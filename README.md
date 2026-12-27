<div align="center">

<img src="docs/assets/dalet_oc.jpg" alt="Dalet" width="180" style="border-radius: 50%;" />

# Dalet

**A Discord companion with her own personality: dry humor, opinions nobody asked for, a memory of the people she talks to, and an unhealthy obsession with osu!.**

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://python.org)
[![discord.py](https://img.shields.io/badge/discord.py-2.x-5865F2?style=for-the-badge&logo=discord&logoColor=white)](https://discordpy.readthedocs.io)
[![DeepSeek](https://img.shields.io/badge/DeepSeek-V3-4D6BFE?style=for-the-badge&logo=deepseek&logoColor=white)](https://deepseek.com)
[![Google Gemini](https://img.shields.io/badge/Google%20Gemini-3.8%20Flash-4285F4?style=for-the-badge&logo=google&logoColor=white)](https://aistudio.google.com)
[![Groq](https://img.shields.io/badge/Groq-LPU%20Speed-F55036?style=for-the-badge&logo=fastapi&logoColor=white)](https://console.groq.com)
[![Turso](https://img.shields.io/badge/Turso-libSQL%20Cloud-00E599?style=for-the-badge&logo=sqlite&logoColor=black)](https://turso.tech)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge)](LICENSE)
[![Ko-fi](https://img.shields.io/badge/Ko--fi-Support%20Dalet-FF5E5B?style=for-the-badge&logo=kofi&logoColor=white)](https://ko-fi.com/daletproyect)

[Features](#features) | [osu! Analytics](#osu-tracking-and-skill-breakdown) | [Conversational Brain and Cognitive Memory](#conversational-brain-and-cognitive-memory) | [Extras](#extras-light-moderation) | [Tech Stack](#tech-stack) | [Web Dashboard](#telemetry-dashboard) | [Getting Started](#getting-started) | [Commands](#commands) | [Architecture](#architecture) | [Support](#support)

**English** │ [Español](README_ES.md)

</div>

---

## Features

Dalet is not an assistant or a help desk. She is a member of the chat with her own voice, and that is the core of the project. Everything else is built around it:

- **Her own personality, not a generic assistant**: Dry humor, firm opinions and a stable character core, with a tone that adapts to each person (Spec-024) and stays in her own voice on technical topics (only information density changes). She defaults to gender-neutral Spanish unless she knows how someone refers to themselves. Talk to her by mentioning `@Dalet` or replying to her; no commands needed. Her name also works when it is clearly said to her ("dalet, what do you think", "right, dalet?"), but not when people only talk about her (Spec-026). Admins can limit her to `@` and replies with `/reactive mode:mention`.
- **Private chat (DMs) & public member summaries**: Use `/dm [message]` (or message her directly) to chat privately — DMs are isolated per user, never read server lore or third-party memories, and share the same global daily AI budget. Inside a server, mentioning another member (`@user`) lets her summarize what that person has publicly said in that same server while respecting `/privacy` opt-outs.
- **Live self-knowledge & daily date awareness**: Her list of commands and active features is generated automatically from the bot at runtime (`services/nlp/capabilities.py`), and she receives the current date (`DALET_TZ`, default `America/Bogota`) once per day to keep web-search answers grounded without breaking prompt caching.
- **She sees images (Spec-028)**: Send her a screenshot or a meme while talking to her (mention, reply, or her name) and she reads it with DeepSeek in the same request as her reply. Only when you talk to her, never in proactive mode. Cheap by default: 1 image per message, up to 5 MB, low detail (512x512), and a daily cap of 10 images per user and 40 per server. Images are not stored.
- **She remembers people — and forgets outdated facts (L0–L3 + Spec-035)**: Hierarchical memory combining an in-RAM channel buffer (**L0**), episodic memories (**L1**), active scenarios with 14-day decay (**L2**) and a durable profile per user (**L3**), plus `PersonaInsights` self-calibration, gated by **TypeSafe Jev (System 1)** in sub-50ms. You can ask her to forget a specific memory about you, and in the same single-pass distillation she flags obsolete `L1` atoms (`contradiction`, `dead_joke`, `expired`) with shadow mode by default (`MEMORY_PRUNE_MODE=shadow`), a daily per-user cap (`MEMORY_PRUNE_DAILY_LIMIT=3`), and full protection for manual memories.
- **Proactive mode (`/proactive`)**: Off by default. When an admin enables it in a channel, she can join conversations on her own, react with emojis, or stay silent (`[PASS]`), with per-channel limits so she does not spam.
- **osu!, taken way too seriously**: 5-dimension skill breakdown (`/skills`) across Aim, Speed, Accuracy, Stamina and Reading with mod re-weighting and her own verdict, plus `/recent`, `/top`, `/map`, `/compare` and more on Bancho, Akatsuki and Gatari.
- **DeepSeek Native Web Search & Fetch + Multi-LLM Load Balancer**: Live web search (`/v1/tools/search`) and Markdown webpage extraction (`/v1/tools/fetch`) powered natively by DeepSeek Function Calling without rigid keyword dictionaries or Gemini Grounding dependency, backed by circuit-breaker failover across Groq, Gemini, and OpenRouter.
- **Full Bilingual Support (i18n)**: English by default for global communities, switchable to Spanish per guild with zero-overhead RAM caching via `/language`.
- **Atomic Design UI**: Modern, typography-focused Discord embeds for scores, user profiles, rankings, and comparisons without visual clutter.
- **Hybrid libSQL Cloud + SQLite Storage**: Cloud-synced database via Turso (HTTP Pipeline) with local SQLite WAL fallback, in-memory caching, and asynchronous log batching.
- **Live Telemetry and Dashboard**: Web panel (Flask) tracking token burn, provider health and latency, per-server AI budgets and the most used commands.
- **Dual-Tone Channel Digests (`/resumir`)**: Historical conversation synthesis of up to 500 messages in either **Serious / Executive** or **Dalet (Sarcastic)** style via `/resumir` and `d.summary`.
- **Production Safeguards (Spec-015..019)**: Pinned dependencies and a separate dev bot (`DALET_ENV=dev`, `dd.` prefix), shared per-user cooldowns and a global rate limiter for the osu! API, daily AI token budgets per server and per user, Discord-webhook error alerts, and user privacy controls (`/privacy`).
- **Extras**: Light, optional moderation (anti-flood with timeout, adult-link and scam filters). No AI, no bans. See [Extras](#extras-light-moderation).

---

## osu! Tracking and Skill Breakdown

Dalet features a complete presentation layer built on the Dalet Atomic Design System ([docs/08_DESIGN_SYSTEM.md](docs/08_DESIGN_SYSTEM.md)), extracting both Bancho Classic and Lazer score formats:

### Skill Breakdown (`/skills` / `d.skills`)
Evaluates a player's top 50/100 plays through mathematical heuristics with PP anchoring, mod filtering (`/skills +mods`), and transparent per-skill confidence (shows the maps behind each skill and flags low-sample skills with an estimate note instead of hiding the number):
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
- **`/achievements` (`d.achievements` / `d.logros` / `d.ach`)**: A permanent collection of osu! achievements verified with official API data only (pp and rank marks, first 5/6/7★ FCs with mod-adjusted stars, 100/200/300pp plays, the "Almost" fail streak, and hidden ones shown as `???`), with unlock dates, rarity among linked players, and a one-time backfill from your top plays. New unlocks show up as one line on `/recent`, `/top` and `/op`. A **With Dalet** category rewards using her: first `/recent`, `/top`, `/op`, `/usercompare` and `/skills`, linking your account, her first reply to you, 5 different osu! commands, 7 and 30 different days, and streaks (`/progress` 5 days in a row, `/recent` 7, chatting with her 3). It counts distinct UTC days, never total uses, is stored in Turso so streaks survive deploys, and shows up even without a linked osu! account. The card is paginated: a summary page (totals, per-category counts, latest and rarest) and one page per category, browsed with a category menu and Previous/Next buttons that only the person who opened it can use; `/achievements category:` or `d.ach plays` opens straight on a page.
- **`/coach` (`d.coach`)**: Replay coach for osu!standard `.osr` files (Spec-032). Dalet finds the exact map by MD5, re-simulates the play from the cursor and key frames and checks her simulation against the counts the replay itself saved. If it matches exactly (most lazer plays) she talks about every note: what kind of miss each one was (no tap, overshot, fell short, sideways, notelock) with editor timestamps, where you lose points by pattern (streams, bursts, jumps, sliders) and whether your cursor overshoots jumps. If it doesn't (stable plays for now), she gives timing only: real-time UR (DT/HT converted), early/late with a 95% interval, UR by thirds and stretches, separating a harder map from a worse you. Always: key alternation and the BPM where you start alternating, life bar drops, what you did well, and a comparison with your own past replays of similar difficulty. Counts, combo and accuracy always come from the replay header. The AI comment only sees the measured facts and is checked number by number (no invented numbers, nothing about reading, nerves or gear); if it fails twice a fixed template is used. 5 analyses per person and 50 per server a day, one at a time, cached 24 h. Only metrics from your own linked replays are stored (never the replay), and coach achievements unlock only when the score also exists on osu!.
- **`/firsts` (`d.op1s`)**: Global #1 scores showcase displaying ranks, accuracy, mods, and beatmap links (with graceful Loved map support).
- **`/rank` (`d.rank`)**: Server leaderboard with live PP/accuracy sync and mode filtering.
- **`/link` & `/unlink`**: Link or unlink your osu! account with automatic initial snapshots.
- **Application Emojis & Custom Chat Reactions (`Spec-010`)**: Automatically loads Discord Application Emojis (`fetch_application_emojis()`) for osu! grades and game modes (with clean text-badge fallbacks) plus Dalet's custom chat emojis (`dalet_stare`, `dalet_meh`) usable inline or as standalone sticker-like replies.
- **Multi-LLM Memory, Selective Pruning & Guardrails (`Spec-011`, `Spec-035`)**: `MemoryService` cascades DeepSeek → Groq (`MEMORY_GROQ_MODEL`) → optional Gemini for `L1–L3` + `PersonaInsights`, learning from both positive rapport and implicit conversational friction, and pruning contradicted/expired/dead-joke `L1` atoms inside the same background pass (shadow mode by default, daily cap, manual memories protected). Context guardrails live in the system prompt with internal-directive leak filtering and automatic provider failover.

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

## Extras: Light Moderation

Moderation is an extra, not the core of Dalet. It is opt-in per server, costs nothing to run (no AI calls) and is frozen since Spec-026: bug fixes only, no new features.

### What it does

1. **Anti-flood (in memory)**: bursts ($\ge 5$ messages in 4 seconds) or repeated messages ($\ge 4$ identical in 8 seconds, 5 for very short ones) are deleted and the author gets a timeout. Attachment signatures (`filename_filesize`) catch the same image spammed across channels.
2. **Text filters (regex)**: adult links and invite spam, Discord Nitro/Steam phishing, token stealers and carding. A zero-tolerance CSAM filter is always on, with false-positive care (Pokemon Go CP, CoD Points, Club Penguin).
3. **Cross-channel spam**: the same user flagged in 2+ channels within 60 seconds is escalated to a timeout.

Images are not scanned. Gemini Vision scanning and the SHA-256 image blacklist were removed in Spec-026 because of their cost. Dalet never bans: the strongest action is a timeout.

### Commands (`/mod`)

| Command | Permission | Description |
| :--- | :--- | :--- |
| `/mod setup [log_channel] [action] [timeout_minutes]` | Administrator | Turns moderation on and sets its options. All optional. |
| `/mod channel <log_channel>` | Administrator | Changes only the alert and audit log channel. |
| `/mod action <notify \| timeout>` | Administrator | Default action for adult-link violations. |
| `/mod timeout <minutes>` | Administrator | Timeout duration (1 to 10080 minutes). |
| `/mod toggle <flood \| links \| scams> [enabled]` | Administrator | Turns a single filter on or off. |
| `/mod ignore <add \| remove \| list> [channel] [module]` | Administrator | Exempts or re-includes channels per module (`all`, `flood`, `links`, `scams`). |
| `/mod status` | Manage Messages | Current settings, active filters, exempt channels and recent actions. |
| `/mod off` | Administrator | Turns moderation off for the server. |

| Action | What happens |
| :--- | :--- |
| `notify` | Deletes the message and posts a report in the log channel. |
| `timeout` | Deletes the message, times the member out and logs it. |

Critical cases (illegal content, floods, cross-channel spam) add an `@here` ping in the log channel.

---

## Tech Stack

| Component | Technologies |
| :--- | :--- |
| Language and Runtime | Python 3.11+ / discord.py 2.x (asyncio) |
| Conversational AI | DeepSeek V3 (primary) / Google Gemini 3.8 Flash (vision, cognition, fallback) |
| Cognitive Router (System 1) | TypeSafe Jev (`typesafety` SDK) / Groq LPU (`openai/gpt-oss-120b`, `20b`) |
| Database Layer | Turso (libSQL Cloud Database over HTTPS) / SQLite 3 (WAL mode local fallback) |
| Web and Telemetry | Flask / vanilla CSS and JS (no chart library) |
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
- **Top Commands (Spec-026)**: The most used slash (`/`) and prefix (`d.`) commands of the last 7 days, with failures, from the local `CommandUsage` table.

---

## Commands

Dalet supports both native Discord Slash Commands (`/`) and the traditional `d.` prefix:

### osu! Commands (Bancho, Akatsuki & Gatari)
| Command | Type | Description |
| :--- | :--- | :--- |
| `/skills [user] [mode] [mods] [server]` | Slash / `d.skills` | 5-dimension skill breakdown (`Aim`, `Speed`, `Acc`, `Stamina`, `Reading`) with level-aware AI verdict (`APEX`, `ALL-ROUNDER`, `SPECIALIST`) |
| `/recent [user] [mode] [filter] [mods] [server]` | Slash / `d.rs`, `d.rs mania`, `d.rp`, `d.or` | Displays latest play with Fail PP & `if FC` simulation and a short comment from Dalet, plus filters (`last`, `best` in 24h, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`) |
| `/top [user] [mode] [filter] [mods] [server]` | Slash / `d.top`, `d.top mania`, `d.rb` | Shows top 5 scores with inline `if FC` PP and Dalet's take, sorted by `pp`, `recent` (*Recent Best*), `acc`, `+mods`, or server |
| `/map [query] [mods] [mode]` | Slash / `d.m`, `d.map`, `d.bm` | Beatmap technical stats (`SR`, `AR/OD/HP/CS`, `BPM`) and `95/98/99/100%` PP table (Reply, embeds, link/ID, or query) |
| `/op [user] [mode] [server]` | Slash / `d.op`, `d.op mania` (old `d.opm/opt/opc` still work) | Displays complete osu! profile, rank, peak rank, accuracy, and grade history |
| `/compare [user] [beatmap] [mods] [server]` | Slash / `d.c`, `d.compare`, `d.mapcompare`, `d.compareplay` | Compares your saved mod/NM scores on a beatmap (detects Reply or Bathbot/owo/Dalet embeds in chat) |
| `/usercompare <user1> [user2] [mode] [server]` | Slash / `d.usercompare`, `d.vs`, `d.uc` | Compares two players head-to-head with shared top map duels and AI verdict |
| `/progress [user]` | Slash / `d.prog` | Displays historical PP progress chart and delta |
| `/achievements [user] [mode] [category]` | Slash / `d.achievements`, `d.logros`, `d.ach` | Shows the osu! achievements Dalet has collected for a player |
| `/coach <replay>` | Slash / `d.coach` (attach the `.osr` or reply to a message with one) | Replay coach: timing, misses and strengths measured from your replay, with a checked comment from Dalet |
| `/firsts [user] [mode] [server]` | Slash / `d.op1s` | Displays global #1 scores for a player |
| `/rank [mode]` | Slash / `d.rank` | Displays the server osu! leaderboard filterable by mode |
| `/link <username> [server]` | Slash / `d.link` | Links your Discord account to your osu! profile per server (`-bancho`, `-aka`, `-rx`, `-gatari`) |
| `/unlink [server]` | Slash / `d.unlink` | Unlinks your osu! account (specific server or all) |

### Conversational AI & Social
| Command | Type | Description |
| :--- | :--- | :--- |
| `/resumir [messages] [style]` | Slash / `d.summary` | Generates a smart AI digest of recent chat (up to 500 msgs) in Serious or Dalet mode |
| `/dm [message]` | Slash | Starts a private chat with Dalet in DMs (isolated per user, shares global daily AI budget) |
| `/lore <topic>` | Slash / `d.lore` | Researches server history and chat archives with cynical commentary |
| `/moments list` / `forget <id>` | Slash / `d.moments` | Inside jokes: saved only when several different people laugh at something Dalet said; she brings one back rarely (at most once a day per channel). Admins, or anyone who is part of a joke, can delete it |
| `/opinions list` / `forget <id>` | Slash / `d.opinions` | `Manage Server` Opinions she keeps: a base set she wrote herself plus the ones she learns talking, the same in every server (they only change when 3 people from 2 servers disagree on 2 different days; only the bot owner can delete one) |
| `/proactive` | Slash (Admin) | Enables or disables spontaneous AI interventions & emoji reactions in the channel |
| `/reactive` | Slash / `d.reactive` (Admin) | When Dalet answers: `all` (default: @Dalet, replies to her, or her name used to address her), `mention` (only @Dalet or replies to her) or `off` (Spec-026) |
| `/channelstatus` | Slash / `d.cs` | Shows the current channel lock, reply mode, and proactive AI state |

### Profile & Server Utilities
| Command | Type | Description |
| :--- | :--- | :--- |
| `/stats [user]` | Slash / `d.stats` | Shows social activity and chat habits for a member |
| `/userinfo [user]` | Slash / `d.userinfo` | Member account creation, server join date, roles, and details |
| `/serverinfo` | Slash / `d.serverinfo` | Overview of server members, ownership, and creation date |
| `/help` | Slash / `d.help` | Interactive categorized command navigator and overview |
| `/changelog` | Slash / `d.changelog` | Displays version release notes, the major milestone, and recently merged PRs (read live from GitHub) |
| `/info` | Slash / `d.info` | Displays Dalet's version, status, and system information |
| `/ping` | Slash / `d.ping`, `d.ms` | Checks bot response and websocket latency in milliseconds |
| `/feedback <message>` | Slash / `d.feedback` | Privately sends feedback, suggestions, or bug reports directly to the developer |
| `/donate` | Slash / `d.donate`, `d.kofi` | Shows Dalet's Ko-fi link, for anyone who wants to support her. Nothing is paywalled |
| `/supporter` | Slash / `d.supporter` | Ko-fi supporter status, or what the membership includes and how to link it. Free limits stay the same |
| `/privacy me` | Slash / `d.privacy` | Shows what Dalet stores about you (messages, memories, profile, osu! link) |
| `/privacy forget` | Slash / `d.forget` | Deletes your stored messages, memories and personality profile (with confirmation) |
| `/privacy optout` / `optin` | Slash / `d.privacy optout` | Stops (or resumes) message logging and memory for you |
| `/privacy server <enabled>` | Slash / `d.privacy server on/off` | `Manage Server` Turns message logging and AI memory on or off for the server |

### Extras: Moderation (Admin Only)
See [Extras: Light Moderation](#extras-light-moderation) for the full `/mod` command list (`setup`, `status`, `toggle`, `ignore`, `action`, `timeout`, `channel`, `off`).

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

# Optional: Date awareness & selective L1 memory pruning (Spec-035)
DALET_TZ=America/Bogota
MEMORY_PRUNE_MODE=shadow
MEMORY_PRUNE_DAILY_LIMIT=3
```

### 4. Discord Bot Permissions

In the [Discord Developer Portal](https://discord.com/developers/applications), ensure your application URL includes:
- **Scopes**: `bot`, `applications.commands`
- **Permissions**: `Read Messages`, `Send Messages`, `Embed Links`, `Manage Messages`, `Moderate Members`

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
|-- handlers/                        <- Discord Cogs (modularized in Spec-034)
|   |-- dalet_slash_commands.py      <- Slash command entry point (delegates to slash/ mixins)
|   |-- dalet_osucommands.py         <- Prefix command entry point (delegates to prefix/ mixins)
|   |-- dalet_nlpchat.py             <- Chat + isolated DM engine (delegates to chat/ mixins)
|   |-- dalet_osu_presenter.py       <- Atomic embed renderer for osu! cards
|   |-- dalet_moderation.py          <- Light auto-moderation cog (/mod commands, frozen)
|   |-- dalet_chatlogger.py          <- Message logger for conversation context
|   |-- dalet_privacy.py             <- /privacy commands (me, forget, optout, server)
|   |-- dalet_supporter.py           <- /supporter Ko-fi membership commands
|   |-- dalet_moments.py             <- /moments and /opinions commands
|   |-- dalet_admcommands_handler.py <- Admin commands (lock, setname, sync, language)
|   |-- dalet_helpcommands_handlers.py <- Interactive /help menus and /donate
|   |-- chat/                        <- common, gating, reply (DM isolation + member summaries)
|   |-- slash/                       <- admin, general (/dm, /resumir...), osu, osu_account
|   |-- prefix/                      <- osu_account, osu_cards, osu_maps
|   `-- modules/                     <- osu_actions, dalet_osuanalyzer, osu_coach_view, osu_achievements_view
|
|-- services/                        <- Business logic services
|   |-- nlp_service.py               <- Compatibility shim for services/nlp/
|   |-- nlp/                         <- service, routing, prompting, text, capabilities, vision, providers/
|   |-- osu_service.py               <- Compatibility shim for services/osu/
|   |-- osu/                         <- users, beatmaps, pp, recommend
|   |-- osu_coach/                   <- Replay parser, simulation engine, judges, commentary (Spec-032)
|   |-- persona/                     <- addressing, tone, moments, opinions
|   |-- memory_service.py            <- L0–L3 memory pyramid, distillation & Spec-035 pruning
|   |-- ai_budget.py                 <- Daily per-server/per-user token, image & coach budgets
|   |-- privacy_service.py           <- Opt-out, server memory toggle, forget_user
|   |-- cooldowns.py                 <- Shared slash/prefix cooldown store
|   |-- moderation_service.py        <- Light moderation (regex filters, anti-flood)
|   `-- dashboard_service.py         <- Flask telemetry and metrics (modularized in dashboard/)
|
|-- database/                        <- Hybrid persistence layer
|   |-- turso_client.py              <- libSQL HTTP Pipeline client (Turso Cloud)
|   |-- sqlite_manager.py            <- SQLite WAL fallback, schema, migrations
|   `-- repositories/                <- admin, user, osu, analytics, moments, osu_achievement, osu_coach, osu_milestone
|
|-- ui/                              <- Atomic Design System and i18n
|   |-- locales.py                   <- Centralized string catalog (EN / ES) + t() helper
|   |-- atoms.py                     <- Design tokens: colors, glyphs, version constants
|   |-- molecules.py                 <- Progress bars, footers, field helpers
|   `-- organisms.py                 <- Composite embeds (user stats, skill cards)
|
`-- docs/                            <- Technical documentation & specs
    |-- 01_ARCHITECTURE.md           <- System design and data flows
    |-- 07_VARIABLES_ENVIRONMENT.md  <- Environment variable reference
    |-- 08_DESIGN_SYSTEM.md          <- Atomic UI design tokens and embed layouts
    `-- specs/                       <- Feature & engineering specs (Spec-015..035)
```

---

## Documentation

| Document | Description |
| :--- | :--- |
| [01 - Architecture](docs/01_ARCHITECTURE.md) | High-level system design, data flows, and resilience patterns |
| [07 - Environment Variables](docs/07_VARIABLES_ENVIRONMENT.md) | Configuration guide for credentials and API keys |
| [08 - Design System](docs/08_DESIGN_SYSTEM.md) | Atomic UI design tokens, typography, and embed layouts |

---

## Support

Dalet is free and will stay free: no feature is locked behind a payment. If you want to help cover the hosting and AI costs, you can support the project on [Ko-fi](https://ko-fi.com/daletproyect). The 3 USD/month membership doubles your daily chat and image limits with her and gives you the Supporter role in her [support server](https://discord.gg/J6UTSP8gz); the extra comes from a separate pool, so free limits never go down (`/supporter`).

---

## Credits & Acknowledgments

- **osu! Grade & Mode Icons**: Sourced from the **miketakular** osu! skin (`assets/discord_emojis/`).

---

<div align="center">

Crafted by **Litxe** · Colombia

</div>
