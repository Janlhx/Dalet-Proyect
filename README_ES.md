<div align="center">

<img src="docs/assets/dalet_oc.jpg" alt="Dalet" width="180" style="border-radius: 50%;" />

# Dalet

**Compañera de Discord con IA conversacional mordaz y rastreador especializado de osu! — con memoria cognitiva reflexiva, análisis de habilidades en 5 dimensiones, balanceador multi-LLM, auto-moderación modular y telemetría en tiempo real.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![discord.py](https://img.shields.io/badge/discord.py-2.x-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discordpy.readthedocs.io)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-V3-4D6BFE?style=for-the-badge&logo=deepseek&logoColor=white)](https://deepseek.com)
[![Google Gemini](https://img.shields.io/badge/Google%20Gemini-3.8%20Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com)
[![Groq](https://img.shields.io/badge/Groq-LPU%20Speed-F55036?style=for-the-badge&logo=fastapi&logoColor=white)](https://console.groq.com)
[![Turso](https://img.shields.io/badge/Turso-libSQL%20Cloud-00E599?style=for-the-badge&logo=sqlite&logoColor=black)](https://turso.tech)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

[Características](#características) | [osu! Analytics](#análisis-y-seguimiento-de-osu) | [Cerebro Conversacional y Memoria](#cerebro-conversacional-y-memoria-cognitiva) | [Auto-Moderación](#auto-moderación-modular) | [Stack Tecnológico](#stack-tecnológico) | [Dashboard](#dashboard-de-telemetría) | [Instalación](#instalación-y-puesta-en-marcha) | [Comandos](#comandos)

[English](README.md) │ **Español**

</div>

---

## Características

Dalet combina inteligencia artificial conversacional avanzada con telemetría de ritmo, seguridad de contenido proactiva y almacenamiento híbrido resiliente:

- **Desglose de Habilidades en 5 Dimensiones (`/skills`)**: Evaluación algorítmica de las mejores jugadas en Aim, Speed, Accuracy, Stamina y Reading calculadas en estrellas ($\star$), con re-ponderación de mods (DT, HR, EZ, FL) y un veredicto mordaz generado con IA.
- **Pirámide Semántica de Memoria (L0–L3)**: Arquitectura cognitiva jerárquica que combina buffer de canal en tiempo real (**L0**), episodios conversacionales con decaimiento temporal (**L1**), grafo de dinámicas sociales entre miembros (**L2**) y dossiers psicológicos consolidados (**L3**), enrutados por **TypeSafe Jev (System 1)** en sub-50ms.
- **Modo Proactivo Inteligente y Reacciones en Discord (`/proactive`)**: Participación orgánica por canal con filtro de ruido, sin indicadores de escritura fantasma (`[PASS]` silencioso) y capacidad de reaccionar con emojis nativos o personalizados directamente a los mensajes.
- **Sistema de Auto-Moderación Modular + Blacklist SHA-256**: Inspección multicapa que combina hashes criptográficos SHA-256 en memoria (`0ms` para bloquear reincidencias de imágenes NSFW/gore sin gastar API), filtros regex heurísticos y escaneo multimodal con Google Gemini Vision. Incluye interruptores por módulo (`images`, `flood`, `links`, `scams`) y exenciones granulares por canal (`/mod ignore`).
- **DeepSeek Native Web Search & Fetch + Load Balancer Multi-LLM**: Búsqueda web en tiempo real (`/v1/tools/search`) y lectura de páginas en Markdown (`/v1/tools/fetch`) integradas directamente en DeepSeek mediante Function Calling autónomo, sin depender de diccionarios rígidos ni de Gemini Grounding. Enrutamiento de alta velocidad con failover automático hacia Groq, Gemini y OpenRouter.
- **Soporte Bilingüe Completo (i18n)**: Inglés por defecto para servidores globales, configurable a Español por servidor con caché en RAM de sub-milisegundo vía `/language`.
- **UI con Atomic Design**: Tarjetas e incrustaciones modernas enfocadas en tipografía e información densa para puntajes, perfiles, rankings y comparaciones, eliminando el ruido visual.
- **Almacenamiento Híbrido libSQL Cloud + SQLite**: Base de datos sincronizada en la nube mediante Turso (HTTP Pipeline) con réplica de respaldo local SQLite WAL, caché en memoria y vaciado asíncrono por lotes.
- **Telemetría y Dashboard en Vivo**: Panel web oscuro en tiempo real (Flask + Chart.js) que monitorea el consumo de tokens (Prompt/Completion), latencias por proveedor y estado de disyuntores.
- **Resúmenes Inteligentes de Canal (`/resumir`)**: Síntesis histórica de hasta 500 mensajes en modo **Serio / Ejecutivo** o **Dalet (Sarcástico)** mediante `/resumir` y `d.summary`.
- **Protecciones de Producción (Spec-015..019)**: Dependencias fijadas y bot de pruebas separado (`DALET_ENV=dev`, prefijo `dd.`), cooldowns por usuario y limitador global para la API de osu!, presupuesto diario de IA por servidor y por usuario, alertas de errores por webhook de Discord y controles de privacidad (`/privacy`).

---

## Análisis y Seguimiento de osu!

Dalet cuenta con una capa de presentación completa basada en el Sistema de Diseño Atómico de Dalet ([docs/08_DESIGN_SYSTEM.md](docs/08_DESIGN_SYSTEM.md)), compatible con Bancho Classic y osu!(lazer):

### Desglose de Habilidades (`/skills` / `d.skills`)
Evalúa los mejores 50 a 100 puntajes de un jugador mediante heurísticas estadísticas con anclaje a PP y filtro de mods (`/skills +mods`):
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
- **`/firsts` (`d.op1s`)**: Vitrina de récords #1 globales del jugador con enlaces a los mapas, precisión, mods y soporte para mapas Loved.
- **`/rank` (`d.rank`)**: Ranking del servidor filtrable por modo con sincronización en tiempo real.
- **`/link` & `/unlink`**: Vinculación y desvinculación de cuenta con snapshots iniciales automáticos.
- **Application Emojis & Reacciones Custom (`Spec-010`)**: Auto-carga Application Emojis de Discord (`fetch_application_emojis()`) para rangos y modos de osu! (con fallback seguro a badges limpios) más emojis propios de Dalet (`dalet_stare`, `dalet_meh`) usables en chat o como respuesta muda estilo sticker.
- **Auto-Calibración Bidireccional & Memoria Multi-LLM (`Spec-011`)**: `MemoryService` usa cascada DeepSeek → Groq (`MEMORY_GROQ_MODEL`) → Gemini opcional para `L1–L3` y `PersonaInsights`, aprendiendo tanto de química positiva como de fricción implícita, con persistencia de `OsuHistory` en Turso Cloud.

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

## Auto-Moderación Modular

Dalet incluye una suite de moderación integrada y configurable para proteger servidores contra raids, contenido ilícito, phishing y spam.

### Capas de Inspección

1. **Anti-Flood y Filtro de Ráfagas (En Memoria)**:
   - Evalúa frecuencia de mensajes ($\ge 5$ mensajes en 4 segundos) y mensajes repetidos ($\ge 3$ en 10 segundos).
   - Genera firmas criptográficas de adjuntos (`filename_filesize`) para detectar spam idéntico de imágenes o GIFs en múltiples canales a la vez.
2. **Blacklist Criptográfica SHA-256 (0ms, 0 Costo API)**:
   - Toda imagen bloqueada por Gemini Vision registra su huella SHA-256 en memoria y base de datos. Si un usuario o raid vuelve a subir la misma imagen, es eliminada instantáneamente sin consumir cuota de IA.
3. **Heurística Regex de Texto (Instantánea, 0 Costo API)**:
   - Comprueba patrones de enlaces adultos, spam de invitaciones, phishing de Discord Nitro / Steam, ladrones de tokens y tráfico ilícito.
   - Protección estricta con tolerancia cero para material CSAM con mitigación de falsos positivos en términos competitivos (Pokémon Go CP, CoD Points, Club Penguin).
4. **Visión Multimodal (Gemini Vision)**:
   - Analiza imágenes y GIFs adjuntos con prompts de clasificación de seguridad calibrados para no bloquear ecchi/waifu art ni masajes de espalda cotidianos.
   - Omite el escaneo automáticamente en canales marcados como NSFW (`channel.is_nsfw() = True`) o exentos con `/mod ignore module:images` para optimizar costos de API.

### Configuración Modular (`/mod`)

| Comando | Permiso | Descripción |
| :--- | :--- | :--- |
| `/mod setup [canal] [acción] [timeout] [ban]` | Administrador | Configuración inicial o actualización completa de parámetros. |
| `/mod channel <canal>` | Administrador | Actualiza solo el canal de alertas y reportes. |
| `/mod action <notify \| timeout \| ban>` | Administrador | Establece la acción por defecto ante infracciones NSFW. |
| `/mod timeout <minutos>` | Administrador | Modifica la duración del aislamiento (1 a 10080 minutos). |
| `/mod toggle <images \| flood \| links \| scams> [enabled]` | Administrador | Activa o desactiva módulos de moderación individualmente. |
| `/mod ignore <add \| remove \| list> [canal] [módulo]` | Administrador | Exime o re-incluye canales por módulo (`all`, `flood`, `images`, `links`, `scams`). Ideal para Mudae, waifus o bots de spam. |
| `/mod status` | Gestionar Mensajes | Muestra el estado operativo, módulos activos, canales exentos y registro reciente. |
| `/mod off` | Administrador | Pausa la auto-moderación en el servidor. |

---

## Comandos

Dalet es compatible tanto con comandos de barra diagonal (`/`) de Discord como con el prefijo tradicional `d.`:

### Comandos de osu! (Bancho, Akatsuki & Gatari)
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/skills [usuario] [modo] [mods] [server]` | Slash / `d.skills` | Desglose de habilidades 5D (Aim, Speed, Acc, Stamina, Reading) con veredicto consciente de nivel (`APEX`, `ALL-ROUNDER`, `SPECIALIST`) |
| `/recent [usuario] [modo] [filtro] [mods] [server]` | Slash / `d.rs`, `d.rsm`, `d.rp`, `d.or` | Muestra tu jugada reciente con PP en fails, `if FC` y filtros (`last`, `best` 24h, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`) |
| `/top [usuario] [modo] [filtro] [mods] [server]` | Slash / `d.top`, `d.topm`, `d.rb` | Muestra tu Top 5 con `if FC`, ordenado por `pp`, `recent` (*Recent Best*), `acc`, `+mods` o servidor |
| `/map [búsqueda] [mods] [modo]` | Slash / `d.m`, `d.map`, `d.bm` | Info técnica de beatmap (`SR`, `AR/OD/HP/CS`, `BPM`) y tabla PP `95/98/99/100%` (Reply, embeds, link o búsqueda) |
| `/op [usuario] [modo] [server]` | Slash / `d.op`, `d.opm`, `d.opt`, `d.opc` | Muestra el perfil completo de osu!, rango, Peak Rank, precisión e historial de notas |
| `/compare [usuario] [mapa] [mods] [server]` | Slash / `d.c`, `d.compare`, `d.mapcompare`, `d.compareplay` | Compara tus jugadas guardadas con mods o `+NM` en un mapa (lee Reply o embeds de Bathbot/owo/Dalet) |
| `/usercompare <user1> [user2] [modo] [server]` | Slash / `d.usercompare`, `d.vs`, `d.uc` | Compara dos jugadores cara a cara con duelo de mapas en común y veredicto IA |
| `/progress [usuario]` | Slash / `d.prog` | Muestra el gráfico histórico de progreso de PP y delta |
| `/firsts [usuario] [modo] [server]` | Slash / `d.op1s` | Muestra los récords #1 globales del jugador |
| `/rank [modo]` | Slash / `d.rank` | Muestra el ranking osu! del servidor filtrable por modo |
| `/link <usuario> [server]` | Slash / `d.link` | Vincula tu cuenta de Discord por servidor (`-bancho`, `-aka`, `-rx`, `-gatari`) |
| `/unlink [server]` | Slash / `d.unlink` | Desvincula tu cuenta de osu! (servidor específico o todos) |

### IA Conversacional y Social
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/resumir [mensajes] [estilo]` | Slash / `d.summary` | Genera un resumen inteligente del chat (hasta 500 mensajes) en modo Serio o Dalet |
| `/lore <tema>` | Slash / `d.lore` | Investiga los archivos del servidor y genera crónicas mordaces |
| `/proactive` | Slash (Admin) | Activa o desactiva intervenciones espontáneas y reacciones de Dalet en el canal |
| `/reactive` | Slash (Admin) | Activa o desactiva las respuestas de Dalet cuando la mencionan |
| `/channelstatus` | Slash / `d.cs` | Muestra el estado actual del canal (bloqueo, modo reactivo y proactivo) |

### Perfil y Utilidades del Servidor
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/stats [usuario]` | Slash / `d.stats` | Estadísticas sociales, actividad y hábitos de conversación de un miembro |
| `/userinfo [usuario]` | Slash / `d.userinfo` | Creación de cuenta, fecha de ingreso, roles y datos de un miembro |
| `/serverinfo` | Slash / `d.serverinfo` | Información general, miembros, propietario y fecha de creación del servidor |
| `/help` | Slash / `d.help` | Navegador interactivo y categorizado de ayuda |
| `/changelog` | Slash / `d.changelog` | Muestra notas de versión, hito mayor y commits recientes de Git |
| `/info` | Slash / `d.info` | Muestra versión, estado e información del sistema de Dalet |
| `/ping` | Slash / `d.ping`, `d.ms` | Consulta la latencia de respuesta y websocket en milisegundos |
| `/say <mensaje>` | Slash / `d.say` | Repite un mensaje con todas las menciones deshabilitadas (`@everyone`, roles, usuarios) |
| `/feedback <mensaje>` | Slash / `d.feedback` | Envía sugerencias, ideas o reportes de fallos de forma privada al creador |
| `/privacy me` | Slash / `d.privacy` | Muestra qué guarda Dalet sobre ti (mensajes, recuerdos, perfil, vínculo osu!) |
| `/privacy forget` | Slash / `d.forget` | Borra tus mensajes, recuerdos y perfil de personalidad (con confirmación) |
| `/privacy optout` / `optin` | Slash / `d.privacy optout` | Detiene (o reactiva) el registro de mensajes y la memoria para ti |
| `/privacy server <enabled>` | Slash / `d.privacy server on/off` | `Gestionar Servidor` Activa o desactiva el registro de mensajes y la memoria de IA del servidor |

### Recordatorios
| Comando | Tipo | Descripción |
| :--- | :--- | :--- |
| `/reminder add <hora> <mensaje> [repetir]` | Slash | Programa recordatorios diarios, semanales o para fechas puntuales |
| `/reminder list` | Slash | Muestra todos los recordatorios activos en el servidor |
| `/reminder edit <id> [hora] [mensaje]` | Slash | Modifica un recordatorio programado existente |
| `/reminder remove <id>` | Slash | Elimina un recordatorio por su identificador |
| `/reminder toggle <id>` | Slash | Pausa o reactiva un recordatorio programado |

### Moderación (Solo Administradores)
| Comando | Permiso | Descripción |
| :--- | :--- | :--- |
| `/mod setup [canal] [acción] [timeout] [ban]` | Administrador | Configuración inicial o actualización de parámetros de moderación |
| `/mod toggle <módulo> [activo]` | Administrador | Activa o desactiva módulos (`images`, `flood`, `links`, `scams`) |
| `/mod ignore <acción> [canal] [módulo]` | Administrador | Exime o re-incluye canales por módulo (`all`, `flood`, `images`, `links`, `scams`) |
| `/mod status` | Gestionar Mensajes | Muestra el estado operativo, módulos activos y canales exentos |
| `/mod action <acción>` | Administrador | Establece la acción por defecto para contenido NSFW (`notify`, `timeout`, `ban`) |
| `/mod timeout <minutos>` | Administrador | Establece la duración del aislamiento en minutos (1 a 10080) |
| `/mod channel <canal>` | Administrador | Modifica el canal de alertas y auditoría |
| `/mod off` | Administrador | Desactiva la auto-moderación en todo el servidor |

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
| Web y Telemetría | Flask / Chart.js / CSS Vanilla |
| API de Ritmo | osu! API v2 (OAuth2 Client Credentials) |
| Despliegue y CI/CD | Render (Despliegue continuo automático sincronizado con rama main) |

---

## Dashboard de Telemetría

Dalet incluye un panel web en tiempo real accesible en el puerto configurado (`http://localhost:8080/` o en tu URL de producción):

- **Consumo de Tokens**: Desglose en tiempo real de tokens Prompt y Completion para DeepSeek, Gemini, Groq y OpenRouter.
- **Gráficos de Tráfico**: Distribución visual de peticiones y balanceo de carga.
- **Disyuntores (Circuit Breakers)**: Indicadores de salud (`HEALTHY`, `COOLDOWN`, `TRIPPED`).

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
```

### 4. Permisos del Bot de Discord

En el [Discord Developer Portal](https://discord.com/developers/applications), asegúrate de que tu URL de invitación contenga:
- **Scopes**: `bot`, `applications.commands`
- **Permissions**: `Read Messages`, `Send Messages`, `Embed Links`, `Manage Messages`, `Moderate Members`, `Ban Members`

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

## Créditos y Agradecimientos

- **Iconos de Rangos (Grades) y Modos de osu!**: Tomados de la skin **miketakular** (`assets/discord_emojis/`).

---

<div align="center">
Hecho con precisión para Discord y la comunidad de osu!.
</div>
