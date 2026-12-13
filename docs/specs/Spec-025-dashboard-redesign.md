# Spec-025 · Dashboard redesign (ops console + Dalet's room)

**Status:** Implemented v1 (2026-12-13) · **Day:** Extra, Sun Dec 13 · **Owner:** Claude
**Direction:** jan picked a mix of "A. Ops console" (structure, honest status) and "B. Dalet's room" (her header, day summary and conversation feed).

## Problem
The dashboard looked generic and "AI-made": six decorative accent colors, monospace on every label, hype labels, the same card shape everywhere, and Chart.js loaded unpinned from a CDN. Some data was misleading: when the bot isn't running, `dashboard_service.py` fell back to a block that hardcoded every provider as `"healthy": True`. There was no history (a Groq 429 an hour ago left no trace) and the per-server AI usage from Spec-017 wasn't shown.

## Changes
1. **Real or unknown, never invented.** The fallback block now reports `healthy: None` and `avg_latency_ms: None`, and `/api/telemetry` adds `ai.live` so the page can say "Dalet is not connected" instead of showing green pills.
2. **Service history** (`services/health_history.py`): in-memory 30-minute buckets for Discord, Turso and each AI provider (worst state in the bucket wins), plus tokens per hour from the cumulative counters. A background task started in `DashboardService.register_bot` samples every 60 s, so history exists even when nobody has the page open. Lost on restart, by design (no new tables).
3. **New fields in `/api/telemetry`** (only additions, nothing renamed): `env`, `status[]` (state, detail, 48-bucket history), `tokens_per_hour[]`, `ai.today` (from `ai_budget.today_totals()`), `discord.name`, `discord.avatar_url`, and `server` + `reply` (first 140 chars) on `recent_interactions`.
4. **Layout:** sidebar (Overview, AI usage, Feedback, Memory & data, System) that becomes a top bar on phones. Overview: day summary sentence, service strips, KPIs, tokens per hour, AI usage by server, latest conversations.
5. **Visual system:** grayscale surfaces; pink only for Dalet herself; green / amber / red only for status, always paired with a word. IBM Plex Sans + IBM Plex Mono (numbers only). English labels, plain words.
6. **No chart library.** 24 bars are plain `<span>`s with a percentage height. Chart.js and the jsDelivr script are gone.
7. **Split files:** `ui/templates/dashboard.html` (markup), `ui/static/dashboard.css`, `ui/static/dashboard.js`. `get_dashboard_html()` inlines the CSS and JS when serving, so Flask needs no new static route.
8. **Access key:** same `localStorage` key and `?key=` support; `window.prompt` replaced by a `<dialog>` with a password field.

## Must not change
- Auth on every `/api/*` endpoint, the `DASHBOARD_SECRET` / `DALET_DEV_MODE` rules and `tests/test_web_security.py` (unchanged, still passes).
- Existing `/api/telemetry` fields keep their names and types (only `healthy`/`avg_latency_ms` in the offline fallback change from fake values to `null`).

## Acceptance criteria
- A provider in cooldown shows "degraded" with seconds left, an amber dot and amber bucket.
- Server table sorted by budget used; Throttled / Near limit / OK / No limit as words.
- Works at 390 px wide; no console errors; all user text escaped before it reaches `innerHTML`.
- `tests/test_dashboard_telemetry.py` and the full suite pass.

## Notes
- The conversation feed holds the last 30 replies in RAM only (as the trigger text already did), behind the dashboard key, cleared on restart.
- Credits: IBM Plex (SIL OFL 1.1, loaded from Google Fonts). Uptime-strip idea from Uptime Kuma (MIT); pattern only, no code copied.
