# Spec-026 · Focus cleanup: her personality is the core

**Status:** Implemented v1 (2026-12-13) · **Day:** Extra, Sun Dec 13 · **Owner:** Claude · **Branch:** `spec-026-focus-cleanup`

## Problem
Dalet grew sideways. Next to the part that makes her different (a member of the chat with her own voice, a memory of the people she talks to, and osu!), she picked up features that compete for maintenance time and money without adding to that identity: reminders, `/say`, and a moderation suite with bans and paid image scanning.

jan decided the core of the project is her personality. The data from Turso on Dec 13 agrees:

| Signal | Value |
| :--- | :--- |
| Users with stored memories (`COUNT(DISTINCT UserID)` in `UserMemories`) | 66 |
| Linked osu! accounts (`OsuAccounts`) | 73 |
| Servers with `ModerationConfig` | 3 of 27 |
| Reminders (`Reminders`) | 0 |

People talk to her and link osu!. Almost nobody uses moderation, and nobody uses reminders. Gemini Vision image scanning was the most expensive moderation piece and jan could no longer pay for it. Bans were the part of moderation jan didn't like.

There was also no way to know which commands are used: `AnalyticsRepository.log_command()` existed but was never called.

## Changes
1. **Join message in her voice.** `on_guild_join` sends a presentation written as Dalet herself (`build_join_embed` in `handlers/dalet_events_handlers.py`): who she is, how to talk to her (mention or reply, no commands), osu!, what admins can do (`/proactive` off by default, `/language`, `/lock`) and the privacy commands. English by default; the "Cambiar a Español" button now also rewrites the same message in Spanish. The channel-picking logic, thumbnail and footer pattern are unchanged. The rotating presence mixes her voice ("the chat, pretending not to read it") with osu! hints.
2. **Moderation trimmed and frozen.**
   - Kept: anti-flood with timeout, regex filters (adult links, scams, CSAM), cross-channel spam, channel exemptions.
   - Removed: the ban action (`/mod setup` and `/mod action` accept only `notify | timeout`; a stored `action = "ban"` or `auto_ban_on_illegal = 1` acts as `timeout`; `_apply_action` has no ban branch). Gemini Vision image scanning, the SHA-256 image blacklist (`_scan_image`, `_parse_vision_response`, `prewarm_blacklist`, `extract_image_urls`, the caches, the `images` module in `/mod toggle` / `/mod ignore` / `/mod status`) and the image-hash methods in `AdminRepository`.
   - No migration: `ModImageHashes` and the `ScanImages` / `AutoBanOnIllegal` columns stay, unused. Old `images` exemptions are ignored and hidden.
   - `AGENTS.md`: moderation is frozen (bug fixes only).
3. **Reminders removed.** `handlers/dalet_reminders.py`, `database/repositories/reminder_repository.py`, `tests/test_reminders.py`, the `/help` category (EN + ES), the `/privacy me` row and its locale strings, the commands list in the chat prompts, README / README_ES. The `Reminders` table stays (no destructive migration).
4. **`/say` and `d.say` removed**, with their help, README and test entries.
5. **Command telemetry.** New `services/command_telemetry.py`:
   - `on_app_command_completion` and `on_command_completion` log a success; the Spec-018 error handlers log a failure (`Success = 0`). Check failures (cooldowns, locked channels, missing permissions) are not counted as failures.
   - Names are stored as `/name` for slash and `d.name` for prefix commands (canonical name, not the alias typed).
   - Fire-and-forget: the write runs in its own `asyncio` task (kept in a module-level set so it isn't garbage-collected) and swallows its own errors.
   - Privacy: if `privacy.can_store()` is false (user opted out or server memory off), the row is written with `UserID = 0` and `UserName = NULL`.
   - Dashboard: `/api/telemetry` gains `commands` (`days`, `total`, `failed`, `top[]` with `name`, `uses`, `users`, `failed`), read straight from the local SQLite file of the current environment. The Overview page shows a "Top commands, last 7 days" table.
6. **Docs sync.** `/help` (EN + ES) now starts with the chat category and moves moderation to "Extras"; changelog entry; README and README_ES lead with her personality, list moderation as an extra, and drop reminders, `/say` and the `Ban Members` permission; privacy policy and terms no longer mention reminders.
7. **When Dalet answers.** See the section below.

## 7. When Dalet answers

### Problem
`DaletNLPChat.on_message` treated a message as "for Dalet" when `bot.user.mentioned_in(message)` was true or when `"dalet"` (or the server custom name) appeared anywhere in the lowercased text. That had four bugs:
- She answered when people talked **about** her ("dalet is broken again"), spending budget and interrupting.
- Substrings matched: "daleth" triggered her, and a short or common custom name triggered her constantly.
- `discord.Member.mentioned_in()` returns `True` for `@everyone` / `@here`, so every announcement triggered her.
- There was no way for a server to say "only when you @ her".

### Design: a cascade
Cheap deterministic rules first, a cheap AI judge only for what is left. When in doubt she stays silent: a missed reply costs nothing (the person can @ her), a wrong reply is disruptive and costs money. The pure logic lives in `services/persona/addressing.py` (`decide()` returns `yes | no | ambiguous`).

1. **Always yes:** a real user mention of the bot (`message.mentions` contains her, or `<@id>` / `<@!id>` in the text; not `@everyone`, not role mentions), or a reply to one of her messages (`message.reference.resolved`, or the bot's message cache; no extra API call).
2. **`@everyone` / `@here` without a real mention:** no.
3. **Vocative position:** the text is tokenized (mentions, custom emoji, URLs and emoji removed; case and accents folded; punctuation kept only to look at commas and `?`). The name must be a **whole word**: `dalet` always, plus the server custom name or nickname when it has at least 3 letters (multi-word names match as a sequence). It is a yes only when the name is clearly vocative:
   - **at the start:** the first word, or the second word when the first is not in the grammatical list below ("oye dalet", "jaja dalet");
   - **at the end:** only with a comma right before it (", dalet", ", dalet!") or a `?` right after it ("¿verdad dalet?", "right dalet?");
   - **never** when the word right before the name is in a small closed grammatical list (prepositions, articles, conjunctions, clitic pronouns), Spanish and English: `a, al, con, de, del, para, por, sobre, sin, contra, hacia, la, el, le, lo, que, y, o, to, with, about, of, for, from, at, by, the, and, or, like, than`. "le pregunté a dalet?", "hablé con dalet", "the bot dalet" go to the judge.
4. **Name present but not vocative:** ambiguous. This covers the name in the middle, the name at the end without a comma or `?`, the name after a grammatical word, and every case during an ongoing conversation. `NLPService.judge_short()` (`services/nlp/judge.py`) asks the cheapest healthy provider (Groq `qwen/qwen3.8-27b`, configurable with `GROQ_JUDGE_MODEL`, then DeepSeek) a one-letter question ("A: to her, B: about her"), `temperature 0`, `max_tokens 3`, 3 s timeout. If Dalet replied to this same user in this same channel in the last 120 s, the prompt adds one line, "Context: Dalet was just talking with this user." (`recently_talking=True`); recent conversation is a hint for the judge, no longer an automatic yes. The judge checks `ai_budget.check()` first and its tokens are recorded through `_record_telemetry_delta`, so it counts against the server and user budget. Error, timeout, budget exhausted or any answer other than a bare `A`: no. The verdict is cached per message id.
5. **No name:** no. Proactive mode is separate and unchanged; a message that only talks about her can still get a proactive reply in a proactive channel.

**Known trade-off:** "dalet is broken again" is a yes by rule 3 (name is the first word). The judge is not consulted for clear vocatives, on purpose: it keeps the common case free and fast.

**Production adjustment (Dec 13).** The first version said yes when the name was among the first 2 or last 2 words, and yes for the name anywhere if Dalet had answered the same user in the last 120 s. In production three messages that talked about her got a reply without reaching the judge: "ayer le hice algunas cosas a dalet" (last word), "estuve haciendo unas cosas con dalet ayer" (second to last) and "chau hola sabias qaue a dalet ayer si" (context rule). In Spanish and English the name often closes a sentence about someone ("a dalet", "con dalet", "to dalet"), so the end position alone is not a vocative signal, and the context rule was too generous. The rules above replace both.

### Mention-only mode
`/reactive` now takes `mode`: `all` (default, the cascade), `mention` (only rule 1: `@Dalet` or replies to her) or `off` (as before). Prefix twin: `d.reactive all|mention|off|status` (`on` stays as an alias of `all`). Admin only. `/channelstatus` and `d.cs` show the mode.

Storage: new nullable column `Servers.ReplyMode`, added with a guarded `ALTER TABLE ... ADD COLUMN` after `PRAGMA table_info` (same pattern as `Servers.Language`); nothing is dropped. `IsReactive` keeps working: `off` writes `IsReactive = 0`, a `NULL` mode reads as `all`. The value is cached in RAM with the other server settings (`UserRepository._get_cached`, 5 min, invalidated on write). The `Servers` table lives only in Turso; the local SQLite file has no server settings, so there is no SQLite path to migrate.

### Acceptance criteria
- `tests/test_addressing.py`: "dalet, qué opinas", "oye dalet que haces", "¿verdad dalet?", "ok, dalet", "jaja dalet" are yes; "le pregunté a dalet", "hablé con dalet ayer", "the bot dalet", "le pregunté a dalet ayer y no sabía" and the three production messages are ambiguous; with a recent reply the judge is still called and its prompt carries the context line; "dalet está rota otra vez" is yes (documented trade-off); "daleth" is no; an `@everyone` announcement is no; a reply to her message is yes; custom names match only as whole words and are ignored under 3 letters; `mention` mode ignores the name; a failing, slow or empty judge returns no; the judge is not called when the budget is exhausted.
- Full `pytest tests/` passes.
- On the dev bot: `dd.reactive mention` then "dalet, hola" gets no answer and "@Dalet hola" does; `dd.reactive all` then "le pregunté a dalet ayer" usually gets no answer and "dalet, hola" does; an `@everyone` message gets no answer.

## Must not change
- Anti-flood thresholds, regex patterns and channel exemptions.
- Every remaining slash command keeps its `d.` twin.
- No table or column is dropped.

## Acceptance criteria
- Full `pytest tests/` suite passes, with no skipped tests added.
- `python -c "import dalet_main"` and the import of every module in `handlers/` work.
- No code reference to reminders, `/say`, `_scan_image`, Gemini or a ban action in moderation.
- A completed command writes exactly one `CommandUsage` row (`tests/test_command_telemetry.py`); opted-out users are stored without identity; a failing write never reaches the command.
- On the dev bot: inviting Dalet to a test server posts the new presentation; the Spanish button rewrites it in Spanish; `/mod action` offers only `notify` and `timeout`; running a few commands makes them appear on the dashboard.
