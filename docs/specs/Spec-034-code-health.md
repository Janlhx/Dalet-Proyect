# Spec-034 — Salud del código: orden, comandos unificados, archivos pequeños y dashboard v2

**Estado:** propuesto (pendiente de aprobación de jan). Sin funciones nuevas para el usuario de Discord.

## Problema
Dalet funciona y tiene buena base (capas `handlers/` · `services/` · `database/repositories/` · `ui/`,
`services/nlp/` ya dividido en Spec-020, 57 archivos de test y CI). Pero al leer el repo (17 dic 2026) hay
cosas que lo hacen difícil de mantener y que se notan como "hecho a prisa":

| Hallazgo | Dato real |
|---|---|
| Archivos gigantes | `services/osu_service.py` 1722 líneas, `handlers/dalet_slash_commands.py` 1706, `handlers/dalet_osu_presenter.py` 1656, `handlers/dalet_osucommands.py` 1346, `handlers/modules/dalet_osuanalyzer.py` 1038, `handlers/dalet_nlpchat.py` 1014 |
| Lógica duplicada slash / `d.` | `slash_recent` hace él mismo: buscar cuenta vinculada → `get_user` → `get_user_recent_scores` → filtrar → enriquecer pp → construir embed → voz de Dalet. El comando `d.rs/rb/rp` repite la misma cadena. Un arreglo hay que hacerlo dos veces. |
| Textos fuera de `ui/locales.py` | Ej.: `"no tienes cuenta vinculada."` escrito a mano dentro del slash. |
| Fines de línea sin regla | Sin `.gitattributes`. Dentro del repo ya todo era LF; el CRLF que se ve en Windows viene de `core.autocrlf=true`. La regla lo deja explícito para cualquier máquina y para CI. |
| Sin formateador ni linter | No hay `ruff`/`black` en `requirements-dev.txt` ni en CI. Estilo e imports varían por archivo. |
| Datos que se pierden en cada deploy | `analytics_repository.py`: `CommandUsage`, `AIInteractions` y `BotErrors` viven solo en SQLite local, que Render borra en cada deploy. |
| Dashboard | Ya está separado en 4 archivos (`dashboard.html` 241, `dashboard.css` 202, `dashboard.js` 544, `dashboard_service.py` 690). No es un archivo de miles de líneas, pero el JS es un solo script y el backend mezcla login, rutas y recolección de datos. |

Nota: el comentario de "dashboard de 2.5k líneas inline" ya no es cierto desde Spec-025.

## Principios
1. **Cada fase es una rama y un PR**, con `pytest tests/ -v` en verde y prueba en el bot dev (`dd.`).
2. **Sin cambio de comportamiento** en las fases 0–3: mismos comandos, mismos embeds, mismos textos.
   Los tests existentes son la red de seguridad; donde no haya test, se agrega uno *antes* de mover código.
3. **Mover primero, mejorar después:** al partir un archivo no se cambia la lógica en el mismo commit.
4. Se respetan las reglas de AGENTS.md (glifos de `ui/atoms.py`, paridad `/` y `d.`, moderación congelada).
5. Al partir módulos se deja un *shim* de compatibilidad (como `services/nlp_service.py`) para no romper imports.

## Fases (en orden de valor)

### Fase 0 — Higiene del repo (rama `spec-034-0-tooling`) · costo bajo, valor alto
- `.gitattributes` con `* text=auto eol=lf` y un commit que solo normaliza fines de línea.
- `ruff` fijado con `==` en `requirements-dev.txt` + `pyproject.toml` con reglas seguras al inicio
  (`E9`, `F` = errores reales: imports sin usar, nombres no definidos; `I` = orden de imports).
- `ruff format` en un commit aparte, y ese commit en `.git-blame-ignore-revs` para que `git blame` lo salte.
- Paso `ruff check` en `.github/workflows/ci.yml`.
- `.gitignore`: `_commit_steps/`, `dalet.log`.
- **Requisito:** mergear antes `fix-graph-duplicate-3` (aún no está en `main`), porque el formateo toca todos los archivos.

### Fase 1 — Un solo camino por comando osu! (rama `spec-034-1-osu-actions`) · el cambio que más se nota al mantener
- Nuevo `handlers/osu/actions.py`: funciones como `recent_card(bot, discord_id, username, mode, filter, mods, server, channel_id, lang)`
  que hacen todo el trabajo y devuelven un resultado (`embed` o un error con clave de locale).
- El slash y el prefijo quedan como "adaptadores" de 10–20 líneas: leen argumentos, llaman la acción, envían.
- Orden: `recent`/`rs/rb/rp` → `top` → `profile`/`op` → resto.
- Textos sueltos pasan a `ui/locales.py` (ES + EN) con el mismo texto que hoy.
- Tests de las acciones con `OsuService` falso (sin red).
- *Por qué no `hybrid_command`:* cambiaría cómo se ven los comandos (opciones del slash, alias `rb/rp`). Una función compartida da la misma paridad sin cambiar nada visible.

### Fase 2 — Partir archivos grandes (una rama por archivo)
- `handlers/dalet_slash_commands.py` → cogs por área: `handlers/slash/osu.py`, `general.py`, `admin.py`…
- `services/osu_service.py` → paquete `services/osu/` (`client.py` con `_request`/limitador, `users.py`, `scores.py`, `pp.py`, `servers.py`) + shim.
- `handlers/dalet_osu_presenter.py` → `ui/osu_cards/` (una tarjeta por archivo).
- Objetivo: ningún archivo de código > ~600 líneas.

### Fase 3 — Que nada importante se borre en un deploy (rama `spec-034-3-persist`)
- Mover `CommandUsage` y `BotErrors` a Turso (agregados por día para no gastar escrituras), `AIInteractions` resumido.
- SQLite local queda solo como caché/buffer, igual que `Messages`.
- Respeta `privacy.can_store()` y `forget_user()`.

### Fase 4 — Dashboard v2 (ramas `spec-034-4a-dashboard-api` y `spec-034-4b-dashboard-ui`)
**4a Backend:** `services/dashboard_service.py` → paquete `services/dashboard/` (`auth.py` login Spec-033, `api.py` rutas `/api/*`,
`collectors.py` lectura de salud/IA/osu!/errores). Endpoints JSON pequeños por sección y con tests.

**4b Frontend, sin paso de build:** módulos ES nativos (`<script type="module">`), sin Node en Render.
- `ui/static/dashboard/` con `app.js` (router por pestañas), `api.js`, una vista por archivo
  (`overview`, `ia`, `osu`, `servidores`, `errores`, `memoria`, `comandos`), `components/` (tarjeta, gráfico, tabla, skeleton).
- `tokens.css` (colores, espacios, tipografía) + un CSS por vista. Modo oscuro, responsive (móvil primero).
- Animaciones con CSS (transiciones de vista, contadores que suben, skeletons al cargar), respetando `prefers-reduced-motion`.
- Actualización en vivo cada N segundos (o SSE si sale barato), sin recargar la página.
- Gráficos: librería pequeña vendorizada (p. ej. uPlot) o SVG propio; nada desde CDN en producción.

### Fase 5 — Pulido final y optimización (al final, como pidió jan)
- Activar más reglas de `ruff` (`B`, `UP`, `SIM`) y arreglar lo que salga.
- Nombres y comentarios consistentes (un idioma por archivo), quitar código muerto.
- Medir: latencia de comandos osu! (logs de `OsuService._request`), uso de memoria en Render, consultas Turso lentas; optimizar solo lo que los números muestren.

## Resultado fases 0 y 1 (17 dic 2026)
- Fase 0 (`spec-034-0-tooling`): `.gitattributes`, `ruff==0.17.8` en dev y CI, 19 imports y 5 variables sin usar fuera,
  imports ordenados, `ruff format` en un commit aparte listado en `.git-blame-ignore-revs`. 630 tests en verde.
- Fase 1 (`spec-034-1-osu-actions`, sobre la fase 0): `handlers/modules/osu_actions.py` con `profile_card`, `recent_card`,
  `top_card` y `sync_snapshot`. `/op`·`d.op`, `/recent`·`d.rs/rp`, `/top`·`d.top/rb` ya llaman a la misma acción.
  Diferencias que existían entre las dos copias y quedan unificadas:
  - el snapshot diario tenía cooldown de 3 min solo en `d.`; ahora también en `/`.
  - "no tiene top plays" estaba escrito a mano en español (distinto en / y d.); ahora es `osu.top_none_user` en ES y EN.
  - el gráfico de pp de `d.top` usaba el nombre tal como lo escribiste; ahora usa el nombre real del jugador, como `/top`.
  - `build_top_card` se llamaba con dos firmas distintas; ahora con una sola.
  Después se sumaron `firsts_card`, `rank_card`, `progress_card`, `map_card`, `compare_card`, `skills_card` y
  `usercompare_card`. Cambios de paso: `/skills` ahora también guarda el snapshot diario (como `d.skills`),
  el aviso "sin mejores jugadas" sale en ES y EN (`osu.skills_none`) y el título de `d.rank` usa `rank.title` como `/rank`.
  `recommend` se queda como está: su parte común es una sola llamada a `recommend_beatmaps_smart`, lo distinto es leer argumentos.
  Resultado: `dalet_osucommands.py` 1346 → 1079 líneas, `dalet_slash_commands.py` 1706 → 1417 (la lógica vive una vez en `osu_actions.py`, 617); 654 tests.

## Resultado fases 2 a 4 (19 dic 2026)
- Fase 2 (`spec-034-2-split-files`): clases grandes partidas en *mixins* (una clase base hereda de varias
  clases pequeñas, una por tema), sin tocar el cuerpo de los métodos. El archivo original queda como punto de
  entrada y reexporta lo de antes, así ningún import se rompe.
  `services/osu/` (users, beatmaps, pp, recommend, common), `handlers/slash/` (general, osu, admin),
  `handlers/prefix/` (osu_account, osu_cards, osu_maps), `ui/osu_cards/` (filters, plays, charts, profile, compare, maps).
  Pendiente: `handlers/slash/osu.py` (738), `dalet_osuanalyzer.py` (1049) y `dalet_nlpchat.py` (1078) siguen por encima de 600.
- Fase 3 (`spec-034-3-persist-telemetry`): `CommandStatsDaily`, `AIStatsDaily` y `BotErrorsDaily` en Turso, una fila
  por día que se suma con UPSERT. Sin IDs ni nombres de usuario. El dashboard lee los comandos de Turso y usa
  SQLite local solo si Turso no tiene datos.
- Fase 4 (`spec-034-4-dashboard-v2`): `services/dashboard/` (health, telemetry, data, pages). Frontend en
  `ui/static/dashboard/css|js`, un archivo por tema, que se concatenan en orden de nombre. Movimiento nuevo
  (`90-motion.css/js`): KPIs que cuentan hasta el valor nuevo, skeleton mientras cargan, entrada de sección,
  elevación al pasar el mouse, punto en vivo que late; todo apagado con `prefers-reduced-motion`.
  No se hizo (queda para la fase 5): vistas nuevas con más datos (p. ej. gráfico de `AIStatsDaily` y `BotErrorsDaily`)
  ni actualización por SSE.

## Presupuesto
Fases 0 y 1 son las de más valor por costo. 2 y 3 son medianas. La 4 es la más grande (la 4b sobre todo);
si el uso de la semana no alcanza, 4b pasa a la semana siguiente sin bloquear nada.

## Tests
- Fase 0: CI corre `ruff check` + `pytest`.
- Fase 1: un test por acción (resultado OK, sin cuenta vinculada, sin plays, filtro vacío) y que slash y prefijo llamen la misma acción.
- Fase 2: los tests existentes pasan sin cambios (solo imports).
- Fase 3: test de repositorio contra Turso falso + `forget_user` borra las filas nuevas.
- Fase 4: tests de cada `/api/*` (auth requerida, forma del JSON).
