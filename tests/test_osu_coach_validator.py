"""Spec-032 (9.5): el comentario de la IA solo pasa si cada número y cada tema salen de los hechos."""

import asyncio

from services.osu_coach import commentary, facts

PAYLOAD = {
    "level": "full",
    "map": {"title": "Help", "version": "Serendipity", "stars": 5.8, "mods": ["HD"], "clock_rate": 1.0},
    "facts": [
        {"id": "F1", "kind": "result", "accuracy": 95.3, "misses": 6, "claim": "none"},
        {"id": "F2", "kind": "ur", "value": 142, "n": 512, "claim": "none"},
        {"id": "F3", "kind": "mean_error", "value": -7.1, "ci95": [-9.4, -4.8], "claim": "early"},
        {"id": "F4", "kind": "misses_by_type", "value": {"aim_over": 4, "no_tap": 2}, "total": 6, "claim": "none"},
    ],
    "allowed_suggestions": ["S2"],
    "not_measurable": facts.NOT_MEASURABLE,
}


def test_valid_comment_passes_and_ids_are_removed():
    text, reasons = commentary.validate(
        "UR 142 en 512 golpes [F2]. Tocas temprano, unos 7 ms [F3]. De 6 misses, 4 fueron pasándote [F4].",
        PAYLOAD,
        "es",
    )
    assert reasons == [] and "[F" not in text and "142" in text


def test_invented_number_is_rejected():
    _, reasons = commentary.validate("Tu UR fue 131 [F2].", PAYLOAD, "es")
    assert any("numbers" in r for r in reasons)


def test_unknown_fact_id_is_rejected():
    _, reasons = commentary.validate("UR 142 [F9].", PAYLOAD, "es")
    assert any("unknown fact ids" in r for r in reasons)


def test_forbidden_topics_es_en():
    for bad in (
        "Fallaste porque estabas nervioso.",
        "Maybe your tablet area is too small.",
        "Te falta lectura en los saltos.",
        "You look tired at the end.",
        "Deberías tener más pp.",
        "Even though it isn't harder: stamina.",
        "Te falta resistencia al final.",
        "That's fatigue.",
        "Se nota el cansancio.",
        "Eso parece trampa.",
    ):
        _, reasons = commentary.validate(bad, PAYLOAD, "es")
        assert any("forbidden" in r for r in reasons), bad


def test_no_suggestion_names_a_cause():
    for sid in ("S1", "S2", "S3", "S4", "S5"):
        for lang in ("es", "en"):
            txt = facts.suggestion_text(sid, lang) or ""
            folded = commentary._fold(txt)
            for word in ("stamina", "resistencia", "fatig", "cansa", "tired", "endurance"):
                assert word not in folded, (sid, lang, txt)


def test_emoji_and_length_are_rejected():
    _, reasons = commentary.validate("Buen UR 142 \U0001f525 [F2]", PAYLOAD, "es")
    assert "emoji" in reasons
    _, reasons = commentary.validate("UR 142. " + "bla " * 200, PAYLOAD, "es")
    assert any("too long" in r for r in reasons)


def test_allowed_suggestion_text_is_exempt():
    sugg = facts.suggestion_text("S2", "es")
    text, reasons = commentary.validate(f"UR 142 [F2]. Sugerencia: {sugg}", PAYLOAD, "es")
    assert reasons == [], reasons


def test_timing_level_cannot_talk_about_single_misses():
    payload = dict(PAYLOAD, level="timing")
    _, reasons = commentary.validate("Tus misses fueron en los saltos.", payload, "es")
    assert any("per-object" in r for r in reasons)


class _FakeNLP:
    def __init__(self, replies):
        self.replies = list(replies)
        self.calls = []

    async def generate_reply(self, prompt, *a, **kw):
        self.calls.append((prompt, kw))
        return self.replies.pop(0) if self.replies else None


def test_comment_retries_once_then_template():
    nlp = _FakeNLP(["UR 999 [F2]", "estás cansado"])
    text, source = asyncio.run(commentary.comment(nlp, PAYLOAD, "es", "jan"))
    assert source == "template" and len(nlp.calls) == 2
    assert "rejected" in nlp.calls[1][0]  # el reintento dice qué falló
    assert "142" in text and "999" not in text
    assert nlp.calls[0][1]["quick_line"] is True  # pasa por generate_reply y su presupuesto


def test_comment_uses_ai_when_valid_and_template_without_budget():
    text, source = asyncio.run(
        commentary.comment(_FakeNLP(["UR 142 [F2], tocas temprano [F3]."]), PAYLOAD, "es", "jan")
    )
    assert source == "ai" and "[F" not in text
    text, source = asyncio.run(commentary.comment(_FakeNLP([None]), PAYLOAD, "en", "jan"))
    assert source == "template" and "142" in text
    text, source = asyncio.run(commentary.comment(None, PAYLOAD, "en", "jan"))
    assert source == "template"


def test_template_numbers_always_validate():
    for lang in ("es", "en"):
        text = commentary.template(PAYLOAD, lang)
        _, reasons = commentary.validate(text, PAYLOAD, lang)
        assert reasons == [], (lang, reasons, text)
