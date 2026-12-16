# Spec-029 · osu! in her voice: a line on every card, milestones she remembers

**Status:** Implemented v1 (2026-12-14), pending dev-bot test · **Day:** Extra, Mon Dec 14 · **Owner:** Claude · **Branch:** `spec-029-osu-voice`

## Problem
osu! is the most used part of Dalet (73 linked accounts on Dec 13) and the way most people meet her. But almost every osu! interaction is a card where she says nothing:

- Only `/skills` and `/usercompare` end with a line of hers. `/recent` and `/top`, the two commands people run most, are plain tables.
- Her memory (L1 to L3) knows nothing about osu!. `OsuHistory` stores daily pp/rank snapshots, but she can't say "you finally passed that DT map" a week later, because nothing turns those numbers into something she remembers.
- The prefix side has 12 per-mode commands (`d.rs/rsm/rst/rsc`, `d.top/topm/topt/topc`, `d.op/opm/opt/opc`) for 3 actions. Every change to one of them is 4 places.

The goal (jan, Dec 13): osu! should feel like something she loves, not a separate tool. Money is tight, so every new AI call must be tiny, capped and optional.

## Design in one paragraph
Each `/recent` and `/top` card gets **one short line in her voice**. The card is sent at once; the line is added a moment later by editing the message, so the card is never slower than today. Only **notable** plays pay for an AI line (a new top play, a near-miss fail, a big pp play, an FC at high accuracy); the rest get a free line from a hand-written bank, or no line. When the play is one of **your own** (your linked account), notable moments are also saved as **osu! milestones** in a new Turso table. When you later talk to her, she may bring up one recent milestone, once, if it fits.

## 1. The line on `/recent` and `/top`

### Where
- `/recent`, `d.rs` (and `d.rp`, `d.rb`): one line about the play shown.
- `/top`, `d.top`: one line about the shape of the top 5 (all DT, farm maps, one huge outlier, very high accuracy...).
- Shown as the last field of the embed, the same style as the `/usercompare` verdict: name `✦ dalet` (`DaletAtoms.GLYPH_VERDICT`, no emoji), value `> *line*`. Max 140 characters.
- Same code path for slash and prefix (a shared helper), so parity is automatic.

### When it is an AI line, a free line, or nothing
`services/osu_voice.py` (new, pure logic, no Discord) classifies the play first. No AI involved:

| Signal (from data we already fetched) | Class |
| :--- | :--- |
| Pass that sits in the player's top 10 by pp (top play we already have in `/top`, or `pp >=` the cached #10 for `/recent`) | `notable` |
| Fail with completion ≥ 85% | `notable` (near-miss) |
| FC (0 misses) with accuracy ≥ 98% on a map ≥ 5★ | `notable` |
| Pass with ≥ 15 misses, or accuracy < 85% | `mild` |
| Anything else | `plain` |

- `notable` → AI line, if the caps below allow it. Otherwise a free line.
- `mild` → free line from the bank (ES + EN, ~15 lines per bucket in `data/osu_voice_lines.json`, editable like the easter egg JSON).
- `plain` → free line 1 time in 3, otherwise no line. A quiet card is fine; a line on every boring play gets old fast.
- `/top` → AI line only the first time we see that top 5 (key: user id + mode + id of the #1 score + sort). Otherwise the cached line.

### Cost controls
1. **Cheapest model, tiny prompt.** A new branch inside `NLPService.generate_reply` (`quick_line=True`) runs **after** the existing budget check (so `ai_budget` and the AGENTS.md rule still apply) and then skips everything expensive: no Jev classification, no tools, no memory, no persona bible. It sends a ~150-token system prompt (her voice in 4 lines) plus ~100 tokens of play facts, `max_tokens 50`, `temperature 0.9`, 4 s timeout. Model order: DeepSeek `deepseek-flash` first (it does not spend tokens reasoning), then Groq `GROQ_JUDGE_MODEL` (the Spec-026 judge model) as backup. Tokens are recorded with `_record_telemetry_delta`, so they count against the server and user budget like every other call.
   - Estimate: ~300 tokens per AI line. With DeepSeek prices from Spec-028 ($0.15–0.30 per 1M input), 1,000 AI lines ≈ 300k tokens ≈ **$0.05–0.10**.
2. **Daily caps, separate from chat** (in `services/ai_budget.py`, same in-memory counters + `AiUsageDaily` persistence as the Spec-028 image caps, new kinds `osu_user` / `osu_server`):
   - `AI_DAILY_OSU_LINES_PER_USER` (default `15`).
   - `AI_DAILY_OSU_LINES_PER_SERVER` (default `120`).
   - When a cap is hit, the play gets a free line. Nothing breaks, nothing is announced.
3. **Cache.** The line is cached by score id (24 h, `TTLCache`, max 2,000 entries). Asking for the same play again costs nothing and shows the same line.
4. **Fallback always.** Timeout, error, empty answer, an answer with an emoji or longer than 140 chars, or a budget block → free line. The card never waits and never fails because of the line.
5. **Kill switch:** `OSU_VOICE_ENABLED=0` turns lines off entirely (no AI, no free lines).

### The edit
- Prefix: `msg = await ctx.send(embed=...)`, then `await msg.edit(embed=with_line)`.
- Slash: `interaction.edit_original_response(embed=with_line)` (or the followup message we already send).
- If the edit fails (message deleted, permissions), it is ignored at debug level.
- The line generation runs in the same task after the send; no new background queue.

## 2. osu! milestones in her memory

### What counts as a milestone
Only for **your own linked Bancho account** (the same rule `_maybe_snapshot` already uses), and only from data the command already fetched (no extra osu! API calls).

| Kind | Detected in | Rule |
| :--- | :--- | :--- |
| `top_play` | `/top`, `/recent`, `d.rb` | A play in your top 5 by pp set in the last 7 days that we haven't saved before (dedupe by score id) |
| `pp_record` | same | A new #1 play (score id differs from the last saved `pp_record`) |
| `rank_jump` | `_maybe_snapshot` (`/op`, `/recent`, `/top`) | Global rank crosses a round mark (1M, 500k, 200k, 100k, 50k, 20k, 10k, 5k, 2k, 1k, 500, 100) compared with the cached rank in `OsuAccounts` |
| `pp_mark` | `_maybe_snapshot` | Total pp crosses a multiple of 1,000 |
| `near_miss` | `/recent` | Fail with completion ≥ 90% on a map ≥ 4★ |

- At most **one milestone per kind per user per day**, and at most **30 per user** kept (older ones deleted on insert).
- Milestones older than **60 days** are not shown to her and are cleaned up on insert.

### Storage
New Turso table, created with `CREATE TABLE IF NOT EXISTS` (no migration of existing tables):

```sql
CREATE TABLE IF NOT EXISTS OsuMilestones (
    MilestoneID INTEGER PRIMARY KEY AUTOINCREMENT,
    UserID      INTEGER NOT NULL,   -- Discord user
    ServerID    INTEGER,            -- server where it was seen (NULL in DMs)
    Mode        TEXT NOT NULL,      -- osu | taiko | fruits | mania
    Kind        TEXT NOT NULL,      -- top_play | pp_record | rank_jump | pp_mark | near_miss
    Value       REAL,               -- pp of the play, new rank, pp mark, or completion %
    Detail      TEXT NOT NULL,      -- one neutral line, see below
    ScoreID     INTEGER,            -- for dedupe of play-based kinds
    CreatedAt   TEXT DEFAULT CURRENT_TIMESTAMP,
    SurfacedAt  TEXT                -- last time it was injected into her context
);
CREATE INDEX IF NOT EXISTS idx_osumilestones_user ON OsuMilestones(UserID, CreatedAt DESC);
CREATE INDEX IF NOT EXISTS idx_osumilestones_server ON OsuMilestones(ServerID, CreatedAt DESC);
```

`Detail` is a short, factual, English line built from a template, not by an AI (free, and the same in every language): `"near_miss: failed Blue Zenith [FOUR DIMENSIONS] +DT at 97.4%"`, `"pp_record: new #1, 412pp on Freedom Dive [FOUR DIMENSIONS] +HD"`, `"rank_jump: global rank 9,842 (passed 10k)"`. The model translates it into her voice when she uses it.

**Why a new table and not `UserMemories` (L1):** L1 is capped at 20 atoms per user and gets consolidated into L3 by DeepSeek; osu! facts would push out personal memories, or be rewritten into vague summaries. A separate table keeps exact numbers, has its own cap, and is easy to read for Spec-030.

### Repository API (for this spec and for Spec-030)
`database/repositories/osu_milestone_repository.py`:
- `add(user_id, server_id, mode, kind, value, detail, score_id=None) -> bool` (applies dedupe, daily limit, 30-row cap).
- `recent_for_user(user_id, server_id, days=14, limit=3) -> list[dict]`
- `recent_for_server(server_id, days=14, limit=10) -> list[dict]` (for Spec-030 inside jokes: "X almost passed Blue Zenith again").
- `mark_surfaced(milestone_id)`
- `delete_user(user_id)`

Each dict: `{id, user_id, server_id, mode, kind, value, detail, created_at, surfaced_at}`.

### How she brings them up
In `MemoryService.get_relevant_context` (the chat path for direct mentions only, never proactive), after the L1–L3 block, add at most **one** line:

```
[osu! de <name>, reciente] near_miss: failed Blue Zenith [FOUR DIMENSIONS] +DT at 97.4% (hace 3 días). Puedes sacarlo si encaja; si no, ignóralo.
```

Rules:
- Only milestones of **the person talking**, from **the same server**, not yet surfaced, younger than 14 days.
- At most **one injected milestone per user per 24 h**, and each milestone is injected **once** (`SurfacedAt`). Exception: if the message is about osu! (existing `OSU_TRIGGER_KEYWORDS`), up to 3 recent ones may be included, surfaced or not, since the person brought it up.
- The line lives in `memory_service.py`, not in `services/nlp/prompts.py`, so it does not collide with Spec-030 prompt edits.

### Privacy
- Saved only if `privacy.can_store(user_id, server_id)` is true (Spec-019): users who opted out or servers with memory off get no milestones.
- `PrivacyService.forget_user()` deletes them (`OsuMilestones` added to `TURSO_USER_TABLES`).
- `/privacy me` shows how many milestones are stored.
- Milestones are only of the person's own account, never someone else's lookup (`d.rs someoneelse` comments on the play but saves nothing).

## 3. One prefix command per action
`d.rs`, `d.top` and `d.op` take the mode as an argument (they already do: `-mania`, `-taiko`, `-ctb`). The per-mode commands stop being separate functions:

- `d.rsm / d.rst / d.rsc` (and their aliases) become aliases of `d.rs`; `d.topm / d.topt / d.topc` of `d.top`; `d.opm / d.opt / d.opc` (and `d.mania`, `d.taiko`, `d.ctb`, `d.catch`) of `d.op`.
- A small map from the alias the user typed (`ctx.invoked_with`) to the default mode keeps them working exactly as today: `d.rsm` is still mania.
- `/help` and the READMEs list 3 commands with "add a mode: `d.rs mania`" instead of 12. Old names keep working forever, so nobody's habits break.
- Slash already has one `/recent`, `/top`, `/op` with a `mode` option. No slash change.
- Cooldown buckets (Spec-016) are unchanged: all of these already map to the shared `osu_card` bucket in `services/cooldowns.py`; the per-mode entries stay as harmless leftovers and a test checks the merged commands still hit `osu_card`.

## Out of scope (for later)
- Proactive osu! comments (she comments on a play nobody asked about). Needs the Spec-027 hardening merged first.
- A per-server switch for the line. The kill switch is global in v1; if a server complains we add `/osuvoice off`.
- Milestones for Akatsuki and Gatari accounts.

## Must not change
- Card layout above the new field, filters, pp calculations, cooldowns.
- `/skills` and `/usercompare` verdicts.
- Every slash command keeps its `d.` twin.
- No table or column is dropped.

## Acceptance criteria
- `tests/test_osu_voice.py`:
  - classification: a top-10 pass, a 92% fail and a 98% FC on 6★ are `notable`; a 20-miss pass is `mild`; a normal pass is `plain`.
  - an AI line is requested only for `notable`; with the user cap reached a free line is used and no provider is called.
  - the same score id twice calls the provider once (cache).
  - timeout, error, emoji or >140 chars → free line; the embed is still sent.
  - `OSU_VOICE_ENABLED=0` → no field added, no call.
  - `quick_line=True` skips Jev and tools and is blocked when `ai_budget.check()` blocks.
- `tests/test_osu_milestones.py`:
  - each kind is detected from sample data; dedupe by score id; one per kind per day; cap 30; 60-day cleanup.
  - nothing saved for someone else's username, for opted-out users, or for servers with memory off.
  - `forget_user` deletes them.
  - context injection: one line max, same server only, marked surfaced, not repeated within 24 h; osu! messages get up to 3.
  - never injected in proactive turns.
- `tests/test_osu_aliases.py`: `d.rsm`, `d.topt`, `d.opc` (and `d.mania`) resolve to the merged command with the right default mode and share its cooldown bucket.
- Full `pytest tests/` passes.
- On the dev bot: `dd.rs` shows the card at once and the line appears a second later; a near-miss fail of your own account gets an AI line and shows up in chat when you next @ her ("dd" prefix, `DALET_ENV=dev`); `dd.rsm` still shows mania.
- Docs sync (VibeWise): `/help` ES/EN, changelog, README, README_ES, `graphify update .`.
