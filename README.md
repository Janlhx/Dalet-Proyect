<div align="center">

<img src="docs/assets/dalet_oc.jpg" alt="Dalet" width="180" style="border-radius: 50%;" />

# Dalet

**Witty AI companion and specialized osu! tracking bot for Discord — featuring cognitive reflective memory, 5-dimension skill analytics, multi-LLM load balancing, granular auto-moderation, and real-time telemetry.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![discord.py](https://img.shields.io/badge/discord.py-2.x-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discordpy.readthedocs.io)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-V3-4D6BFE?style=for-the-badge&logo=deepseek&logoColor=white)](https://deepseek.com)
[![Google Gemini](https://img.shields.io/badge/Google%20Gemini-3.8%20Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com)
[![Groq](https://img.shields.io/badge/Groq-LPU%20Speed-F55036?style=for-the-badge&logo=fastapi&logoColor=white)](https://console.groq.com)
[![Turso](https://img.shields.io/badge/Turso-libSQL%20Cloud-00E599?style=for-the-badge&logo=sqlite&logoColor=black)](https://turso.tech)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)

[Features](#features) | [osu! Analytics](#osu-tracking-and-skill-breakdown) | [Conversational Brain and Cognitive Memory](#conversational-brain-and-cognitive-memory) | [Auto-Moderation](#modular-auto-moderation) | [Tech Stack](#tech-stack) | [Web Dashboard](#telemetry-dashboard) | [Getting Started](#getting-started) | [Commands](#commands) | [Architecture](#architecture)

**English** │ [Español](README_ES.md)

</div>

---

## Features

Dalet combines conversational AI with rhythm game telemetry, proactive content security, and resilient hybrid storage:

- **5-Dimension Skill Breakdown (`/skills`)**: Algorithmic evaluation of user top plays across Aim, Speed, Accuracy, Stamina, and Reading in star ratings ($\star$) with mod re-weighting (DT, HR, EZ, FL) and an AI verdict.
- **L0–L3 Semantic Pyramid Memory**: Hierarchical cognitive architecture combining an in-RAM channel buffer (**L0**), time-decaying episodic memories (**L1**), cross-member social relationship graphs (**L2**), and consolidated psychological dossiers (**L3**), gated by **TypeSafe Jev (System 1)** in sub-50ms.
- **Smart Proactive Mode & Native Discord Reactions (`/proactive`)**: Per-channel autonomous participation with filler-noise filtering, zero ghost typing indicators (silent `[PASS]`), and the ability to react with native or custom guild emojis directly on messages.
- **Granular Auto-Moderation + SHA-256 Blacklist**: Multi-layer detection combining 0ms SHA-256 cryptographic image hashing (blocking repeat NSFW/gore uploads without burning API quota), instant regex heuristic filters, and Google Gemini Vision scanning. Fully modular with individual toggles (`images`, `flood`, `links`, `scams`) and per-channel exemptions (`/mod ignore`).
- **DeepSeek Native Web Search & Fetch + Multi-LLM Load Balancer**: Live web search (`/v1/tools/search`) and Markdown webpage extraction (`/v1/tools/fetch`) powered natively by DeepSeek Function Calling without rigid keyword dictionaries or Gemini Grounding dependency, backed by circuit-breaker failover across Groq, Gemini, and OpenRouter.
- **Full Bilingual Support (i18n)**: English by default for global communities, switchable to Spanish per guild with zero-overhead RAM caching via `/language`.
- **Atomic Design UI**: Modern, typography-focused Discord embeds for scores, user profiles, rankings, and comparisons without visual clutter.
- **Hybrid libSQL Cloud + SQLite Storage**: Cloud-synced database via Turso (HTTP Pipeline) with local SQLite WAL fallback, in-memory caching, and asynchronous log batching.
- **Live Telemetry and Dashboard**: Real-time dark-mode web panel (Flask + Chart.js) tracking Prompt/Completion token burn, provider latencies, and circuit breaker status.
- **Dual-Tone Channel Digests (`/resumir`)**: Historical conversation synthesis of up to 500 messages in either **Serious / Executive** or **Dalet (Sarcastic)** style via `/resumir` and `d.summary`.
- **Production Safeguards (Spec-015..019)**: Pinned dependencies and a separate dev bot (`DALET_ENV=dev`, `dd.` prefix), shared per-user cooldowns and a global rate limiter for the osu! API, daily AI token budgets per server and per user, Discord-webhook error alerts, and user privacy controls (`/privacy`).

---

## osu! Tracking and Skill Breakdown

Dalet features a complete presentation layer built on the Dalet Atomic Design System ([docs/08_DESIGN_SYSTEM.md](docs/08_DESIGN_SYSTEM.md)), extracting both Bancho Classic and Lazer score formats:

### Skill Breakdown (`/skills` / `d.skills`)
Evaluates a player's top 50/100 plays through mathematical heuristics with PP anchoring and mod filtering (`/skills +mods`):
- **Aim**: Circle Size (CS), jump velocity, and spatial pattern difficulty.
- **Speed**: Effective BPM scaling (1.5x with DoubleTime) and high-density burst analysis.
- **Accuracy**: Overall Difficulty (OD), hit distribution ($300$s vs $100$s/$50$s), and strict timing mod multipliers.
- **Stamina**: Drain length, note count ($\ge 1200$), and sustained streams.
- **Reading**: Low Approach Rate (AR $\le 8.5$), technical map patterns, and Hidden (HD) reading pressure.
- **Dalet's Verdict**: A sharp, 2-line AI roast dissecting player imbalances and choke habits.

### Core Cards
- **`/recent` (`d.rs` / `d.rp` / `d.recent` / `d.or`)**: High-density recent play card with `rosu-pp` Fail PP (`passed_objects`), inline `if FC` simulation, filters (`last`, `best` in 24h, `pass` only, `+mods`), detailed hits `[300/100/50/Miss]`, combo, and mod-adjusted map stats (`AR`, `OD`, `HP`, `CS`, `BPM`, `Length`).
- **`/top` (`d.top` / `d.rb`)**: Top 5 ranked scores with inline `if FC` PP estimates on chokes, sorting/filter modes (`pp`, `recent` / *Recent Best*, `acc`, `+mods`), country badges, and mathematically verified Weighted PP.
- **`/map` (`d.m` / `d.map`)**: Explicit beatmap info card showing mod-adjusted `SR`, `AR/OD/HP/CS`, `BPM`, object counts, and a `95% / 98% / 99% / 100% SS` PP table (supports links, IDs, text queries, `+mods`, Reply, or scanning recent channel embeds from any bot).
- **`/recommend` (`d.rec` / `d.recommend`)**: Skill-aware beatmap recommender querying modern ranked maps (`osu! API v2` + `rosu-pp` PP previews), excluding maps already in your Top 50, with style (`auto`, `aim`, `streams`, `speed`, `tech`, `farm`, `chill`, `warmup`) and `+mods` filters (also available in lite 1–2 map mode inside AI chat).
- **`/op` (`d.op`)**: Full user profile overview with **Peak Rank** (`#N`), global/country rank, **Max Combo**, **Ranked Score**, progress bar, and grade counts (`SS`, `S`, `A`).
- **`/compare` (`d.c` / `d.compare` / `d.mapcompare` / `d.compareplay`)**: Compares your (or another player's) saved scores on a beatmap (with mods or `+NM`), detecting beatmaps directly from a Reply or recent channel embeds by **Bathbot**, **owo**, or **Dalet** (with `rosu-pp` Fail / `if FC` enrichment).
- **`/usercompare` (`d.usercompare` / `d.vs` / `d.uc`)**: Direct head-to-head comparison between two players displaying PP differentials, stat leads, **shared top map duels**, and Dalet's AI duel verdict.
- **`/progress` (`d.prog`)**: Historical PP progress chart tracking growth over time with clean typographic styling and zero emojis.
- **`/firsts` (`d.op1s`)**: Global #1 scores showcase displaying ranks, accuracy, mods, and beatmap links (with graceful Loved map support).
- **`/rank` (`d.rank`)**: Server leaderboard with live PP/accuracy sync and mode filtering.
- **`/link` & `/unlink`**: Link or unlink your osu! account with automatic initial snapshots.
- **Application Emojis & Custom Chat Reactions (`Spec-010`)**: Automatically loads Discord Application Emojis (`fetch_application_emojis()`) for osu! grades and game modes (with clean text-badge fallbacks) plus Dalet's custom chat emojis (`dalet_stare`, `dalet_meh`) usable inline or as standalone sticker-like replies.
- **Bidirectional Self-Calibration & Multi-LLM Memory (`Spec-011`)**: `MemoryService` cascades DeepSeek → Groq (`MEMORY_GROQ_MODEL`) → optional Gemini for `L1–L3` + `PersonaInsights`, learning from both positive rapport and implicit conversational friction, while `OsuHistory` persists in Turso Cloud.

---

## Conversational Brain and Cognitive Memory

Dalet features an authentic Discord persona: sharp, witty, conversational, and direct, staying far away from generic corporate sycophancy and shallow anime tropes. She acts like a genuine community peer with dry humor, no unprovoked cruelty, stylish acceptance of genuine praise, and a quiet awareness of her canon origin (created by Litxe, a Data Science & AI Engineering student).

### L0–L3 Semantic Pyramid, `GuildCommunityLore`, `PersonaInsights` & TypeSafe Jev Routing
- **System 1 Cognitive Gating**: Uses **TypeSafe Jev** to evaluate in milliseconds whether an incoming message requires deep memory retrieval, classify social sentiment, and gate background reflection — saving over 75% of unnecessary LLM calls.
- **Hierarchical Memory & Self-Calibration ($0 Overhead)**:
  - **L0 (Working Buffer)**: Immediate in-RAM channel context with **strict participant attribution** (`[Participante: X (habla ahora)]`) to prevent multi-user misattribution, plus dynamic grammatical gender matching.
  - **L1 (Episodic Memory)**: Specific interactions (`UserMessage` + `DaletThought`) with strict relevance gating, ranked by exponential time decay and importance.
  - **L2 (Social Graph & Active Scenario)**: Active scenarios and cross-user dynamics with a 14-day temporal decay window.
  - **L3 (Semantic Dossier)**: Consolidated psychological profile per user, automatically synthesized as episodes accumulate.
  - **GuildCommunityLore (Lightweight Server Memory)**: Atomic SQLite/Turso persistence for recurring memes, local nicknames, and community lore with $O(1)$ in-memory caching.
  - **Self-Calibration (`PersonaInsights`)**: Single-pass background distillation that continuously refines Dalet's conversational timing, sarcasm balance, and social awareness per guild without extra LLM calls.
- **Proactive Mode & Native Emoji Reactions**: When `/proactive` is enabled in a channel, Dalet evaluates conversations every few meaningful messages and autonomously chooses whether to drop a 1-line quip, react with an emoji (`[REACTION: 💀]`, subject to a 180s per-channel cooldown), or stay silent (`[PASS]`).

### Multi-LLM Routing
- **Dynamic Language Selection**: Adapts replies between English and Spanish based on guild settings.
- **Direct REST Integration**: Uses direct HTTP client connections for Google Gemini 3.8 Flash, bypassing Python SDK overhead.
- **Circuit Breakers**: Detects rate limits (`429`) and upstream errors (`503`), instantly shifting traffic across DeepSeek, Groq, and OpenRouter without dropping active user queries.

---

## Modular Auto-Moderation

Dalet provides an integrated, opt-in moderation suite designed to secure Discord communities against raids, illicit material, phishing, and spam.

### Inspection Layers

1. **Anti-Flood and Burst Filter (In-Memory)**:
   - Evaluates message frequency ($\ge 5$ messages in 4 seconds) and duplicate content ($\ge 3$ repeated messages in 10 seconds).
   - Generates attachment signatures (`filename_filesize`) to detect identical image or GIF spam launched across multiple channels simultaneously.
2. **SHA-256 Cryptographic Image Blacklist (0ms, 0 API Cost)**:
   - Any image flagged by Gemini Vision has its SHA-256 hash recorded in memory and the database. Repeat uploads are intercepted and deleted instantaneously without burning AI quota.
3. **Text Regex Heuristics (Instant, 0 API Cost)**:
   - Scans against categorized pattern libraries for adult links, invite spam, Discord Nitro/Steam phishing, token stealers, carding, and unauthorized data trade.
   - Strict, zero-tolerance CSAM contextual regex protection with false-positive mitigation (differentiating competitive terms like Pokemon Go CP, CoD Points, and Club Penguin).
4. **Multimodal Vision Layer (Gemini Vision)**:
   - Inspects attached images and GIFs using safety classification prompts.
   - Automatically bypasses scanning in native Discord NSFW channels (`channel.is_nsfw() = True`) to eliminate unnecessary API costs.

### Modular Administration (`/mod`)

Administrators can configure parameters individually without executing full setups:

| Command | Permission | Description |
| :--- | :--- | :--- |
| `/mod setup [log_channel] [action] [timeout_minutes] [auto_ban_on_illegal]` | Administrator | Initial configuration or full update. Parameters are optional. |
| `/mod channel <log_channel>` | Administrator | Updates only the alert and audit log channel. |
| `/mod action <notify \| timeout \| ban>` | Administrator | Sets the default enforcement action for adult content violations. |
| `/mod timeout <minutes>` | Administrator | Modifies timeout duration (1 to 10080 minutes). |
| `/mod toggle <images \| flood \| links \| scams> [enabled]` | Administrator | Enables or disables individual moderation modules on demand. |
| `/mod ignore <add \| remove \| list> [channel] [module]` | Administrator | Exempts or re-includes channels per module (`all`, `flood`, `images`, `links`, `scams`). Ideal for Mudae, waifu art channels, or spam bots. |
| `/mod status` | Manage Messages | Displays current operational status, active modules, exempt channels, and recent enforcement log. |
| `/mod off` | Administrator | Pauses auto-moderation for the server. |

### Enforcement Actions

| Action | Execution Details |
| :--- | :--- |
| `notify` | Deletes violating content and sends an embed report to the log channel. |
| `timeout` | Deletes content, applies a member timeout, and logs the event. |
| `ban` | Deletes content and bans the user from the guild. |

Critical infractions (illegal content or cross-channel raid floods) prepend high-priority `@here` pings in the configured moderation channel for rapid staff intervention.

---

## Tech Stack

| Component | Technologies |
| :--- | :--- |
| Language and Runtime | Python 3.11+ / discord.py 2.x (asyncio) |
| Conversational AI | DeepSeek V3 (primary) / Google Gemini 3.8 Flash (vision, cognition, fallback) |
| Cognitive Router (System 1) | TypeSafe Jev (`typesafety` SDK) / Groq LPU (`openai/gpt-oss-120b`, `20b`) |
| Database Layer | Turso (libSQL Cloud Database over HTTPS) / SQLite 3 (WAL mode local fallback) |
| Web and Telemetry | Flask / Chart.js / Vanilla CSS |
| Rhythm Game API | osu! API v2 (OAuth2 Client Credentials) |
| Hosting and CI/CD | Render (Web Service deployment with automatic continuous deploy) |

---

## Telemetry Dashboard

Dalet includes a built-in real-time monitoring web dashboard hosted on the application port (`http://localhost:8080/` or your production URL):

- **Token Consumption**: Real-time breakdown of Prompt and Completion tokens for DeepSeek, Gemini, Groq, and OpenRouter.
- **Traffic Graphs**: Visual request distribution and provider load balancing.
- **Circuit Breaker Status**: Health indicators (`HEALTHY`, `COOLDOWN`, `TRIPPED`).
- **Gateway Metrics**: Discord API latency, connected guilds, total members, and uptime.
- **Live Event Feed**: Real-time log of AI queries, response latencies, and system events.

---

## Commands

Dalet supports both native Discord Slash Commands (`/`) and the traditional `d.` prefix:

### osu! Commands (Bancho, Akatsuki & Gatari)
| Command | Type | Description |
| :--- | :--- | :--- |
| `/skills [user] [mode] [mods] [server]` | Slash / `d.skills` | 5-dimension skill breakdown (`Aim`, `Speed`, `Acc`, `Stamina`, `Reading`) with level-aware AI verdict (`APEX`, `ALL-ROUNDER`, `SPECIALIST`) |
| `/recent [user] [mode] [filter] [mods] [server]` | Slash / `d.rs`, `d.rsm`, `d.rp`, `d.or` | Displays latest play with Fail PP & `if FC` simulation, plus filters (`last`, `best` in 24h, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`) |
| `/top [user] [mode] [filter] [mods] [server]` | Slash / `d.top`, `d.topm`, `d.rb` | Shows top 5 scores with inline `if FC` PP, sorted by `pp`, `recent` (*Recent Best*), `acc`, `+mods`, or server |
| `/map [query] [mods] [mode]` | Slash / `d.m`, `d.map`, `d.bm` | Beatmap technical stats (`SR`, `AR/OD/HP/CS`, `BPM`) and `95/98/99/100%` PP table (Reply, embeds, link/ID, or query) |
| `/op [user] [mode] [server]` | Slash / `d.op`, `d.opm`, `d.opt`, `d.opc` | Displays complete osu! profile, rank, peak rank, accuracy, and grade history |
| `/compare [user] [beatmap] [mods] [server]` | Slash / `d.c`, `d.compare`, `d.mapcompare`, `d.compareplay` | Compares your saved mod/NM scores on a beatmap (detects Reply or Bathbot/owo/Dalet embeds in chat) |
| `/usercompare <user1> [user2] [mode] [server]` | Slash / `d.usercompare`, `d.vs`, `d.uc` | Compares two players head-to-head with shared top map duels and AI verdict |
| `/progress [user]` | Slash / `d.prog` | Displays historical PP progress chart and delta |
| `/firsts [user] [mode] [server]` | Slash / `d.op1s` | Displays global #1 scores for a player |
| `/rank [mode]` | Slash / `d.rank` | Displays the server osu! leaderboard filterable by mode |
| `/link <username> [server]` | Slash / `d.link` | Links your Discord account to your osu! profile per server (`-bancho`, `-aka`, `-rx`, `-gatari`) |
| `/unlink [server]` | Slash / `d.unlink` | Unlinks your osu! account (specific server or all) |

### Conversational AI & Social
| Command | Type | Description |
| :--- | :--- | :--- |
| `/resumir [messages] [style]` | Slash / `d.summary` | Generates a smart AI digest of recent chat (up to 500 msgs) in Serious or Dalet mode |
| `/lore <topic>` | Slash / `d.lore` | Researches server history and chat archives with cynical commentary |
| `/proactive` | Slash (Admin) | Enables or disables spontaneous AI interventions & emoji reactions in the channel |
| `/reactive` | Slash (Admin) | Enables or disables AI replies when Dalet is mentioned |
| `/channelstatus` | Slash / `d.cs` | Shows the current channel lock, reactive, and proactive AI state |

### Profile & Server Utilities
| Command | Type | Description |
| :--- | :--- | :--- |
| `/stats [user]` | Slash / `d.stats` | Shows social activity and chat habits for a member |
| `/userinfo [user]` | Slash / `d.userinfo` | Member account creation, server join date, roles, and details |
| `/serverinfo` | Slash / `d.serverinfo` | Overview of server members, ownership, and creation date |
| `/help` | Slash / `d.help` | Interactive categorized command navigator and overview |
| `/changelog` | Slash / `d.changelog` | Displays version release notes, major milestone, and recent commits |
| `/info` | Slash / `d.info` | Displays Dalet's version, status, and system information |
| `/ping` | Slash / `d.ping`, `d.ms` | Checks bot response and websocket latency in milliseconds |
| `/say <message>` | Slash / `d.say` | Repeats a message with all user, role, and `@everyone` mentions disabled |
| `/feedback <message>` | Slash / `d.feedback` | Privately sends feedback, suggestions, or bug reports directly to the developer |
| `/privacy me` | Slash / `d.privacy` | Shows what Dalet stores about you (messages, memories, profile, osu! link) |
| `/privacy forget` | Slash / `d.forget` | Deletes your stored messages, memories and personality profile (with confirmation) |
| `/privacy optout` / `optin` | Slash / `d.privacy optout` | Stops (or resumes) message logging and memory for you |
| `/privacy server <enabled>` | Slash / `d.privacy server on/off` | `Manage Server` Turns message logging and AI memory on or off for the server |

### Reminders
| Command | Type | Description |
| :--- | :--- | :--- |
| `/reminder add <time> <msg> [repeat]` | Slash | Schedule daily, weekly, or specific date reminders |
| `/reminder list` | Slash | Displays all active reminders created in the server |
| `/reminder edit <id> [time] [msg]` | Slash | Edits an existing scheduled reminder |
| `/reminder remove <id>` | Slash | Deletes a scheduled reminder by its ID |
| `/reminder toggle <id>` | Slash | Pauses or unpauses a reminder by its ID |

### Moderation (Admin Only)
| Command | Permission | Description |
| :--- | :--- | :--- |
| `/mod setup [log_ch] [action] [timeout] [ban]` | Administrator | Initial setup or full update of auto-moderation parameters |
| `/mod toggle <module> [enabled]` | Administrator | Enables or disables modules (`images`, `flood`, `links`, `scams`) |
| `/mod ignore <action> [ch] [module]` | Administrator | Exempts or re-includes channels per module (`all`, `flood`, `images`, `links`, `scams`) |
| `/mod status` | Manage Messages | Displays current operational status, active modules, and exempt channels |
| `/mod action <action>` | Administrator | Sets default enforcement action for NSFW (`notify`, `timeout`, `ban`) |
| `/mod timeout <minutes>` | Administrator | Sets timeout isolation duration in minutes (1 to 10080) |
| `/mod channel <channel>` | Administrator | Modifies the alert and audit log channel |
| `/mod off` | Administrator | Disables auto-moderation across the server |

### Admin and Server Management
| Command | Permission | Description |
| :--- | :--- | :--- |
| `/language [en/es]` / `d.language` | Administrator | Configures server language (English default / Español) |
| `/lock` / `d.lock` | Administrator | Locks Dalet commands in the current channel |
| `/unlock` / `d.unlock` | Administrator | Unlocks Dalet commands in the current channel |
| `/setwelcome` / `d.setwelcome` | Administrator | Configures the welcome message channel |
| `/removewelcome` / `d.removewelcome` | Administrator | Removes the welcome channel and disables greetings |
| `/setname <name>` / `d.setname` | Administrator | Sets a custom bot nickname for this server |
| `d.dbtables` | Administrator | Checks table health and row counts in Turso Cloud / SQLite |
| `d.sync [here/global/clear]` | Administrator | Synchronizes slash commands to the guild or globally |

---

## Getting Started

### 1. Clone the repository
```bash
git clone https://github.com/Janlhx/Dalet-Proyect.git
cd Dalet-Proyect
```

### 2. Create virtual environment and install dependencies
```bash
python -m venv venv

# Windows:
venv\Scripts\activate

# Linux / macOS:
source venv/bin/activate

pip install -r requirements.txt
```

### 3. Configure environment variables (`.env`)
Create a `.env` file in the project root:

```env
# Discord Bot
DISCORD_TOKEN=your_discord_bot_token

# Hybrid Databases
TURSO_DATABASE_URL=https://your-database-name.turso.io
TURSO_AUTH_TOKEN=your_turso_auth_token

# AI Providers
AI_ROUTING_MODE=auto
DEEPSEEK_API_KEY=your_deepseek_api_key
GEMINI_API_KEY=your_gemini_api_key
GEMINI_MODEL=gemini-3.8-flash
GROQ_API_KEY=your_groq_api_key
OPENROUTER_API_KEY=your_openrouter_api_key

# osu! API v2
OSU_CLIENT_ID=your_osu_client_id
OSU_CLIENT_SECRET=your_osu_client_secret

# Web Dashboard
PORT=8080
```

### 4. Discord Bot Permissions

In the [Discord Developer Portal](https://discord.com/developers/applications), ensure your application URL includes:
- **Scopes**: `bot`, `applications.commands`
- **Permissions**: `Read Messages`, `Send Messages`, `Embed Links`, `Manage Messages`, `Moderate Members`, `Ban Members`

Enable the following **Privileged Gateway Intents**:
- `Server Members Intent`
- `Message Content Intent`

### 5. Launch Dalet
```bash
python dalet_main.py
```

### 6. Synchronize slash commands
After initial startup, run in any authorized channel:
```
d.sync
```

---

## Architecture

```
Dalet-Proyect/
|-- dalet_main.py                    <- Bootstrap, cog loader, Flask dashboard, retry loop
|
|-- handlers/                        <- Discord Cogs
|   |-- dalet_slash_commands.py      <- Unified slash commands (osu!, utilities)
|   |-- dalet_osucommands.py         <- Prefix commands (d.skills, d.op, d.recent)
|   |-- dalet_osu_presenter.py       <- Atomic embed renderer for osu! cards
|   |-- dalet_nlpchat.py             <- Contextual conversation engine and memory hook
|   |-- dalet_moderation.py          <- Granular auto-moderation cog (/mod commands)
|   |-- dalet_chatlogger.py          <- Message logger for conversation context
|   |-- dalet_admcommands_handler.py <- Admin commands (lock, setname, sync, language)
|   |-- dalet_helpcommands_handlers.py <- Help menus and command documentation
|   |-- dalet_reminders.py           <- Scheduled reminders system
|   |-- dalet_greetings.py           <- Welcome and farewell dispatchers
|   |-- dalet_events_handlers.py     <- on_ready, on_command_error, presence rotation
|   `-- modules/
|       `-- dalet_osuanalyzer.py     <- 5-dimension skill calculation engine
|
|-- services/                        <- Business logic services
|   |-- nlp_service.py               <- Multi-LLM load balancer (DeepSeek, Gemini, Groq)
|   |-- moderation_service.py        <- Content moderation (regex, anti-flood, vision)
|   |-- osu_service.py               <- Async osu! API v2 client
|   |-- memory_service.py            <- Cognitive memory and reflection engine
|   `-- dashboard_service.py         <- Flask telemetry and metrics
|
|-- database/                        <- Hybrid persistence layer
|   |-- turso_client.py              <- libSQL HTTP Pipeline client (Turso Cloud)
|   |-- sqlite_manager.py            <- SQLite WAL fallback, schema, migrations
|   `-- repositories/
|       |-- admin_repository.py      <- Server config, moderation config, channel locks
|       |-- user_repository.py       <- User memories, message history, social stats
|       |-- osu_repository.py        <- osu! profiles, score snapshots, history
|       `-- analytics_repository.py  <- AI telemetry and error tracking
|
|-- ui/                              <- Atomic Design System and i18n
|   |-- locales.py                   <- Centralized string catalog (EN / ES) + t() helper
|   |-- atoms.py                     <- Design tokens: colors, glyphs, version constants
|   |-- molecules.py                 <- Progress bars, footers, field helpers
|   `-- organisms.py                 <- Composite embeds (user stats, skill cards)
|
`-- docs/                            <- Technical documentation
    |-- 01_ARCHITECTURE.md           <- System design and data flows
    |-- 07_VARIABLES_ENVIRONMENT.md  <- Environment variable reference
    `-- 08_DESIGN_SYSTEM.md          <- Atomic UI design tokens and embed layouts
```

---

## Documentation

| Document | Description |
| :--- | :--- |
| [01 - Architecture](docs/01_ARCHITECTURE.md) | High-level system design, data flows, and resilience patterns |
| [07 - Environment Variables](docs/07_VARIABLES_ENVIRONMENT.md) | Configuration guide for credentials and API keys |
| [08 - Design System](docs/08_DESIGN_SYSTEM.md) | Atomic UI design tokens, typography, and embed layouts |

---

## Credits & Acknowledgments

- **osu! Grade & Mode Icons**: Sourced from the **miketakular** osu! skin (`assets/discord_emojis/`).

---

<div align="center">

Crafted by **Litxe** · Colombia

</div>
