# Spec-023 · Easter egg commands

**Status:** Implemented v1 (2026-12-12) · **Day:** Extra, Sat Dec 12 · **Owner:** Claude

## Problem
Friends asked for small hidden jokes, like other bots reacting to "owo", but with Dalet's own humor instead of a copy. They should be fun without spamming channels or getting in the way of the AI chat.

## Changes
1. **Data file `data/easter_eggs.json`**: two sections. `commands` are prefix commands (`d.ol` in prod, `dd.ol` in dev) with aliases; `keywords` fire when the whole message is exactly that phrase (case and accents ignored). Each entry picks a random reply from its list. Edit the file and restart to add more.
2. **Cog `handlers/dalet_eastereggs.py`**: one `on_message` listener handles both kinds. Eggs are not registered as real commands, so they never appear in `/help` and `on_command_error` stays silent for them.
3. **Anti-spam:** 15 s per user and 5 s per channel, silent (no cooldown notice, the joke just doesn't repeat).
4. **Server toggle:** `/eastereggs <enabled>` (Manage Server), prefix `d.eastereggs on|off` (hidden). Stored in table `ServerEasterEggs`; on by default.
5. **AI chat:** `dalet_nlpchat` ignores messages that match a keyword egg, so Dalet doesn't answer twice.

## First eggs
- `d.ol` / `d.jelou` and the keyword "jai jelou" → **JAI JELOU**
- `d.silencio` / `d.shh` and the keyword "dalet di algo" → **Iba a decir algo pero mejor hago silencio**

## Acceptance criteria
- Eggs reply once, respect cooldowns and the server toggle, and don't show in `/help`.
- Unknown `d.` words still behave as before (silent CommandNotFound).
- `tests/test_eastereggs.py` passes.

## Notes
- No slash versions of the eggs on purpose (they'd show in the command picker and stop being hidden). The toggle has both slash and prefix, per AGENTS.md.
