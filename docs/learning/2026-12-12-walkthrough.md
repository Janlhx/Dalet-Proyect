# What changed in Dalet on Dec 12, 2026, and why

This is a walkthrough of everything we changed today that isn't committed yet. Each section covers one spec and goes in the same order:

1. **The problem:** what was wrong or risky.
2. **What changed:** the files, with short code excerpts.
3. **The concept:** the general idea behind the change, so you can recognize it in other projects.

The full plans are in `docs/specs/Spec-0NN-*.md`. To see the exact lines that changed in any file, run `git diff <file>` in the project folder, or open the Source Control tab in VS Code.

---

## Spec-015 · Safe releases: dev bot, pinned dependencies

### The problem
- Testing a change meant running it with the real bot, in real servers, against the real Turso database. One bad test could break things for 1.3k people or mess up their stored memories.
- `requirements.txt` had loose versions like `httpx>=0.27`. Every time Render rebuilt, it could install a newer library than the one you tested with. Most "it worked yesterday" bugs come from this.

### What changed
**`config.py` (new):** one place that decides which environment the bot is running in.

```python
DALET_ENV = (os.getenv("DALET_ENV") or "prod").strip().lower()
IS_DEV = DALET_ENV == "dev"

PROD_PREFIXES = ("d.", "D.")
DEV_PREFIXES = ("dd.", "DD.", "Dd.")
COMMAND_PREFIXES = DEV_PREFIXES if IS_DEV else PROD_PREFIXES

def get_discord_token():
    if IS_DEV:
        return os.getenv("DISCORD_TOKEN_DEV")
    return os.getenv("DISCORD_TOKEN")

def turso_enabled() -> bool:
    if IS_DEV:
        return os.getenv("DALET_DEV_USE_TURSO", "").strip() == "1"
    return True
```

Setting `DALET_ENV=dev` in your `.env` changes these things at once:
- The bot logs in as a **different bot** (`DISCORD_TOKEN_DEV`), so the real Dalet keeps running.
- It listens to `dd.` instead of `d.`, so if both bots are in the same server they don't both answer.
- Slash commands are synced only to `DEV_GUILD_ID` (`handlers/dalet_events_handlers.py`, `on_ready`). Syncing to a single server is instant. A global sync can take up to an hour to show up.
- **Turso is turned off.** Everything goes to a local file, `dalet_dev.db`. This was the dev-DB fix you found while testing: at first, memories in dev were going nowhere. Now `database/turso_client.py` swaps the Turso client for a local SQLite client that works the same way:

```python
if not config.turso_enabled():
    from libsql_client.sqlite3_utils import Sqlite3Client
    path = config.dev_db_path()
    _init_dev_schema(path)          # creates the same tables as sql/turso/*.sql
    cls._client = Sqlite3Client(path)
```

The rest of the code (`BaseRepository`, the repos) has no idea it's talking to a local file. It calls the same `execute()` method either way.

**`requirements.txt`:** every library is pinned with `==` to the exact version we tested (`httpx==0.29.0`, `discord.py==2.6.4`, ...). `pytest` moved to **`requirements-dev.txt`**, because the production bot doesn't need test tools. You already updated `ci.yml` to install the dev file.

### The concepts
- **Environment-based config:** the same code runs in different places (your PC, Render, CI). The *environment variables* decide how it behaves, not `if` checks spread all over the code. Keeping all of that in one module (`config.py`) means there's one file to read to understand it.
- **Separate dev and prod:** never test on production data. Big companies have whole "staging" copies. For a Discord bot, a second bot token plus a local database does the same job.
- **Pinned dependencies (reproducible builds):** `==` means "install exactly this". Upgrades become a deliberate choice that you test, not a surprise. Dependabot (the 76 alerts) will suggest upgrades as PRs, and CI tests them before you merge.

---

## Spec-016 · osu! API hardening: cooldowns, shared client, Retry-After

### The problem
- Anyone could spam `/recommend` or `d.skills`. Each run makes many osu! API calls and downloads beatmaps. One person could use up the bot's API quota for everyone.
- `osu_service.py` created a **new HTTP client for every request**, which means a new connection (TCP + TLS handshake) every time. That's slow and wasteful.
- When osu! answered **429 Too Many Requests**, the bot just failed. It ignored the `Retry-After` header, where the server says how long to wait.

### What changed
**`services/cooldowns.py` (new):** per-user cooldowns. The key detail is that slash and prefix commands share the **same bucket**, so you can't dodge the cooldown by alternating `/recent` and `d.rs`.

```python
BUCKET_SECONDS = {"osu_card": 5.0, "osu_heavy": 30.0}

def hit(self, user_id, bucket, now=None) -> float:
    key = (int(user_id), bucket)
    until = self._until.get(key, 0.0)
    if now < until:
        return until - now          # still on cooldown: return seconds left
    self._until[key] = now + BUCKET_SECONDS.get(bucket, 5.0)
    return 0.0                      # allowed
```

`OsuHandler.cog_check` (prefix) and `SlashCommands.interaction_check` (slash) call `hit()` before every osu! command. If the user is on cooldown, they get **one** notice (`should_notify`), not one per attempt. Slash notices are ephemeral ("only you can see this").

**`services/osu_service.py`:**
- A **token bucket** (`_RateLimiter`) caps the whole bot at about 60 osu! requests per minute, with bursts of up to 20:

```python
async def acquire(self):
    async with self._lock:
        while True:
            now = time.monotonic()
            self.tokens = min(self.capacity, self.tokens + (now - self.updated) * self.rate)
            self.updated = now
            if self.tokens >= 1:
                self.tokens -= 1
                return
            await asyncio.sleep((1 - self.tokens) / self.rate)
```

  Think of a bucket holding 20 coins. Each request spends one coin, and a new coin drips in every second. If the bucket is empty, you wait for the next coin.
- **One shared `httpx.AsyncClient`** (`self._http`), created once and closed on shutdown (`osu_service.close()` in `dalet_main.py`). It reuses connections.
- **429 handling:** wait for `Retry-After` seconds, or 1s, 2s, 4s if the header is missing. Retry up to 3 times, then give up with a clear `OsuRateLimitedError`.

### The concepts
- **Rate limiting vs cooldowns:** a cooldown limits *one user*, which keeps things fair. A rate limiter limits *the whole bot*, which keeps us inside the API's rules. You need both.
- **Token bucket:** the most common rate-limit algorithm. It allows short bursts but caps the average rate. Discord's own limits work this way.
- **Retry-After and exponential backoff:** when a server says "slow down", listen to it. If it doesn't say how long, wait twice as long on each retry (1, 2, 4...). Retrying right away just makes the ban longer. The login 429 from earlier today (Spec-022) is the same idea applied to Discord's login.
- **Connection reuse:** creating a client is expensive, and reusing one is nearly free. The same rule applies to database connections.

---

## Spec-017 · Per-server AI budget

### The problem
AI calls cost real money and quota. One very active server, or one user spamming Dalet, could burn the whole day's DeepSeek/Gemini quota for every other server.

### What changed
**`services/ai_budget.py` (new):** daily token limits per server (300k) and per user (40k), plus a cap of 8 AI replies per minute per channel. All of them can be changed with env vars, and `AI_UNLIMITED_SERVERS` skips the limits for servers you choose (like your own).

```python
def check(self, scope=None, count_channel_reply=False, now=None) -> str | None:
    if scope.server_id in self.unlimited_servers:
        return None
    if self.server_tokens.get(scope.server_id, 0) >= self.server_limit:
        return "server"
    if self.user_tokens.get(scope.user_id, 0) >= self.user_limit:
        return "user"
    ...
```

The interesting part is **how the budget knows which server and user a request belongs to**. `generate_reply` sits deep inside the NLP code and doesn't receive the Discord message. Instead of passing `server_id` through 10 functions, we use a **ContextVar**:

```python
_current_scope: ContextVar[AiScope] = ContextVar("dalet_ai_scope", default=AiScope())

def set_ai_scope(server_id=None, user_id=None, channel_id=None):
    _current_scope.set(AiScope(server_id, user_id, channel_id))
```

The chat handler and the command hooks call `set_ai_scope(...)` at the start. Any code that runs later for that message can call `get_ai_scope()`. `nlp/service.py` checks the budget before calling an LLM, and `nlp/telemetry.py` records the tokens used afterwards. The dashboard shows the top servers for the day.

### The concepts
- **Quotas per tenant:** each server is a "tenant" sharing the same resources. Any multi-tenant service needs per-tenant limits, or one noisy neighbor ruins it for everyone.
- **ContextVar:** like a global variable, except each async task gets its own copy. Two messages from two servers processed at the same time don't mix up their scopes. `asyncio.create_task` copies the current context, so background work is still counted for the right server.
- **Known limit:** the counters live in memory, so they reset when the bot restarts. That's fine for now. Saving them in the database is a possible next step.

---

## Spec-018 · Error alerts

### The problem
When something broke on Render, you only found out if you happened to read the logs, or if a user complained.

### What changed
**`services/alerts.py` (new):** a `logging.Handler`. Any `logger.error(...)` anywhere in the bot, plus a few important warnings (circuit breaker open, login 429), gets posted to a Discord channel through a **webhook** (`ALERT_WEBHOOK_URL`).

```python
def emit(self, record):
    try:
        if not self._should_consider(record):
            return
        send, repeats = self.admit(self._key(record))
        if not send:
            return
        self._enqueue(self._format(record, repeats))
    except Exception:
        pass  # logging must never crash the bot
```

Guards against alert spam:
- **Dedup:** the same error is sent at most once every 10 minutes. The next alert says "repeated N times".
- **Cap:** at most 30 alerts per hour.
- **Worker thread:** sending happens in the background, so a slow webhook never blocks the bot.

Also: slash-command errors now reach a global handler (`tree.on_error`), which shows the user a translated error message. Background loops (presence rotation, reminders) restart themselves after an error instead of dying silently. A startup summary (environment, DB, providers) is posted to the alerts channel on boot.

### The concepts
- **Observability:** you can't fix what you can't see. Alerts turn "a user told me it's broken" into "I knew before anyone noticed".
- **Plug into logging, don't replace it:** because this is a logging handler, none of the existing `logger.error` calls had to change. This is the same idea Sentry uses.
- **Webhooks:** a URL that accepts a POST and turns it into a Discord message. No bot connection is needed, so alerts still arrive even when the bot itself is in trouble.
- **Alert fatigue:** if alerts spam, people mute the channel and miss the real one. Dedup and caps are just as important as the alerts themselves.

**To do on Render:** set `ALERT_WEBHOOK_URL` (Channel settings → Integrations → Webhooks → copy URL).

---

## Spec-019 · Privacy controls

### The problem
Dalet logs messages and builds memories and personality profiles about users, including people who never used a command. Users couldn't see this data or delete it, and admins couldn't turn it off. Discord's Developer Policy requires honoring deletion requests, and this matters if you ever want the bot verified (needed past 100 servers).

### What changed
**`services/privacy_service.py` + `handlers/dalet_privacy.py` (new):**
- `/privacy me`: what Dalet stores about you (message count, memories, profile, osu! link).
- `/privacy forget`: deletes your rows from every table, after you confirm with a button. Can also unlink osu!.
- `/privacy optout` / `optin`: Dalet stops logging and remembering you.
- `/privacy server` (admins): turns memory off for the whole server.
- Every command has a `d.` version (AGENTS.md rule).

There is one gate that the chat logger and the memory service both check:

```python
async def can_store(self, user_id, server_id) -> bool:
    if user_id and await self.is_opted_out(user_id):
        return False
    if server_id and not await self.is_server_memory_enabled(server_id):
        return False
    return True
```

- **Retention:** messages older than 30 days (`MESSAGES_RETENTION_HOURS=720`) are deleted every hour. The old SQL TTL file was written for Postgres and never actually ran.
- `docs/PRIVACY_POLICY.md` now describes exactly what is stored and how to delete it.

### The concepts
- **Data minimization and retention:** only keep what you need, and only for as long as you need it. Old data you don't have can't leak.
- **One gate, checked everywhere:** the privacy rule lives in one function (`can_store`). If it were copied into every handler, one would eventually be forgotten.
- **Fail-open vs fail-closed:** if the privacy check itself errors, `can_store` currently allows storing (fail-open), so a DB hiccup doesn't break chat. A stricter bot would fail-closed. It's a trade-off worth knowing about.

---

## Spec-020 · Splitting nlp_service.py

### The problem
`services/nlp_service.py` was about 2,800 lines in one file: prompts, safety filters, tools, four LLM providers, routing and telemetry, all mixed together. Hard to read, hard to test, and every change risked breaking something unrelated.

### What changed
It's now a package, `services/nlp/`:

| File | What's in it |
|---|---|
| `service.py` | `NLPService`, assembled from the pieces below |
| `routing.py` | Which provider to use, failover, circuit breaker |
| `providers/deepseek.py`, `gemini.py`, `groq.py`, `openrouter.py` | One file per LLM API |
| `prompts.py`, `prompting.py` | The persona text, and how prompts are built |
| `safety.py` | Filters (blocked hosts, etc.) |
| `tools.py`, `tool_exec.py` | Tool definitions, and running them |
| `telemetry.py`, `text.py` | Token counting/usage, text helpers |

`NLPService` is built from **mixins**, small classes that each bring a group of methods:

```python
class NLPService(TelemetryMixin, TextMixin, PromptMixin, RoutingMixin, ToolExecMixin,
                 DeepSeekMixin, GeminiMixin, GroqMixin, OpenRouterMixin):
```

The old `services/nlp_service.py` is now a 5-line **shim** that re-exports everything, so all existing `from services.nlp_service import ...` lines keep working:

```python
from services.nlp import *  # noqa
from services.nlp import NLPService, _BLOCKED_HOSTNAMES
```

### The concepts
- **Refactoring without changing behavior:** the goal was to move code, not change it. The test suite passing before and after is what proves that.
- **Separation of concerns:** to fix a Gemini bug, you open `providers/gemini.py` and nothing else.
- **Shims for backwards compatibility:** move the code, but leave a signpost at the old address so nothing breaks. You can delete it later.

---

## Spec-021 · Docs and tests in sync

- `.env.example` now lists **every** env var the code reads (we checked against the code), with comments.
- `AGENTS.md`, `README.md`, `README_ES.md`, `/help` and `changelog_service.py` mention the new commands, following the AGENTS.md rule to keep them in sync.
- `docs/07_VARIABLES_ENVIRONMENT.md` explains the new variables.

**Concept:** docs that lie are worse than no docs. Updating them in the same change as the code is the only way they stay true.

---

## Extra: chat cooldown notices

### The problem
When a user talked to Dalet too much, she went quiet because of the rate limit. To the user, it looked like she was ignoring them or broken.

### What changed
`handlers/dalet_nlpchat.py`, `_notify_cooldown`: Dalet replies **once** per cooldown window with a short notice ("give me 30s"), and **the notice deletes itself after 10 seconds**.

```python
key = (message.guild.id, message.author.id)
if now < self._cooldown_notified.get(key, 0.0):
    return                                    # already told them this window
self._cooldown_notified[key] = now + max(seconds, 10.0)
await message.reply(t(f"chat.cooldown_{kind}", lang, wait=wait), delete_after=10)
```

**Why not an ephemeral message?** Discord only allows "only you can see this" messages as replies to **interactions** (slash commands, buttons). A normal chat message can't get one, so a self-deleting reply is the closest we can get.

There's also a small fix in the same file: the ✅ after "dalet recuerda que..." now only appears if the memory was **actually saved**. Before, it showed even when saving failed, which hid the dev-DB bug.

---

## Spec-023 · Easter eggs

### What changed
- **`data/easter_eggs.json`:** the jokes live in a data file, not in code. Adding one means editing JSON and restarting.
- **`handlers/dalet_eastereggs.py`:** one `on_message` listener. Messages are normalized (lowercase, extra spaces and `!?.¿¡` removed) and then looked up:

```python
def normalize(text):
    return " ".join((text or "").lower().split()).strip(" .!?¡¿")

def match_keyword(content):
    return _KEYWORDS.get(normalize(content))   # "Jai  Jelou!!" -> "jai jelou"
```

- Eggs are **not real commands**, so they never show up in `/help` or the slash command picker. The `on_command_error` handler stays silent for them.
- There's a 15s cooldown per user and 5s per channel, with no notice (the joke just doesn't repeat). `/eastereggs` lets admins turn them off per server.
- The AI chat skips messages that match a keyword, so Dalet doesn't answer twice.

### The concepts
- **Data-driven design:** behavior that changes often (jokes, phrases) goes in data. Logic that rarely changes stays in code.
- **Normalization:** clean up user input before comparing it, so small variations still match.

---

## The CI hang fix (from the rate-limit thread)

### The problem
On GitHub Actions, every test passed, and then the job **hung forever** without finishing.

### Why
`tests/conftest.py` had a cleanup hook (`pytest_sessionfinish`) that created a **new event loop** to run `await SQLiteManager.close()`. But the database connection and its `asyncio.Lock` belonged to the event loop of an **earlier test**, which had already been closed. Awaiting something tied to a dead loop waits forever.

### The fix
Don't use async at all at shutdown. Stop the aiosqlite worker thread directly and wait for it to exit:

```python
conn = getattr(SQLiteManager, "_connection", None)
if conn is not None:
    conn.stop()                      # tell aiosqlite's background thread to close and exit
    worker = getattr(conn, "_thread", None)
    if worker is not None and worker.is_alive():
        worker.join(timeout=5)       # wait at most 5s
```

The other thread also suggested adding `timeout-minutes: 10` to the job in `ci.yml` as a safety net, so a hang fails fast instead of burning hours. Check whether your `ci.yml` has it, because I can't edit that file from here.

### The concepts
- **Event loops:** asyncio runs everything on a loop. Locks, futures and connections are tied to the loop that created them. Mixing loops is one of the most common asyncio bugs ("attached to a different loop", or a silent hang like this one).
- **Threads behind async libraries:** `aiosqlite` is really a normal thread running sqlite3, with an async wrapper around it. A thread that's still running (and isn't a daemon thread) keeps the Python process alive. That's why the job never exited.
- **Timeouts as a safety net:** anything that can hang should have a timeout.

---

## How it all fits together

| Before today | After |
|---|---|
| Tests ran on the real bot and real data | Dev bot + local DB (`DALET_ENV=dev`) |
| Library versions could change on any deploy | Pinned versions, upgrades on purpose |
| One user could spam the osu! API or the AI | Cooldowns, a rate limiter, daily budgets |
| You found errors by reading logs | Alerts in a Discord channel |
| No way for users to see or delete their data | `/privacy`, opt-out, retention |
| A 2.8k-line file | A package with clear modules |
| CI could hang forever | Clean shutdown + timeout |

**What you need to do on Render (prod):** set `ALERT_WEBHOOK_URL`, and optionally `AI_UNLIMITED_SERVERS` (your own server IDs, comma-separated). Don't set `DALET_ENV` there, because it defaults to `prod`.

## Questions to check your understanding
1. Why does `d.rs` followed by `/recent` still hit the cooldown?
2. What would go wrong if dev mode still wrote to Turso?
3. Why do alerts get deduplicated, and what happens to the repeats?
4. Why does the chat cooldown notice delete itself instead of being "only you can see this"?
5. What does `Retry-After: 30` tell the bot to do?
