# Spec-015 · Safe releases

**Status:** Implemented (2026-12-12) · **Day:** Sun Dec 13 · **Owner:** Claude (code) + jan (GitHub/Discord/Render settings)

## Problem
Every push to `main` deploys to Render and reaches ~1.3k users. Several dependencies in `requirements.txt` are unpinned (`google-genai`, `libsql-client`, `httpx`, `psutil`, `pytz`, `aiosqlite`, `matplotlib`, `numpy`, `rosu-pp-py`, `typesafe-sdk`), so a new upstream release can break CI or production without any code change. There is no separate bot for testing; UI changes (e.g. the six `/op` commits on Dec 3) are tested live.

## Changes
### Code (Claude)
1. Pin every package in `requirements.txt` to the version currently installed on Render (`pip freeze` from the working environment). Move `pytest` and `pytest-asyncio` to `requirements-dev.txt`; CI installs both files.
2. Add environment selection in `dalet_main.py`:
   - `DALET_ENV=dev|prod` (default `prod`).
   - In dev: use `DISCORD_TOKEN_DEV`, prefix `dd.` instead of `d.`, sync slash commands only to `DEV_GUILD_ID` (instant, no global sync), and skip writes to the production Turso DB (use local SQLite only).
   - Log the active environment at startup.
3. Add `.env.dev.example` with the dev variables.

### Settings (jan, ~15 min each)
1. Discord Developer Portal: create a second application "Dalet Dev", invite it to a private test server, put its token in `.env` as `DISCORD_TOKEN_DEV`.
2. GitHub: branch protection on `main` (require PR, require the `Dalet CI / test` check to pass, no force push).
3. Render: confirm auto-deploy is from `main` only.
4. Delete the stale `Refactor-Bugfixes` branch if nothing in it is needed (last touched Sep 2026).

## Acceptance criteria
- `pip install -r requirements.txt` on a clean venv installs exact versions only.
- `DALET_ENV=dev python dalet_main.py` starts the dev bot on the test server with `dd.` prefix and doesn't touch Turso.
- A push directly to `main` is rejected by GitHub; a PR with failing tests can't be merged.

## Out of scope
Docker image, staging environment on Render.

## Implementation notes
- `config.py` holds the environment switch; `DALET_ENV=dev` also uses `dalet_dev.db`. Dev prefixes are `dd.` / `DD.` / `Dd.`.
- Versions were pinned to the latest releases on Dec 12, 2026. If Render had older versions of the previously unpinned packages, check `pip freeze` on Render once and adjust.
