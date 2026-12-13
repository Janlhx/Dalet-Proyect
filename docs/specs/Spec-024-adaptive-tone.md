# Spec-024 · Adaptive tone with a stable core

**Status:** Implemented v1 (2026-12-13) · **Day:** Extra, Sun Dec 13 · **Owner:** Claude · **Approved by:** jan (without `/tone`)

## Problem
Dalet was meant to adjust her tone to each person, server and moment without losing her dry, sarcastic core. In practice the adaptation felt random, she repeated herself, and old jokes leaked into new conversations. The sarcasm works with friends but can read as rude to strangers in new servers.

## Root causes (before this spec)
1. **Repeated "paciencia" line was not the AI.** `handlers/dalet_nlpchat.py` answered a message sent twice within 10 s with one of 3 hardcoded Spanish lines picked at random, so 1 in 3 times it repeated, and always in Spanish.
2. **Old context leaked.** L0 was the last 6 to 10 channel messages with no time limit and no timestamps. L1 facts were injected when they shared a single word of 3+ letters with the new message.
3. **Style lessons were global.** `get_recent_persona_insights(limit=3)` returned the 3 newest lessons from any user in any server, for everyone.
4. **Per-person calibration was usually missing.** L3 was injected at most once every 10 minutes per user.
5. **No sense of familiarity.** The only adaptive signal was the per-message mood.

## Changes
1. **Tone dial** (`services/persona/tone.py`): familiarity `new` / `regular` / `close` from the user's message count and active days in this server (`UserRepository.get_user_server_activity`, cached 5 min; an L3 that mentions banter promotes `regular` to `close`). Level = familiarity (1..3) nudged by mood (banter +1, frustrated/serious −1), clamped 0..3. Injected as a short `[TONE DIAL]` block in the user prompt for direct mentions only.
2. **Always-on calibration:** the user's L3 profile travels inside the tone block on every reply (labelled "use it for tone, don't bring it up"). The 10-minute cooldown now applies only to facts (L2, L1).
3. **Scoped lessons:** `PersonaInsights` gets a `ServerID` column (auto-migrated). `get_scoped_persona_insights(user_id, server_id)` returns this user's lessons first, then this server's, then the system seeds (`UserID = 0`); never another server's; skips lessons older than 30 days and near-duplicates. Pruning keeps 30 lessons per server and drops ones older than 30 days.
4. **Fresh context:** `get_channel_messages` returns timestamps. L0 drops messages older than 30 minutes; if nothing recent is left it keeps 2 and labels them as old. L1 needs 2+ shared keywords (3+ for memories older than 60 days) unless the user asks about their memory.
5. **No repeats:** the chat cog remembers Dalet's last 8 replies per channel. A near-identical reply (same first 4 words or ≥75% similar) is dropped in proactive mode and regenerated once with a "don't repeat" hint on mentions. The duplicate-message notice moved to `ui/locales.py` (`chat.repeat_1..3`, EN + ES) and never repeats the last one used in the channel.
6. **Prompt:** core persona gains a short "TONE DIAL" rule and new examples of warm-dry replies to newcomers (EN + ES).

No new commands, so no `/help` or slash/prefix parity changes. English stays the default reply language.

## Acceptance criteria
- A brand-new user gets dry, playful replies with no personal jabs; a `close` user still gets full sarcasm.
- A lesson learned in server A never appears in server B's prompt.
- Messages older than 30 minutes don't appear as current chat context.
- The same canned or generated line is not sent twice in a row in a channel.
- `tests/test_adaptive_tone.py` and the existing suite pass.

## Out of scope
- Manual tone settings per server (`/tone`) or per user. Can come later if the automatic dial isn't enough.
