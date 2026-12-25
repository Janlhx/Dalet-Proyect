import asyncio
import inspect
import json
import logging
import os
import re
import time
from datetime import datetime, timezone

logger = logging.getLogger("dalet.services.memory")

_MEMORY_ANALYSIS_PROMPT = """Eres el motor de Pirámide Semántica Cognitiva (L0 -> L1 -> L2 -> L3) y Auto-Calibrador de Personalidad de Dalet (una chica en Discord ingeniosa, sarcástica y directa, pero cómplice y leal con los miembros del servidor, nunca cruel gratuitamente ni robótica).
Tu tarea tiene DOS objetivos en una sola pasada al observar la conversación actual (L0) de {user_name} con Dalet:

[ESTADO ACTUAL DE MEMORIA DEL USUARIO]:
- L3 (Perfil Persona duradero + calibración social): "{current_persona_l3}"
- L2 (Escenario/Contexto activo actual): "{current_scenario_l2}"

[INTERACCIÓN RECIENTE (L0)]:
Usuario ({user_name}): "{user_message}"
Respuesta de Dalet: "{dalet_reply}"

OBJETIVO 1 — MEMORIA DEL USUARIO (`save`: true/false):
Evalúa si este mensaje revela algún rasgo DURADERO, hobby real, carrera/estudios, proyecto importante o la dinámica social que mejor funciona con {user_name} (ej. si le gusta el sarcasmo pesado o prefiere charla más cómplice/relajada).
¡FILTRO ANTI-RUIDO ESTRICTO! Pon `"save": false` y NO guardes como recuerdo:
- Detalles situacionales efímeros o irrelevantes del momento (ej. "tiene Discord en el segundo monitor", "está mirando el chat", "no vio un mensaje", "acaba de entrar").
- Saludos simples, bromas pasajeras sin trasfondo personal, o quejas puntuales del momento.
- Consultas externas puntuales ("qué hora es", "a cómo está el dólar").
- Si actualizas `persona_l3`, incluye siempre una nota breve de calibración social (cómo tratar a este usuario para que la charla fluya genial sin saturarlo con el mismo chiste).

OBJETIVO 2 — AUTO-ENTRENAMIENTO BIDIRECCIONAL DE PERSONALIDAD (`style_lesson`, opcional):
Evalúa la química real entre la respuesta de Dalet (`dalet_reply`) y la reacción del usuario (`user_message`).
NO esperes a que el usuario se queje literalmente ("eres cruel"). Aprende tanto de fricciones implícitas como de aciertos reales:
1. `lesson_type: "correction"` (Fricción o fallo):
   - Fricción implícita: el usuario cortó seco ("ok", "ya", "bueno") o cambió de tema incómodo tras la respuesta de Dalet.
   - Literalidad robótica: Dalet tomó una frase retórica/sarcástica/errata literal dando soporte técnico no pedido.
   - Crueldad gratuita o bucle temático: Dalet atacó pesado sin gracia o forzó/repitió el mismo chiste viejo.
2. `lesson_type: "positive"` (Química y acierto):
   - El usuario reaccionó con risa genuina, complicidad o siguió el hilo animado gracias a un remate seco, brevedad, emoji mudo o nivel exacto de sarcasmo de Dalet.
   - Registra qué enfoque funcionó para replicar esa naturalidad en el servidor.
Si la interacción fue rutinaria/neutra sin una lección clara (ni fallo ni acierto notable), deja `"lesson_type": ""`, `"style_lesson": ""` y `"critique": ""`.

Responde ÚNICAMENTE con un objeto JSON en crudo con esta estructura exacta:
{{
  "save": true | false,
  "topic": "gustos" | "personal" | "humor" | "emocional" | "interaccion" | "general",
  "user_message": "cita o resumen breve de lo que dijo el usuario (si save es true)",
  "dalet_thought": "L1 (Átomo): Hecho concreto duradero o preferencia social de esta interacción en 1 frase (vacío si save es false).",
  "scenario_l2": "L2 (Escenario Actual): En qué anda el usuario últimamente a nivel de estudios, juegos o proyectos reales (máx 2 frases, vacío si save es false).",
  "persona_l3": "L3 (Perfil Persona + Calibración): Identidad estable del usuario, gustos base y cómo calibrar el sarcasmo/complicidad con él/ella (máx 2-3 frases, vacío si save es false).",
  "lesson_type": "correction" | "positive" | "",
  "critique": "Breve diagnóstico de 1 frase (qué falló o qué generó buena química; vacío si no aplica).",
  "style_lesson": "Regla accionable y concisa en 1 frase para calibrar a Dalet en futuras charlas (vacío si no aplica)."
}}
"""

_MEMORY_STOPWORDS = {
    # Español
    "que",
    "con",
    "por",
    "para",
    "una",
    "uno",
    "unos",
    "unas",
    "los",
    "las",
    "del",
    "como",
    "cómo",
    "pero",
    "este",
    "esta",
    "esto",
    "estos",
    "estas",
    "eso",
    "esa",
    "esos",
    "esas",
    "aquel",
    "mas",
    "más",
    "muy",
    "sin",
    "sobre",
    "entre",
    "hasta",
    "desde",
    "cuando",
    "cuándo",
    "donde",
    "dónde",
    "quien",
    "quién",
    "cual",
    "cuál",
    "todo",
    "toda",
    "todos",
    "todas",
    "hacer",
    "hace",
    "hizo",
    "tiene",
    "tengo",
    "tienes",
    "estoy",
    "está",
    "estas",
    "estás",
    "estaban",
    "eres",
    "soy",
    "somos",
    "fue",
    "fueron",
    "son",
    "era",
    "eran",
    "hay",
    "algo",
    "nada",
    "poco",
    "mucho",
    "muchos",
    "muchas",
    "tambien",
    "también",
    "solo",
    "sólo",
    "mejor",
    "peor",
    "creo",
    "dice",
    "dijo",
    "decir",
    "puede",
    "puedo",
    "puedes",
    "quiero",
    "quieres",
    "siento",
    "parece",
    "porque",
    "porqué",
    "pues",
    "entonces",
    "ahora",
    "antes",
    "despues",
    "después",
    "siempre",
    "nunca",
    "cada",
    "otro",
    "otra",
    "otros",
    "otras",
    "mismo",
    "misma",
    "tanto",
    "tanta",
    "algun",
    "algún",
    "alguna",
    "alguien",
    "nadie",
    "hola",
    "buenas",
    "buenos",
    "dias",
    "días",
    "noches",
    "tardes",
    "gracias",
    "favor",
    "dalet",
    "bot",
    "server",
    "servidor",
    "canal",
    "chat",
    "mensaje",
    "usuario",
    "cosa",
    "cosas",
    "vez",
    "veces",
    "bien",
    "mal",
    "ver",
    "ves",
    "mira",
    "oye",
    "sabes",
    "sabe",
    "mis",
    "tus",
    "sus",
    "nos",
    "les",
    # Inglés
    "the",
    "and",
    "for",
    "that",
    "this",
    "with",
    "from",
    "your",
    "have",
    "has",
    "had",
    "are",
    "was",
    "were",
    "been",
    "what",
    "when",
    "where",
    "which",
    "who",
    "whom",
    "whose",
    "why",
    "how",
    "about",
    "into",
    "over",
    "after",
    "before",
    "between",
    "under",
    "again",
    "further",
    "then",
    "once",
    "here",
    "there",
    "all",
    "any",
    "both",
    "each",
    "few",
    "more",
    "most",
    "other",
    "some",
    "such",
    "only",
    "own",
    "same",
    "than",
    "too",
    "very",
    "can",
    "will",
    "just",
    "should",
    "now",
    "like",
    "know",
    "think",
    "want",
    "need",
    "make",
    "made",
    "take",
}

_EXPLICIT_SELF_MEMORY_TRIGGERS = (
    "recuerdas",
    "te acuerdas",
    "qué sabes de mí",
    "que sabes de mi",
    "me conoces",
    "quién soy",
    "quien soy",
    "mi memoria",
    "sobre mí",
    "sobre mi",
    "remember me",
    "what do you know about me",
    "who am i",
)


def _extract_meaningful_words(text: str) -> set[str]:
    """Extrae palabras con carga semántica real filtrando stopwords y términos cortos."""
    if not text:
        return set()
    raw_words = re.findall(r"[a-záéíóúüñ]{3,}", text.lower())
    return {w for w in raw_words if w not in _MEMORY_STOPWORDS and len(w) >= 3}


def _parse_timestamp_age(ts_str: str) -> tuple[float | None, str]:
    """
    Calcula la antigüedad en días y una etiqueta legible (ej. 'hace 3 días', 'hace 2 meses')
    a partir de un timestamp ISO o SQLite ('YYYY-MM-DD HH:MM:SS').
    """
    if not ts_str or not str(ts_str).strip():
        return None, ""
    try:
        clean = str(ts_str).strip().replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        now = datetime.now(timezone.utc)
        delta_days = max(0.0, (now - dt).total_seconds() / 86400.0)
        if delta_days < 1.0:
            return delta_days, "hoy"
        if delta_days < 2.0:
            return delta_days, "ayer"
        if delta_days < 14.0:
            return delta_days, f"hace {int(delta_days)} días"
        if delta_days < 60.0:
            weeks = max(2, int(delta_days // 7))
            return delta_days, f"hace {weeks} semanas"
        months = max(2, int(delta_days // 30))
        return delta_days, f"hace {months} meses"
    except Exception:
        return None, ""


def _record_age_seconds(record) -> float | None:
    """Antigüedad en segundos de un mensaje de L0 (None si no tiene timestamp: está en el buffer, es reciente)."""
    ts = record.get("timestamp") if hasattr(record, "get") else None
    if ts is None:
        ts = record.get("Timestamp") if hasattr(record, "get") else None
    if not ts:
        return None
    age_days, _ = _parse_timestamp_age(str(ts))
    return None if age_days is None else age_days * 86400.0


def _filter_fresh_history(records: list, window_sec: float, stale_keep: int) -> tuple[list, bool]:
    """Spec-024: quita del historial (L0) los mensajes de hace más de `window_sec`.

    `records` viene del más nuevo al más viejo. Si no queda ninguno reciente, conserva los
    `stale_keep` más nuevos y devuelve stale_only=True para que el prompt los marque como viejos.
    """
    fresh = []
    for rec in records:
        age = _record_age_seconds(rec)
        if age is None or age <= window_sec:
            fresh.append(rec)
        else:
            break  # ordenados del más nuevo al más viejo: a partir de aquí todo es viejo
    if fresh:
        return fresh, False
    return list(records[:stale_keep]), bool(records)


# Modelo de Groq para la destilación de memoria (catálogo vigente: GET /openai/v1/models).
DEFAULT_MEMORY_GROQ_MODEL = "openai/gpt-oss-120b"
# Tope de respuesta para la destilación en Groq: el JSON de memoria es corto y así la petición
# entera (prompt + max_tokens) queda bajo el TPM del plan gratis (ver services/nlp/groq_limits.py).
_MEMORY_GROQ_MAX_TOKENS = 1024
_MEMORY_ALERT_INTERVAL_S = 3600.0
_last_memory_alert_ts = 0.0


def _provider_key(nlp_service, attr: str, env_name: str) -> str:
    """Clave del proveedor: del NLPService si existe (str), o del entorno si no hay servicio."""
    if nlp_service is not None:
        val = getattr(nlp_service, attr, None)
        return val.strip() if isinstance(val, str) else ""
    return (os.getenv(env_name) or "").strip()


def _memory_providers(nlp_service) -> list[tuple[str, str]]:
    """Orden de la cascada de memoria: DeepSeek -> Groq -> Gemini (opcional)."""
    order = (
        ("deepseek", "deepseek_api_key", "DEEPSEEK_API_KEY"),
        ("groq", "groq_api_key", "GROQ_API_KEY"),
        ("gemini", "gemini_api_key", "GEMINI_API_KEY"),
    )
    out = []
    for name, attr, env_name in order:
        key = _provider_key(nlp_service, attr, env_name)
        if key:
            out.append((name, key))
    return out


def _record_memory_usage(
    nlp_service, provider: str, p_tokens: int, c_tokens: int, cost: float, latency_ms: int
) -> None:
    """Registra tokens igual que los proveedores del chat (telemetría + presupuesto de IA)."""
    telemetry = getattr(nlp_service, "telemetry", None)
    if isinstance(telemetry, dict) and isinstance(telemetry.get(provider), dict):
        bucket = telemetry[provider]
        try:
            bucket["requests"] += 1
            bucket["prompt_tokens"] += p_tokens
            bucket["completion_tokens"] += c_tokens
            lat = bucket.get("latencies_ms")
            if isinstance(lat, list):
                lat.append(latency_ms)
                if len(lat) > 50:
                    lat.pop(0)
        except Exception:
            pass
    recorder = getattr(nlp_service, "_record_telemetry_delta", None)
    if recorder is not None and inspect.iscoroutinefunction(recorder):
        try:
            asyncio.get_running_loop().create_task(recorder(provider, 1, p_tokens, c_tokens, cost))
        except RuntimeError:
            pass


def _alert_memory_failure(failed: list[str]) -> None:
    """Todos los proveedores fallaron: log + alerta al webhook (máx 1 por hora)."""
    global _last_memory_alert_ts
    providers = ", ".join(failed) or "ninguno"
    logger.warning(f"[MEMORY] Destilación fallida: todos los proveedores fallaron ({providers}).")
    now = time.time()
    if now - _last_memory_alert_ts < _MEMORY_ALERT_INTERVAL_S:
        return
    _last_memory_alert_ts = now
    try:
        from services.alerts import notify

        notify(
            "Memoria de Dalet sin proveedor",
            f"La destilación de memoria L1-L3 / PersonaInsights falló en todos los proveedores ({providers}). "
            "No se están guardando recuerdos nuevos. Revisa claves, saldo y modelos.",
            color=0xED4245,
        )
    except Exception:
        pass


_VALID_PRUNE_REASONS = ("contradiction", "dead_joke", "expired")
_PROTECTED_MEMORY_TOPICS = ("manual", "explicit", "nombre", "name", "identity")
_PROTECTED_MEMORY_PREFIXES = ("recuerda que", "remember that", "mi nombre es", "my name is")


def _is_protected_manual_memory(mem: dict) -> bool:
    """True si el recuerdo fue guardado explícitamente por el usuario y nunca debe podarse solo."""
    topic = str(mem.get("topic") or "").strip().lower()
    if topic in _PROTECTED_MEMORY_TOPICS:
        return True
    content = str(mem.get("content") or "").strip().lower()
    user_msg = str(mem.get("user_message") or "").strip().lower()
    return any(content.startswith(p) or user_msg.startswith(p) for p in _PROTECTED_MEMORY_PREFIXES)


def _prune_mode() -> str:
    """Modo de poda automática: 'shadow' (por defecto, solo registra) o 'live' (borra con tope)."""
    mode = (os.getenv("MEMORY_PRUNE_MODE") or "shadow").strip().lower()
    return mode if mode in ("shadow", "live") else "shadow"


def _prune_daily_limit() -> int:
    try:
        return max(0, int((os.getenv("MEMORY_PRUNE_DAILY_LIMIT") or "3").strip()))
    except ValueError:
        return 3


class MemoryService:
    """
    Servicio de memoria cognitiva para Dalet basado en Pirámide Semántica (L0 -> L1 -> L2 -> L3).
    - L3 (Persona): Identidad estable, rasgos base y relación con Dalet.
    - L2 (Scenario): Contexto activo, proyectos actuales y estado reciente (caduca tras 14 días).
    - L1 (Atom): Hechos puntuales y conclusiones granulares en UserMemories (solo por relevancia estricta).
    - L0 (Conversation): Historial reciente de mensajes del canal.
    """

    SCENARIO_L2_MAX_AGE_DAYS = 14.0  # L2 deja de inyectarse como 'actual' si lleva >14 días sin cambios
    ATOM_L1_MAX_AGE_DAYS = 60.0  # Átomos L1 >60 días requieren coincidencia fuerte (>=2 palabras clave)
    MEMORY_INJECTION_COOLDOWN_SEC = 600.0  # 10 min entre inyecciones pasivas de L3/L2 al mismo usuario
    L0_FRESH_WINDOW_SEC = 30 * 60.0  # Spec-024: el chat de hace > 30 min ya no cuenta como conversación actual
    L0_STALE_KEEP = 2  # si no hay nada reciente, se dejan como mucho 2 mensajes viejos etiquetados
    L1_MIN_OVERLAP = 2  # Spec-024: un recuerdo necesita >= 2 palabras clave en común para inyectarse

    def __init__(self, user_repo):
        self.repo = user_repo
        self.max_db_history = 10  # Ventana optimizada de mensajes (L0)
        self.max_atoms_per_user = 20  # Tope de átomos L1 por usuario tras consolidar en L2/L3
        self._user_memory_cooldown: dict[int, float] = {}  # {user_id: last_analysis_timestamp}
        self._memory_injection_cooldown: dict[int, float] = {}  # {user_id: last_context_injection_ts}
        # Spec-030: {(canal, usuario): {"moment", "opinion", "question"}}; caduca solo si no hubo respuesta
        from cachetools import TTLCache

        self._last_flavor = TTLCache(maxsize=2000, ttl=300)
        # Spec-035: contador diario (UTC) de podas automáticas por usuario
        self._prune_day: str = ""
        self._prune_daily_counts: dict[int, int] = {}

    async def _apply_obsolete_memories(
        self,
        user_id: int,
        user_name: str,
        raw_obsolete,
        prune_candidates: dict[int, dict],
    ) -> list[dict]:
        """Valida y aplica (o solo registra en shadow mode) los átomos L1 obsoletos (Spec-035)."""
        if not prune_candidates or not isinstance(raw_obsolete, list):
            return []

        from datetime import datetime, timezone

        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        if today != self._prune_day:
            self._prune_day = today
            self._prune_daily_counts.clear()

        mode = _prune_mode()
        daily_limit = _prune_daily_limit()
        used_today = self._prune_daily_counts.get(int(user_id), 0)
        remaining = max(0, daily_limit - used_today) if mode == "live" else 2
        if mode == "live" and remaining <= 0:
            logger.info(f"[MEMORY PRUNE][LIMIT] {user_name} ({user_id}) ya alcanzó el tope diario ({daily_limit}).")
            return []

        accepted = []
        seen_ids = set()
        for item in raw_obsolete:
            if len(accepted) >= min(2, remaining):
                break
            if not isinstance(item, dict):
                continue
            try:
                mid = int(item.get("id"))
            except (TypeError, ValueError):
                continue
            reason = str(item.get("reason") or "").strip().lower()
            if mid not in prune_candidates or mid in seen_ids or reason not in _VALID_PRUNE_REASONS:
                continue
            seen_ids.add(mid)
            atom = prune_candidates[mid]
            note = str(item.get("note") or "").strip()[:140]
            accepted.append(
                {
                    "id": mid,
                    "reason": reason,
                    "note": note,
                    "topic": atom.get("topic") or "general",
                    "content": str(atom.get("content") or "")[:140],
                }
            )

        if not accepted:
            return []

        if mode == "shadow":
            for entry in accepted:
                logger.info(
                    f"🧠 [MEMORY PRUNE][SHADOW] {user_name} id={entry['id']} "
                    f"reason={entry['reason']} note='{entry['note']}' content='{entry['content']}'"
                )
            return accepted

        if hasattr(self.repo, "delete_user_memories_by_ids"):
            deleted = await self.repo.delete_user_memories_by_ids(user_id, [e["id"] for e in accepted])
            self._prune_daily_counts[int(user_id)] = used_today + deleted
            for entry in accepted:
                logger.info(
                    f"🧠 [MEMORY PRUNE][LIVE] {user_name} id={entry['id']} "
                    f"reason={entry['reason']} note='{entry['note']}' content='{entry['content']}'"
                )
        return accepted

    async def get_relevant_context(
        self,
        channel_id: int,
        user_id: int,
        current_message: str,
        check_user_memory: bool = True,
        bot_id: int = None,
        bot_name: str = "Dalet",
        user_name: str = "Usuario",
        server_id: int = None,
    ) -> str:
        """
        Construye el contexto de conversación Top-Down usando la Pirámide Semántica:
        1. L3 (Persona) + L2 (Escenario Actual vigente) desde UserPersonas, sujeto a cooldown anti-repetición
        2. L1 (Átomos relevantes) desde UserMemories (SOLO si hay coincidencia semántica real con el mensaje actual)
        3. L0 (Chat reciente del canal)
        """
        history_section = []

        # Ajustar límite de mensajes según longitud del mensaje actual (mínimo 6 para no perder contexto)
        msg_len = len(current_message.split())
        history_limit = 6 if msg_len <= 3 else self.max_db_history

        # 1. Capa L0: Historial Unificado del Canal
        try:
            db_history = await self.repo.get_channel_messages(channel_id, history_limit)
            if db_history:
                db_history, stale_only = _filter_fresh_history(db_history, self.L0_FRESH_WINDOW_SEC, self.L0_STALE_KEEP)
                if stale_only:
                    history_section.append(
                        "(Nota: estos mensajes son de hace más de 30 min; no son la conversación actual. "
                        "No los retomes salvo que el usuario se refiera a ellos.)"
                    )
                for record in reversed(db_history):
                    rec_uid = record.get('user_id') or record.get('UserID')
                    usr = record.get('username') or record.get('UserName') or 'Desconocido'
                    cnt = record.get('content') or record.get('Content') or ''
                    if not cnt.strip():
                        continue

                    is_bot = False
                    if bot_id and rec_uid == bot_id:
                        is_bot = True
                    elif usr.lower() in ("dalet", (bot_name or "").lower()):
                        is_bot = True

                    if is_bot:
                        author_tag = f"Tú ({bot_name})"
                    elif rec_uid and user_id and rec_uid == user_id:
                        author_tag = f"{usr} (habla ahora)"
                    else:
                        author_tag = usr
                    history_section.append(f"{author_tag}: {cnt}")
        except Exception as e:
            logger.error(f"Error obteniendo historial L0: {e}")

        # 2. Capas L3 (Persona), L2 (Escenario) y L1 (Átomos) sobre el usuario
        pyramid_lines = []
        if check_user_memory:
            now = time.time()
            lower_current = (current_message or "").lower()
            explicit_self_query = any(trig in lower_current for trig in _EXPLICIT_SELF_MEMORY_TRIGGERS)
            last_injected = self._memory_injection_cooldown.get(user_id, 0.0)
            in_cooldown = (now - last_injected) < self.MEMORY_INJECTION_COOLDOWN_SEC and not explicit_self_query

            # 2a. Consultar L1 primero para saber si el usuario tocó un tema específico de su memoria
            matched_l1 = []
            try:
                memories_raw = await self.repo.get_all_user_memories(user_id)
                if memories_raw:
                    msg_words = _extract_meaningful_words(current_message)

                    def _extract(row):
                        if hasattr(row, "get"):
                            return (
                                row.get("user_message") or row.get("UserMessage") or "",
                                row.get("dalet_thought") or row.get("DaletThought") or "",
                                row.get("content") or row.get("Content") or "",
                                row.get("topic") or row.get("Topic") or "general",
                                row.get("timestamp") or row.get("Timestamp") or "",
                            )
                        try:
                            return (
                                row["user_message"],
                                row["dalet_thought"],
                                row["content"],
                                row.get("topic", "general"),
                                row.get("timestamp", ""),
                            )
                        except Exception:
                            u = row[2] if len(row) > 2 else ""
                            d = row[3] if len(row) > 3 else ""
                            c = row[1] if len(row) > 1 else str(row)
                            t = row[0] if len(row) > 0 else "general"
                            ts = row[4] if len(row) > 4 else ""
                            return (u or "", d or "", c or "", t or "general", ts or "")

                    for m in memories_raw:
                        u_msg, d_th, cnt, topic, ts_val = _extract(m)
                        search_text = f"{u_msg} {d_th} {cnt}"
                        mem_words = _extract_meaningful_words(search_text)
                        overlap = mem_words & msg_words

                        # Spec-024: una sola palabra en común no basta (era la causa de recuerdos colados);
                        # se exigen >= 2 palabras clave salvo que el usuario pregunte por su memoria.
                        if len(overlap) < self.L1_MIN_OVERLAP and not explicit_self_query:
                            continue

                        age_days, age_label = _parse_timestamp_age(ts_val)
                        # Si el recuerdo tiene más de 60 días, exigir al menos 3 palabras clave en común
                        if (
                            age_days is not None
                            and age_days > self.ATOM_L1_MAX_AGE_DAYS
                            and len(overlap) < 3
                            and not explicit_self_query
                        ):
                            continue

                        age_tag = f" [{age_label}]" if age_label else ""
                        line = ""
                        if d_th:
                            line = f"• [L1 - Átomo ({topic}){age_tag}]: {d_th}"
                            if u_msg:
                                line += f' (Dijo: "{u_msg[:100]}")'
                        elif cnt:
                            line = f"• [L1 - Dato ({topic}){age_tag}]: {cnt}"

                        if line:
                            matched_l1.append((len(overlap), line))

                    # Ordenar por mayor número de palabras clave en común y tomar máx 2
                    matched_l1.sort(key=lambda item: item[0], reverse=True)
            except Exception as e:
                logger.error(f"Error obteniendo recuerdos L1 de usuario: {e}")

            # 2b. Consultar L3 y L2 (UserPersonas) solo si no está en cooldown o si hay match temático L1 / consulta explícita
            if not in_cooldown or matched_l1 or explicit_self_query:
                try:
                    if hasattr(self.repo, "get_user_persona"):
                        persona_data = await self.repo.get_user_persona(user_id)
                        if persona_data:
                            s_l2 = (persona_data.get("scenario_l2") or "").strip()
                            updated_at = persona_data.get("updated_at") or ""
                            age_days, age_label = _parse_timestamp_age(updated_at)

                            # Spec-024: L3 ya no va aquí; viaja en cada respuesta dentro del dial de tono
                            # (ver get_tone_profile), así que la pirámide solo lleva hechos (L2/L1).
                            # Solo inyectar L2 si sigue vigente (<= 14 días) o no tiene timestamp antiguo
                            if s_l2 and (age_days is None or age_days <= self.SCENARIO_L2_MAX_AGE_DAYS):
                                l2_tag = f" ({age_label})" if age_label else ""
                                pyramid_lines.append(f"• [L2 - Escenario Actual{l2_tag}]: {s_l2}")
                except Exception as e:
                    logger.error(f"Error obteniendo UserPersona (L2/L3): {e}")

                for _, l1_line in matched_l1[:2]:
                    pyramid_lines.append(l1_line)

                if pyramid_lines:
                    self._memory_injection_cooldown[user_id] = now

        # Construir contexto final con directiva estricta anti-repetición
        final_parts = []

        # 2d. Inyectar Memoria Ligera de Servidor (GuildCommunityLore - $0 Costo Extra)
        if server_id and hasattr(self.repo, "get_guild_lore"):
            try:
                server_lores = await self.repo.get_guild_lore(server_id)
                if server_lores:
                    msg_words = _extract_meaningful_words(current_message)
                    matched_lore = []
                    for item in server_lores:
                        t = (item.get("Topic") or "").strip()
                        s = (item.get("LoreSummary") or "").strip()
                        if not t or not s:
                            continue
                        topic_words = _extract_meaningful_words(f"{t} {s}")
                        if topic_words & msg_words:
                            matched_lore.append(f"• [{t}]: {s}")
                    if matched_lore:
                        final_parts.append(
                            "[MEMORIA Y MEMES DEL SERVIDOR (Contexto Comunitario)]:\n"
                            + "\n".join(matched_lore[:2])
                            + "\n(Nota: Es contexto pasivo de fondo. Úsalo con sutileza solo si encaja de verdad, sin forzar chistes ni repetirlos como disco rayado)."
                        )
            except Exception as e:
                logger.debug(f"Error consultando GuildCommunityLore: {e}")

        # 2c. Inyectar reglas globales de auto-calibración de personalidad aprendidas por Dalet
        try:
            # Spec-024: solo lecciones de este usuario / este servidor (+ semillas del sistema), nunca de otro server
            if hasattr(self.repo, "get_scoped_persona_insights"):
                rules = await self.repo.get_scoped_persona_insights(user_id, server_id, limit=3)
                if rules:
                    rule_lines = [f"• {r}" for r in rules]
                    if rule_lines:
                        final_parts.append(
                            "[AUTO-CALIBRACIÓN DE PERSONALIDAD APRENDIDA (Lecciones propias de Dalet)]:\n"
                            + "\n".join(rule_lines)
                        )
        except Exception as e:
            logger.debug(f"Error obteniendo PersonaInsights: {e}")

        if pyramid_lines:
            header = f"[PIRÁMIDE SEMÁNTICA DE {user_name.upper()} (L2 -> L1)]:\n" + "\n".join(pyramid_lines)
            instruction = (
                "[DIRECTIVA DE MEMORIA PASIVA — ANTI-REPETICIÓN]:\n"
                f"Esta es tu memoria interna sobre {user_name}. Es SOLO contexto silencioso de fondo.\n"
                "- PROHIBIDO sacar a colación gustos, estudios, proyectos o anécdotas de esta lista si el usuario está hablando de otra cosa.\n"
                "- NO repitas chistes ni referencias a recuerdos viejos que no vengan al caso con el mensaje actual.\n"
                "- Enfócate en responder directamente a lo que dice AHORA y al CHAT RECIENTE (L0)."
            )
            final_parts.append(f"{header}\n\n{instruction}")

        # Spec-030: chiste interno del servidor y su opinión (también en lo proactivo; nada personal)
        if server_id:
            history_text = " ".join(history_section[-6:])
            for line in await self._server_flavor_lines(channel_id, user_id, server_id, current_message, history_text):
                final_parts.append(line)

        # Spec-029: hitos de osu! de quien habla (solo menciones directas; nunca en lo proactivo)
        if check_user_memory:
            osu_line = await self._osu_milestone_line(user_id, server_id, user_name, current_message)
            if osu_line:
                final_parts.append(osu_line)

        if history_section:
            final_parts.append("CHAT RECIENTE (L0):\n" + "\n".join(history_section))

        return "\n\n".join(final_parts) if final_parts else "Sin historial previo."

    async def get_tone_profile(self, user_id: int, server_id: int | None) -> tuple[str, str]:
        """Spec-024: devuelve (familiaridad, calibración) para el dial de tono.

        - familiaridad: new / regular / close según la actividad del usuario EN ESTE servidor
        - calibración: el perfil L3 del usuario (cómo tratarlo), recortado; se inyecta en cada respuesta
        """
        from services.persona.tone import FAMILIARITY_NEW, classify_familiarity

        persona_l3 = ""
        try:
            if hasattr(self.repo, "get_user_persona"):
                persona = await self.repo.get_user_persona(user_id)
                if persona:
                    persona_l3 = (persona.get("persona_l3") or "").strip()
        except Exception as e:
            logger.debug(f"[TONE] No se pudo leer L3 de {user_id}: {e}")

        activity = {"total_messages": 0, "days_active": 0}
        try:
            if hasattr(self.repo, "get_user_server_activity"):
                activity = await self.repo.get_user_server_activity(user_id, server_id) or activity
        except Exception as e:
            logger.debug(f"[TONE] No se pudo leer actividad de {user_id}: {e}")
            return FAMILIARITY_NEW, persona_l3[:240]

        familiarity = classify_familiarity(
            activity.get("total_messages", 0), activity.get("days_active", 0), persona_l3
        )
        return familiarity, persona_l3[:240]

    async def _server_flavor_lines(
        self, channel_id: int, user_id: int, server_id: int, current_message: str, history_text: str
    ) -> list[str]:
        """Spec-030: como mucho un chiste interno y una opinión. Guarda lo elegido para `after_reply`."""
        lines = []
        picked = {"moment": None, "opinion": None, "question": current_message}
        try:
            from services.privacy_service import privacy

            server_memory = await privacy.is_server_memory_enabled(server_id)
        except Exception:
            server_memory = False
        try:
            from services.persona.opinions import get_opinion_service

            lang = (
                "es"
                if re.search(r"\b(que|qué|de|el|la|es|por|pero|como|cómo)\b", (current_message or "").lower())
                else "en"
            )
            opinion = await get_opinion_service().opinion_for(current_message, lang)
            if opinion:
                lines.append(opinion["line"])
                picked["opinion"] = opinion
        except Exception as e:
            logger.debug(f"Error eligiendo opinión: {e}")
        if server_memory:
            try:
                from services.persona.moments import get_moment_service

                words = _extract_meaningful_words(current_message) | _extract_meaningful_words(history_text)
                moment = await get_moment_service().pick_callback(server_id, channel_id, words)
                if moment:
                    lines.append(get_moment_service().callback_line(moment))
                    picked["moment"] = moment
            except Exception as e:
                logger.debug(f"Error eligiendo momento: {e}")
        self._last_flavor[(channel_id, user_id)] = picked
        return lines

    def take_flavor(self, channel_id: int, user_id: int) -> dict:
        """Lo que se inyectó en el último contexto de este usuario en este canal (y se olvida)."""
        return self._last_flavor.pop((channel_id, user_id), None) or {}

    @staticmethod
    async def _osu_milestone_line(user_id: int, server_id, user_name: str, current_message: str) -> str | None:
        try:
            from services.nlp.tools import OSU_TRIGGER_KEYWORDS
            from services.osu_milestones import get_milestone_service

            lower = (current_message or "").lower()
            is_osu = any(kw in lower for kw in OSU_TRIGGER_KEYWORDS)
            return await get_milestone_service().context_line(user_id, server_id, user_name, is_osu)
        except Exception as e:
            logger.debug(f"Error obteniendo hitos de osu!: {e}")
            return None

    @staticmethod
    async def _privacy_allows(user_id: int) -> bool:
        """Spec-019: no construir memoria si el usuario hizo opt-out o el servidor la apagó."""
        try:
            from services.ai_budget import get_ai_scope
            from services.privacy_service import privacy

            return await privacy.can_store(user_id, get_ai_scope().server_id)
        except Exception:
            return True

    async def add_memory(
        self,
        user_id: int,
        user_name: str,
        content: str,
        topic: str = "general",
        user_message: str | None = None,
        dalet_thought: str | None = None,
    ):
        """Guarda un recuerdo atómico (L1) sobre el usuario en la BD."""
        if not await self._privacy_allows(user_id):
            return None
        return await self.repo.add_user_memory(
            user_id=user_id,
            user_name=user_name,
            content=content,
            topic=topic,
            user_message=user_message,
            dalet_thought=dalet_thought,
        )

    async def analyze_and_record_memory(
        self,
        user_id: int,
        user_name: str,
        user_message: str,
        dalet_reply: str,
        nlp_service,
        server_id: int | None = None,
        opinion_stance: str | None = None,
        on_opinion_pushback=None,
    ):
        """
        Destilación Single-Pass en background (L0 -> L1 + L2 + L3 + PersonaInsights):
        1. Recupera L3 (Persona) y L2 (Escenario) actuales del usuario.
        2. Analiza con Gemini si el mensaje aporta información significativa o una lección de estilo para Dalet.
        3. Guarda el nuevo átomo L1, evoluciona L2 y L3 en UserPersonas, poda átomos L1 antiguos (>20)
           y registra lecciones de auto-calibración en PersonaInsights si aplica.
        """
        if not user_message or not dalet_reply or not nlp_service:
            return

        if not await self._privacy_allows(user_id):
            return

        clean_msg = user_message.strip()
        lower_msg = clean_msg.lower()

        # Detectar si el mensaje contiene feedback directo sobre la actitud/tono de Dalet
        tone_feedback_keywords = (
            "grosera",
            "cruel",
            "arrogante",
            "pesada",
            "odiosa",
            "borde",
            "mala onda",
            "hostil",
            "literal",
            "repetitiva",
            "cortante",
            "rude",
            "mean",
            "arrogant",
        )
        has_tone_feedback = any(kw in lower_msg for kw in tone_feedback_keywords)

        # Filtros rápidos heurísticos (0 costo de tokens para mensajes triviales salvo que sea feedback de tono)
        words = clean_msg.split()
        if not has_tone_feedback and (len(words) < 4 or len(clean_msg) < 15):
            return

        trivial_phrases = (
            "hola",
            "buenos dias",
            "buenas noches",
            "buenas tardes",
            "adios",
            "chao",
            "jaja",
            "jajaja",
            "xd",
            "ok",
            "vale",
            "dale",
            "que tal",
            "como estas",
            "dalet on",
            "estoy on",
            "gracias",
        )
        if any(lower_msg == t for t in trivial_phrases):
            return

        # Cooldown por usuario: máx 1 análisis cada 30s (o 5s si hay feedback explícito de tono)
        now = time.time()
        last_time = self._user_memory_cooldown.get(user_id, 0.0)
        cooldown_window = 5.0 if has_tone_feedback else 30.0
        if (now - last_time) < cooldown_window:
            return

        self._user_memory_cooldown[user_id] = now

        # Ejecutar análisis cognitivo con cascada Multi-LLM (DeepSeek -> Groq -> Gemini opcional)
        try:
            if not _memory_providers(nlp_service):
                return

            # Obtener L3 y L2 actuales para que evolucionen incrementalmente
            current_l3 = "Sin perfil previo registrado."
            current_l2 = "Sin escenario activo registrado."
            if hasattr(self.repo, "get_user_persona"):
                existing_persona = await self.repo.get_user_persona(user_id)
                if existing_persona:
                    current_l3 = existing_persona.get("persona_l3") or current_l3
                    current_l2 = existing_persona.get("scenario_l2") or current_l2

            # Spec-035: candidatos L1 podables (excluye recuerdos manuales/explícitos)
            prune_candidates: dict[int, dict] = {}
            if hasattr(self.repo, "get_user_memories_with_ids"):
                try:
                    raw_atoms = await self.repo.get_user_memories_with_ids(user_id, limit=20)
                    for atom in raw_atoms or []:
                        mid = atom.get("memory_id")
                        if mid is None or _is_protected_manual_memory(atom):
                            continue
                        prune_candidates[int(mid)] = atom
                except Exception as e:
                    logger.debug(f"[MEMORY PRUNE] Error obteniendo candidatos L1: {e}")

            prompt = _MEMORY_ANALYSIS_PROMPT.format(
                user_name=user_name,
                current_persona_l3=current_l3[:500],
                current_scenario_l2=current_l2[:400],
                user_message=clean_msg[:300],
                dalet_reply=dalet_reply[:300],
            )
            if opinion_stance:
                # Spec-030: una sola señal extra dentro de la misma llamada (sin costo de otra llamada)
                prompt += (
                    f"\n\nAdemás: en esta respuesta Dalet sostuvo esta opinión: \"{opinion_stance[:160]}\". "
                    f"Agrega al JSON la clave \"opinion_pushback\": true si {user_name} le lleva claramente la "
                    "contraria a esa opinión; si no, false."
                )
            if prune_candidates:
                lines = [
                    f"- id={mid} | {str(a.get('topic') or 'general')[:24]} | {str(a.get('content') or '')[:140]}"
                    for mid, a in list(prune_candidates.items())[:15]
                ]
                prompt += (
                    "\n\nRecuerdos L1 activos de este usuario (NO incluir si siguen vigentes o hay duda):\n"
                    + "\n".join(lines)
                    + '\nAgrega al JSON la clave opcional "obsolete_memories": [{"id": <int>, '
                    '"reason": "contradiction" | "dead_joke" | "expired", "note": "<breve>"}] '
                    "SOLO si el mensaje actual contradice explícitamente un recuerdo, declara muerto/raro un chiste viejo "
                    "o confirma que un evento con fecha ya pasó. Máximo 2 elementos; si no aplica, []."
                )

            http_client = getattr(nlp_service, "_http_client", None)
            close_client = False
            if not http_client:
                import httpx

                http_client = httpx.AsyncClient(timeout=10.0)
                close_client = True

            try:
                result = await self._call_memory_llm(http_client, prompt, nlp_service=nlp_service)
                if not isinstance(result, dict):
                    return

                if opinion_stance and on_opinion_pushback and result.get("opinion_pushback") is True:
                    try:
                        await on_opinion_pushback()
                    except Exception as e:
                        logger.debug(f"Error registrando desacuerdo con opinión: {e}")

                # Spec-035: poda selectiva de átomos L1 obsoletos (shadow por defecto)
                if prune_candidates and result.get("obsolete_memories"):
                    try:
                        await self._apply_obsolete_memories(
                            user_id=user_id,
                            user_name=user_name,
                            raw_obsolete=result.get("obsolete_memories"),
                            prune_candidates=prune_candidates,
                        )
                    except Exception as e:
                        logger.debug(f"[MEMORY PRUNE] Error aplicando poda selectiva: {e}")

                thought = (result.get("dalet_thought") or result.get("atom_l1") or result.get("thought") or "").strip()

                if result.get("save") and thought:
                    usr_quote = result.get("user_message", clean_msg[:120])
                    topic = result.get("topic", "general")
                    new_l2 = (result.get("scenario_l2") or "").strip()
                    new_l3 = (result.get("persona_l3") or "").strip()

                    # 1. Guardar nuevo Átomo L1
                    await self.add_memory(
                        user_id=user_id,
                        user_name=user_name,
                        content=thought,
                        topic=topic,
                        user_message=usr_quote,
                        dalet_thought=thought,
                    )

                    # 2. Evolucionar L2 (Escenario) y L3 (Persona) si el modelo los sintetizó
                    if (new_l2 or new_l3) and hasattr(self.repo, "upsert_user_persona"):
                        await self.repo.upsert_user_persona(
                            user_id=user_id,
                            user_name=user_name,
                            persona_l3=new_l3
                            or (current_l3 if current_l3 != "Sin perfil previo registrado." else thought),
                            scenario_l2=new_l2
                            or (current_l2 if current_l2 != "Sin escenario activo registrado." else thought),
                        )

                    # 3. Podar átomos L1 antiguos más allá del límite (ej. 20)
                    if hasattr(self.repo, "prune_old_user_memories"):
                        await self.repo.prune_old_user_memories(user_id, max_atoms=self.max_atoms_per_user)

                    logger.info(f"🧠 [MEMORY PYRAMID] L1/L2/L3 actualizado para {user_name} ({topic}): '{thought}'")

                # 4. Registrar lección de auto-calibración bidireccional (fricción implícita o química positiva)
                style_lesson = (result.get("style_lesson") or "").strip()
                critique = (result.get("critique") or "").strip()
                lesson_type = (result.get("lesson_type") or "").strip().lower()
                if style_lesson and hasattr(self.repo, "add_persona_insight"):
                    tag = "[Acierto]" if lesson_type == "positive" else "[Calibración]"
                    tagged_critique = f"{tag} {critique}".strip() if critique else tag
                    await self.repo.add_persona_insight(
                        user_id=user_id,
                        user_name=user_name,
                        user_message=clean_msg[:200],
                        dalet_reply=dalet_reply[:200],
                        critique=tagged_critique,
                        style_rule=style_lesson,
                        server_id=server_id,
                    )
                    logger.info(
                        f"✦ [PERSONA SELF-TRAINING] Nueva regla ({lesson_type or 'correction'}): '{style_lesson}' ({tagged_critique})"
                    )
            finally:
                if close_client:
                    await http_client.aclose()

        except Exception as e:
            logger.warning(f"[MEMORY] Error analizando recuerdo en segundo plano: {e}")

    async def _call_memory_llm(self, http_client, prompt: str, nlp_service=None) -> dict | None:
        """
        Ejecuta la destilación cognitiva con cascada resiliente de proveedores:
        1) DeepSeek (mismo cliente/modelo que el chat: DEEPSEEK_MODEL, por defecto deepseek-flash).
        2) Groq con un modelo vigente (MEMORY_GROQ_MODEL, por defecto openai/gpt-oss-120b).
        3) Gemini solo si hay GEMINI_API_KEY (opcional; la clave va en header, nunca en la URL).
        Si todos los proveedores configurados fallan, avisa por el webhook de alertas (máx 1/hora).
        """
        providers = _memory_providers(nlp_service)
        if not providers:
            return None
        from services.nlp.groq_limits import estimate_tokens, groq_request_budget

        failures: list[str] = []
        for name, api_key in providers:
            try:
                if name == "deepseek":
                    result = await self._memory_via_openai_compatible(
                        http_client,
                        prompt,
                        nlp_service,
                        provider="deepseek",
                        url="https://api.deepseek.com/chat/completions",
                        api_key=api_key,
                        model=(os.getenv("DEEPSEEK_MODEL") or "deepseek-flash").strip(),
                        timeout=15.0,
                    )
                elif name == "groq":
                    result = None
                    if estimate_tokens(prompt) + _MEMORY_GROQ_MAX_TOKENS > groq_request_budget():
                        # Plan gratis de Groq: pasaría el TPM y volvería un 413; directo al siguiente
                        logger.info(
                            f"[MEMORY] Groq omitido: prompt de ~{estimate_tokens(prompt)} tokens "
                            f"supera el presupuesto ({groq_request_budget()})."
                        )
                    else:
                        result = await self._memory_via_openai_compatible(
                            http_client,
                            prompt,
                            nlp_service,
                            provider="groq",
                            url="https://api.groq.com/openai/v1/chat/completions",
                            api_key=api_key,
                            model=(os.getenv("MEMORY_GROQ_MODEL") or DEFAULT_MEMORY_GROQ_MODEL).strip(),
                            timeout=15.0,
                            max_tokens=_MEMORY_GROQ_MAX_TOKENS,
                        )
                else:
                    result = await self._memory_via_gemini(http_client, prompt, nlp_service, api_key)
            except Exception as e:
                logger.warning(f"[MEMORY] Error llamando a {name}: {type(e).__name__}: {e}")
                result = None

            if isinstance(result, dict):
                return result
            failures.append(name)

        _alert_memory_failure(failures)
        return None

    async def _memory_via_openai_compatible(
        self,
        http_client,
        prompt: str,
        nlp_service,
        *,
        provider: str,
        url: str,
        api_key: str,
        model: str,
        timeout: float,
        max_tokens: int | None = None,
    ) -> dict | None:
        t0 = time.time()
        payload = {
            "model": model,
            "messages": [{"role": "user", "content": prompt}],
            "temperature": 0.2,
            "response_format": {"type": "json_object"},
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        resp = await http_client.post(
            url,
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            json=payload,
            timeout=timeout,
        )
        if resp.status_code == 413:
            # Demasiado grande para el límite por minuto: no se reintenta el mismo contenido
            logger.warning(f"[MEMORY] {provider} ({model}) 413: petición demasiado grande; siguiente proveedor.")
            return None
        if resp.status_code != 200:
            logger.warning(f"[MEMORY] {provider} ({model}) respondió status {resp.status_code}; intentando fallback...")
            return None
        data = resp.json()
        raw_text = (data["choices"][0]["message"].get("content") or "").strip()
        parsed = self._parse_json_response(raw_text)
        if parsed is None:
            return None
        usage = data.get("usage") or {}
        p_tokens = int(usage.get("prompt_tokens") or len(prompt) // 4)
        c_tokens = int(usage.get("completion_tokens") or len(raw_text) // 4)
        cost = round((p_tokens * 0.00000014) + (c_tokens * 0.00000028), 6) if provider == "deepseek" else 0.0
        _record_memory_usage(nlp_service, provider, p_tokens, c_tokens, cost, int((time.time() - t0) * 1000))
        logger.info(f"[MEMORY] Destilación OK vía {provider} ({model})")
        return parsed

    async def _memory_via_gemini(self, http_client, prompt: str, nlp_service, api_key: str) -> dict | None:
        raw_model = os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip()
        gemini_models = []
        for candidate in (raw_model, "gemini-2.5-flash"):
            if candidate and candidate not in gemini_models:
                gemini_models.append(candidate)

        payload = {
            "contents": [{"parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.2, "response_mime_type": "application/json"},
        }
        for model_name in gemini_models:
            t0 = time.time()
            try:
                resp = await http_client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
                    headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                    json=payload,
                    timeout=10.0,
                )
                if resp.status_code != 200:
                    logger.warning(
                        f"[MEMORY] gemini ({model_name}) respondió status {resp.status_code}; intentando fallback..."
                    )
                    continue
                data = resp.json()
                raw_text = data["candidates"][0]["content"]["parts"][0]["text"].strip()
                parsed = self._parse_json_response(raw_text)
                if parsed is None:
                    continue
                usage = data.get("usageMetadata") or {}
                p_tokens = int(usage.get("promptTokenCount") or len(prompt) // 4)
                c_tokens = int(usage.get("candidatesTokenCount") or len(raw_text) // 4)
                _record_memory_usage(nlp_service, "gemini", p_tokens, c_tokens, 0.0, int((time.time() - t0) * 1000))
                logger.info(f"[MEMORY] Destilación OK vía gemini ({model_name})")
                return parsed
            except Exception as e:
                logger.warning(f"[MEMORY] Fallo llamando a gemini ({model_name}): {type(e).__name__}")
        return None

    @staticmethod
    def _parse_json_response(raw_text: str) -> dict | None:
        cleaned = (raw_text or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
            cleaned = re.sub(r"\s*```$", "", cleaned)
        try:
            parsed = json.loads(cleaned)
            return parsed if isinstance(parsed, dict) else None
        except Exception as e:
            logger.warning(f"[MEMORY] JSON inválido en destilación: {e}")
            return None
