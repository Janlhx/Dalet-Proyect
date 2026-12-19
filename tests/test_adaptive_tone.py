"""Spec-024: dial de tono adaptativo y anti-repetición."""

from services.persona.tone import (
    FAMILIARITY_CLOSE,
    FAMILIARITY_NEW,
    FAMILIARITY_REGULAR,
    RecentReplies,
    build_tone_block,
    classify_familiarity,
    compute_tone,
    is_too_similar,
    pick_non_repeating,
)


def test_familiarity_levels():
    assert classify_familiarity(3, 1) == FAMILIARITY_NEW
    assert classify_familiarity(80, 5) == FAMILIARITY_REGULAR
    assert classify_familiarity(900, 30) == FAMILIARITY_CLOSE
    # muchos mensajes en un solo día no alcanzan para "regular"
    assert classify_familiarity(400, 1) == FAMILIARITY_NEW


def test_l3_profile_promotes_one_level_at_most():
    assert classify_familiarity(80, 5, "Le gusta el sarcasmo pesado") == FAMILIARITY_CLOSE
    # un perfil L3 hace que deje de ser desconocido, pero nunca salta directo a cercano
    assert classify_familiarity(3, 1, "le gusta el banter") == FAMILIARITY_REGULAR
    assert classify_familiarity(3, 1, "") == FAMILIARITY_NEW


def test_dial_mood_nudges_and_clamps():
    assert compute_tone(FAMILIARITY_NEW, "casual").level == 1
    assert compute_tone(FAMILIARITY_NEW, "serious").level == 0
    assert compute_tone(FAMILIARITY_CLOSE, "banter").level == 3
    assert compute_tone(FAMILIARITY_REGULAR, "frustrated").level == 1


def test_stranger_prompt_forbids_personal_jabs():
    block = build_tone_block(compute_tone(FAMILIARITY_NEW), "en")
    assert "not at the person" in block
    assert "[TONE DIAL]" in block


def test_tone_block_spanish_and_calibration():
    block = build_tone_block(compute_tone(FAMILIARITY_CLOSE), "es", calibration="le encanta el humor seco")
    assert "[DIAL DE TONO]" in block and "le encanta el humor seco" in block


def test_similarity_detects_near_repeats():
    prev = ["¿crees que por repetirlo te voy a contestar más rápido? paciencia."]
    assert is_too_similar("crees que por repetirlo te voy a contestar mas rapido? paciencia", prev)
    assert is_too_similar("crees que por repetirlo voy a ir más rápido", prev)  # misma apertura
    assert not is_too_similar("ya te leí, una vez basta.", prev)


def test_similarity_ignores_reaction_tags():
    assert not is_too_similar("[REACTION: 💀]", ["[REACTION: 😆]"])


def test_recent_replies_is_bounded():
    rr = RecentReplies(per_channel=2)
    for r in ("a", "b", "c"):
        rr.add(1, r)
    assert list(rr.get(1)) == ["b", "c"]


def test_pick_non_repeating_never_repeats_last():
    opts = ["uno", "dos", "tres"]
    for _ in range(20):
        assert pick_non_repeating(opts, "dos") != "dos"


# --- Integración con MemoryService y prompts ---------------------------------------------

from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, MagicMock

import pytest

from services.memory_service import MemoryService, _filter_fresh_history


def _ts(minutes_ago: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%d %H:%M:%S")


def test_fresh_history_drops_old_messages():
    records = [  # del más nuevo al más viejo, como los devuelve el repositorio
        {"content": "buffer", "timestamp": None},
        {"content": "hace 5 min", "timestamp": _ts(5)},
        {"content": "el chiste de 5+10", "timestamp": _ts(180)},
    ]
    fresh, stale_only = _filter_fresh_history(records, 30 * 60, 2)
    assert [r["content"] for r in fresh] == ["buffer", "hace 5 min"]
    assert stale_only is False


def test_fresh_history_keeps_two_labelled_when_all_old():
    records = [{"content": f"m{i}", "timestamp": _ts(120 + i)} for i in range(5)]
    fresh, stale_only = _filter_fresh_history(records, 30 * 60, 2)
    assert [r["content"] for r in fresh] == ["m0", "m1"]
    assert stale_only is True


@pytest.mark.asyncio
async def test_old_joke_not_in_context_and_stale_note_when_quiet():
    repo = MagicMock()
    repo.get_channel_messages = AsyncMock(
        return_value=[
            {"user_id": 1, "username": "jan", "content": "cuánto es 5+10", "timestamp": _ts(240)},
        ]
    )
    service = MemoryService(repo)
    ctx = await service.get_relevant_context(10, 1, "hola dalet", check_user_memory=False, user_name="jan")
    assert "más de 30 min" in ctx  # se marca como viejo


@pytest.mark.asyncio
async def test_single_shared_word_no_longer_injects_memory():
    repo = MagicMock()
    repo.get_channel_messages = AsyncMock(return_value=[])
    repo.get_user_persona = AsyncMock(return_value=None)
    repo.get_all_user_memories = AsyncMock(
        return_value=[
            {
                "topic": "gustos",
                "user_message": "me encanta la pizza",
                "dalet_thought": "Le encanta la pizza.",
                "content": "Le encanta la pizza.",
                "timestamp": _ts(10),
            },
        ]
    )
    service = MemoryService(repo)
    ctx = await service.get_relevant_context(10, 1, "alguien quiere pizza?", check_user_memory=True, user_name="jan")
    assert "Le encanta la pizza" not in ctx
    ctx = await service.get_relevant_context(
        10, 1, "me encanta la pizza hawaiana", check_user_memory=True, user_name="jan"
    )
    assert "Le encanta la pizza" in ctx


@pytest.mark.asyncio
async def test_get_tone_profile_uses_server_activity_and_l3():
    repo = MagicMock()
    repo.get_user_persona = AsyncMock(return_value={"persona_l3": "Le gusta el banter pesado."})
    repo.get_user_server_activity = AsyncMock(return_value={"total_messages": 120, "days_active": 6})
    familiarity, calibration = await MemoryService(repo).get_tone_profile(1, 55)
    repo.get_user_server_activity.assert_awaited_once_with(1, 55)
    assert familiarity == FAMILIARITY_CLOSE
    assert "banter" in calibration


@pytest.mark.asyncio
async def test_get_tone_profile_defaults_to_new_on_db_error():
    repo = MagicMock()
    repo.get_user_persona = AsyncMock(return_value=None)
    repo.get_user_server_activity = AsyncMock(side_effect=RuntimeError("db down"))
    familiarity, _ = await MemoryService(repo).get_tone_profile(1, 55)
    assert familiarity == FAMILIARITY_NEW


def test_prompt_includes_tone_dial_and_avoid_lines():
    from services.nlp.prompting import PromptMixin

    prompt = PromptMixin()._format_user_prompt_with_context(
        "hola",
        "ctx",
        "jan",
        language="en",
        familiarity=FAMILIARITY_NEW,
        user_mood="casual",
        tone_calibration="likes dry humor",
        avoid_lines=["saying it again won't make me answer faster."],
    )
    assert "[TONE DIAL]" in prompt and "not at the person" in prompt
    assert "likes dry humor" in prompt
    assert "[DON'T REPEAT YOURSELF]" in prompt


def test_prompt_without_familiarity_has_no_dial():
    from services.nlp.prompting import PromptMixin

    prompt = PromptMixin()._format_user_prompt_with_context("hola", "ctx", "jan", language="en")
    assert "[TONE DIAL]" not in prompt


def test_repeat_notice_strings_exist_in_both_languages():
    from ui.locales import t

    for lang in ("en", "es"):
        lines = {t(f"chat.repeat_{i}", lang) for i in (1, 2, 3)}
        assert len(lines) == 3 and not any(line.startswith("chat.") for line in lines)
    assert t("chat.repeat_2", "en") != t("chat.repeat_2", "es")


@pytest.mark.asyncio
async def test_scoped_insights_never_cross_servers():
    """La consulta real (SQLite en memoria): lecciones del usuario > del server > semillas; nunca de otro server."""
    import sqlite3

    from database.repositories.user_repository import UserRepository

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE PersonaInsights (InsightID INTEGER PRIMARY KEY AUTOINCREMENT, UserID INTEGER,
                  UserName TEXT, UserMessage TEXT, DaletReply TEXT, Critique TEXT, StyleRule TEXT NOT NULL,
                  ServerID INTEGER, CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP)""")
    rows = [
        (0, None, "semilla del sistema: no tomar literal las erratas", "now"),
        (7, 100, "con jan en el server A: banter pesado sin miedo", "now"),
        (8, 100, "en el server A a la gente le gusta el humor seco corto", "now"),
        (9, 200, "en el server B: ir más suave con los nuevos y no picar", "now"),
        (7, 100, "lección vieja que ya caducó por completo hace tiempo", "-40 days"),
    ]
    for uid, sid, rule, age in rows:
        db.execute(
            "INSERT INTO PersonaInsights (UserID, ServerID, StyleRule, CreatedAt) VALUES (?, ?, ?, datetime('now', ?))",
            (uid, sid, rule, "+0 days" if age == "now" else age),
        )

    repo = UserRepository()

    async def fake_fetch_all(query, *args):
        return [dict(r) for r in db.execute(query, args).fetchall()]

    repo.fetch_all = fake_fetch_all
    rules = await repo.get_scoped_persona_insights(7, 100, limit=3)
    assert rules[0].startswith("con jan en el server A")
    assert "en el server A a la gente" in rules[1]
    assert rules[2].startswith("semilla")
    assert not any("server B" in r for r in rules)
    assert not any("caducó" in r for r in rules)

    rules_b = await repo.get_scoped_persona_insights(7, 200, limit=3)
    assert not any("server A" in r for r in rules_b)
