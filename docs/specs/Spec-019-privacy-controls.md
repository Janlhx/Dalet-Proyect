# Spec-019 · Privacy controls

**Status:** Implemented (2026-12-12), with notes below · **Day:** Thu Dec 17 · **Owner:** Claude

## Problem
`handlers/dalet_chatlogger.py` logs every non-command message in every server into `Messages`, and the memory system builds `UserMemories`, `UserPersonas` (L2/L3 profiles) and `PersonaInsights` about users, including people who never used a command. Users can't see or delete this, and server admins can't turn it off. This matters for trust and for Discord bot verification later (Developer Policy requires respecting user data deletion requests).

## Changes
1. **`/privacy me` (and `d.privacy`)**: ephemeral summary of what Dalet stores about the caller: message count, number of memory atoms, whether a persona profile exists, linked osu! account.
2. **`/privacy forget` (and `d.forget`)**: confirmation button, then delete the user's rows from `Messages`, `UserMemories`, `UserPersonas`, and any per-user references in insights/lore; clear caches. Keeps the osu! link unless the user also picks "unlink osu!".
3. **`/privacy optout`**: user-level flag; the chat logger and memory service skip opted-out users entirely (no logging, no memory extraction). Reversible with `/privacy optin`.
4. **Server toggle (admins, `Manage Server`)**: `/config memory on|off`. When off, the server's messages aren't logged and no memories are built there.
5. **Retention:** confirm `sql/08_Privacy_TTL.sql` is applied in Turso; make sure `Messages` older than the TTL are purged on a schedule.
6. **Policy:** update `docs/PRIVACY_POLICY.md` to match exactly what's stored, how long, and how to delete it.

## Acceptance criteria
- After `/privacy forget`, queries for that user id return nothing in the tables above (test with local SQLite).
- An opted-out user's messages are never written to `Messages`.
- Slash and prefix versions both exist; all strings in EN + ES.

## Implementation notes (deviations)
- The server toggle is `/privacy server <enabled>` (Manage Server) instead of `/config memory`, to keep all privacy commands in one group. Prefix: `d.privacy server on|off`.
- Message retention defaults to 30 days (`MESSAGES_RETENTION_HOURS=720`) instead of 48h, because `/lore` searches the local message log. The old `sql/08_Privacy_TTL.sql` was Postgres-only and never applied to SQLite/Turso; the purge now runs hourly from `ChatLogger`.
- `GuildCommunityLore` is per server, not per user, so `forget` doesn't touch it.
