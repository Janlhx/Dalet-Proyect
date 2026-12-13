# Spec-018 · Error alerts and slash-command error handling

**Status:** Implemented (2026-12-12) · **Day:** Wed Dec 16 · **Owner:** Claude (code) + jan (create alert channel/webhook)

## Problem
- Failures are only visible in `dalet.log` / Render logs. The Nov 11 run had Gemini failing to initialise (`'NoneType' object has no attribute 'Client'`, i.e. the `google.genai` import failed), a crash in the `rotate_presence` task, and repeated Turso timeouts, all unnoticed.
- `handlers/dalet_events_handlers.py` has `on_command_error` for prefix commands, but there is no handler for slash command errors (`bot.tree.on_error`), so slash failures can leave users with "The application did not respond".

## Changes
1. **Alert sink:** a logging handler that forwards `ERROR`+ records to a private Discord channel via webhook (`ALERT_WEBHOOK_URL`). Deduplicate identical errors within 10 minutes and include a count; cap at N alerts/hour.
2. **Slash error handler:** `bot.tree.on_error` that logs with traceback, replies with a localized friendly message (ephemeral), and handles cooldown/permission errors like the prefix handler does.
3. **Background tasks:** wrap `rotate_presence` and other `tasks.loop` jobs with `@task.error` handlers so one exception doesn't kill the loop silently.
4. **Startup health summary:** after `on_ready`, post one alert listing which providers initialised (DeepSeek/Gemini/Groq/OpenRouter), DB mode (Turso or local fallback) and osu! auth status. Fix the Gemini import failure found in the log.
5. **Circuit breaker events:** alert when a provider's breaker opens and when it recovers.

## Acceptance criteria
- Raising an exception inside a slash command gives the user a clean message and sends one alert to the webhook.
- 50 identical errors in a minute produce one alert with a count, not 50.
- Startup posts a health summary; Gemini shows as healthy when the key is set.

## jan
Create a private `#dalet-alerts` channel and a webhook; put the URL in `.env` / Render as `ALERT_WEBHOOK_URL`.
