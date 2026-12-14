# Spec-027 · Proactive mode hardening

**Status:** Implemented v1 (2026-12-14) · **Day:** Extra, Mon Dec 14 · **Owner:** Claude · **Branch:** `spec-027-proactive-hardening`

## Problem
Proactive mode is opt-in: an admin enables a channel with `/proactive` or `d.proactive add`. Before this spec, the flow in `handlers/dalet_nlpchat.py` was: every non-bot message increments a per-channel counter (`_should_respond`); after at least 6 messages and a 45 s cooldown, on a "meaningful" message, a 30% chance rising to a guaranteed intervention at 20 messages; skip messages that mention other bots; a token-bucket rate limit with lower priority; then a full LLM call that answers with a line, an emoji reaction (180 s cooldown) or `[PASS]`.

Gaps:

| # | Gap | Effect |
| :--- | :--- | :--- |
| a | The counter counts **messages**, not people | One user alone can force an intervention by typing 6 to 20 messages. |
| b | No cap and no pre-check | Every `[PASS]` costs a full LLM call (thousands of tokens). Proactive mode could drain the server's 2M tokens/day budget, and then mentions stop working. |
| c | Cost charged to the wrong owner | `set_ai_scope` used the author of the triggering message, so a person who just said something in chat paid for a reply they never asked for. |
| d | Admin commands | `d.proactive debug` and `d.proactive list` had no admin check, and `debug` echoed the exception text to Discord. |
| e | State leak | A new channel's state started from the **global** `self.last_reply_time`, so speaking in channel A put channel B in cooldown. `debug` also showed the global counter, not the channel's. |

## Changes
The decision rules moved to a new module, `services/proactive.py` (`ProactiveGate`), which never talks to Discord or an AI provider, so it can be tested without a bot. `DaletNLPChat` keeps the per-channel state in its `proactive_channels` TTLCache and calls the gate. The old constants are re-exported from `handlers/dalet_nlpchat.py`.

The cascade, from cheapest to most expensive (`DaletNLPChat._maybe_proactive`):

1. In-memory rules (`ProactiveGate.observe`): cooldown, threshold, meaningful message, distinct people, hourly line cap, random roll.
2. Proactive budget slice (`ai_budget.check()` with a proactive scope).
3. Existing rate limit with `priority="proactive"`.
4. One-letter pre-filter (cheap judge).
5. The full LLM call (`generate_response`, unchanged prompt).

### 1. Count people, not messages
- Per channel, the state keeps `authors`: a deque of `(timestamp, author_id)` (no text). An intervention is only considered when at least `PROACTIVE_MIN_AUTHORS` (default 2) distinct humans wrote in the last `PROACTIVE_ACTIVE_WINDOW_SEC` (default 600) seconds. Bots never reach this code (`on_message` returns early for bots).
- Each author counts at most `MIN_MESSAGES_BETWEEN_REPLIES // 2` (= 3) messages toward the threshold (`effective_count`). With the default threshold of 6 this already needs two people; the time window makes sure both are part of the current conversation. The raw message count still drives the probability ramp up to the guaranteed intervention at 20.
- After a `[PASS]` (or any skip that consumed an evaluation) the channel keeps half the threshold as `carry`, as before.

### 2. Own budget slice, charged to the server
- `AiScope` has a new field `proactive`. `set_proactive_scope(server_id, channel_id)` sets a scope **without a user**. A proactive turn (pre-filter, main call and the background memory analysis it starts) is charged to the server only, never to the person who wrote the message.
- `AiBudget.record()` adds proactive usage to `server_tokens` (it is still part of the server total) and also to `proactive_tokens`.
- `PROACTIVE_BUDGET_SHARE` (default `0.2`): proactive mode may use at most 20% of `AI_DAILY_TOKENS_PER_SERVER` (400,000 tokens with the default 2M). When the slice is used up, `check()` returns `"proactive"` only for proactive scopes: proactive mode stops silently for the rest of the UTC day and mentions keep the remaining 80%. Servers in `AI_UNLIMITED_SERVERS`, `AI_DAILY_TOKENS_PER_SERVER=0` or a share of `0` mean no own cap.
- Persistence: the existing `AiUsageDaily` table gets a new `Kind = 'proactive'` row per server (`EntityID` = server id). `load()` reads it at startup, so the slice survives restarts and deploys. No schema change. `/privacy forget` is unaffected: these rows hold no user data.

### 3. Hourly caps per channel (decided by jan: per hour, not per day)
- `PROACTIVE_MAX_MESSAGES_PER_CHANNEL_HOUR` (default 6) spoken lines and `PROACTIVE_MAX_REACTIONS_PER_CHANNEL_HOUR` (default 12) reactions, counted over a **rolling 60-minute window** (a deque of timestamps per channel).
- Line cap reached: the evaluation is skipped before any AI call (`reason=cap`), and a line generated while the cap was hit by a concurrent turn is dropped. Reaction cap reached: the model is not offered reactions (`allow_reactions=False`).
- In memory only: a restart resets them, which at worst allows one extra hour. The persistent daily brake is the 20% budget slice.
- Why hourly: a lively hour does not mute her for the rest of the day; as soon as her oldest intervention leaves the window she can speak again.

### 4. Cheap pre-filter
- Before the full call, `run_prefilter()` asks `NLPService.judge_short` (Spec-026, Groq `GROQ_JUDGE_MODEL`, then DeepSeek; `max_tokens=3`, 3 s timeout, `temperature 0`):
  > This is a group chat on Discord. Dalet is a witty member of the chat who was not addressed. Recent messages: ... Would a witty friend naturally chime in right now? Answer Y or N.
- Context: the last 6 messages of the channel, read from Discord history at that moment (not stored), each trimmed to 160 characters, mentions replaced with `@user`. No personal memories, no persona prompt.
- Only a clear `Y` runs the full call. `N`, empty, error, timeout or budget exhausted: skip silently (`reason=prefilter_N`, with the same short pause as a `[PASS]`).
- Its tokens go through `_record_telemetry_delta`, so they are counted in the proactive slice.

### 5. Fixes
- `d.proactive debug` and `d.proactive list` require administrator, like `add`, `remove` and `clear`. `debug` and the other subcommands log the exception with `exc_info` and send a generic error, never the exception text.
- New channels start with `last_reply_time = 0` (`new_channel_state()`), not the global value.
- `debug` now shows this channel's state: effective threshold, active people, last intervention, lines and reactions in the last hour, channel rate-limit tokens (fixed to match the real bucket: 15 tokens, 1 every 3 s) and the remaining proactive budget of the server.
- Slash parity: `/proactive enabled:true` and `d.proactive add` both answer with the same localized line (EN + ES, `admin.proactive_limits`) describing the limits. No new slash subcommand: debug and list stay prefix-only admin tools, as before.

### 6. Observability
- One INFO line per decision that passed the cheap rules: `[PROACTIVE] skip reason=few_authors|cap|budget|ratelimit|other_bot|prefilter_N channel=<id>`, `[PROACTIVE] pass`, `[PROACTIVE] spoke`, `[PROACTIVE] reacted`. Per-message skips (`cooldown`, `few_messages`, `not_meaningful`, `chance`) go to DEBUG so the log is not flooded. `few_authors` and `cap` consume the evaluation (short pause) so they are not logged on every message.
- Dashboard: `/api/telemetry` gains `proactive` (`evaluated`, `prefilter_yes`, `prefilter_no`, `spoke`, `reacted`, `passed`, `skipped` by reason, `tokens`, `budget_share`, `limits`). The Overview page shows a "Proactive today" table. Counters are in memory and reset at 00:00 UTC or on restart; `tokens` comes from the persisted budget.

### 7. Settings
All new settings are env vars with defaults, documented in `.env.example` and `docs/07_VARIABLES_ENVIRONMENT.md`:

| Variable | Default |
| :--- | :--- |
| `PROACTIVE_MIN_AUTHORS` | `2` |
| `PROACTIVE_ACTIVE_WINDOW_SEC` | `600` |
| `PROACTIVE_BUDGET_SHARE` | `0.2` |
| `PROACTIVE_MAX_MESSAGES_PER_CHANNEL_HOUR` | `6` |
| `PROACTIVE_MAX_REACTIONS_PER_CHANNEL_HOUR` | `12` |

## Acceptance criteria
- [x] One author with 30 meaningful messages never triggers an intervention; two authors can.
- [x] A second author who wrote outside the active window does not count.
- [x] 6 lines within an hour block the 7th; once the oldest leaves the 60-minute window, she can speak again. Same for 12 reactions.
- [x] When the proactive share is used up, proactive turns are blocked while a mention in the same server is still allowed; the slice survives a restart (`AiUsageDaily` `Kind = 'proactive'`).
- [x] Proactive tokens are not charged to the user (`user_tokens` stays empty; pre-filter runs with no user in scope).
- [x] Pre-filter `N` → no main call; `Y` → main call; error or empty → no call. Budget exhausted → neither the pre-filter nor the main call runs.
- [x] `d.proactive debug` and `d.proactive list` require administrator; `debug` never sends exception text.
- [x] A new channel does not inherit the global `last_reply_time`.
- [x] One INFO line per decision; the dashboard exposes the "Proactive today" block.
- [x] `pytest tests/ -v` green; tests in `tests/test_proactive_hardening.py`.

## Known trade-offs
- Hourly caps and dashboard counters are in memory (lost on restart). The budget slice is the persistent brake.
- Reading 6 messages of history costs one Discord API call, but only after every cheap rule, the budget and the rate limit passed.
- The memory analysis that runs after a proactive line is also charged to the proactive slice (it is part of the cost of that turn).
- Author IDs (no text) stay in RAM for at most the active window; they are not written anywhere.
