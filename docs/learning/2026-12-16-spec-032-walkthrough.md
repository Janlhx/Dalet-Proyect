# Spec-032: logros de osu! y laboratorio de replays (walkthrough)

Rama `spec-032-osu-achievements`, basada en `spec-029-osu-voice` (usa la tabla de hitos de 029).
**Orden de merge: primero el PR de Spec-029 y después el de Spec-032.**

Esta entrega cubre dos fases de la spec (`docs/specs/Spec-032-osu-replay-coach.md`):

- **Fase 2b:** logros que salen solo de datos oficiales de la API de osu! (`/achievements`).
- **Fase 0:** el laboratorio que mide si podemos reconstruir un replay con exactitud antes de construir `/coach`.

El coach (`/coach`) todavía no existe: sus logros están definidos en el catálogo, pero inactivos y ocultos.

---

## 1. Qué cambió

| Archivo | Qué hace |
| :--- | :--- |
| `data/osu_achievements.json` | Catálogo fijo: código, categoría, fuente (`api` o `replay`), regla y si es oculto |
| `services/osu_achievements.py` | Reglas puras (sin Discord ni BD) + servicio que aplica privacidad, cuenta propia y guarda |
| `database/repositories/osu_achievement_repository.py` | Tablas `OsuAchievements` y `OsuAchievementState` en Turso |
| `handlers/modules/osu_achievements_view.py` | Tarjeta de `/achievements`, adelanto de `/progress` y la línea "Logro: ..." |
| `handlers/modules/osu_card_voice.py` | Después de enviar `/recent`, `/top` y (nuevo) `/op`, revisa logros y edita la tarjeta una sola vez |
| `handlers/dalet_slash_commands.py` / `dalet_osucommands.py` | `/achievements` y `d.achievements` (`d.logros`, `d.ach`), adelanto en `/progress` y `d.prog` |
| `services/cooldowns.py` | Bucket `osu_achievements` (10 s) compartido por slash y prefijo |
| `services/privacy_service.py` | `/privacy me` cuenta los logros; `forget_user` los borra |
| `ui/locales.py` | Nombres y descripciones ES + EN en la voz de Dalet, sin emojis |
| `tools/replay_lab/` | Laboratorio de la fase 0 (no lo carga el bot) |
| `tests/test_osu_achievements.py`, `tests/test_replay_lab.py` | 23 pruebas nuevas |

---

## 2. Conceptos

### 2.1 Catálogo de logros vs. hitos de Spec-029

Parecen lo mismo, pero sirven para cosas distintas:

| | Hito (Spec-029) | Logro (Spec-032) |
| :--- | :--- | :--- |
| Para quién | Para **ella**: que se acuerde y lo saque en el chat | Para **el jugador**: una colección que ver y perseguir |
| Duración | 60 días, máximo 30 por persona | Permanente |
| Forma | Eventos libres ("near_miss: falló X al 95%") | Catálogo fijo con reglas exactas |

No se duplica nada: cuando desbloqueas un logro **en vivo**, también se crea un hito `achievement`, así Dalet
lo puede mencionar en el chat con las reglas de 029. Ojo: 029 permite un hito por tipo y día, así que si
desbloqueas tres logros a la vez, ella recuerda uno. Los logros del retroactivo no crean hitos (son viejos).

```python
# services/osu_achievements.py (OsuAchievementService._unlock_all)
if remember:
    for code in new_codes:
        await self.milestone_repo.add(
            user_id, server_id, mode, "achievement", hit.get("value"),
            f"achievement: unlocked '{name(code, 'en')}'", (hit.get("evidence") or {}).get("score_id"),
        )
```

### 2.2 Por qué primero los datos de la API

Un logro es una afirmación pública ("jan hizo FC en un 6★"). La spec pide **fuente oficial primero**: lo que
osu! ya validó en sus servidores (puntajes, pp, rank) no se puede falsificar editando un archivo. Un `.osr`
sí se puede editar, así que los logros del coach necesitarán además que el puntaje exista en osu!.

Dos decisiones para no dar logros falsos:

- **Estrellas con mods.** Un FC "de 6★" cuenta las estrellas de la jugada con mods. Si los mods cambian la
  dificultad (DT, HR, EZ, HT, FL...) y no tenemos el SR oficial con mods, **no se desbloquea**. Mejor tarde
  que mal.
- **FC exacto:** pasó, 0 misses y (la API dice `perfect`/`is_perfect_combo` **o** combo = combo máximo del mapa).

```python
def play_stars(play: dict) -> float | None:
    attrs = play.get("beatmap_attributes") or {}
    sr = _float(play.get("official_sr")) or _float(attrs.get("star_rating"))
    if sr:
        return sr
    mods = set(mod_acronyms(play.get("mods")))
    if mods - SR_NEUTRAL_MODS:      # DT/HR/... sin SR oficial: no sabemos, no adivinamos
        return None
    return _float((play.get("beatmap") or {}).get("difficulty_rating"))
```

### 2.3 Solo tu cuenta, cero llamadas extra

Igual que los hitos de 029: solo se revisa si consultas **tu propia** cuenta de Bancho vinculada, y solo con
datos que el comando ya pidió. Si haces `/recent peppy`, nada de peppy se guarda.

- `/recent`: la jugada mostrada (FC, pp, ocultos, contador de "Casi") + tu pp y rank del perfil.
- `/top`: tus 100 mejores; cada logro se fecha con la jugada **más antigua** que lo cumple.
- `/op`: solo pp total y rank.

### 2.4 `UnlockedAt` = fecha del puntaje

Si hiciste tu primer FC de 5★ en marzo y Dalet lo ve hoy, el logro dice **marzo**. Las marcas de pp y rank
usan la fecha del primer snapshot de `OsuHistory` donde ya se cumplían (en el retroactivo) o la de hoy (en vivo).

### 2.5 El retroactivo (backfill)

La primera vez que abres **tus** logros en un modo, Dalet revisa una sola vez:

1. tu perfil (1 llamada: para saber tu id de osu!, pp y rank),
2. tus 100 mejores jugadas (1 llamada),
3. como mucho 10 llamadas de atributos para FCs con DT/HR cuyo SR con mods no venía en la respuesta,
4. tu historial `OsuHistory` (ya está en la BD, sin llamadas).

Se marca como hecho **antes** de llamar a la API (estado `retro_done` en `OsuAchievementState`), así que si
osu! falla no se reintenta en cada `/achievements`. Las filas quedan con `Source = 'retro'`.

### 2.6 El contador de "Casi"

"Casi" = 5 fails pasado el 95% de mapas de 4★ o más. Como un fail se puede ver varias veces (`/recent` dos
veces seguidas), el contador guarda los últimos 20 ids de jugada y no cuenta dos veces la misma.

### 2.7 Rareza

"12% de los vinculados" = jugadores con ese logro / filas de `OsuAccounts`. Es un `COUNT` agrupado en Turso,
cacheado una hora en memoria.

---

## 3. Cómo se ve

`/achievements` (o `d.ach`, `d.logros`, `d.ach @alguien mania`):

```
✦ Logros de Litxe (osu!)
5 / 17 logros
▸ Más reciente: Primer FC de 6★ · 2026-11-12

▸ Progreso
✓ Cuatro cifras · 1,000pp · 2025-02-01 · 40% de los vinculados
▫ Cinco mil │ Llega a 5.000pp. El pasto puede esperar.
▸ Jugadas
✓ Primer FC de 6★ · 6.30★ · 2026-11-12
▫ Casi │ Falla 5 veces pasado el 95% de un mapa de 4★ o más. Me dolieron todas.
▸ Secretos
▫ ???
```

En `/recent`, `/top` y `/op`, cuando desbloqueas algo, la tarjeta gana una línea `★ Logro: Primer FC de 6★`
(antes de la línea de Dalet). Sin mensajes aparte ni pings. `/progress` muestra los 3 últimos y "Ver todos: /achievements".

---

## 4. Supuestos (cámbialos si quieres)

1. Nombre: `/achievements`, con gemelo `d.achievements` y alias `d.logros`, `d.ach`.
2. Adelanto de los 3 últimos logros en `/progress` y `d.prog`.
3. Los logros de otra persona se pueden ver; los del coach mostrarán solo el nombre, sin sus números.
4. Los logros del coach están en el catálogo como `source: "replay"` y no aparecen ni cuentan en "N / M"
   hasta que exista `/coach`.
5. Ocultos ("Secretos"): solo los que se detectan gratis con datos que ya tenemos: **When you see it**
   (combo de exactamente 727), **La última nota** (fail con el 99% del mapa hecho, ≥ 3★) y **Coleccionista**
   (10 logros). Los ligados a ella, como "mostrarle 25 replays", esperan al coach.
6. Cooldown de `/achievements`: 10 s (bucket propio, porque el primer uso hace el retroactivo).
7. Nombres en inglés en el hito de 029 (el texto que lee la IA), igual que los demás hitos.
8. El retroactivo también fecha las marcas de pp/rank con `OsuHistory`; si no hay historial, usa la fecha de hoy.

---

## 5. Laboratorio de replays (fase 0)

La regla de la spec: **el código mide y, si no puede reconstruir el replay con exactitud, no opina.** El
laboratorio mide qué tan exacto es un juez sencillo, antes de escribir una línea del coach de verdad.

```powershell
python -m tools.replay_lab.run C:\Users\juans\Documents\Dalet-replays
```

Cómo valida al juez: el `.osr` trae los conteos reales que dio el juego (300/100/50/miss). El juez no los
mira: solo usa el cursor, las teclas y el mapa, simula la partida y al final se comparan. Si cuadran
exacto, el juez entendió la partida igual que osu!.

Piezas que vale la pena leer:

- `osr.py`: descompresión con límite (`LZMADecompressor.decompress(data, max_length=cap)`) y bloque de lazer.
- `beatmap.py`: apilado (stacking). Sin él, en los stacks el cursor parecería fuera del círculo.
- `judge.py`: ventanas `floor(80 - 6·OD) - 0.5` (el redondeo de stable), notelock y UR en tiempo real
  (cada error se divide por la velocidad de DT/HT).

**Resultado con tus 58 replays** (8 de stable en `%LOCALAPPDATA%\osu!\Replays` y 50 de lazer en
`%APPDATA%\osu\exports`, solo leídos; reporte en `C:\Users\juans\Documents\Dalet-replays\report.md`):

| | Juzgados | Exactos | Misses iguales |
| :--- | ---: | ---: | ---: |
| lazer | 48 | 43 (90%) | 44 (92%) |
| lazer, solo pasadas | 44 | **43 (98%)** | |
| stable | 8 | 0 | 1 |

- **lazer cumple el criterio de la spec (≥ 95%) en jugadas pasadas.** Los que no cuadran son fails: lazer
  deja de juzgar en el momento exacto del fail.
- **stable no**, y era lo esperado: allí el juicio de un slider depende de los ticks y la cola, que el juez
  mínimo no simula. Las diferencias son de pocos objetos y el UR sale realista. Para stable toca probar
  osu-replay-judge (variable `REPLAY_JUDGE_BIN`) o simular sliders completos.
- **Bug encontrado en osrparse 7.0.1:** descarta los frames de relleno `256|-500` sin sumar su tiempo, y eso
  corría replays de stable unos 130 ms (todo salía miss). También falla con tiempos con decimales de algunos
  replays de lazer. Por eso los frames los arma nuestro lector con las reglas de `LegacyScoreDecoder`.
- 2 replays de lazer no se pudieron juzgar: el mapa ya no se encuentra por MD5 (se actualizó o no está subido).
- Tamaño: mediana 43 KB, máximo 130 KB. Tiempo de parseo + juez: p95 alrededor de 0.3 s en tu PC.

---

## 6. Probarlo en el bot dev

```powershell
cd C:\Users\juans\Documents\Dalet-Proyect-spec032
$env:DALET_ENV = "dev"
python dalet_main.py
```

En Discord, con el prefijo `dd.`:

1. `dd.ach` → la primera vez hace el retroactivo (dice "Revisé tus top plays...") y muestra la colección.
2. `dd.ach` otra vez → ya no repite el retroactivo.
3. `dd.ach @otro` → ves sus logros, pero sin retroactivo (solo corre con los tuyos).
4. `dd.rs` / `dd.top` / `dd.op` con tu cuenta → si algo se desbloquea, la tarjeta gana la línea "Logro: ...".
5. `dd.prog` → al final, "Últimos logros".
6. `/privacy me` → nueva fila "Logros de osu! desbloqueados".

Pruebas: `pytest tests/ -v` → 366 pasan (23 nuevas).

## 7. Lo que no se hizo

- `graphify update .`: no está instalado en este PC y la carpeta `graphify-out/` no existe en el repo.
- El coach (`/coach`) y sus logros: esperan a decidir el motor para stable.
- `docs/PRIVACY_POLICY.md`: se actualizará con el coach (hoy los logros solo guardan datos públicos de osu!).

## 8. Logros "Con Dalet" y rachas

Categoría nueva (`dalet_use`, "Con Dalet" / "With Dalet") que va antes de Secretos. Premia usar a Dalet,
no jugar mejor: primer `/recent`, `/top`, `/op`, `/usercompare` y `/skills`, cuenta vinculada, que te
responda en el chat, 5 comandos de osu! distintos, 7 y 30 días distintos, y rachas (`/progress` 5 días
seguidos, `/recent` 7, chat 3). La lógica está en `services/dalet_usage.py`.

**Dónde se guarda.** Tabla `DaletUsageStats` en Turso, una fila por (usuario, clave): `Days` (días
distintos), `Streak` (racha actual), `BestStreak`, `LastDay` (día UTC) y `FirstAt`. Claves: `any`
(cualquier comando o chat), `chat` y `cmd:<comando>` (slash y prefijo comparten clave: `/recent`,
`d.rs` y `d.rp` son `cmd:recent`). "5 comandos distintos" = cuántas filas `cmd:` tienes.

**Por qué en Turso y no en CommandUsage.** CommandUsage es SQLite local y Render la borra en cada
deploy. Una racha de 7 días se perdería con cualquier push a `main`. Turso sobrevive.

**Cómo se cuenta una racha.** El día es la fecha UTC (la misma que usa el presupuesto de IA). Si
`LastDay` es ayer, la racha sube 1; si es hoy, no cambia nada; si es más antiguo, vuelve a 1. Por eso
el spam no da nada: solo cuentan días distintos, nunca usos totales.

**Cuánto cuesta.** Una caché en memoria de (usuario, clave, día): el primer uso del día lee y escribe
una fila por clave; el resto de usos de ese día no toca la BD. Tras un reinicio, como mucho se repite
una lectura (la fila ya dice que hoy contó, así que no suma dos veces).

**Cómo te enteras.** Desde el mismo hook de telemetría (`track_command`, slash y `d.`), con la misma
línea "Logro: ..." en la tarjeta del comando que acabas de usar. Los del chat (Hola, Dalet; racha de
chat) no se agregan a su mensaje: se guardan y quedan como hito de Spec-029 para que ella lo saque si
encaja. Nunca en turnos proactivos.

**Retroactivo.** Una vez por usuario y proceso: si ya tienes fila en `OsuAccounts` te da "Cuenta
vinculada", y si ya tienes `UserPersonas` o `UserMemories`, "Hola, Dalet". Sin anunciarlos.

**Privacidad.** Respeta `privacy.can_store` (optout o memoria del servidor apagada = no se guarda nada),
`forget_user` borra `DaletUsageStats` y los logros (se guardan en `OsuAchievements` con `Mode = 'dalet'`,
así que `/privacy me` los cuenta). `/achievements` muestra esta categoría aunque no tengas osu! vinculado.

## Páginas por categoría (discord.ui.View, menús y timeouts)

**Qué es un `discord.ui.View`.** Es el contenedor de los controles que van pegados a un mensaje
(botones, menús). Discord no guarda lógica: cuando alguien toca un control, le manda al bot una
*interacción* y la View en memoria decide qué hacer. `/achievements` arma todas las páginas de una vez
(`build_achievement_pages`: Resumen + Progreso, Jugadas, Con Dalet, Coach si algún día está activo, y
Secretos) y la View (`AchievementsView` en `handlers/modules/osu_achievements_view.py`) solo cambia
cuál embed se ve con `interaction.response.edit_message(...)`. Por eso pasar de página no vuelve a
tocar la BD ni a calcular la rareza.

**Menú de selección.** Un `discord.ui.Select` con una opción por página (sin emojis); al elegir, su
callback lee `select.values[0]` y salta a esa página. Los botones Anterior/Siguiente hacen lo mismo
moviendo el índice, y se deshabilitan en los extremos. `interaction_check` corre antes de cualquier
callback: si quien toca no es quien abrió el comando, le responde en privado (`ephemeral`) "usa
/achievements tú" y no cambia nada.

**Timeouts.** La View vive en la memoria del proceso, así que no puede quedar escuchando para siempre:
tras 120 s sin uso, discord.py llama a `on_timeout`, que deshabilita los controles y edita el mensaje
para que se vean grises (si el mensaje ya no existe, el error se ignora). Tras un reinicio del bot los
controles viejos tampoco responderían, por eso es mejor apagarlos que dejarlos "vivos" de mentira.

## 9. Juez de stable: sliders, ticks y cómo juzga stable

El juez mínimo de la fase 0 cuadraba en lazer (98% de las jugadas pasadas) pero en stable no acertaba ni una. La razón
es que en stable **un slider no se juzga por la cabeza**, sino por cuánto del slider seguiste. Esto es lo que ahora
simula `tools/replay_lab/judge_stable.py`.

### 9.1 Partes de un slider

- **Recorrido:** sale de los puntos del `.osu` según el tipo de curva: `L` (línea), `P` (arco de círculo que pasa por
  3 puntos), `B` (Bézier; un punto repetido, el "ancla roja", corta la curva en tramos) y `C` (Catmull). Se recorta a
  la longitud que dice el `.osu` (`beatmap.slider_path`).
- **Velocidad:** `100 × SliderMultiplier × SV / duración_del_beat` en px por ms. El SV sale del punto de timing heredado
  (`-100 / valor`, entre 0.1 y 10). Duración = repeticiones × longitud / velocidad.
- **Ticks:** cada `100 × SliderMultiplier × SV / SliderTickRate` px, menos los que caen a menos de 10 ms del final del
  tramo. En los tramos de vuelta van al revés.
- **Repeticiones:** la flecha al final de cada tramo menos el último.
- **Cola "legacy":** stable no mira el final exacto, sino **36 ms antes** (nunca antes de la mitad del slider). Por eso
  soltar justo al final no rompe nada.

Todo esto lo hace `beatmap.slider_events`, copiando `SliderEventGenerator` de lazer. Con los replays de lazer se puede
comprobar: la cantidad de ticks generados coincide exacto con lo que lazer guarda en `maximum_statistics`.

### 9.2 Seguir la bola

En cada frame del replay (y en cada tick) se mira si estás **siguiendo**: alguna tecla apretada y el cursor cerca de la
bola. "Cerca" cambia: para **empezar** a seguir tienes que estar dentro del círculo (1× el radio); una vez que sigues,
vale todo el **follow circle** (2.4× el radio). Si sueltas o te sales, vuelves a necesitar 1×.

### 9.3 La nota del slider en stable

Se cuentan las partes tocadas: cabeza + ticks + repeticiones + cola.

| Partes tocadas | Nota |
| :--- | :--- |
| todas | 300 |
| al menos la mitad | 100 |
| alguna | 50 |
| ninguna | miss |

La precisión de la cabeza **no importa** en stable (solo si la tocaste dentro de la ventana de 50). Es la gran diferencia
con lazer, donde la cabeza tiene su propio 300/100/50.

### 9.4 Combo y slider breaks

Cabeza, ticks, repeticiones y cola suman 1 al combo cada uno. Fallar la cabeza, un tick o una repetición **rompe el
combo** (eso es un *slider break*, aunque el slider termine en 100). Fallar la cola no lo rompe: solo no suma.

### 9.5 Notelock

En stable solo se puede tocar el **primer objeto sin juzgar**. Si tocas el siguiente mientras el anterior todavía está en
su ventana de 50, el toque se ignora (el círculo "tiembla"). Probé también la regla de lazer ("vale si ya pasó el
inicio del anterior"), y con los replays de stable la de stable cuadra mejor en misses.

### 9.6 Resultados (58 replays de jan)

| Motor | stable exactos | Diferencia media en stable | Combo stable igual | lazer pasadas exactas |
| :--- | ---: | ---: | ---: | ---: |
| Juez mínimo (antes) | 0 / 8 | 15.3 objetos | — | 43 / 44 |
| Juez de stable (ahora) | 0 / 8 | 5.2 objetos | 4 / 8 | 43 / 44 (lazer sigue con el mínimo) |

Ningún replay de stable cuadra exacto todavía, pero el error bajó de ~2% a ~0.7% de los objetos. Lo que falta está en
`Dalet-replays/report.md`: frecuencia con la que stable mira el cursor, excepciones del notelock en stacks, vueltas de
spinner y ScoreV2.

**osu-replay-judge (Rust)**, medido después (lo compilé en esta PC; binario de 1.78 MB): en stable cuadra exacto 2 de 8
replays y se desvía 4.3 objetos de media, contra 0 de 8 y 5.3 del juez de Python; en 3 de 8 el de Python queda más cerca y
el combo máximo de Rust coincide solo en 1 de 8. En lazer empatan (43 de 44 pasadas). No le gana claramente al de Python, así
que el coach sigue con Python. Detalle en `Dalet-replays/report.md`.

**Conclusión para el coach:** los 300/100/50 ya vienen en la cabecera del replay; el simulador sirve para decir *dónde*
pasó cada fallo y con qué timing. Para eso el juez de Python alcanza y corre en Render sin binarios.

## 10. Fase 1: el coach (`/coach` y `d.coach`)

**Qué hace.** Subes un `.osr` (o respondes a un mensaje que lo tenga) y Dalet devuelve una tarjeta con lo que se puede medir
de ese replay, sin inventar nada.

**De dónde sale cada número.**

- 300/100/50/miss, combo y accuracy: siempre de la cabecera del replay, nunca del simulador.
- Nivel **full**: solo cuando la simulación da exactamente los mismos conteos que la cabecera. Entonces se puede decir de
  qué tipo fue cada miss (sin tocar, te pasaste, te quedaste corto, de lado, temprano, tarde, notelock), qué patrón te cuesta
  (streams, saltos, sliders, después de un break, partes más difíciles) y si te pasas o te quedas corto en los saltos.
- Nivel **timing**: si la simulación se desvía poco (≤ 3% de los objetos o 5), solo se dan datos agregados: UR real y error
  medio con intervalo de confianza del 95%, UR por tercios y por sección, uso de teclas y caídas de la barra de vida. Sin
  afirmaciones sobre objetos concretos.
- Cada afirmación tiene su umbral (sección 6.3 del spec): sesgo solo con |media| ≥ 3 ms, el intervalo sin el 0 y ≥ 50 notas;
  comparación de grupos solo con ≥ 20 notas por grupo y diferencia real.

**Por dónde pasa el replay** (`services/osu_coach/`):

1. `osr.py`: lee el archivo con límites (3 MB, LZMA acotado, solo osu! standard) y rechaza RX/AP/Auto/Cinema/TP.
2. `service.py`: busca el mapa por MD5 vía `OsuService` y comprueba el MD5 del `.osu` descargado.
3. `engine.py`: corre el juez en `asyncio.to_thread` con 20 s de tope, un análisis a la vez y cola de 3. El resultado se
   guarda en caché 24 h por hash.
4. `metrics.py`: calcula todo lo anterior.
5. `facts.py`: arma una lista cerrada de hechos (F1, F2…) y de sugerencias permitidas (`data/osu_coach_suggestions.json`).
6. `commentary.py`: le pasa esos hechos a la IA (DeepSeek, con Groq de respaldo) y valida la respuesta: solo números que
   estén en los hechos, sin temas que un replay no muestra (lectura, nervios, equipo, pp), sin emojis, máximo 600 caracteres.
   Si falla dos veces, usa una plantilla escrita en código.

**Detalle que costó encontrar:** el modelo de DeepSeek razona antes de contestar y gastaba todos los tokens pensando, así que
devolvía texto vacío y siempre salía la plantilla. Se arregló pidiendo `thinking: disabled` solo para esta llamada.

**Límites:** 60 s de cooldown compartido entre `/coach` y `d.coach`; 5 análisis por usuario y 50 por servidor al día
(guardados en `AiUsageDaily`, así que sobreviven a un reinicio). Si el análisis falla antes de empezar no se cobra.

**Historial y logros:** solo se guarda en `OsuReplayAnalyses` (Turso) si el replay es tuyo (tu cuenta vinculada) y aceptas
que Dalet guarde datos. Con ≥ 3 replays parecidos (±0.75★) la tarjeta te compara contigo mismo. Los logros de Coach solo se
dan con nivel full, replay propio y la puntuación encontrada en osu!. `/forget me` borra todo esto.

**Ejemplos reales (tus replays):**

- Lazer, Thaehan - Help [Serendipity] 7.26★, nivel full: 90.59%, 26 misses, UR 159 sin sesgo, tercios 127·163·165,
  streams 25% de error contra 10% del resto; misses: te pasaste 11, corto 8, de lado 6, sin tocar 1.
- Stable, Aki - Wanna Be My Dream [Insane] +HDDT 6.77★, nivel timing (la simulación se desvía 8 objetos): UR 117 (pasado a
  tiempo real desde 1.5x), sin sesgo, tercios 118·128·100, vida baja al 47% en 1:11.

**Lo que queda para después:** botones por miss (fase 2), métrica del coach en el dashboard y probarlo en el bot de dev.
