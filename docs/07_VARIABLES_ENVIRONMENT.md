# 🔑 Environment Variables Reference (`.env`)

> Complete reference for all configuration keys used by Dalet. Never commit the `.env` file to source control — it is excluded via `.gitignore`.

---

## 📋 Configuration Keys

### 1. Discord Gateway

| Variable | Required | Description | Where to obtain |
| :--- | :--- | :--- | :--- |
| `DISCORD_TOKEN` | **Yes** | Authentication token for your Discord bot application | [Discord Developer Portal](https://discord.com/developers/applications) → Your App → Bot → Reset Token |

> **Privileged Intents Required:** In the Developer Portal, enable **Server Members Intent** and **Message Content Intent** under Bot → Privileged Gateway Intents.

> **Bot Permissions:** Your invite URL must include: `Read Messages`, `Send Messages`, `Embed Links`, `Manage Messages`, `Moderate Members`, `Ban Members`. The last three are required for auto-moderation to apply actions beyond notify-only.

---

### 2. Hybrid Persistence (Turso Cloud + Local SQLite)

| Variable | Required | Description | Default / Example |
| :--- | :--- | :--- | :--- |
| `TURSO_DATABASE_URL` | **Yes** | HTTP/libSQL endpoint for your cloud database | `https://your-db-name.turso.io` |
| `TURSO_AUTH_TOKEN` | **Yes** | JWT authorization token issued by Turso | Generated via `turso db tokens create <name>` |
| `LOCAL_DB_PATH` | No | Path to local SQLite WAL fallback database | `dalet_local.db` |

---

### 3. Artificial Intelligence & Multi-LLM Load Balancer

| Variable | Required | Description | Default / Example |
| :--- | :--- | :--- | :--- |
| `AI_ROUTING_MODE` | No | Routing strategy: `auto`, `deepseek`, `gemini`, `groq`, or `openrouter` | `auto` |
| `DEEPSEEK_API_KEY` | No | DeepSeek API key — primary conversational model | `sk-...` |
| `DEEPSEEK_MODEL` | No | DeepSeek model identifier | `deepseek-flash` |
| `GEMINI_API_KEY` | **Yes** | Google Gemini API key — vision, moderation, and conversational fallback | [Google AI Studio](https://aistudio.google.com) |
| `GEMINI_MODEL` | No | Active Gemini model name | `gemini-2.5-flash` |
| `GROQ_API_KEY` | No | Groq API key for ultra-fast low-latency inference (<200ms) | [Groq Console](https://console.groq.com) |
| `GROQ_MODEL` | No | Primary model hosted on Groq LPU | `openai/gpt-oss-120b` |
| `GROQ_MODEL_FALLBACK` | No | Fallback model on Groq | `openai/gpt-oss-20b` |
| `GROQ_JUDGE_MODEL` | No | Small Groq model for the one-letter addressing judge (Spec-026). Must answer within `max_tokens=3`, so avoid reasoning models like `gpt-oss` | `qwen/qwen3.8-27b` |
| `MEMORY_GROQ_MODEL` | No | Groq model for memory distillation when DeepSeek fails (memory cascade: DeepSeek → Groq → Gemini only if `GEMINI_API_KEY`) | `openai/gpt-oss-120b` |
| `OPENROUTER_API_KEY` | No | OpenRouter API key for free-tier and diverse open-source models | [OpenRouter](https://openrouter.ai) |
| `OPENROUTER_MODEL` | No | Model slug on OpenRouter | `openrouter/free` |

> **Note on `GEMINI_API_KEY`:** Gemini is used for two independent purposes — image vision in conversations and image scanning in the content moderation pipeline. A paid-tier API key (Google AI Studio with billing enabled) is recommended for production, as it provides higher rate limits and ensures moderation image scans don't consume the free-tier quota. The `GEMINI_MODEL` variable controls which model is used for both tasks.

---

### 4. osu! API v2

| Variable | Required | Description | Where to obtain |
| :--- | :--- | :--- | :--- |
| `OSU_CLIENT_ID` | **Yes** | OAuth2 Client ID from osu! account settings | [osu.ppy.sh Account Settings](https://osu.ppy.sh/home/account/edit) → OAuth |
| `OSU_CLIENT_SECRET` | **Yes** | OAuth2 Client Secret from osu! account settings | Generated upon registering application |

---

### 5. Web Telemetry Dashboard & Hosting

| Variable | Required | Description | Default / Example |
| :--- | :--- | :--- | :--- |
| `PORT` | No | Port for the live Flask web dashboard and Render health checks | `8080` |
| `DASHBOARD_SECRET` | No | Dashboard password, typed on `/login` (sets a signed HttpOnly session cookie). Scripts may also send it as `Authorization: Bearer`. `?key=` is no longer accepted | Long random string; empty disables the dashboard unless `DALET_DEV_MODE=1` |
| `DASHBOARD_SESSION_KEY` | No | Key that signs the dashboard session cookie (Spec-033). Rotating it logs everyone out | `python -c "import secrets; print(secrets.token_urlsafe(48))"`; derived from `DASHBOARD_SECRET` if unset |
| `OWNER_ID` | No | Discord User ID of the bot creator (grants administrative override) | Numeric Discord Snowflake (e.g. `293847582910293847`) |

---

## 📝 Minimal `.env` Example

```env
# Required for core functionality
DISCORD_TOKEN=your_discord_bot_token
TURSO_DATABASE_URL=https://your-db-name.turso.io
TURSO_AUTH_TOKEN=your_turso_auth_token
GEMINI_API_KEY=your_gemini_api_key
OSU_CLIENT_ID=12345
OSU_CLIENT_SECRET=your_osu_client_secret

# Recommended for full functionality
AI_ROUTING_MODE=auto
DEEPSEEK_API_KEY=sk-your_deepseek_key
GEMINI_MODEL=gemini-2.5-flash
GROQ_API_KEY=gsk_your_groq_key
OPENROUTER_API_KEY=sk-or-your_openrouter_key

# Optional
PORT=8080
DASHBOARD_SECRET=your_random_secret
DASHBOARD_SESSION_KEY=another_long_random_value
```

---

### Scale-readiness settings (Spec-015..019)

| Variable | Required | Description | Default |
| :--- | :--- | :--- | :--- |
| `DALET_ENV` | No | `prod` or `dev`. Use `dev` only in your local `.env`. Dev uses `DISCORD_TOKEN_DEV`, the `dd.` prefix, syncs slash commands only to `DEV_GUILD_ID`, and stores data in `dalet_dev.db` without touching Turso | `prod` |
| `DISCORD_TOKEN_DEV` | Dev only | Token of the separate "Dalet Dev" application | — |
| `DEV_GUILD_ID` | Dev only | Test server ID for instant slash command sync | — |
| `DALET_DEV_USE_TURSO` | No | `1` lets the dev bot use the production Turso DB (not recommended) | off |
| `OSU_API_MAX_PER_MINUTE` / `OSU_API_BURST` | No | Global limiter for osu! API v2 requests | `60` / `20` |
| `AI_DAILY_TOKENS_PER_SERVER` | No | Daily AI token budget per server (`0` = unlimited) | `2000000` |
| `AI_DAILY_TOKENS_PER_USER` | No | Daily AI token budget per user, total across all servers (`0` = unlimited) | `250000` |
| `SUPPORT_GUILD_ID` | No | Spec-031: Dalet's support server; empty turns off the Ko-fi role check (manual grants still work) | (empty) |
| `SUPPORTER_ROLE_ID` | No | Spec-031: role the Ko-fi bot gives to the membership tier | (empty) |
| `SUPPORTER_RECHECK_HOURS` | No | Spec-031: how often a supporter's role is checked again | `6` |
| `SUPPORTER_TOKEN_MULTIPLIER` | No | Spec-031: supporter chat cap = free cap x this | `2` |
| `SUPPORTER_IMAGE_MULTIPLIER` | No | Spec-031: supporter image cap = free cap x this | `2` |
| `SUPPORTER_POOL_DAILY_TOKENS` | No | Spec-031: global daily ceiling for supporters' extra usage (never billed to a server; `0` = unlimited) | `2000000` |
| `SUPPORT_INVITE_URL` | No | Spec-031: support server invite shown in /supporter | value in `ui/atoms.py` |
| `AI_DAILY_OSU_LINES_PER_USER` | No | Spec-029: AI lines on /recent and /top cards per user per day (`0` = unlimited); after the cap she uses a free hand-written line | `15` |
| `AI_DAILY_OSU_LINES_PER_SERVER` | No | Spec-029: AI lines on osu! cards per server per day (`0` = unlimited) | `120` |
| `COACH_DAILY_PER_USER` | No | Spec-032: replays analyzed by `/coach` per user per day (`0` = unlimited; the bot owner and `DALET_ENV=dev` have no cap) | `5` |
| `COACH_DAILY_PER_SERVER` | No | Spec-032: replays analyzed by `/coach` per server per day (`0` = unlimited) | `50` |
| `OSU_VOICE_ENABLED` | No | Spec-029: `0` turns off her line on osu! cards (no AI, no free lines) | `1` |
| `INSIDE_JOKES_ENABLED` | No | Spec-030: `0` turns off inside jokes (no detection, no callbacks) | `1` |
| `MOMENT_MIN_PEOPLE` | No | Spec-030: distinct people who must laugh in a normal server (small servers need 2; never 1) | `3` |
| `MOMENT_SMALL_SERVER_ACTIVE` | No | Spec-030: fewer distinct people than this in 7 days makes a server "small" | `15` |
| `MOMENT_MIN_MEMBER_DAYS` | No | Spec-030: members newer than this don't count as laughers | `3` |
| `MOMENTS_PER_SERVER_DAY` / `MOMENTS_MAX_PER_SERVER` / `MOMENT_TTL_DAYS` | No | Spec-030: new jokes per day, stored per server, days before an unused joke expires | `3` / `20` / `45` |
| `MOMENT_CALLBACKS_PER_CHANNEL_DAY` / `MOMENT_COOLDOWN_DAYS` | No | Spec-030: callbacks per channel per day, days before the same joke can return | `1` / `3` |
| `OPINION_MIN_PEOPLE` / `OPINION_MIN_SERVERS` / `OPINIONS_MAX_TOTAL` | No | Spec-030: distinct people and distinct servers (on 2+ days) needed to weaken a learned opinion; learned opinions are global, this is the total kept | `3` / `2` / `200` |
| `AI_REPLIES_PER_CHANNEL_PER_MINUTE` | No | Max chat replies per channel per minute | `8` |
| `AI_UNLIMITED_SERVERS` | No | Comma-separated server IDs exempt from AI budgets | — |
| `ALERT_WEBHOOK_URL` | No | Discord webhook of a private channel that receives error alerts the startup health summary and the daily health summary | — |
| `HEALTH_SUMMARY_HOUR_UTC` | No | UTC hour (0-23) when the daily health summary is sent to `ALERT_WEBHOOK_URL` | `12` |
| `MESSAGES_RETENTION_HOURS` | No | How long the local message log is kept (`0` = never purge) | `720` |
| `OWNER_ID` | No | Your Discord ID, fallback recipient for `/feedback` | — |

Run tests with `pip install -r requirements-dev.txt` and `pytest tests/ -v`.
