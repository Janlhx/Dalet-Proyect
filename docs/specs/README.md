# Dalet specs: scale-readiness week (Dec 13–19, 2026)

These specs continue the existing `Spec-NNN` numbering used in commit messages (last one: Spec-014).
Goal of the week: put best practices in place before Dalet grows to more servers.

| Spec | Title | Day | Depends on |
|------|-------|-----|------------|
| [Spec-015](Spec-015-safe-releases.md) | Safe releases: pinned deps, dev bot, protected main | Sun 13 | — |
| [Spec-016](Spec-016-osu-api-hardening.md) | osu! API hardening: cooldowns, shared client, Retry-After | Mon 14 | 015 |
| [Spec-017](Spec-017-ai-budget-per-server.md) | Per-server AI budget and chat throttling | Tue 15 | 015 |
| [Spec-018](Spec-018-error-alerts.md) | Error alerts and slash-command error handling | Wed 16 | 015 |
| [Spec-019](Spec-019-privacy-controls.md) | Privacy controls: user data view/delete, server memory toggle | Thu 17 | 015 |
| [Spec-020](Spec-020-split-nlp-service.md) | Split `services/nlp_service.py` into modules | Fri 18 | 015, 017 |
| [Spec-021](Spec-021-docs-and-tests-sync.md) | Docs, env example and test sync | Sat 19 | all |
| [Spec-022](Spec-022-login-rate-limit.md) | Login rate-limit recovery (429 at startup) | Hotfix, Sat 12 | — |
| [Spec-023](Spec-023-easter-eggs.md) | Easter egg commands and keywords | Extra, Sat 12 | 015 |
| [Spec-024](Spec-024-adaptive-tone.md) | Adaptive tone with a stable core | Extra, Sun 13 | 019, 020 |
| [Spec-025](Spec-025-dashboard-redesign.md) | Dashboard redesign: real health data, service history, server budgets | Extra, Sun 13 | 017, 020 |
| [Spec-026](Spec-026-focus-cleanup.md) | Focus cleanup: her voice on join, lighter moderation, no reminders or /say, command telemetry | Extra, Sun 13 | 018, 019, 025 |
| [Spec-028](Spec-028-image-vision.md) | She sees images: cheap DeepSeek vision only when addressed, with daily caps | Extra, Mon 14 | 017, 019, 026 |
| [Spec-029](Spec-029-osu-in-her-voice.md) | osu! in her voice: a line on /recent and /top, milestones she remembers, one prefix command per action | Extra, Mon 14 | 016, 017, 019, 026 |
| [Spec-032](Spec-032-osu-replay-coach.md) | osu! replay coach and achievements: API achievements first (/achievements), replay lab (phase 0), coach later | Extra, Wed 16 | 016, 017, 019, 029 |
| [Spec-030](Spec-030-inside-jokes-and-opinions.md) | Inside jokes that come back (moments) and opinions she keeps, not trainable by one person | Extra, Mon 14 | 019, 027, 029 |
| [Spec-031](Spec-031-kofi-supporters.md) | Ko-fi supporter membership: Supporter role is the source of truth, x2 caps from a separate pool, free limits untouched | Extra, Wed 16 | 017, 019, 028 |
| [Spec-034](Spec-034-code-health.md) | Code health: ruff + LF, one shared path per osu! command, smaller files, persistent telemetry, dashboard v2, final polish | Thu 17 | 015, 020, 025, 033 |


## How we work each spec
1. Branch per spec: `spec-0NN-short-name`.
2. Claude writes the change in the local folder; jan reviews the diff.
3. Run `pytest tests/ -v` locally, then test on the dev bot (Spec-015).
4. Commit as `type(scope): summary (Spec-0NN)`, push the branch, merge to `main` only when CI is green.
5. Update `services/changelog_service.py` and `/help` when user-facing behavior changes (AGENTS.md rule).

## House rules that apply to every spec (from AGENTS.md)
- No colorful emojis in embeds/buttons/replies; use glyphs from `ui/atoms.py`.
- Every slash command change has a matching `d.` prefix command change.
- User-facing text goes through `ui/locales.py` (EN + ES).
