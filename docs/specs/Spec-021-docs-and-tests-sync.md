# Spec-021 · Docs, env example and test sync

**Status:** Implemented (2026-12-12) · **Day:** Sat Dec 19 · **Owner:** Claude

## Problem
- `AGENTS.md` references files that don't exist anymore: `bot.py` (now `dalet_main.py`), `database/connection.py`, `dalet_memory.db` (now `dalet_local.db`).
- `.env.example` lists only 8 variables, but the code reads ~26, including `DEEPSEEK_API_KEY`, `GROQ_API_KEY`, `OWNER_ID`, `AI_ROUTING_MODE`, model overrides, `TYPESAFE_API_KEY`, and duplicate Turso names (`TURSO_DATABASE_URL`/`TURSO_URL`/`LIBSQL_URL`, `TURSO_AUTH_TOKEN`/`TURSO_TOKEN`/`LIBSQL_AUTH_TOKEN`).
- README badges/claims should match reality (e.g. model names).

## Changes
1. Update `AGENTS.md` architecture section to the real file names and add the new rules from this week (branch + CI, dev bot, cooldown helper, budget check, privacy opt-out).
2. Rewrite `.env.example` with every variable, grouped and commented, marking required vs optional; pick one canonical name for Turso URL/token and keep the others as deprecated fallbacks.
3. Update `docs/07_VARIABLES_ENVIRONMENT.md`, `README.md`, `README_ES.md`, `/help` and `services/changelog_service.py` for Specs 015–020.
4. Tests: make sure each spec added tests; run the full suite and fix anything flaky.
5. Regenerate the graphify output if jan still uses it.

## Acceptance criteria
- Every `os.getenv` name in the code appears in `.env.example`.
- No doc references a missing file.
- CI green on `main`.
