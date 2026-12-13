# Spec-017 · Per-server AI budget and chat throttling

**Status:** Implemented (2026-12-12), with notes below · **Day:** Tue Dec 15 · **Owner:** Claude

## Problem
LLM telemetry (`NLPService.telemetry`, `data/ai_telemetry.json`) is tracked per provider only. Nothing stops one very active server (or one user in proactive mode) from consuming most of the daily token budget for everyone.

## Changes
1. **Usage tracking per server and per user:** record prompt + completion tokens per `server_id` and `user_id` per day (new table `AiUsageDaily(server_id, user_id, day, prompt_tokens, completion_tokens, requests)`, batched like the existing log flushing).
2. **Limits (env-configurable defaults):**
   - `AI_DAILY_TOKENS_PER_SERVER` (e.g. 200k)
   - `AI_DAILY_TOKENS_PER_USER` (e.g. 30k)
   - `AI_REPLIES_PER_CHANNEL_PER_MINUTE` (e.g. 6) for chat and proactive replies
3. **Enforcement point:** a single `check_budget(server_id, user_id, channel_id)` call before `generate_reply` (and before `/resumir`, `/skills` verdict). When over budget: proactive mode goes silent; direct mentions get one short in-character "I'm tired, come back later" line (localized), no LLM call.
4. **Owner override:** servers listed in `AI_UNLIMITED_SERVERS` skip limits (your home server).
5. **Dashboard:** add a "Top servers by tokens today" table.

## Acceptance criteria
- With a tiny limit in tests, the next call is refused without hitting any provider.
- Usage resets at 00:00 UTC.
- Dashboard shows per-server usage.

## Out of scope
Paid tiers / premium servers.

## Implementation notes (deviations)
- Usage counters live in memory (`services/ai_budget.py`), not in an `AiUsageDaily` table, so they reset when the bot restarts as well as at 00:00 UTC. Persisting them is a follow-up if restarts become a loophole.
- The dashboard gets the data through `/api/telemetry` (`ai.top_servers_today`); the HTML table in `ui/templates/dashboard.html` is still to do.
- Default per-channel limit is 8 replies/minute.
- Persistence (2026-12-13): counters are persisted to Turso table `AiUsageDaily` (Day, Kind, EntityID, Tokens, Requests) every 60 s with an additive UPSERT; today's totals are loaded at startup before the first flush; 30 days of history kept. Limits: 250k tokens/user/day (global), 2M/server/day. This replaces the in-memory-only note above. The dashboard now renders `top_servers_today` and `top_users_today` tables; `PrivacyService.forget_user()` deletes the user's `AiUsageDaily` rows.
