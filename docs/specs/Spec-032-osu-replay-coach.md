# Spec-032 · Coach de replays de osu! y logros: el código mide, Dalet explica

**Estado:** Fase 1 (coach `/coach` y `d.coach`) implementada en la rama `spec-032-coach` (2026-12-16), pendiente de probar en el bot de dev · **Dueño:** Claude · **Rama:** `spec-032-osu-achievements` · **Depende de:** Spec-016 (cliente osu! compartido), Spec-017/028 (presupuesto IA), Spec-029 (voz de Dalet en osu! y tabla de hitos)

## 1. Problema

Un usuario mandó por `d.feedback`: *"que pueda leer los osz de replays y hacer de coach"* (quería decir `.osr`, el archivo de replay; `.osz` es un mapa empaquetado). osu! es lo más usado de Dalet, y un coach encaja con la dirección del producto: que osu! se sienta como algo que a ella le encanta.

El riesgo es claro y jan lo dijo: **no puede desinformar y no puede ser simplón.** Un coach que inventa ("te falta lectura", "practica más saltos") porque suena bien es peor que no tener coach. Los LLM son muy buenos sonando convincentes sin datos, así que el diseño entero gira alrededor de una regla:

> **El código mide. La IA solo explica lo que el código midió, citándolo. Lo que no se mide, no se dice.**

## 2. Diseño en un párrafo

El jugador sube su `.osr` con `/coach` (o `d.coach` con el archivo adjunto). Dalet descarga el mapa exacto (verificando el hash MD5 que trae el replay), **simula la partida objeto por objeto** a partir de los movimientos del cursor y las teclas grabadas, y **comprueba que su simulación da los mismos 300/100/50/misses que el replay dice que sacó**. Si no coincide, no da análisis fino (solo lo global que sí es seguro). Si coincide, calcula métricas verificables: unstable rate, si golpea temprano o tarde, en qué tipo de patrón falla (streams, saltos, sliders, partes más difíciles del mapa), por qué falló cada miss (no apuntó, se pasó o se quedó corto, tocó a destiempo, no tocó), cómo alterna los dedos. Esos números van en una tarjeta **escrita por el código**. Después, Dalet añade un comentario en su voz, generado por la IA con **solo esos hechos como entrada**, y un validador revisa que cada número que diga exista en los hechos. Si el replay es tuyo (cuenta vinculada), se guardan las métricas (no el replay) y la próxima vez te compara **contra ti mismo**, no contra reglas genéricas.

## 3. Conceptos (para aprender)

### 3.1 Qué hay dentro de un `.osr`
Según el formato oficial ([wiki osr](https://osu.ppy.sh/wiki/osu!_File_Formats/Osr_(file_format))):

- **Cabecera:** modo de juego, versión del cliente, **MD5 del mapa**, nombre del jugador, cantidad de 300/100/50/gekis/katus/misses, puntaje, combo máximo, si fue FC, **mods** (como número de bits), la gráfica de vida, la fecha y el id del puntaje online.
- **Los datos del replay:** una lista comprimida (LZMA) de "frames" con el formato `w|x|y|z`:
  - `w` = milisegundos desde el frame anterior,
  - `x, y` = posición del cursor en el campo de juego (0-512 x 0-384 "osu!pixels"),
  - `z` = qué teclas estaban presionadas (bits: M1=1, M2=2, K1=4, K2=8, humo=16).
- El replay **no** trae los hit errors ni los juicios por objeto. Solo trae el cursor y las teclas. Por eso hay que **re-simular** la partida contra el mapa para saber qué pasó con cada círculo. Esto es la parte difícil y la que decide si el coach es confiable.
- **Replays de lazer:** cuando lazer exporta un `.osr`, añade al final un bloque extra comprimido con JSON (versión de cliente `>= 30000001`): mods con sus ajustes (por ejemplo DT a 1.3x), estadísticas y pausas. Lo leemos para mods que el número de bits viejo no puede expresar ([LegacyScoreDecoder.cs de ppy/osu](https://github.com/ppy/osu/blob/master/osu.Game/Scoring/Legacy/LegacyScoreDecoder.cs)).

### 3.2 Ventanas de golpe (hit windows) y OD
Cada círculo tiene un momento exacto en el que "debería" tocarse. Cuanto más cerca, mejor juicio. El tamaño de esas ventanas depende del **OD** (Overall Difficulty) del mapa ([wiki OD](https://osu.ppy.sh/wiki/Beatmap/Overall_difficulty)):

| Juicio | Ventana (± ms) | Con OD 8 |
| :--- | :--- | :--- |
| 300 | `80 - 6 × OD` | ±32 ms |
| 100 | `140 - 8 × OD` | ±76 ms |
| 50 | `200 - 10 × OD` | ±120 ms |

- **HR** multiplica el OD por 1.4 (máximo 10), **EZ** lo divide a la mitad.
- **DT/HT** no cambian el OD, pero como la canción va 1.5x / 0.75x, en tiempo real las ventanas son 33% más chicas / más grandes.
- En stable, por redondeo, la ventana real puede ser hasta 0.5 ms más chica que la fórmula. No cambia ningún consejo, pero el simulador debe replicarlo para que la verificación cuadre.

### 3.3 Hit error, temprano/tarde y unstable rate (UR)
- **Hit error** de un golpe = momento en que tocaste − momento correcto. Negativo = temprano, positivo = tarde.
- **Error medio:** el promedio de todos tus hit errors. Si es −6 ms, tiendes a tocar temprano.
- **Unstable rate (UR):** la desviación estándar de tus hit errors × 10 ([wiki UR](https://osu.ppy.sh/wiki/Gameplay/Unstable_rate)). Mide **qué tan constante** eres, no si eres temprano o tarde. UR 100 = la mayoría de tus golpes caen dentro de unos ±10 ms de tu propio promedio. Más bajo = más consistente.
- **Con DT/HT:** stable mide el UR en "tiempo del mapa", así que un UR con DT sale inflado ×1.5. Lazer, desde 2023.1130.0, lo mide en tiempo real ([wiki UR](https://osu.ppy.sh/wiki/Gameplay/Unstable_rate); el código divide cada error por la velocidad: [HitEventExtensions.cs](https://github.com/ppy/osu/blob/master/osu.Game/Rulesets/Scoring/HitEventExtensions.cs)). **Dalet siempre mostrará el UR en tiempo real ("convertido")** y lo dirá, para que se pueda comparar un replay con DT contra uno sin mods.
- Ojo: un error medio de −3 ms en 80 golpes puede ser puro ruido. Por eso usamos **intervalos de confianza** (sección 6.3): solo se dice "tocas temprano" si la estadística lo respalda.

### 3.4 Radio del círculo, Hard Rock y el cursor
- El radio del círculo en osu!pixels es `(54.4 − 4.48 × CS) × 1.00041` ([wiki CS](https://osu.ppy.sh/wiki/Beatmap/Circle_size)). HR multiplica CS por 1.3 (máximo 10), EZ lo divide a la mitad, y HR además **voltea el mapa verticalmente**, así que para comparar el cursor con el mapa hay que voltear el mapa (`y → 384 − y`). Se verifica con un replay HR en las pruebas.
- Con el cursor podemos medir **dónde estaba cuando tocaste**: dentro o fuera del círculo, y si estaba "pasado" o "corto" respecto a la dirección del salto (proyectando el vector cursor→centro sobre la dirección objeto anterior→objeto actual).

### 3.5 Notelock y slider breaks
- **Notelock:** en stable (y en lazer con el mod Classic) no puedes golpear un círculo mientras el anterior siga "vivo". Si tocas el siguiente demasiado pronto, el toque se ignora y el círculo shakea. Un miss por notelock **no es un error de puntería**, y decir "fallaste el salto" ahí sería desinformar. El simulador tiene que modelarlo.
- **Slider break:** romper el combo al no completar un slider (fallar la cabeza o un tick). Te dan un 100 en vez de un miss ([wiki Slider break](https://osu.ppy.sh/wiki/Gameplay/Judgement/Slider_break)). Para detectarlo hay que simular el "follow circle" (2.4× el radio) a lo largo de la curva del slider. Es la parte más delicada.

## 4. Flujo completo

```
.osr adjunto ──► 1. Validar archivo (tamaño, cabecera, modo, mods, LZMA con límite)
              ──► 2. Buscar el mapa por MD5 (API v2 /beatmaps/lookup?checksum=) y bajar el .osu (osu.ppy.sh/osu/<id>, ya lo usa osu_service)
              ──► 3. Verificar que MD5(.osu) == MD5 del replay   (si el mapa cambió: se rechaza)
              ──► 4. Simular juicios objeto por objeto (motor, sección 7)
              ──► 5. VERIFICACIÓN CRUZADA: 300/100/50/miss/combo simulados == cabecera
                      ├─ coincide  → nivel "completo"
                      └─ no coincide → nivel "solo global" (sin análisis por objeto)
              ──► 6. Métricas (sección 6) + dificultad por sección (rosu-pp-py, ya instalado)
              ──► 7. Tarjeta de datos (código) + comentario de Dalet (IA restringida, sección 9)
              ──► 8. Si es tu replay (cuenta vinculada): guardar métricas para comparar después
```

El paso 5 es el seguro contra la desinformación más importante. Si nuestro simulador cree que pasó algo distinto a lo que el juego registró, cualquier conclusión fina ("fallaste 3 saltos") podría ser falsa. En ese caso Dalet lo dice honestamente: *"Este replay no lo pude reconstruir con exactitud, así que solo te doy lo general."*

**Nivel "solo global"** (sin simulación confiable) solo muestra lo que sale directo del archivo: precisión, misses, combo, mods, gráfica de vida (dónde cayó la vida), uso de teclas (cuánto alternas, cuánto mantienes presionado). Nada sobre timing ni puntería.

## 5. Qué entra y qué no (alcance)

- **Fase 1: solo osu!standard.** Taiko, catch y mania tienen otras reglas; quedan como fases futuras.
- Se rechazan con un mensaje claro: Relax, Autopilot, Auto, Cinema, Target Practice, SpunOut (cambia los spinners, se puede aceptar ignorando spinners: pregunta abierta), mods de lazer con ajustes que el motor no entiende, mapas que ya no están en el servidor oficial, mapas de más de 15 minutos.
- No se acusa a nadie de hacer trampa ni se habla de eso. Dalet es coach, no anticheat.

## 6. Qué medimos (y con qué confianza)

### 6.1 Clasificación de patrones (objetiva, desde el .osu)
Cada objeto del mapa recibe etiquetas calculadas con reglas fijas (los umbrales viven en config, y la definición viaja con los hechos para que la IA no la reinterprete). Los tiempos se pasan a **tiempo real** (divididos por la velocidad de DT/HT).

| Etiqueta | Regla |
| :--- | :--- |
| `stream` | racha de ≥ 5 círculos seguidos con ≤ 125 ms entre cada uno (1/4 a ≥ 120 BPM) |
| `burst` | racha de 3-4 con ese mismo ritmo |
| `jump` | distancia desde el final del objeto anterior ≥ 2.5 diámetros y ≤ 250 ms de tiempo |
| `slider` | cabeza de slider |
| `after_break` | primer objeto después de un break o spinner |
| `peak` | objeto en el 20% de secciones más difíciles del mapa según `Difficulty.strains()` de rosu-pp-py |
| tercio del mapa | inicio / medio / final (para ver resistencia) |

Esto permite frases verificables como "de tus 9 misses, 6 fueron en saltos y 5 en el 20% más difícil del mapa".

### 6.2 Métricas

| Métrica | Cómo | Nivel requerido | Confianza |
| :--- | :--- | :--- | :--- |
| Precisión, misses, combo, mods | Cabecera | global | Total (es lo que el juego guardó) |
| Dónde cayó la vida | Gráfica de vida de la cabecera | global | Alta (resolución ~1-2 s) |
| Uso de teclas: % alternado en streams, duración media de cada toque | Frames de teclas | global | Alta |
| BPM de cambio: a partir de qué velocidad pasas de un dedo a alternar (de ReTrace) | Frames de teclas + ritmo del mapa | completo | Solo si hay ≥ 20 notas a cada lado del cambio |
| Momento exacto de cada miss (`mm:ss:ms`, formato del editor de osu!) | Simulación | completo | Total |
| Error medio (temprano/tarde) | Hit errors de círculos + cabezas de slider | completo | Alta con ≥ 50 golpes, con intervalo de confianza |
| UR (convertido a tiempo real) | Desviación estándar × 10 | completo | Alta con ≥ 50 golpes |
| Error medio y UR por patrón y por tercio | Igual, por grupo | completo | Solo si el grupo tiene ≥ 20 golpes |
| Diferencia entre dedos (K1 vs K2) | Error medio por tecla | completo | Solo si cada tecla tiene ≥ 30 golpes y la diferencia es significativa |
| Tipo de cada miss | Ver 6.4 | completo | Alta por miss, con "no clasificado" como opción honesta |
| Pasarse / quedarse corto en saltos | Proyección del cursor al tocar | completo | Alta con ≥ 15 saltos |
| Slider breaks y dónde | Simulación del follow circle | completo (fase 2) | Solo si el motor los reproduce y la verificación cuadra |
| Comparación contigo mismo | Historial guardado | completo + ≥ 3 replays previos similares | Ver sección 8 |

### 6.3 Cuándo un número se convierte en una afirmación
Un número siempre se puede **mostrar**. Pero para que Dalet **afirme** algo ("tocas tarde", "en streams te pierdes"), el código exige:

- **Temprano/tarde:** `|media| ≥ 3 ms` **y** el intervalo de confianza del 95% (`media ± 1.96 × desv / √n`) no incluye el 0.
- **"Peor en X que en Y":** ambos grupos con ≥ 20 golpes y la diferencia de UR ≥ 15% **o** de tasa de error (100s+misses) estadísticamente distinta (test de proporciones).
- **"Te cansas al final":** UR del último tercio vs primer tercio con la misma regla. Si el final del mapa es más difícil (strains de rosu-pp), se dice eso en vez de "te cansas": **la dificultad del mapa se separa del jugador.**
- **Muro de habilidad vs. partes fáciles** (idea tomada de ReTrace, ver 7.1): el mapa se corta en secciones de ~8 compases y se compara la dificultad de cada sección (`strains()` de rosu-pp) con tu tasa de error y UR en ella. Si los errores se concentran en las secciones más difíciles, Dalet dice *"el mapa te supera en estas partes"* (muro de habilidad). Si fallas proporcionalmente más en las partes fáciles que en las difíciles, dice solo eso: *"fallas más en las partes tranquilas que en las difíciles"*. ReTrace lo llama "problema de concentración", pero **eso es una causa mental que no se puede medir**, así que Dalet describe el patrón y no adivina el porqué.
- Si no se cumple, el hecho sale con `claim: "none"` y la IA tiene prohibido sacar conclusiones de él.

### 6.4 Por qué falló cada miss
Para cada miss, mirando la ventana de ese objeto en el replay:

| Tipo | Condición | Lo que Dalet puede decir |
| :--- | :--- | :--- |
| `no_tap` | Ninguna tecla nueva presionada en la ventana | "no tocaste" |
| `aim_over` | Tocaste a tiempo pero fuera del círculo, pasado en la dirección del salto | "te pasaste" |
| `aim_under` | Igual, pero sin llegar | "te quedaste corto" |
| `aim_side` | Fuera del círculo, desviado de lado | "apuntaste de lado" |
| `tap_early` / `tap_late` | Cursor dentro, pero toque fuera de la ventana de 50 | "tocaste muy temprano/tarde" |
| `notelock` | Cursor dentro y toque a tiempo, pero el objeto anterior seguía vivo | "notelock: tocaste antes de terminar el anterior" |
| `slider_break` | (fase 2) | "rompiste el slider" |
| `unclassified` | Nada de lo anterior encaja con seguridad | nada concreto |

### 6.5 Lo que NO se puede medir, y Dalet no dirá
Esto va literal en las instrucciones de la IA y en el validador:

- **Lectura** (si "leíste mal" el mapa), AR o HD como causa. Un miss por mala lectura se ve igual que uno por puntería.
- Estado mental: nervios, presión, concentración, motivación.
- Cansancio físico como causa (sí puede decir "tu UR subió en el último tercio", no "estás cansado").
- Equipo: tableta vs mouse, sensibilidad, área, teclado, FPS, lag. El replay no lo trae.
- Offset/audio mal configurado, salvo un sesgo consistente en ≥ 5 mapas distintos (ver tabla de sugerencias).
- Comparaciones con otros jugadores, rank o pp que "deberías" tener.
- Qué mapas practicar, salvo sugerencias de la tabla cerrada (sección 9.4).
- Nada sobre trampas.

## 7. Motor de simulación (librerías evaluadas)

| Opción | Qué es | Pros | Contras |
| :--- | :--- | :--- | :--- |
| [osrparse 7.0.1](https://pypi.org/project/osrparse) | Parser Python de `.osr` | Liviano, estable, solo lee el archivo | No simula juicios ni lee el bloque extra de lazer (lo leemos aparte, ~20 líneas) |
| [rosu-pp-py 4.0.2](https://pypi.org/project/rosu-pp-py) | Dificultad/pp (Rust) | **Ya está en requirements.txt**, lee `.osu`, da `strains()` por sección | No simula replays |
| [osu-replay-judge](https://github.com/Ohdmire/osu-replay-judge) | Simulador en Rust (MIT, 2026) | Reproduce la lógica de lazer objeto por objeto: notelock (incluida la "Classic" de stable), sliders con follow circle, ticks, colas. Su README reporta **0 diferencias en 167 replays reales (283,863 eventos)** contra lazer | Proyecto nuevo de un solo autor; validado contra lazer, no contra stable; es un binario (subprocess) que hay que compilar en CI y descargar en el build de Render con hash fijado |
| [circleguard / circlecore](https://circleguard.github.io/circlecore) | Librería Python de anticheat | Tiene `ur()`, juicios con sliderbreaks | Hecha para anticheat; licencia cambió a **AGPL** (5.4.1) y luego **GPL3** (6.x), arrastra dependencias (ossapi, numpy); no documenta notelock. No se recomienda |
| [OSRA](https://github.com/NeekoVN/osra) | Analizador web en TypeScript (MIT, alpha) | Buena referencia de qué métricas muestra un analizador (aim vs tap, finger-lock, hold) | Corre en navegador; solo referencia, no dependencia |
| Simulador propio en Python | Círculos + cabezas de slider + notelock | Sin binarios, todo en el repo | Replicar sliders y notelock al milímetro es trabajo y fácil de equivocar |

**Recomendación:** `osrparse` para leer + `rosu-pp-py` para el mapa y la dificultad, y decidir el motor de juicios con una **Fase 0 de validación**:

1. Juntar 30 replays reales (de jan, de quien pidió la función y voluntarios), mezclando stable y lazer, con y sin DT/HR/HD, con sliderbreaks y notelocks.
2. Pasarlos por osu-replay-judge y por un simulador Python mínimo.
3. Criterio: el motor elegido debe cuadrar **exacto** 300/100/50/miss/combo en ≥ 90% de los replays stable y ≥ 95% de los lazer. Los que no cuadren se analizan para entender por qué.
4. Si ninguno llega, la fase 1 sale solo con nivel "global" + timing de círculos donde los misses cuadren, y los sliders esperan.

### 7.1 Proyectos parecidos y qué aprendimos (solo inspiración)

**[ReTrace](https://stardance.hackclub.com/projects/27848)** ([web](https://retrace-osu.vercel.app)), proyecto individual hecho en ~19 horas para Hack Club. Analiza `.osr` en el navegador: vuelve a juzgar círculos, sliders y spinners (con notelock de stable y velocidad de mods), y da UR, sesgo de timing, desglose por secciones y por patrones (saltos, streams, bursts), un panel de "manos" (K1/K2, un dedo vs alternar y el BPM donde cambias), un coach con fortalezas, fallos y ejercicios, y una reseña de IA que solo recibe datos medidos.
- **Adoptamos:** comparar la curva de dificultad del mapa con tu rendimiento por sección (6.3), el BPM de cambio de dedos (6.2), mostrar fortalezas y no solo fallos (10) y dar el momento exacto de cada miss.
- **Con cuidado:** dice que sus juicios quedan "a uno o dos golpes" del marcador real, según su autor, sin validación publicada. Nosotros exigimos que cuadre **exacto** y, si no, damos solo lo general. También evitamos etiquetas mentales como "problema de concentración".
- **No adoptamos:** el modelo gratis de OpenRouter para la reseña (calidad y disponibilidad variables; usamos DeepSeek con validador), las recomendaciones de mapas para farmear (fuera de alcance; Dalet ya tiene `/recommend`) y el visor de replays (no encaja en Discord).
- **Código:** no encontramos repositorio público ni licencia, así que **no se reutiliza nada de su código**; solo ideas.

**[osu! Miss Analyzer](https://top.gg/bot/752035690237394944)** (bot de Discord de ThereGoesMySanity, código en `github.com/ThereGoesMySanity/osuMissAnalyzer`). Encuentra los misses de una jugada y pone un botón por miss (10 por defecto, máximo 25). Acepta replays subidos al canal y también busca replays guardados en los servidores de osu! (solo existen para puntajes en el top de cada mapa).
- **Adoptamos:** los botones por miss (fase 2).
- **No adoptamos:** responder solo a cualquier replay subido o a los `rs` de otros bots. En Dalet sería gasto y ruido sin que nadie lo pida; se queda como comando explícito.
- **Licencia:** no la pudimos leer (el servicio de lectura tenía un límite temporal con GitHub), así que también es solo inspiración hasta revisarla.

Ninguno de los dos hace lo que nos diferencia: verificar la simulación contra el puntaje antes de opinar, validar cada número que dice la IA y compararte contra tu propio historial, con logros verificados en osu!.

La verificación cruzada del paso 5 sigue activa **en producción, siempre**, sea cual sea el motor. El motor puede tener bugs; la verificación evita que lleguen al usuario.

## 8. Comparación contigo mismo

- Nueva tabla en Turso `OsuReplayAnalyses`: `id, discord_user_id, osu_user_id, beatmap_id, beatmap_md5, replay_hash (único), mods, clock_rate, stars, played_at, level ('full'|'global'), acc, misses, ur_real, mean_error, stats_json (por patrón/tercio/tecla/tipo de miss), engine_version, created_at`. **No se guarda el replay.**
- Solo se guarda si el nombre (o el `UserID` del bloque de lazer) del replay coincide con tu cuenta osu! vinculada. Analizar el replay de otro se puede, pero no entra a ningún historial.
- Se compara contra tus replays de **dificultad parecida** (±0.75★ después de mods) en los últimos 90 días, con **mínimo 3** previos. Se dice dónde cae este replay dentro de tu rango ("tu UR más bajo de los últimos 6 replays de 5-6★"), no si "mejoraste" por una sola partida.
- Si hay menos de 3, Dalet lo dice: "todavía no tengo suficientes replays tuyos para compararte".
- `/privacy forget` borra también estas filas (mismo patrón que AiUsageDaily en Spec-019).
- Los récords personales que salen de aquí pueden desbloquear logros (sección 13), que a su vez quedan como hitos de Spec-029 en su memoria.

## 9. La IA: cómo se le impide inventar

### 9.1 Dos capas en la respuesta
1. **Tarjeta de datos**, escrita 100% por código. Es la fuente de verdad: aunque la IA fallara, los números de la tarjeta son correctos.
2. **Comentario de Dalet** (campo `✦ dalet`, mismo estilo que Spec-029), de 3 a 6 líneas en su voz, generado a partir de los hechos.

### 9.2 Entrada: hechos estructurados, no el replay
La IA nunca ve el replay ni el mapa. Recibe un JSON corto como este:

```json
{
  "level": "full",
  "map": {"title": "...", "stars": 5.8, "mods": ["HD","DT"], "clock_rate": 1.5},
  "facts": [
    {"id": "F1", "kind": "ur", "value": 142, "unit": "ur_real", "n": 512, "claim": "none"},
    {"id": "F2", "kind": "mean_error", "value": -7.1, "ci95": [-9.4, -4.8], "unit": "ms", "claim": "early"},
    {"id": "F3", "kind": "misses_by_type", "value": {"aim_over": 4, "no_tap": 1, "notelock": 1}, "total": 6},
    {"id": "F4", "kind": "group_compare", "a": "jump", "b": "stream", "metric": "error_rate", "a_value": 0.18, "b_value": 0.06, "claim": "worse_in_a"},
    {"id": "F5", "kind": "history", "metric": "ur_real", "value": 142, "rank_in_history": "2/7", "claim": "near_best"}
  ],
  "allowed_suggestions": ["S2"],
  "not_measurable": ["reading", "mental_state", "fatigue_cause", "equipment", "offset", "other_players"]
}
```

### 9.3 Reglas del prompt (resumen)
- Solo puedes usar los hechos dados. Cada frase con un número termina con su id, por ejemplo `[F2]`.
- Solo puedes afirmar lo que dice `claim`. Si es `none`, puedes mostrar el número pero no sacar conclusiones.
- No hables de nada en `not_measurable`. Si el usuario lo pregunta después en el chat, responde que el replay no lo muestra.
- Sugerencias: solo las de `allowed_suggestions`, con su texto de la tabla, marcadas como sugerencia.
- Su voz (sarcástica, cariñosa con osu!), pero los datos mandan.

### 9.4 Tabla cerrada de sugerencias
Escrita a mano, revisada por jan, en `data/osu_coach_suggestions.json` (ES + EN). Cada una tiene un disparador medible. Ejemplos:

| Id | Disparador | Sugerencia |
| :--- | :--- | :--- |
| S1 | Sesgo temprano/tarde significativo en ≥ 5 mapas distintos de tu historial | Revisar el offset universal |
| S2 | `aim_over` ≥ 60% de los misses de puntería, ≥ 4 casos | Tus saltos se pasan: practica frenar el cursor al llegar |
| S3 | Error en streams significativamente mayor que en el resto + alternado < 50% | Practicar alternar en streams cortos |
| S4 | ≥ 2 misses por notelock | Explicar notelock: no toques el siguiente antes de tiempo en patrones rápidos |
| S5 | Error del último tercio mayor que el primero, sin que el mapa sea más difícil al final | El último tercio es tu parte más inestable y el mapa no es más difícil ahí; ver si se repite en otros replays (sin nombrar causa) |

### 9.5 Validador después de la IA (código)
1. Extrae todos los números de la respuesta y verifica que cada uno exista en los hechos (con tolerancia de formato: `142`, `-7.1 ms`, `7 ms` → `-7.1` redondeado).
2. Verifica que los ids citados existan y quita las etiquetas `[F2]` antes de mostrar.
3. Lista de temas prohibidos (lectura, nervios, tableta, mouse, sensibilidad, FPS, "deberías tener X pp", trampa...) en ES y EN.
4. Máximo 600 caracteres, sin emojis (regla de AGENTS.md).
5. Si falla: un reintento diciéndole qué falló; si vuelve a fallar, **plantilla sin IA** construida con los mismos hechos. El usuario nunca ve un comentario no validado.

### 9.6 Modelo y coste
- DeepSeek (el modelo principal de chat) con ~1,500 tokens de entrada y ≤ 250 de salida; si no responde, Groq; si nada, plantilla.
- Con precios de Spec-028/029 (~$0.15-0.30 por 1M de entrada), **1,000 análisis ≈ $0.30-0.60**. Casi todo el coste es CPU, no IA.
- Pasa por el presupuesto de `ai_budget` (usuario y servidor) como cualquier llamada.

## 10. Experiencia de uso

- **Comandos:** `/coach replay:<archivo .osr>` y `d.coach` con el `.osr` adjunto, o `d.coach` respondiendo a un mensaje que tiene un `.osr`. Comparten cooldown (bucket nuevo en `services/cooldowns.py`, regla de AGENTS.md). No hay detección automática de replays en el chat: solo cuando lo piden, para no gastar sin querer.
- **Respuesta:** primero "analizando tu replay..." (o `defer` en slash), luego la tarjeta.
- **Tarjeta (sin emojis de colores, glifos de `ui/atoms.py`):**
  - Título: `Artista - Título [Dificultad] +HDDT · 5.8★`
  - **Resumen:** precisión, misses, combo, "verificado contra el puntaje del replay" o "solo análisis general".
  - **Timing:** UR real, error medio con dirección o "sin sesgo claro".
  - **Dónde fallas:** tabla corta por patrón (golpes, 100s, misses, error medio).
  - **Lo que hiciste bien:** 1-2 puntos fuertes medidos (por ejemplo, sin sesgo de timing, UR bajo en streams). Idea de ReTrace: un coach que solo enumera fallos desanima, y los puntos fuertes también se calculan con las reglas de 6.3.
  - **Misses:** desglose por tipo, con el momento de cada uno en formato del editor (`01:23:456`) para que el jugador lo busque en el mapa.
  - **Fase 2 (de MissAnalyzer):** un botón por miss (máx. 10) que muestra ese miss: tipo, momento y, opcionalmente, una imagen pequeña del recorrido del cursor alrededor del círculo (matplotlib).
  - **Contra ti mismo:** si hay historial suficiente.
  - **✦ dalet:** su comentario.
  - Pie: "Medido de tu replay. Lo que un replay no muestra (lectura, nervios, equipo) no lo opino."
- **Fase 2:** imagen opcional con el hit error a lo largo del mapa (matplotlib ya está instalado), estilo la barra de hit error del juego.
- Textos en `ui/locales.py` (ES + EN). Actualizar `/help` y `changelog_service.py`.

## 11. Límites, abuso y rendimiento

### 11.1 Validación del archivo
- Extensión `.osr` y `attachment.size ≤ 3 MB` **antes** de descargar (un replay de 3-4 minutos suele pesar cientos de KB; se mide en fase 0).
- Cabecera coherente: modo 0, versión plausible, strings de longitud razonable.
- Descompresión LZMA con **límite de salida** (`LZMADecompressor` con `max_length`, por ejemplo 30 MB) para evitar bombas de compresión, y máximo 300,000 frames.
- MD5 del `.osu` descargado igual al del replay.

### 11.2 Límites
- Cooldown de 60 s por usuario.
- `COACH_DAILY_PER_USER=5`, `COACH_DAILY_PER_SERVER=50` (persistidos en `AiUsageDaily` como los otros límites, con kinds nuevos). Sin tope diario para el dueño del bot (`OWNER_ID` / dueño de la aplicación) ni con `DALET_ENV=dev`; el cooldown sí aplica.
- Caché por hash del replay (24 h): pedir el mismo replay otra vez no cuesta nada.
- **Un análisis a la vez en todo el bot** (`asyncio.Semaphore(1)`), cola máxima de 3; si está lleno: "estoy ocupada con otro replay, intenta en un minuto".
- Llamadas a osu! (lookup por checksum + descarga del `.osu`) por el cliente compartido de Spec-016, con caché.

### 11.3 CPU y memoria en Render
- El trabajo pesado (parseo, simulación, métricas con numpy) va **fuera del event loop de Discord**: `asyncio.to_thread` para Python/numpy, o `subprocess` con timeout si el motor es el binario Rust (no bloquea el GIL). Timeout total 20 s.
- Estimación (a medir en fase 0): un replay de 4 minutos tiene ~15,000 frames y ~1,000-2,000 objetos; parseo + simulación + métricas deberían tomar menos de 1 s en una CPU normal. **Ojo:** si Dalet corre en un plan con 0.1 CPU, eso puede volverse 5-10 s, de ahí el mensaje de "analizando" y el semáforo.
- Memoria: el replay descomprimido son unos pocos MB, se libera al terminar. numpy y rosu-pp-py ya están cargados. No se agrega nada grande.
- Métrica nueva en el dashboard: análisis por día, tiempo p95, % de replays con verificación exacta (si baja, hay un bug en el motor).

## 12. Privacidad
- El `.osr` se procesa en memoria y se descarta. Solo se guardan métricas, y solo de tus propios replays vinculados.
- Actualizar `docs/PRIVACY_POLICY.md` con esta tabla.

## 13. Logros de osu! que Dalet colecciona (`/achievements`)

Idea de jan (Dec 15): aprovechar los hitos para que haya una **colección de logros** que Dalet va juntando por cada jugador, y que dé una razón más para usarla.

### 13.1 Qué ya está en Spec-029 y qué es nuevo
| | Spec-029 "hitos" (ya construido, en revisión) | Spec-032 "logros" (nuevo) |
| :--- | :--- | :--- |
| Para qué | Que **ella recuerde** cosas recientes y las saque en el chat | Que **el jugador vea y persiga** una colección |
| Vida | Temporal: máx. 30 por usuario, se borran a los 60 días | **Permanente**: un logro desbloqueado no se pierde |
| Forma | Eventos libres (`near_miss`, `pp_record`...) | **Catálogo fijo** con reglas exactas, nombre y descripción |
| Tabla | `OsuMilestones` | `OsuAchievements` (nueva) |

No se duplica nada: **desbloquear un logro también crea un hito de Spec-029** (`kind = 'achievement'`), así Dalet lo recuerda y lo puede mencionar en el chat con las mismas reglas de 029 (una vez, solo si encaja, nunca en modo proactivo). Y los hitos de 029 que ya existen (`pp_mark`, `rank_jump`, `pp_record`) alimentan logros del catálogo en vez de calcularse dos veces.

### 13.2 La regla para que sean exactos
Un logro es una afirmación pública ("Juan hizo FC en un 6★"), así que tiene reglas más estrictas que el coach:

1. **Fuente oficial primero.** Todo lo que se pueda comprobar con datos de los servidores de osu! (API v2: puntajes, pp, rank, FC) sale de ahí, no del replay. Esos datos los validó osu!, nosotros no.
2. **Un `.osr` se puede editar** (incluso osrparse puede escribir replays). Por eso un logro que sale del coach exige:
   - análisis de nivel "completo" (la simulación cuadró, sección 4),
   - replay **tuyo** (cuenta vinculada),
   - y que el puntaje **exista en osu!**: buscamos tus puntajes en ese mapa (`GET /beatmaps/{beatmap}/scores/users/{user}/all`) y debe haber uno con los mismos mods, conteos de 300/100/50/miss y combo. Si el replay es local, de un mapa no subido o no aparece, el coach igual funciona, pero **no desbloquea logros**.
3. **Reglas en el catálogo, no en la IA.** La IA nunca decide si un logro se desbloquea; solo puede comentar uno ya desbloqueado.
4. **Evidencia guardada:** cada logro guarda el id del puntaje (o hash del replay) y el valor exacto, así siempre se puede mostrar "por qué" lo tienes.
5. **Logros comparativos contra ti mismo** (por ejemplo, "récord de UR") solo cuentan dentro de la misma banda de dificultad (±0.75★ tras mods), con UR convertido a tiempo real y con ≥ 300 golpes, para que un mapa fácil sin DT no "gane" un récord injusto.

### 13.3 Catálogo inicial (propuesta, ~25 logros)
En `data/osu_achievements.json` (nombre y descripción en ES + EN en `ui/locales.py`, sin emojis). Ejemplos:

| Categoría | Logro | Regla (fuente) |
| :--- | :--- | :--- |
| Progreso | Mil, dos mil... | pp total cruza 1k / 2k / 5k / 10k (API, ya lo detecta 029) |
| Progreso | Rank de 6 / 5 / 4 cifras | rank global cruza 100k / 10k / 1k (API) |
| Jugadas | Primer FC de 5★ / 6★ / 7★ | puntaje con 0 misses y combo máximo del mapa, estrellas con mods (API) |
| Jugadas | Top play de 100 / 200 / 300 pp | tu mejor puntaje supera la marca (API) |
| Jugadas | "Casi" | 5 fails con ≥ 95% del mapa completado (API, `/recent`). Logro con humor, en su voz |
| Coach | Primer replay | tu primer análisis completo |
| Coach | Metrónomo | UR convertido < 100 en un mapa ≥ 4★ con ≥ 300 golpes (replay verificado) |
| Coach | Récord de UR | tu UR más bajo en una banda de dificultad, con ≥ 3 replays previos en esa banda (replay verificado) |
| Coach | Sin sesgo | error medio con intervalo de confianza dentro de ±2 ms en ≥ 300 golpes (replay verificado) |
| Coach | Dos dedos | ≥ 90% alternado en streams, en un mapa con ≥ 100 notas de stream (replay verificado) |
| Coach | Corregido | el % de misses por "pasarte" bajó a la mitad comparado con tu mediana de los 5 replays anteriores (replay verificado) |
| Dalet | Ocultos | 3-4 logros secretos ligados a ella (por ejemplo, mostrarle 25 replays). Se ven como "???" hasta desbloquearse |

Se puede ampliar sin código: añadir una entrada al JSON si la regla usa una métrica que ya existe.

### 13.4 Cuándo se revisan (coste casi cero)
- Igual que 029: **solo con datos que el comando ya pidió** (`/recent`, `/top`, `/op`, `/coach`). Ninguna llamada extra a osu!, salvo la verificación del puntaje en `/coach` (1 llamada, con caché).
- **Retroactivo, una vez:** la primera vez que alguien abre `/achievements`, se revisan sus top plays (1 llamada, con el cooldown normal) y su historial `OsuHistory` para darle los logros que ya merecía. Se marcan con la fecha real del puntaje, no la de hoy.
- Sin IA: nombres y descripciones son fijos. El único texto de IA es la línea de Dalet en la tarjeta cuando desbloqueas algo, usando la línea de Spec-029 (mismos límites diarios).

### 13.5 Dónde se ven: recomendación
**Comando propio + adelanto en `/progress`:**
- `/achievements [usuario] [modo]` y su gemelo `d.achievements` (alias `d.logros`, `d.ach`), con bucket de cooldown propio en `services/cooldowns.py`.
  - Cabecera: `14 / 25 logros` y el más reciente.
  - Un campo por categoría con lo desbloqueado (fecha y valor) y lo que falta **con su requisito visible**, para que haya algo que perseguir. Los ocultos aparecen como "???".
  - Rareza: "lo tiene el 12% de los jugadores vinculados a Dalet" (un `COUNT` en Turso, cacheado 1 h). Esto le da valor a cada logro sin coste.
  - Si la lista crece, un menú para cambiar de categoría (fase 2).
- `/progress` (ya existe: gráfica de pp) añade un campo **"Últimos logros"** con los 3 más recientes y un pie "Ver todos: /achievements". Así quien ya usa `/progress` descubre la colección.
- Al desbloquear un logro en `/recent`, `/top` o `/coach`, la tarjeta muestra una línea `Logro: <nombre>`. Nada de mensajes aparte ni pings.

**Por qué no meterlo todo en `/progress`:** `/progress` ya es una gráfica con resumen de pp. Meter ahí una colección de 25 logros lo vuelve largo en móvil, y un comando con nombre propio es lo que hace que la gente lo pruebe y lo comparta ("mira mis logros de Dalet").

### 13.6 Tabla
```sql
CREATE TABLE IF NOT EXISTS OsuAchievements (
    UserID      INTEGER NOT NULL,   -- Discord user
    Mode        TEXT NOT NULL,
    Code        TEXT NOT NULL,      -- id del catálogo, ej. 'fc_6star'
    Value       REAL,               -- valor exacto (UR, estrellas, pp...)
    Evidence    TEXT NOT NULL,      -- JSON: score_id o replay_hash, beatmap_id, mods
    Source      TEXT NOT NULL,      -- 'api' | 'replay' | 'retro'
    ServerID    INTEGER,            -- dónde se vio (para "primero del servidor")
    UnlockedAt  TEXT NOT NULL,      -- fecha del puntaje, no de la detección
    CreatedAt   TEXT DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (UserID, Mode, Code)
);
```
- Privacidad igual que 029: solo si `privacy.can_store()` lo permite, `/privacy forget` los borra, `/privacy me` los cuenta.
- Ver los logros de otra persona: se puede (como las medallas de osu!), pero los logros del coach muestran solo el nombre, no los números de su replay (pregunta abierta 9).

### 13.7 Pruebas
- `tests/test_osu_achievements.py`: cada regla del catálogo con datos de ejemplo; nada se desbloquea con un replay "global", ajeno, local o cuyo puntaje no aparece en osu!; el récord de UR respeta la banda y el mínimo de golpes; retroactivo usa la fecha del puntaje; desbloquear crea el hito de 029 una sola vez; `forget_user` borra; paridad `/achievements` vs `d.achievements` y bucket de cooldown compartido.

## 14. Fases

| Fase | Contenido |
| :--- | :--- |
| 0 | Validación: 30 replays, elegir motor, medir tiempos y tamaños. Sin código en producción |
| 1 | `/coach` + `d.coach`, nivel global y completo para círculos/cabezas de slider, misses por tipo, patrones, tarjeta + comentario validado, límites |
| 2 | Slider breaks, historial y comparación contigo mismo, gráfico de hit error |
| 2b | Logros (sección 13): los de fuente API pueden salir **antes** que el coach, porque solo dependen de Spec-029; los del coach llegan con la fase 2 |
| 3 | Taiko/mania, mods de lazer con velocidades personalizadas, subir un `.osu` para mapas no subidos |

## 15. Pruebas
- `tests/test_osu_coach_parse.py`: cabecera, frames, bloque de lazer, archivos corruptos, bomba LZMA.
- `tests/test_osu_coach_judge.py`: los replays de la fase 0 como fixtures (o sus resúmenes) con conteos esperados.
- `tests/test_osu_coach_metrics.py`: UR, error medio, intervalos, conversión DT/HT, volteo HR, clasificación de patrones y de misses con mapas sintéticos.
- `tests/test_osu_coach_validator.py`: respuestas de IA con números inventados, temas prohibidos, emojis → deben caer en la plantilla.
- Paridad slash/prefijo.

## 16. Fuentes
- Formato `.osr`: https://osu.ppy.sh/wiki/osu!_File_Formats/Osr_(file_format)
- Overall difficulty y ventanas: https://osu.ppy.sh/wiki/Beatmap/Overall_difficulty
- Unstable rate (y cambio de lazer 2023.1130.0): https://osu.ppy.sh/wiki/Gameplay/Unstable_rate
- Circle size: https://osu.ppy.sh/wiki/Beatmap/Circle_size
- Slider break: https://osu.ppy.sh/wiki/Gameplay/Judgement/Slider_break
- Cálculo de UR en lazer: https://github.com/ppy/osu/blob/master/osu.Game/Rulesets/Scoring/HitEventExtensions.cs
- Bloque extra de lazer en `.osr`: https://github.com/ppy/osu/blob/master/osu.Game/Scoring/Legacy/LegacyScoreDecoder.cs
- API v2 (lookup por checksum, límite 60 req/min): https://osu.ppy.sh/docs/index.html
- osrparse: https://pypi.org/project/osrparse
- osu-replay-judge: https://github.com/Ohdmire/osu-replay-judge
- circleguard (licencias en el changelog): https://data.safetycli.com/changelogs/circleguard
- OSRA: https://github.com/NeekoVN/osra
- ReTrace (página y devlogs): https://stardance.hackclub.com/projects/27848 y https://stardance.hackclub.com/projects/27848/devlogs/20027
- osu! Miss Analyzer: https://top.gg/bot/752035690237394944
- Código actual: `services/osu_service.py` (ya descarga `.osu` de `osu.ppy.sh/osu/<id>` y usa rosu-pp-py 4.0.2).

## 17. Preguntas abiertas para jan
1. **Motor:** ¿aceptas un binario en Rust (osu-replay-judge) compilado en GitHub Actions y descargado en el build de Render, si gana la fase 0? La alternativa todo-Python es más lenta de construir y más fácil de equivocar con sliders.
2. **Replays para la fase 0:** ¿puedes juntar unos 30 `.osr` (tuyos, de quien lo pidió y de amigos), stable y lazer, con varios mods?
3. **Límites:** ¿3 análisis por persona al día y 30 por servidor te parecen bien? ¿Los supporters de Ko-fi (Spec-031) tendrían más?
4. **Historial:** ¿guardamos métricas solo de replays propios vinculados, como propone la spec?
5. **Nombre:** ¿`/coach` o `/replay`?
6. **Logros:** ¿te gusta `/achievements` (con alias `d.logros`) + adelanto en `/progress`? ¿Algún logro que quieras sí o sí, o alguno oculto con chiste interno de Dalet?
7. **SpunOut y mapas no subidos:** ¿los aceptamos ignorando spinners / pidiendo el `.osu`, o se rechazan en fase 1?
8. **Plan de Render:** ¿en qué plan corre Dalet ahora (CPU)? Cambia cuánto tarda cada análisis.
9. **Logros ajenos:** al ver los logros de otra persona, ¿mostramos también los números del coach (su UR, etc.) o solo el nombre del logro?
10. **Orden:** ¿sacamos primero los logros de fuente API (dependen solo de Spec-029 y no necesitan replays) y el coach después de la fase 0?
11. **Replays sin subir archivo:** como Miss Analyzer, Dalet podría bajar replays guardados en osu! (solo existen para puntajes altos en cada mapa). ¿Lo exploramos para una fase posterior?
