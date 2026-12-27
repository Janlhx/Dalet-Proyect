<div align="center">

<img src="docs/assets/dalet_oc.jpg" alt="Dalet" width="180" style="border-radius: 50%;" />

# Dalet

**Una compañera de Discord con personalidad propia: humor seco, opiniones que nadie pidió, memoria de la gente con la que habla y una obsesión poco sana con osu!.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![discord.py](https://img.shields.io/badge/discord.py-2.x-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discordpy.readthedocs.io)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-V3-4D6BFE?style=for-the-badge&logo=deepseek&logoColor=white)](https://deepseek.com)
[![Google Gemini](https://img.shields.io/badge/Google%20Gemini-3.8%20Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com)
[![Groq](https://img.shields.io/badge/Groq-LPU%20Speed-F55036?style=for-the-badge&logo=fastapi&logoColor=white)](https://console.groq.com)
[![Turso](https://img.shields.io/badge/Turso-libSQL%20Cloud-00E599?style=for-the-badge&logo=sqlite&logoColor=black)](https://turso.tech)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Support%20Dalet-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/daletproyect)

[Características](#características) | [osu! Analytics](#análisis-y-seguimiento-de-osu) | [Cerebro Conversacional y Memoria](#cerebro-conversacional-y-memoria-cognitiva) | [Extras](#extras-moderación-ligera) | [Stack Tecnológico](#stack-tecnológico) | [Dashboard](#dashboard-de-telemetría) | [Instalación](#instalación-y-puesta-en-marcha) | [Comandos](#comandos) | [Arquitectura](#arquitectura) | [Apoyo](#apoyo)

[English](README.md) │ **Español**

</div>

---

## Características

Dalet no es una asistente ni un centro de soporte. Es una más del chat, con voz propia, y ese es el corazón del proyecto. Todo lo demás se construye alrededor:

- **Personalidad propia, no una asistente genérica**: Humor seco, opiniones firmes y un núcleo de carácter estable, con un tono que se adapta a cada persona (Spec-024) y mantiene su voz en temas técnicos (solo cambia la densidad de información). Usa español neutro salvo que sepa cómo se refiere alguien a sí mismo. Para hablarle basta con mencionar `@Dalet` o responderle; no hacen falta comandos. Su nombre también sirve cuando se lo dicen a ella ("dalet, qué opinas", "¿verdad dalet?"), pero no cuando solo hablan de ella (Spec-026). Los admins pueden limitarla a `@` y respuestas con `/reactive mode:mention`.
- **Chat privado (DM) y resúmenes públicos de miembros**: Usa `/dm [mensaje]` (o escríbele directo al privado) para charlar en DM — los privados están aislados por usuario, nunca leen lore de servidores ni recuerdos de terceros, y comparten el mismo presupuesto diario global de IA. Dentro de un servidor, al mencionar a otro miembro (`@usuario`) puede resumir lo que esa persona ha hablado públicamente en ese mismo servidor respetando los opt-outs de `/privacy`.
- **Autoconocimiento en vivo y consciencia de fecha**: Su lista de comandos y funciones activas se genera automáticamente desde el bot al arrancar (`services/nlp/capabilities.py`), y recibe la fecha actual (`DALET_TZ`, por defecto `America/Bogota`) una vez al día para anclar búsquedas web sin romper el *prompt caching*.
- **Ve imágenes (Spec-028)**: Mándale una captura o un meme mientras le hablas (mención, respuesta o su nombre) y la lee con DeepSeek en la misma petición de su respuesta. Solo cuando le hablas a ella, nunca en modo proactivo. Barato por defecto: 1 imagen por mensaje, hasta 5 MB, detalle bajo (512x512) y un tope diario de 10 imágenes por usuario y 40 por servidor. Las imágenes no se guardan.
- **Se acuerda de la gente — y olvida datos caducados (L0–L3 + Spec-035)**: Memoria jerárquica con buffer de canal en RAM (**L0**), recuerdos episódicos (**L1**), escenarios activos con decaimiento de 14 días (**L2**) y un perfil duradero por usuario (**L3**), más auto-calibración con `PersonaInsights`, enrutada por **TypeSafe Jev (System 1)** en sub-50ms. Puedes pedirle que olvide un recuerdo concreto tuyo y, en la misma pasada en segundo plano, detecta átomos `L1` obsoletos (`contradiction`, `dead_joke`, `expired`) con modo sombra por defecto (`MEMORY_PRUNE_MODE=shadow`), tope diario por usuario (`MEMORY_PRUNE_DAILY_LIMIT=3`) y protección total para recuerdos manuales.
- **Modo proactivo (`/proactive`)**: Apagado por defecto. Si un admin lo activa en un canal, puede meterse sola en la conversación, reaccionar con emojis o quedarse callada (`[PASS]`), con límites por canal para no hacer spam.
- **osu!, tomado demasiado en serio**: Desglose de habilidades en 5 dimensiones (`/skills`) en Aim, Speed, Accuracy, Stamina y Reading con re-ponderación de mods y su propio veredicto, además de `/recent`, `/top`, `/map`, `/compare` y más en Bancho, Akatsuki y Gatari.
- **DeepSeek Native Web Search & Fetch + Load Balancer Multi-LLM**: Búsqueda web en tiempo real (`/v1/tools/search`) y lectura de páginas en Markdown (`/v1/tools/fetch`) integradas directamente en DeepSeek mediante Function Calling autónomo, sin depender de diccionarios rígidos ni de Gemini Grounding. Enrutamiento de alta velocidad con failover automático hacia Groq, Gemini y OpenRouter.
- **Soporte Bilingüe Completo (i18n)**: Inglés por defecto para servidores globales, configurable a Español por servidor con caché en RAM de sub-milisegundo vía `/language`.
- **UI con Atomic Design**: Tarjetas e incrustaciones modernas enfocadas en tipografía e información densa para puntajes, perfiles, rankings y comparaciones, eliminando el ruido visual.
- **Almacenamiento Híbrido libSQL Cloud + SQLite**: Base de datos sincronizada en la nube mediante Turso (HTTP Pipeline) con réplica de respaldo local SQLite WAL, caché en memoria y vaciado asíncrono por lotes.
- **Telemetría y Dashboard en Vivo**: Panel web (Flask) que muestra el consumo de tokens, la salud y latencia de cada proveedor, el presupuesto de IA por servidor y los comandos más usados.
- **Resúmenes Inteligentes de Canal (`/resumir`)**: Síntesis histórica de hasta 500 mensajes en modo **Serio / Ejecutivo** o **Dalet (Sarcástico)** mediante `/resumir` y `d.summary`.
- **Protecciones de Producción (Spec-015..019)**: Dependencias fijadas y bot de pruebas separado (`DALET_ENV=dev`, prefijo `dd.`), cooldowns por usuario y limitador global para la API de osu!, presupuesto diario de IA por servidor y por usuario, alertas de errores por webhook de Discord y controles de privacidad (`/privacy`).
- **Extras**: Moderación ligera y opcional (anti-flood con timeout, filtros de enlaces adultos y scams). Sin IA y sin baneos. Ver [Extras](#extras-moderación-ligera).

---

## Análisis y Seguimiento de osu!

Dalet cuenta con una capa de presentación completa basada en el Sistema de Diseño Atómico de Dalet ([docs/08_DESIGN_SYSTEM.md](docs/08_DESIGN_SYSTEM.md)), compatible con Bancho Classic y osu!(lazer):

### Desglose de Habilidades (`/skills` / `d.skills`)
Evalúa los mejores 50 a 100 puntajes de un jugador mediante heurísticas estadísticas con anclaje a PP, filtro de mods (`/skills +mods`) y transparencia por skill (muestra los mapas detrás de cada skill y marca con nota de estimación las que tienen poca muestra en lugar de ocultar el dato):
- **Aim**: Circle Size (CS), velocidad angular de saltos y dificultad geométrica.
- **Speed**: Escala de BPM efectivo (1.5x con DoubleTime) y densidad de ráfagas rápidas.
- **Accuracy**: Overall Difficulty (OD), distribución de impactos ($300$ vs $100$/$50$) y multiplicadores de precisión estricta.
- **Stamina**: Longitud de drenado, conteo de notas ($\ge 1200$) y secuencias continuas.
- **Reading**: Approach Rate bajo (AR $\le 8.5$), densidad visual técnica y presión de lectura con Hidden (HD).
- **Veredicto de Dalet**: Un roast sarcástico y directo de 2 líneas que desglosa debilidades y manías del jugador.

### Tarjetas Principales
- **`/recent` (`d.rs` / `d.rp` / `d.recent` / `d.or`)**: Tarjeta densa de jugada reciente con motor `rosu-pp` para PP real en fails (`passed_objects`), proyección `if FC`, filtros (`last`, `best` en 24h, `pass`, `+mods`), impactos `[300/100/50/Miss]`, combo y atributos del mapa escalados a mods (`AR`, `OD`, `HP`, `CS`, `BPM`, `Tiempo`).
- **`/top` (`d.top` / `d.rb`)**: Las 5 mejores jugadas con `if FC` en cada choke/miss, filtros (`pp`, `recent` / *Recent Best*, `acc`, `+mods`), banderas y PP Ponderado matemáticamente verificado.
- **`/map` (`d.m` / `d.map`)**: Ficha técnica de beatmap bajo invocación explícita con `SR`, `AR/OD/HP/CS`, `BPM`, conteo de objetos y tabla de PP (`95% / 98% / 99% / 100% SS`) con soporte de links, IDs, búsqueda, `+mods`, Reply o embeds recientes de otros bots.
- **`/recommend` (`d.rec` / `d.recommend`)**: Recomendador moderno de mapas basado en tus **skills reales** (`osu! API v2` + simulación `rosu-pp`), excluyendo mapas que ya tienes en tu Top 50, con filtros de estilo (`auto`, `aim`, `streams`, `speed`, `tech`, `farm`, `chill`, `warmup`) y `+mods` (y versión *lite* de 1–2 mapas en el chat IA).
- **`/op` (`d.op`)**: Perfil completo de osu! con **Récord Máximo Histórico** (`Peak Rank #N`), rango global/nacional, **Combo Máximo**, **Ranked Score**, barra de progreso y conteo de récords (`SS`, `S`, `A`).
- **`/compare` (`d.c` / `d.compare` / `d.mapcompare` / `d.compareplay`)**: Compara tus mejores jugadas guardadas en un mapa (con mods o `+NM`), detectando automáticamente el mapa desde un Reply o embeds recientes de **Bathbot**, **owo** o **Dalet** con enriquecimiento `rosu-pp` (`if FC`).
- **`/usercompare` (`d.usercompare` / `d.vs` / `d.uc`)**: Duelo cara a cara 1v1 entre dos jugadores con estadísticas comparadas, **duelo de mapas en común en el Top** y veredicto con IA.
- **`/progress` (`d.prog`)**: Gráfico histórico de progreso de PP a lo largo del tiempo con diseño tipográfico y sin emojis.
- **`/achievements` (`d.achievements` / `d.logros` / `d.ach`)**: Colección permanente de logros de osu! verificados solo con datos oficiales de la API (marcas de pp y rank, primeros FC de 5/6/7★ con estrellas con mods, jugadas de 100/200/300pp, la racha de fails "Casi" y ocultos que se ven como `???`), con fecha, rareza entre los jugadores vinculados y una revisión retroactiva única de tus top plays. Los logros nuevos aparecen como una línea en `/recent`, `/top` y `/op`. La categoría **Con Dalet** premia usarla: primer `/recent`, `/top`, `/op`, `/usercompare` y `/skills`, vincular la cuenta, su primera respuesta en el chat, 5 comandos de osu! distintos, 7 y 30 días distintos, y rachas (`/progress` 5 días seguidos, `/recent` 7, hablar con ella 3). Cuenta días UTC distintos, nunca usos totales, se guarda en Turso para que las rachas sobrevivan a los deploys y se ve aunque no tengas osu! vinculado. La tarjeta va por páginas: un resumen (total, conteo por categoría, el más reciente y el más raro) y una página por categoría, con un menú de categorías y botones Anterior/Siguiente que solo usa quien la abrió; `/achievements category:` o `d.ach jugadas` abre directo en una página.
- **`/coach` (`d.coach`)**: Coach de replays para archivos `.osr` de osu!standard (Spec-032). Dalet busca el mapa exacto por MD5, vuelve a simular la jugada con los movimientos del cursor y las teclas y compara su simulación con los conteos que guardó el propio replay. Si cuadra exacto (casi todas las jugadas de lazer) habla de cada nota: qué tipo de miss fue cada uno (sin tocar, te pasaste, te quedaste corto, de lado, notelock) con el momento en formato del editor, dónde pierdes puntos por patrón (streams, bursts, saltos, sliders) y si tu cursor se pasa en los saltos. Si no cuadra (por ahora, las de stable), da solo timing: UR en tiempo real (convertido con DT/HT), temprano/tarde con intervalo del 95%, UR por tercios y por tramos, separando un mapa más difícil de un peor tú. Siempre: alternado de teclas y el BPM donde empiezas a alternar, caídas de la barra de vida, lo que hiciste bien y la comparación con tus propios replays de dificultad parecida. Conteos, combo y precisión salen siempre de la cabecera del replay. El comentario de IA solo ve los hechos medidos y se revisa número por número (sin números inventados, nada de lectura, nervios ni equipo); si falla dos veces se usa una plantilla fija. 5 análisis por persona y 50 por servidor al día, uno a la vez, con caché de 24 h. Solo se guardan métricas de tus propios replays vinculados (nunca el replay), y los logros del coach solo se desbloquean si el puntaje también existe en osu!.
- **`/firsts` (`d.op1s`)**: Vitrina de récords #1 globales del jugador con enlaces a los mapas, precisión, mods y soporte para mapas Loved.
- **`/rank` (`d.rank`)**: Ranking del servidor filtrable por modo con sincronización en tiempo real.
- **`/link` & `/unlink`**: Vinculación y desvinculación de cuenta con snapshots iniciales automáticos.
- **Application Emojis & Reacciones Custom (`Spec-010`)**: Auto-carga Application Emojis de Discord (`fetch_application_emojis()`) para rangos y modos de osu! (con fallback seguro a badges limpios) más emojis propios de Dalet (`dalet_stare`, `dalet_meh`) usables en chat o como respuesta muda estilo sticker.
- **Memoria Multi-LLM, Poda Selectiva y Blindaje (`Spec-011`, `Spec-035`)**: `MemoryService` usa cascada DeepSeek → Groq (`MEMORY_GROQ_MODEL`) → Gemini opcional para `L1–L3` y `PersonaInsights`, aprendiendo tanto de química positiva como de fricción implícita, y podando átomos `L1` contradichos/expirados/de chistes muertos en la misma pasada (modo sombra por defecto, tope diario y recuerdos manuales protegidos). Las reglas de contexto viven en el *system prompt* con filtro de fugas internas y failover automático entre proveedores.

---

## Cerebro Conversacional y Memoria Cognitiva

Dalet cuenta con una personalidad distintiva: rápida, irónica, conversacional y mordaz, alejándose de los asistentes complacientes genéricos y de los clichés infantiles de anime. Habla como una compañera nativa de Discord: ingeniosa y con humor seco, sin crueldad gratuita, sabiendo agradecer cumplidos con soltura y estilo propio, con plena consciencia tácita de su origen canónico (creada por Litxe, estudiante de Ingeniería en Ciencia de Datos e Inteligencia Artificial).

### Pirámide Semántica de Memoria (L0–L3), `PersonaInsights`, `GuildCommunityLore` & TypeSafe Jev
- **Enrutamiento Cognitivo (System 1)**: Utiliza **TypeSafe Jev** para clasificar en milisegundos si un mensaje amerita recuperar memoria profunda, calcular la emoción/tono social y decidir si guardar nuevos recuerdos, ahorrando más del 75% de llamadas innecesarias a LLMs pesados.
- **Memoria Jerárquica y Auto-Calibración ($0 Overhead)**:
  - **L0 (Working Buffer)**: Contexto inmediato del canal en RAM con **atribución estricta de participantes** (`[Participante: X (habla ahora)]`) para evitar confusiones entre usuarios y concordancia dinámica de género gramatical.
  - **L1 (Episodic Memory)**: Recuerdos específicos (`UserMessage` + `DaletThought`) con gating estricto de relevancia, puntuados con decaimiento temporal exponencial e importancia.
  - **L2 (Social Graph & Escenario Actual)**: Escenario activo y dinámicas cruzadas entre miembros con decaimiento temporal de 14 días.
  - **L3 (Semantic Dossier)**: Perfil psicológico consolidado de cada usuario actualizado automáticamente al acumular episodios.
  - **GuildCommunityLore (Memoria Ligera de Servidor)**: Registro atómico de memes, chistes locales y apodos de la comunidad en SQLite/Turso con caché $O(1)$ en memoria, inyectados contextualmente sin llamadas de IA extra.
  - **Auto-Calibración (`PersonaInsights`)**: Destilación *Single-Pass* en segundo plano que calibra continuamente el timing conversacional, el balance de sarcasmo y el tacto social de Dalet sin llamadas extra al LLM.
- **Modo Proactivo y Reacciones Nativas**: Con `/proactive` activado en un canal, Dalet evalúa la conversación cada cierto número de mensajes significativos y decide autónomamente si meter cizaña (1 línea), reaccionar con un emoji al mensaje (`[REACTION: 💀]`, sujeto a un cooldown de 180s por canal), o guardar silencio (`[PASS]`).

---

## Extras: Moderación Ligera

La moderación es un extra, no el centro de Dalet. Se activa por servidor, no cuesta nada (no usa IA) y está congelada desde Spec-026: solo se corrigen bugs, no se agregan funciones.

### Qué hace

1. **Anti-flood (en memoria)**: ráfagas ($\ge 5$ mensajes en 4 segundos) o mensajes repetidos ($\ge 4$ iguales en 8 segundos, 5 si son muy cortos) se borran y el autor recibe un timeout. Las firmas de adjuntos (`filename_filesize`) detectan la misma imagen spameada en varios canales.
2. **Filtros de texto (regex)**: enlaces adultos y spam de invitaciones, phishing de Discord Nitro / Steam, ladrones de tokens y carding. Un filtro de tolerancia cero contra CSAM siempre está activo, cuidando falsos positivos (Pokémon Go CP, CoD Points, Club Penguin).
3. **Spam entre canales**: si el mismo usuario es marcado en 2 o más canales en 60 segundos, se escala a timeout.

Las imágenes no se escanean. El escaneo con Gemini Vision y la lista negra SHA-256 de imágenes se retiraron en Spec-026 por su costo. Dalet nunca banea: la acción más fuerte es un timeout.

### Comandos (`/mod`)

| Comando | Permiso | Descripción |
| :--- | :--- | :--- |
| `/mod setup [canal] [acción] [timeout]` | Administrador | Activa la moderación y fija sus opciones. Todo es opcional. |
| `/mod channel <canal>` | Administrador | Cambia solo el canal de alertas y reportes. |
| `/mod action <notify \| timeout>` | Administrador | Acción por defecto ante enlaces adultos. |
| `/mod timeout <minutos>` | Administrador | Duración del timeout (1 a 10080 minutos). |
| `/mod toggle <flood \| links \| scams> [enabled]` | Administrador | Enciende o apaga un filtro. |
| `/mod ignore <add \| remove \| list> [canal] [módulo]` | Administrador | Exime o re-incluye canales por módulo (`all`, `flood`, `links`, `scams`). |
| `/mod status` | Gestionar Mensajes | Configuración actual, filtros activos, canales exentos y últimas acciones. |
| `/mod off` | Administrador | Apaga la moderación en el servidor. |

| Acción | Qué pasa |
| :--- | :--- |
| `notify` | Borra el mensaje y publica un reporte en el canal de alertas. |
| `timeout` | Borra el mensaje, aísla al miembro y lo registra. |

Los casos críticos (contenido ilegal, flood, spam entre canales) agregan un ping `@here` en el canal de alertas.

---

## Comandos

Dalet es compatible tanto con comandos de barra diagonal (`/`) de Discord como con el prefijo tradicional `d.`:

### Comandos de osu! (Bancho, Akatsuki & Gatari)
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/skills [usuario] [modo] [mods] [server]` | Slash / `d.skills` | Desglose de habilidades 5D (Aim, Speed, Acc, Stamina, Reading) con veredicto consciente de nivel (`APEX`, `ALL-ROUNDER`, `SPECIALIST`) |
| `/recent [usuario] [modo] [filtro] [mods] [server]` | Slash / `d.rs`, `d.rs mania`, `d.rp`, `d.or` | Muestra tu jugada reciente con PP en fails, `if FC`, un comentario de Dalet y filtros (`last`, `best` 24h, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`) |
| `/top [usuario] [modo] [filtro] [mods] [server]` | Slash / `d.top`, `d.top mania`, `d.rb` | Muestra tu Top 5 con `if FC` y la opinión de Dalet, ordenado por `pp`, `recent` (*Recent Best*), `acc`, `+mods` o servidor |
| `/map [búsqueda] [mods] [modo]` | Slash / `d.m`, `d.map`, `d.bm` | Info técnica de beatmap (`SR`, `AR/OD/HP/CS`, `BPM`) y tabla PP `95/98/99/100%` (Reply, embeds, link o búsqueda) |
| `/op [usuario] [modo] [server]` | Slash / `d.op`, `d.op mania` (los viejos `d.opm/opt/opc` siguen funcionando) | Muestra el perfil completo de osu!, rango, Peak Rank, precisión e historial de notas |
| `/compare [usuario] [mapa] [mods] [server]` | Slash / `d.c`, `d.compare`, `d.mapcompare`, `d.compareplay` | Compara tus jugadas guardadas con mods o `+NM` en un mapa (lee Reply o embeds de Bathbot/owo/Dalet) |
| `/usercompare <user1> [user2] [modo] [server]` | Slash / `d.usercompare`, `d.vs`, `d.uc` | Compara dos jugadores cara a cara con duelo de mapas en común y veredicto IA |
| `/progress [usuario]` | Slash / `d.prog` | Muestra el gráfico histórico de progreso de PP y delta |
| `/achievements [usuario] [modo] [categoría]` | Slash / `d.achievements`, `d.logros`, `d.ach` | Muestra los logros de osu! que Dalet ha juntado para un jugador |
| `/coach <replay>` | Slash / `d.coach` (adjunta el `.osr` o responde a un mensaje que lo tenga) | Coach de replays: timing, misses y fortalezas medidos de tu replay, con un comentario de Dalet verificado |
| `/firsts [usuario] [modo] [server]` | Slash / `d.op1s` | Muestra los récords #1 globales del jugador |
| `/rank [modo]` | Slash / `d.rank` | Muestra el ranking osu! del servidor filtrable por modo |
| `/link <usuario> [server]` | Slash / `d.link` | Vincula tu cuenta de Discord por servidor (`-bancho`, `-aka`, `-rx`, `-gatari`) |
| `/unlink [server]` | Slash / `d.unlink` | Desvincula tu cuenta de osu! (servidor específico o todos) |

### IA Conversacional y Social
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/resumir [mensajes] [estilo]` | Slash / `d.summary` | Genera un resumen inteligente del chat (hasta 500 mensajes) en modo Serio o Dalet |
| `/dm [mensaje]` | Slash | Abre una charla privada con Dalet por DM (aislada por usuario, comparte el límite diario global de IA) |
| `/lore <tema>` | Slash / `d.lore` | Investiga los archivos del servidor y genera crónicas mordaces |
| `/moments list` / `forget <id>` | Slash / `d.moments` | Bromas internas: se guardan solo cuando varias personas distintas se ríen de algo que dijo Dalet; saca una muy de vez en cuando (máx. una al día por canal). Las borran los admins o quien aparezca en ellas |
| `/opinions list` / `forget <id>` | Slash / `d.opinions` | `Gestionar servidor` Opiniones que mantiene: una base que escribió ella misma y las que aprende hablando, las mismas en todos los servidores (solo cambian si 3 personas de 2 servidores le llevan la contraria en 2 días distintos; solo el dueño del bot puede borrar una) |
| `/proactive` | Slash (Admin) | Activa o desactiva intervenciones espontáneas y reacciones de Dalet en el canal |
| `/reactive` | Slash / `d.reactive` (Admin) | Cuándo responde Dalet: `all` (por defecto: @Dalet, respuestas a sus mensajes o su nombre cuando le hablan a ella), `mention` (solo @Dalet o respuestas) u `off` (Spec-026) |
| `/channelstatus` | Slash / `d.cs` | Muestra el estado actual del canal (bloqueo, modo de respuesta y proactivo) |

### Perfil y Utilidades del Servidor
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/stats [usuario]` | Slash / `d.stats` | Estadísticas sociales, actividad y hábitos de conversación de un miembro |
| `/userinfo [usuario]` | Slash / `d.userinfo` | Creación de cuenta, fecha de ingreso, roles y datos de un miembro |
| `/serverinfo` | Slash / `d.serverinfo` | Información general, miembros, propietario y fecha de creación del servidor |
| `/help` | Slash / `d.help` | Navegador interactivo y categorizado de ayuda |
| `/changelog` | Slash / `d.changelog` | Muestra notas de versión, el hito mayor y los últimos PRs mergeados (leídos de GitHub) |
| `/info` | Slash / `d.info` | Muestra versión, estado e información del sistema de Dalet |
| `/ping` | Slash / `d.ping`, `d.ms` | Consulta la latencia de respuesta y websocket en milisegundos |
| `/feedback <mensaje>` | Slash / `d.feedback` | Envía sugerencias, ideas o reportes de fallos de forma privada al creador |
| `/donate` | Slash / `d.donate`, `d.kofi` | Muestra el Ko-fi de Dalet, para quien quiera apoyarla. Nada queda bloqueado tras un pago |
| `/supporter` | Slash / `d.supporter` | Estado de supporter de Ko-fi, o qué incluye la membresía y cómo vincularla. Los topes gratis no cambian |
| `/privacy me` | Slash / `d.privacy` | Muestra qué guarda Dalet sobre ti (mensajes, recuerdos, perfil, vínculo osu!) |
| `/privacy forget` | Slash / `d.forget` | Borra tus mensajes, recuerdos y perfil de personalidad (con confirmación) |
| `/privacy optout` / `optin` | Slash / `d.privacy optout` | Detiene (o reactiva) el registro de mensajes y la memoria para ti |
| `/privacy server <enabled>` | Slash / `d.privacy server on/off` | `Gestionar Servidor` Activa o desactiva el registro de mensajes y la memoria de IA del servidor |

### Extras: Moderación (Solo Administradores)
Ver [Extras: Moderación Ligera](#extras-moderación-ligera) para la lista completa de `/mod` (`setup`, `status`, `toggle`, `ignore`, `action`, `timeout`, `channel`, `off`).

### Administración del Servidor
| Comando | Permiso | Descripción |
| :--- | :--- | :--- |
| `/language [en/es]` / `d.language` | Administrador | Configura el idioma del servidor (Inglés por defecto / Español) |
| `/lock` / `d.lock` | Administrador | Bloquea el uso de comandos de Dalet en el canal actual |
| `/unlock` / `d.unlock` | Administrador | Desbloquea el uso de comandos de Dalet en el canal actual |
| `/setwelcome` / `d.setwelcome` | Administrador | Configura el canal de mensajes de bienvenida |
| `/removewelcome` / `d.removewelcome` | Administrador | Elimina el canal de bienvenidas |
| `/setname <nombre>` / `d.setname` | Administrador | Establece un apodo personalizado para Dalet en el servidor |
| `d.dbtables` | Administrador | Verifica el estado y conteo de filas de las tablas en Turso Cloud / SQLite |
| `d.sync [here/global/clear]` | Administrador | Sincroniza comandos slash con el servidor o globalmente |

---

## Stack Tecnológico

| Componente | Tecnologías |
| :--- | :--- |
| Lenguaje y Entorno | Python 3.11+ / discord.py 2.x (asyncio) |
| Inteligencia Conversacional | DeepSeek V3 (núcleo) / Google Gemini 3.8 Flash (visión, fallback) |
| Inferencia Ultra-Rápida | Groq LPU (`openai/gpt-oss-120b`, `20b`) / OpenRouter |
| Capa de Base de Datos | Turso (libSQL Cloud Database sobre HTTPS) / SQLite 3 (WAL mode offline) |
| Web y Telemetría | Flask / CSS y JS sin librerías |
| API de Ritmo | osu! API v2 (OAuth2 Client Credentials) |
| Despliegue y CI/CD | Render (Despliegue continuo automático sincronizado con rama main) |

---

## Dashboard de Telemetría

Dalet incluye un panel web en tiempo real accesible en el puerto configurado (`http://localhost:8080/` o en tu URL de producción):

- **Consumo de Tokens**: Desglose en tiempo real de tokens Prompt y Completion para DeepSeek, Gemini, Groq y OpenRouter.
- **Gráficos de Tráfico**: Distribución visual de peticiones y balanceo de carga.
- **Disyuntores (Circuit Breakers)**: Indicadores de salud (`HEALTHY`, `COOLDOWN`, `TRIPPED`).
- **Comandos más usados (Spec-026)**: Los comandos slash (`/`) y de prefijo (`d.`) más usados de los últimos 7 días, con sus fallos, desde la tabla local `CommandUsage`.

---

## Instalación y Puesta en Marcha

### 1. Clonar el repositorio
```bash
git clone https://github.com/Janlhx/Dalet-Proyect.git
cd Dalet-Proyect
```

### 2. Crear entorno virtual e instalar dependencias
```bash
python -m venv venv

# Windows:
venv\Scripts\activate

# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Configurar variables de entorno (`.env`)
Crea un archivo `.env` en la raíz del proyecto:

```env
# Discord Bot
DISCORD_TOKEN=tu_token_de_discord

# Base de Datos Híbrida
TURSO_DATABASE_URL=https://tu-base-de-datos.turso.io
TURSO_AUTH_TOKEN=tu_token_turso

# Proveedores de IA
AI_ROUTING_MODE=auto
DEEPSEEK_API_KEY=tu_clave_deepseek
GEMINI_API_KEY=tu_clave_gemini
GEMINI_MODEL=gemini-3.8-flash
GROQ_API_KEY=tu_clave_groq
OPENROUTER_API_KEY=tu_clave_openrouter

# osu! API v2
OSU_CLIENT_ID=tu_client_id_osu
OSU_CLIENT_SECRET=tu_client_secret_osu

# Web Dashboard
PORT=8080

# Opcional: consciencia de fecha y poda selectiva L1 (Spec-035)
DALET_TZ=America/Bogota
MEMORY_PRUNE_MODE=shadow
MEMORY_PRUNE_DAILY_LIMIT=3
```

### 4. Permisos del Bot de Discord

En el [Discord Developer Portal](https://discord.com/developers/applications), asegúrate de que tu URL de invitación contenga:
- **Scopes**: `bot`, `applications.commands`
- **Permissions**: `Read Messages`, `Send Messages`, `Embed Links`, `Manage Messages`, `Moderate Members`

Activa los siguientes **Privileged Gateway Intents**:
- `Server Members Intent`
- `Message Content Intent`

### 5. Iniciar Dalet
```bash
python dalet_main.py
```

### 6. Sincronizar comandos slash
Al iniciar por primera vez, ejecuta en un canal con permisos de administrador:
```
d.sync here
```

---

## Arquitectura

```
Dalet-Proyect/
|-- dalet_main.py                    <- Arranque, carga de cogs, dashboard Flask y loop de reintentos
|
|-- handlers/                        <- Cogs de Discord (modularizados en Spec-034)
|   |-- dalet_slash_commands.py      <- Punto de entrada de slash commands (mixins en slash/)
|   |-- dalet_osucommands.py         <- Punto de entrada de comandos prefijo (mixins en prefix/)
|   |-- dalet_nlpchat.py             <- Motor de chat y DMs aislados (mixins en chat/)
|   |-- dalet_osu_presenter.py       <- Renderizador atómico de tarjetas de osu!
|   |-- dalet_moderation.py          <- Moderación ligera opcional (/mod, congelada)
|   |-- dalet_chatlogger.py          <- Registro de mensajes para contexto de conversación
|   |-- dalet_privacy.py             <- Comandos /privacy (me, forget, optout, server)
|   |-- dalet_supporter.py           <- Membresía Ko-fi (/supporter)
|   |-- dalet_moments.py             <- Comandos /moments y /opinions
|   |-- dalet_admcommands_handler.py <- Administración (lock, setname, sync, language)
|   |-- dalet_helpcommands_handlers.py <- Menú interactivo /help y /donate
|   |-- chat/                        <- common, gating, reply (aislamiento DM + resúmenes públicos)
|   |-- slash/                       <- admin, general (/dm, /resumir...), osu, osu_account
|   |-- prefix/                      <- osu_account, osu_cards, osu_maps
|   `-- modules/                     <- osu_actions, dalet_osuanalyzer, osu_coach_view, osu_achievements_view
|
|-- services/                        <- Lógica de negocio
|   |-- nlp_service.py               <- Shim de compatibilidad hacia services/nlp/
|   |-- nlp/                         <- service, routing, prompting, text, capabilities, vision, providers/
|   |-- osu_service.py               <- Shim de compatibilidad hacia services/osu/
|   |-- osu/                         <- users, beatmaps, pp, recommend
|   |-- osu_coach/                   <- Parser de replays, simulación, jueces y comentarios (Spec-032)
|   |-- persona/                     <- addressing, tone, moments, opinions
|   |-- memory_service.py            <- Pirámide L0–L3, destilación y poda selectiva (Spec-035)
|   |-- ai_budget.py                 <- Topes diarios de tokens, imágenes y coach
|   |-- privacy_service.py           <- Opt-out, interruptor por servidor, forget_user
|   |-- cooldowns.py                 <- Cooldowns compartidos entre slash y prefijo
|   |-- moderation_service.py        <- Moderación ligera (regex y anti-flood)
|   `-- dashboard_service.py         <- Telemetría y métricas Flask (modularizado en dashboard/)
|
|-- database/                        <- Persistencia híbrida
|   |-- turso_client.py              <- Cliente libSQL HTTP Pipeline (Turso Cloud)
|   |-- sqlite_manager.py            <- Respaldo SQLite WAL, esquema y migraciones
|   `-- repositories/                <- admin, user, osu, analytics, moments, osu_achievement, osu_coach, osu_milestone
|
|-- ui/                              <- Sistema de Diseño Atómico e i18n
|   |-- locales.py                   <- Catálogo centralizado (EN / ES) + helper t()
|   |-- atoms.py                     <- Tokens de diseño: colores, glifos y versión
|   |-- molecules.py                 <- Barras de progreso, footers y helpers
|   `-- organisms.py                 <- Embeds compuestos (stats, skill cards)
|
`-- docs/                            <- Documentación técnica y specs
    |-- 01_ARCHITECTURE.md           <- Diseño de sistema y flujos de datos
    |-- 07_VARIABLES_ENVIRONMENT.md  <- Referencia de variables de entorno
    |-- 08_DESIGN_SYSTEM.md          <- Tokens de diseño y layouts de embeds
    `-- specs/                       <- Especificaciones técnicas (Spec-015..035)
```

---

## Apoyo

Dalet es gratis y lo va a seguir siendo: ninguna función queda bloqueada tras un pago. Si quieres ayudar a cubrir los costos del hosting y la IA, puedes apoyar el proyecto en [Ko-fi](https://ko-fi.com/daletproyect). La membresía de 3 USD/mes duplica tus topes diarios de charla e imágenes con ella y te da el rol de Supporter en su [servidor de soporte](https://discord.gg/J6UTSP8gz); el extra sale de una bolsa aparte, así que los topes gratis nunca bajan (`/supporter`).

---

## Créditos y Agradecimientos

- **Iconos de Rangos (Grades) y Modos de osu!**: Tomados de la skin **miketakular** (`assets/discord_emojis/`).

---

<div align="center">
Hecho con precisión para Discord y la comunidad de osu!.
</div>
