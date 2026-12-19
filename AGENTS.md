# AGENTS.md — Dalet v4 Agentic Engineering & Cloud Architecture Blueprint

Bienvenido al repositorio de **Dalet v4**. Cualquier agente principal o subagente que opere en este workspace debe respetar la arquitectura y reglas definidas aquí.

## 1. Arquitectura Cloud & Cognitiva (Dalet v4)
- **Compute & Gateway (`dalet_main.py`):** Proceso único en Render que ejecuta el cliente WebSocket de Discord (`discord.py`) + servidor HTTP Flask de telemetría (`DashboardService`). Entorno (`prod`/`dev`) en `config.py`.
- **Dual-Engine Persistence (`database/turso_client.py` + `database/sqlite_manager.py` + `database/repositories/`):**
  - Datos persistentes en **Turso (libSQL HTTPS)**; mensajes recientes y telemetría en **SQLite WAL** local (`dalet_local.db`, `dalet_dev.db` en dev) y caché en memoria `TTLCache` (`O(1)`).
- **Cerebro Multi-LLM & Enrutamiento (`services/nlp/`, ver abajo; `services/nlp_service.py` es solo un shim de compatibilidad):**
  - `service.py` (orquestador `NLPService`), `routing.py` (salud, Jev, selección), `providers/` (DeepSeek, Gemini, Groq, OpenRouter), `tool_exec.py`, `tools.py`, `prompts.py`, `prompting.py`, `text.py`, `telemetry.py`, `safety.py` (anti-SSRF).
  - **TypeSafe Jev (`System One`):** Clasificación rápida de intención y puerta proactiva (`$0` / baja latencia).
  - **Gemini 3.8 Flash / 2.5 Flash + Groq (Llama 3.3 70B):** Generación conversacional con *Tool Calling* autónomo y rotación automática ante errores `429`.
- **Pirámide Semántica `L0–L3` + Auto-Entrenamiento (`services/memory_service.py`):**
  - `L0`: Historial de canal unificado.
  - `L1`: Átomos cognitivos en `UserMemories` con gating léxico estricto (sin stopwords).
  - `L2`: Escenario activo en `UserPersonas` con decaimiento temporal de 14 días.
  - `L3`: Perfil Persona duradero + calibración social por usuario.
  - `PersonaInsights`: Reglas globales de auto-corrección de personalidad destiladas en una sola pasada (*Single-Pass Background Distillation*).

## 2. Reglas Inquebrantables para Agentes
1. **Cero Emojis en UI de Discord (`.agents/rules/dalet-style.md`):**
   - Prohibido usar emojis coloridos en Embeds, botones o respuestas de comandos. Usa exclusivamente glifos tipográficos de `ui/atoms.py`: `✦`, `▸`, `▫`, `│`, `★`, `✓`, `✕`.
2. **Paridad de Comandos (`Slash /` + `Prefijo d.`):**
   - Todo cambio en los comandos slash (`handlers/dalet_slash_commands.py` + mixins en `handlers/slash/`) debe reflejarse en los de prefijo (`handlers/dalet_osucommands.py` + mixins en `handlers/prefix/`) (`d.top`, `d.rb`, `d.recent`, `d.rs`, `d.rp`, `d.op`).
   - La lógica de cada comando osu! vive una sola vez en `handlers/modules/osu_actions.py` (Spec-034); slash y prefijo solo leen argumentos y envían.
3. **Flujo de entrega (Spec-015):**
   - Rama por spec (`spec-0NN-nombre`), `pytest tests/ -v` en verde y prueba en el bot dev (`DALET_ENV=dev`, prefijo `dd.`) antes de mergear a `main`. Render despliega desde `main`.
   - Dependencias siempre fijadas con `==` en `requirements.txt`; herramientas de test en `requirements-dev.txt`.
   - Specs en `docs/specs/`.
4. **Protecciones de escala (Spec-016..019):**
   - Comandos de osu! nuevos: registrar su bucket en `services/cooldowns.py` (slash y prefijo comparten cooldown). Toda llamada a osu! v2 pasa por `OsuService._request` (cliente compartido, limitador, `Retry-After`).
   - Toda generación de IA pasa por `NLPService.generate_reply`, que aplica el presupuesto de `services/ai_budget.py`; el scope (servidor/usuario/canal) se fija en `before_invoke`, `interaction_check` o `on_message`.
   - Errores: usar `logger.error(..., exc_info=...)`; `services/alerts.py` los envía a `ALERT_WEBHOOK_URL`.
   - Cualquier dato nuevo por usuario debe respetar `privacy.can_store()` y borrarse en `PrivacyService.forget_user()` (`services/privacy_service.py`).
5. **Moderación congelada (Spec-026):**
   - `handlers/dalet_moderation.py` y `services/moderation_service.py` solo reciben bug fixes, sin funciones nuevas. No hay ban ni escaneo de imágenes con IA: la acción más fuerte es timeout y no puede quedar ninguna llamada a Gemini en moderación.
6. **Sincronización Continua VibeWise (`.agents/rules/vibewise.md`):**
   - Mantén sincronizados `handlers/dalet_helpcommands_handlers.py`, `services/changelog_service.py`, `README.md`, `README_ES.md` y el grafo `graphify-out/` (`graphify update .`).

## 3. Ecosistema Agéntico Local (`.agents/`)
- **Skills (`.agents/skills/`):**
  - `dalet-osu-card-craft`: Diseño de embeds de osu!, filtros y gráficos PP.
  - `dalet-persona-calibration`: Calibración de personalidad, memoria `L0–L3`, `GuildCommunityLore` y `PersonaInsights`.
  - `dalet-vibewise-sync`: Sincronización documental y Graphify.
  - `typesafe-ai`: Primitivas de juicio estructurado con TypeSafe Jev.
- **Subagentes Persistentes (`.agents/agents/`):**
  - `osu-ux-engineer`: Especialista en embeds limpios (mobile-first), filtros osu!, `rosu-pp-py` y paridad `/` vs `d.`.
  - `persona-memory-auditor`: Auditor de tono orgánico, atribución multi-usuario, concordancia de género y memoria `L0–L3`.
  - `vibewise-doc-keeper`: Sincronización de `/help` (ES/EN), `changelog_service.py`, READMEs y `graphify update .`.
  - `security-qa-verifier`: Auditoría SSRF/OWASP, aislamiento multi-servidor y verificación integral `pytest`.
- **Plugin & MCP Propio (`.agents/plugins/dalet-devkit/`):**
  - Servidor MCP `dalet-brain-mcp` (`tools/dalet_mcp_server.py`) con acceso directo a la salud de la BD, Pirámide Semántica `L1–L3` y `PersonaInsights`.
- **Hooks de Seguridad (`.agents/hooks.json`):**
  - `PreToolUse` (`tools/dalet_hook_guard.py`): Bloquea comandos destructivos (`git push --force`, borrado de `.env` o `.db`) y audita el uso de herramientas.
