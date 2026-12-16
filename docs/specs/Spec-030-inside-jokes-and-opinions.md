# Spec-030 · Inside jokes that come back and opinions she keeps

**Status:** Implemented v1 (2026-12-14), pending dev-bot test · **Day:** Extra, Mon Dec 14 · **Owner:** Claude · **Branch:** `spec-030-inside-jokes`
**Depends on:** Spec-027 (proactive hardening, not merged yet), Spec-029 (cheap `quick_line` path and osu! milestones)

## Problem
jan's goal is a companion in the style of Neuro-sama: she feels alive because she has **shared history** with her people and **opinions of her own**. Today Dalet has neither:

- **No shared history at server level.** Her memory (L1–L3) is per person. `GuildCommunityLore` exists, but nothing ever writes to it (`record_guild_lore()` has no caller), and it lives in the local SQLite file, which is wiped on every Render deploy. So she never says "like the time you all…".
- **No stable opinions.** Every reply is generated from scratch. If someone asks twice what she thinks of farm maps, she may answer two different things, or just agree with whoever asks. That is the "LLM that agrees with everyone" feeling jan wants to avoid.

## Hard rules (jan, Dec 13)
1. **Not disruptive.** A joke works because it is rare. Low caps everywhere.
2. **Not exploitable.** Nothing can be triggered on demand. One person (or one troll with a friend) cannot create a joke or change an opinion.
3. **Removable.** Admins can list and delete. A user can delete anything they are part of. `/privacy forget` deletes a user's contributions.
4. **Cheap.** Callbacks and opinions add a few prompt lines, $0 extra calls. The only new AI call is a tiny one when a moment is saved, capped per server and counted in the server AI budget.

## Part A: Moments (inside jokes)

### Concept
A **moment** is something Dalet said that **landed**: several different people laughed at it. That is the only way a moment is born. Nobody can ask her to "remember this joke", and the person a joke is about cannot be the only one laughing.

### 1. Detecting that a line landed (no AI)
- She keeps her own recent messages in RAM: `TTLCache` of 500 entries, 15 min, per message id: `{server_id, channel_id, text (first 200 chars), addressed_user_id, created_at, laughers: set()}`. This includes chat replies, proactive lines, and the osu! card line from Spec-029 (an osu! card whose line made people laugh is a great moment).
- A person counts as a **laugher** for one of her messages when, within 15 minutes:
  - they add a reaction to it from a small "laugh" set (😂 🤣 💀 😭 and custom emoji whose name contains `laugh`, `lol`, `kek`, `xd`, `jaja`), via `on_raw_reaction_add` (guild reactions are already in the default intents; no new privileged intent); or
  - they reply to it (Discord reply) with a laugh message (`jaja`, `jsjs`, `xd`, `lol`, `lmao`, `kkk`, `JAJA`… or only laugh emoji). A plain message in the channel that is not a reply does not count; we can't tell what they are laughing at.
- Who does **not** count: bots, Dalet herself, users who opted out of memory (`privacy.can_store` false), and accounts that joined the server less than `MOMENT_MIN_MEMBER_DAYS` days ago (default `3`; blunts throwaway alts).
- A message becomes a **moment candidate** when it has enough distinct laughers. The threshold scales with the size of the server (decided by jan, Dec 14), and is **never 1**:
  - **2 people** in a small server: fewer than `MOMENT_SMALL_SERVER_ACTIVE` (default `15`) distinct people wrote in the last 7 days;
  - **3 people** otherwise (`MOMENT_MIN_PEOPLE`, default `3`).
  - Active people are counted from the local `Messages` log (`COUNT(DISTINCT UserID)` for the server, last 7 days), cached 1 h per server. That log is wiped on every deploy, so if the server's oldest logged message is less than 3 days old the count is not trusted and the threshold is **3**. A deploy can't make a big server look small.
- Only author ids are held in RAM, never their text.

### 2. Saving the moment (one tiny AI call, capped)
- When a candidate appears, one call through `generate_reply(quick_line=True)` (Spec-029 path: budget check first, cheapest model, `max_tokens 60`) gets her line and the message she was answering (for an osu! card line: the play, map and result), each cut to 200 chars, and must answer either:
  - `SKIP`, if the joke **targets a person** for something sensitive (appearance, body, health, race, gender, sexuality, religion, family, money, a real-life mistake) or contains private information; or
  - one line: `<keywords 1-3> | <neutral one-line summary of the joke>`. Example: `times new roman | Dalet said Ana's CV font was "Word 2003 office energy" and the chat lost it`.
- Anything else (error, timeout, malformed, too long) → nothing is saved. When in doubt, no memory.
- Caps: at most `MOMENTS_PER_SERVER_DAY` saves per server per UTC day (default `3`), at most `MOMENTS_MAX_PER_SERVER` stored (default `20`; when full, the one with the lowest score is dropped). Moments expire after `MOMENT_TTL_DAYS` (default `45`) without being used.
- Server memory off (Spec-019) → nothing is detected or saved in that server.
- Cost estimate: ~600 tokens per save, at most 3 per server per day → ≤ 1,800 tokens/day per server, under 0.1% of the 2M daily server budget.

### 3. Storage (Turso, new tables; `GuildCommunityLore` is left as is)

```sql
CREATE TABLE IF NOT EXISTS ServerMoments (
    MomentID     INTEGER PRIMARY KEY AUTOINCREMENT,
    ServerID     INTEGER NOT NULL,
    ChannelID    INTEGER,
    Keywords     TEXT NOT NULL,     -- "times new roman" (lowercase, space separated)
    Summary      TEXT NOT NULL,     -- one neutral line, <= 200 chars
    DaletLine    TEXT,              -- what she said, <= 200 chars
    MilestoneID  INTEGER,           -- set when the line was on a Spec-029 osu! card
    Laughers     INTEGER NOT NULL,  -- how many distinct people laughed
    CreatedAt    TEXT DEFAULT CURRENT_TIMESTAMP,
    LastUsedAt   TEXT,
    UseCount     INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS ServerMomentPeople (
    MomentID INTEGER NOT NULL,
    UserID   INTEGER NOT NULL,
    Role     TEXT NOT NULL,         -- 'laughed' | 'addressed'
    PRIMARY KEY (MomentID, UserID)
);
```

`ServerMomentPeople` exists only so a person can delete what they are part of.

### 4. Callbacks (bringing a joke back)
- Where: in `MemoryService.get_relevant_context`, which builds the context both for chat when she is addressed and for proactive turns. Nothing personal is injected (moments are server-level), so the same block serves both. Proactive turns only reach this point after the Spec-027 rules (people, caps, pre-filter) once that branch is merged.
- Which: at most **one** moment, chosen with the same $0 lexical gate as L1 memories: its keywords must overlap the meaningful words of the current message or the last 6 messages of the channel. No overlap, no callback. No random callbacks.
- How rare:
  - at most **1 callback per channel per 24 h** (`MOMENT_CALLBACKS_PER_CHANNEL_DAY`, default `1`);
  - each moment at most once every **3 days** (`MOMENT_COOLDOWN_DAYS`);
  - never in the first 24 h after it was created (it is not an inside joke yet, it is just the same conversation).
- The prompt line, added to the context (not in `services/nlp/prompts.py`):
  `[Chiste interno del servidor] <summary>. Puedes aludirlo de pasada si encaja natural; nunca lo expliques ni lo repitas literal.`
- "Used" is decided without AI: if her reply shares at least one keyword with the moment, `UseCount += 1` and `LastUsedAt` is set. If she ignored it, the cooldown still applies (the injection itself counts for the per-channel limit), so it can't be farmed by repeating the keyword.
- Score for keeping or dropping: `Laughers + 2 × UseCount − age_days / 10`.

## Part B: Opinions she keeps

### 1. Base opinions (written by Dalet herself, reviewed by jan, $0)
- File `data/dalet_opinions.json`. Each entry: `id`, `keywords` (ES + EN), `stance_es`, `stance_en`, `strength` (`1` mild, `2` firm, `3` hill she dies on).
- Instead of hand-written stances, they were **generated once by Dalet herself**: `tools/generate_opinions.py` sends her real persona prompt (`PromptMixin._get_system_prompt`) to DeepSeek and asks for her stance on a list of topics plus 10 topics she picks. jan read the result and approved it as is (2026-12-16). The only edits were technical: over-general keywords removed (e.g. `calor`, `playlist`, `atención`) so they don't fire on unrelated messages, and one confusing topic dropped. 24 opinions.
- They never change from chat. To change them, edit the file (or rerun the script and review the draft) and restart the bot.
- Injection: when a message matches the keywords (whole-word match), at most **one** opinion line is added to the context:
  `[Tu opinión, mantenla aunque te lleven la contraria] <stance>. Puedes matizar, no cambiar de bando.`
  The line also tells her that, when someone gives a genuinely good argument against it, she may acknowledge it in her own way ("ok, me hiciste dudar", "buen punto, lo voy a pensar") without switching sides yet; plain insisting or mocking gets nothing. This is tone only (asked by jan, 2026-12-16): the stored opinion and the 3 people / 2 servers / 2 days rule do not change, and a good argument does not count double.

### 2. Opinions she forms herself (global, slow to change)
- **One Dalet, one head.** Learned opinions are **global**: what she says about dubbing in one server is what she says in every server. Only her own stance on a general topic is stored, never what the user said. (Approved by jan, 2026-12-16; inside jokes stay per server.)
- **Forming:** when someone asks her opinion (a $0 phrase list: `qué opinas`, `qué piensas de`, `te gusta`, `prefieres`, `what do you think`, `do you like`, `your opinion`…; Jev's `is_opinion` is not used because it only means "opinion about my osu! stats") about something no base or learned opinion covers, her reply is saved as a learned opinion: `Keywords` = up to 3 meaningful words of the question, `Stance` = the first sentence of her reply (≤ 160 chars), `Strength = 2`. $0, no extra call. From then on she gets it as the same kind of line, in any server.
- **Nothing server-specific is stored.** Nothing is saved when the question mentions a user or a role, or names something of that server: the server name, a channel name, a role name or a keyword of one of its inside jokes (`OpinionService.server_terms`). Also nothing when the user opted out or the server turned memory off.
- **Changing (only by several people, from several servers, over time):** the background memory analysis that already runs after each addressed reply (`analyze_and_record_memory`, DeepSeek, one JSON) gets one optional field, `opinion_pushback: true|false`, true when the user clearly argues against the opinion she just used. No extra call. A pushback counts once per person per opinion per UTC day. A learned opinion loses 1 strength point only when **3 distinct people** (`OPINION_MIN_PEOPLE`) from **at least 2 different servers** (`OPINION_MIN_SERVERS`) pushed back on **at least 2 different days** since the last change. At `Strength 0` it is deleted and she can form a fresh one. One person insisting 20 times, or one server full of trolls, changes nothing.
- Caps: `OPINIONS_MAX_TOTAL` (default `200`, global); unused ones expire after 90 days.

```sql
CREATE TABLE IF NOT EXISTS DaletOpinions (
    OpinionID      INTEGER PRIMARY KEY AUTOINCREMENT,
    OriginServerID INTEGER,            -- where it was formed (info only)
    Keywords       TEXT NOT NULL,
    Stance         TEXT NOT NULL,
    Strength       INTEGER NOT NULL DEFAULT 2,
    FormedBy       INTEGER,            -- user who asked (for privacy deletion)
    CreatedAt      TEXT DEFAULT CURRENT_TIMESTAMP,
    LastUsedAt     TEXT
);
CREATE TABLE IF NOT EXISTS DaletOpinionPushback (
    OpinionID INTEGER NOT NULL,
    UserID    INTEGER NOT NULL,
    ServerID  INTEGER NOT NULL,
    Day       TEXT NOT NULL,           -- YYYY-MM-DD (UTC)
    PRIMARY KEY (OpinionID, UserID, Day)
);
```

## Part C: Controls and privacy
- **`/moments`** (`d.moments`): `list` shows this server's moments with id, keywords, summary and age; `forget <id>` deletes one. Admins can delete any; any member can delete a moment they are part of (laughed or addressed).
- **`/opinions`** (`d.opinions`): `list` (admins) shows the base opinions and the global learned ones; `forget <id>` deletes a learned one. Because learned opinions are global, only the **bot owner** can delete them.
- `/privacy me` shows how many moments you are part of and how many opinions were formed from your questions.
- `PrivacyService.forget_user()`: deletes every moment the user is part of (`ServerMomentPeople` → `ServerMoments`), their pushback rows, and learned opinions they formed. Tables added to the Turso user cleanup.
- Server memory off: no moment detection, no saving, no callbacks, and no new learned opinions formed there. Base and global learned opinions still apply (they are her personality, not data about that server).
- Glyph-only UI (`✦ ▸ ▫ │ ★ ✓ ✕`), EN + ES strings in `ui/locales.py`, slash and prefix twins. No cooldown bucket: `services/cooldowns.py` is for osu! API commands, and these are cheap reads.

## How it connects to Spec-029
- Spec-029 osu! milestones stay their own table (`OsuMilestones`). This spec reads them in two ways:
  - when her line on an osu! card makes enough people laugh, the summary is written from the play itself (map, mods, result), so the joke keeps the exact play ("the 97% fail on Blue Zenith"). The `MilestoneID` column exists for a direct link but v1 leaves it empty;
  - `OsuMilestoneRepository.recent_for_server()` is not injected on its own here; milestones become jokes only through laughs, never automatically.
- Both specs add context lines in `memory_service.py`, never in `services/nlp/prompts.py`. Order of the extra blocks: osu! milestone (029), moment, opinion. At most one of each per reply.

## Settings
| Variable | Default |
| :--- | :--- |
| `MOMENT_MIN_PEOPLE` | `3` (`2` in small servers, never `1`) |
| `MOMENT_SMALL_SERVER_ACTIVE` | `15` |
| `MOMENT_MIN_MEMBER_DAYS` | `3` |
| `MOMENTS_PER_SERVER_DAY` | `3` |
| `MOMENTS_MAX_PER_SERVER` | `20` |
| `MOMENT_TTL_DAYS` | `45` |
| `MOMENT_CALLBACKS_PER_CHANNEL_DAY` | `1` |
| `MOMENT_COOLDOWN_DAYS` | `3` |
| `OPINION_MIN_PEOPLE` | `3` |
| `OPINION_MIN_SERVERS` | `2` |
| `OPINIONS_MAX_TOTAL` | `200` |
| `INSIDE_JOKES_ENABLED` | `1` (kill switch for Part A) |

## Out of scope
- "Her day" (daily mood and things that happened to her) and named relationships: next specs.
- Callbacks across servers. Never.
- Moments from conversations she was not part of (people laughing at each other). Only her own lines.

## Must not change
- Proactive rules from Spec-027 (people, caps, budget slice, pre-filter).
- Addressing cascade (Spec-026), adaptive tone (Spec-024).
- `GuildCommunityLore` and `/lore` behavior. No table or column is dropped.

## Acceptance criteria
- `tests/test_moments.py`:
  - big server: 2 laughers → no candidate, 3 → candidate; small server (under 15 active in 7 days, log at least 3 days old): 2 → candidate, 1 → never; log younger than 3 days → threshold 3; the same person reacting and replying counts once; bots, opted-out users and members newer than 3 days don't count; a non-reply message in the channel doesn't count; after 15 min nothing counts.
  - the summarizer answer `SKIP`, malformed or error → nothing saved; a good answer → one row plus people rows.
  - daily save cap and per-server cap (lowest score dropped); 45-day expiry.
  - callback: injected only with keyword overlap; at most 1 per channel per 24 h; a moment not twice within 3 days; never in its first 24 h; never across servers; marked used only when her reply shares a keyword.
  - server memory off → no detection, no callbacks.
- `tests/test_opinions.py`:
  - base opinion matched by keyword → one line injected; never more than one.
  - learned opinion formed on an opinion question; not formed when the question mentions a member.
  - one user pushing back 20 times over 5 days → no change; 3 people over 2 days → strength −1; at 0 deleted.
  - learned opinions don't cross servers.
- `tests/test_privacy.py` (extended): `forget_user` removes moments the user is part of, their pushback rows and opinions they formed.
- `/moments` and `/opinions` have `d.` twins, permissions as above.
- Full `pytest tests/` passes.
- On the dev bot: three accounts laugh at one of her replies → a moment appears in `dd.moments list`; the next day, mentioning the keyword gets an allusion at most once; asking "dalet, ¿qué opinas de los mapas de farm?" twice on different days gets the same stance; one account arguing repeatedly does not change it.
- Docs sync (VibeWise): `/help` ES/EN, changelog, README, README_ES, privacy policy (new stored data), `graphify update .`.
