# Spec-016 · osu! API hardening

**Status:** Implemented (2026-12-12) · **Day:** Mon Dec 14 · **Owner:** Claude
**Coordinate with:** the "Find why Dalet got rate limited" thread, which flagged these same gaps. Check its findings before editing `services/osu_service.py`.

## Problem
- osu! commands (`/recent`, `/top`, `/skills`, `/map`, `/recommend`, `/op`, `/compare` and their `d.` equivalents) have no per-user cooldown. One user spamming them burns the shared osu! API quota for every server.
- `services/osu_service.py` opens a new `httpx.AsyncClient` per request (lines ~169, 206, 303, 364, 506, 516): no connection reuse, extra TLS handshakes.
- `_request` doesn't handle HTTP 429 or honor `Retry-After`.

## Changes
1. **Shared client:** one `httpx.AsyncClient` created in `OsuService.__init__`/`start()` with sane timeouts and connection limits, closed on bot shutdown.
2. **429 handling in `_request`:** on 429, read `Retry-After` (fallback: exponential backoff 1s → 2s → 4s, max 3 tries), log a warning with the endpoint, then raise a typed `OsuRateLimited` error the commands turn into a friendly localized message.
3. **Global throttle:** an `asyncio.Semaphore` + simple token bucket capping requests/minute to stay under osu!'s documented limit (verify the current limit in the osu! API docs before setting it).
4. **Per-user cooldowns:** a shared decorator/helper applied to both slash and prefix osu! commands (parity rule). Starting values: 1 use / 5s for cards, 1 / 30s for `/skills` and `/recommend` (heavy). Cooldown message localized via `ui/locales.py`.

## Acceptance criteria
- Running `/recent` 10 times in 5 seconds triggers a cooldown message after the first call, in the user's language.
- A mocked 429 with `Retry-After: 2` waits ~2s and retries; after 3 failures the user gets a clean error, not a traceback.
- Only one `httpx.AsyncClient` exists for osu! during runtime.
- New tests in `tests/test_osu_service_auth.py` (or a new `test_osu_rate_limits.py`) cover 429 + Retry-After and cooldown behavior.
