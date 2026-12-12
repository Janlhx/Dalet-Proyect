# Spec-022: Login rate-limit recovery (429 at startup)

**Status:** in review · **Day:** hotfix, Sat 12 · **Depends on:** —

## Why
On 2026-12-12 Dalet stayed offline for hours: every startup failed right after
`logging in using static token` with `Rate Limit 429`, even after a fresh manual deploy.
discord.py already retries Discord's own 429s (JSON with `retry_after`), so a 429 that
reaches `main()` during login is almost always a Cloudflare block on the outgoing IP
(error 1015). On Render that IP is shared with other apps, so the block can come from
someone else. The old loop retried every 5 minutes forever, logged nothing useful, and
never reset its counter.

## Change (`dalet_main.py`, login/retry loop only)
- New `_login_429_wait(e, attempt)` helper:
  - Logs status type, `Retry-After`, `CF-Ray` and the first 200 chars of the body.
  - Cloudflare/IP block (HTML, `1015`, or no `X-RateLimit-Scope` header): wait 15, 30, then 60 min (cap), plus 0–20% jitter.
  - Real Discord 429: wait `Retry-After` (or 60 s × attempt, max 5 min), plus jitter.
- `retry_count` resets when the failure happens after the bot had logged in, so only consecutive failures count toward the "stop after 5 errors" rule.

## Out of scope
- Retrying only the login without rebuilding services (bigger refactor; touches the bot construction that Spec-015 edits).
- Moving off a shared IP (hosting decision, see thread notes).

## Test
1. `python -m py_compile dalet_main.py` and `pytest tests/ -v`.
2. On Render while blocked: the log line now shows `[Cloudflare/IP bloqueada]`, the body and a ~15 min wait.
3. Normal startup still logs in and `on_ready` runs.
