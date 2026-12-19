"""Spec-026 (sección 7): ¿le están hablando A Dalet o SOBRE Dalet?"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from cachetools import TTLCache

from services.persona import addressing
from services.persona.addressing import AMBIGUOUS, NO, YES, decide


@pytest.mark.parametrize(
    "text",
    [
        "dalet, qué opinas",
        "oye dalet que haces",
        "¿verdad dalet?",
        "right dalet?",
        "ok, dalet",
        "jaja dalet",
        "DÁLET ayúdame con este mapa",
        "que piensas de este mapa, <:pog:123456> dalet",
        "y tú qué opinas, dalet!",
        "entonces qué opinas dalet?",
    ],
)
def test_vocative_name_is_yes(text):
    assert decide(text) == YES


@pytest.mark.parametrize(
    "text",
    [
        # Los tres mensajes reales de la prueba en producción (13 dic): hablaban SOBRE ella
        "ayer le hice algunas cosas a dalet",
        "estuve haciendo unas cosas con dalet ayer",
        "chau hola sabias qaue a dalet ayer si",
        # Nombre tras una palabra gramatical o en medio: duda -> juez
        "le pregunté a dalet",
        "hablé con dalet ayer",
        "the bot dalet",
        "i was talking to dalet",
        "a dalet le gusta el café",
        "¿le preguntaste a dalet?",
        "le pregunté a dalet ayer y no sabía",
        # Al final sin coma ni pregunta: ya no es automático
        "que piensas de este mapa <:pog:123456> dalet",
        "hola hola dalet hola hola",
    ],
)
def test_non_vocative_name_goes_to_judge(text):
    assert decide(text) == AMBIGUOUS


def test_known_tradeoff_talking_about_her_at_the_start_is_yes():
    # Aceptado y documentado: la regla de posición no consulta al juez.
    assert decide("dalet está rota otra vez") == YES


@pytest.mark.parametrize("text", ["daleth", "el daleth es una letra hebrea muy bonita", "hola a todos", ""])
def test_no_whole_word_name_is_no(text):
    assert decide(text) == NO


def test_everyone_announcement_is_no():
    assert decide("@everyone announcement: torneo el sábado", mention_everyone=True) == NO
    assert decide("@here dalet hoy hay torneo", mention_everyone=True) == NO


def test_real_mention_and_reply_are_yes():
    assert decide("mira esto", bot_mentioned=True) == YES
    assert decide("y eso por qué", reply_to_bot=True) == YES
    # Una mención real gana aunque también haya @everyone
    assert decide("@everyone hola", bot_mentioned=True, mention_everyone=True) == YES


def test_recent_conversation_is_no_longer_an_auto_yes():
    # La regla de contexto se quitó: ahora es solo una pista para el juez.
    with pytest.raises(TypeError):
        decide("le pregunté a dalet ayer", recent_conversation=True)


def test_judge_prompt_mentions_recent_conversation_only_when_true():
    assert "just talking with this user" in addressing.judge_prompt("x", "Dalet", recently_talking=True)
    assert "just talking" not in addressing.judge_prompt("x", "Dalet")


def test_custom_name_whole_word():
    assert decide("luna, qué opinas", custom_name="Luna") == YES
    assert decide("lunar eclipse hoy", custom_name="Luna") == NO
    assert decide("ayer le dije a luna que el mapa era fácil y no", custom_name="Luna") == AMBIGUOUS
    # "dalet" sigue funcionando con un nombre personalizado
    assert decide("dalet, hola", custom_name="Luna") == YES


def test_multi_word_custom_name():
    assert decide("hey dalet bot que tal", custom_name="Dalet Bot") == YES
    assert decide("oye señorita luna", custom_name="Señorita Luna") == YES


def test_short_custom_names_are_ignored():
    assert addressing.name_variants("Al") == [["dalet"]]
    assert decide("al final no fui", custom_name="Al") == NO


def test_mention_mode_ignores_name():
    assert decide("dalet, qué opinas", mode="mention") == NO
    assert decide("hola", bot_mentioned=True, mode="mention") == YES
    assert decide("y eso", reply_to_bot=True, mode="mention") == YES


def test_off_mode_is_always_no():
    assert decide("hola", bot_mentioned=True, mode="off") == NO


def test_tokenize_strips_noise():
    assert addressing.tokenize("<@123> Dálet!! mira https://osu.ppy.sh/b/1 <:pog:99> 😀") == ["dalet", "mira"]


@pytest.mark.parametrize(
    "answer,expected", [("A", True), (" a.", True), ("B", False), ("", False), (None, False), ("Answer", False)]
)
def test_parse_judge_answer(answer, expected):
    # Estricto: solo una "A" suelta cuenta; cualquier otra cosa es duda y ante la duda, no.
    assert addressing.parse_judge_answer(answer) is expected


def test_judge_failure_returns_no():
    failing = SimpleNamespace(judge_short=AsyncMock(side_effect=RuntimeError("boom")))
    assert asyncio.run(addressing.judge_addressing(failing, "le pregunté a dalet ayer")) is False


def test_judge_none_and_missing_service_return_no():
    empty = SimpleNamespace(judge_short=AsyncMock(return_value=None))
    assert asyncio.run(addressing.judge_addressing(empty, "x")) is False
    assert asyncio.run(addressing.judge_addressing(None, "x")) is False


def test_judge_timeout_returns_no():
    async def slow(prompt, timeout=3.0):
        await asyncio.sleep(5)
        return "A"

    svc = SimpleNamespace(judge_short=slow)
    assert asyncio.run(addressing.judge_addressing(svc, "x", timeout=0.05)) is False


def test_judge_says_to_her():
    svc = SimpleNamespace(judge_short=AsyncMock(return_value="A"))
    assert asyncio.run(addressing.judge_addressing(svc, "x")) is True


# --- Integración con el cog (sin Discord real) ---


def _cog(bot_id=999):
    from handlers.dalet_nlpchat import DaletNLPChat

    cog = DaletNLPChat.__new__(DaletNLPChat)
    cog.bot = MagicMock()
    cog.bot.user = SimpleNamespace(id=bot_id)
    cog.bot.cached_messages = []
    cog._last_reply_to = TTLCache(maxsize=10, ttl=120)
    cog._addressing_cache = TTLCache(maxsize=10, ttl=600)
    return cog


def _msg(content, mentions=(), reference=None, everyone=False, mid=1):
    return SimpleNamespace(
        id=mid,
        content=content,
        mentions=list(mentions),
        reference=reference,
        mention_everyone=everyone,
        channel=SimpleNamespace(id=10),
        author=SimpleNamespace(id=20),
    )


def test_cog_reply_to_dalet_message_is_yes():
    cog = _cog()
    ref = SimpleNamespace(resolved=SimpleNamespace(author=SimpleNamespace(id=999)), message_id=5)
    msg = _msg("y eso qué", reference=ref)
    assert cog._is_reply_to_bot(msg) is True
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is True


def test_cog_reply_to_someone_else_is_not_a_reply_to_dalet():
    cog = _cog()
    ref = SimpleNamespace(resolved=SimpleNamespace(author=SimpleNamespace(id=1)), message_id=5)
    assert cog._is_reply_to_bot(_msg("jaja", reference=ref)) is False


def test_cog_everyone_is_not_a_bot_mention():
    cog = _cog()
    msg = _msg("@everyone torneo", everyone=True)
    assert cog._is_bot_mentioned(msg) is False
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is False


def test_cog_real_mention_detected():
    cog = _cog()
    assert cog._is_bot_mentioned(_msg("<@999> hola", mentions=[SimpleNamespace(id=999)])) is True
    assert cog._is_bot_mentioned(_msg("<@!999> hola")) is True


def test_cog_ambiguous_asks_judge_once_per_message():
    cog = _cog()
    cog.bot.nlp_service = SimpleNamespace(judge_short=AsyncMock(return_value="B"))
    msg = _msg("le pregunté a dalet ayer y no sabía", mid=77)
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is False
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is False
    assert cog.bot.nlp_service.judge_short.await_count == 1


def test_cog_recent_reply_still_asks_judge_with_context_flag():
    import time

    cog = _cog()
    cog.bot.nlp_service = SimpleNamespace(judge_short=AsyncMock(return_value="B"))
    cog._last_reply_to[(10, 20)] = time.time()
    msg = _msg("chau hola sabias qaue a dalet ayer si", mid=88)
    # Antes: sí automático por el contexto. Ahora: el juez decide (y aquí dice "sobre ella").
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is False
    assert cog.bot.nlp_service.judge_short.await_count == 1
    prompt = cog.bot.nlp_service.judge_short.await_args.args[0]
    assert "just talking with this user" in prompt


def test_cog_no_recent_reply_sends_no_context_flag():
    cog = _cog()
    cog.bot.nlp_service = SimpleNamespace(judge_short=AsyncMock(return_value="A"))
    msg = _msg("estuve haciendo unas cosas con dalet ayer", mid=89)
    assert asyncio.run(cog._is_addressed(msg, "Dalet", "all", False)) is True
    assert "just talking" not in cog.bot.nlp_service.judge_short.await_args.args[0]


def test_cog_mention_mode_ignores_name():
    cog = _cog()
    assert asyncio.run(cog._is_addressed(_msg("dalet, qué opinas"), "Dalet", "mention", False)) is False


# --- Juez en NLPService: presupuesto agotado = no se llama a nadie ---


def test_judge_short_respects_budget(monkeypatch):
    from services import ai_budget as budget_mod
    from services.nlp.judge import JudgeMixin

    monkeypatch.setattr(budget_mod.ai_budget, "check", lambda *a, **k: "server")
    svc = JudgeMixin.__new__(JudgeMixin)
    svc._http_client = SimpleNamespace(post=AsyncMock())
    svc._is_groq_healthy = lambda: True
    svc._is_deepseek_healthy = lambda: True
    svc.groq_api_key = "k"
    assert asyncio.run(svc.judge_short("x")) is None
    svc._http_client.post.assert_not_awaited()


def test_judge_default_groq_model_is_current():
    """llama-3.1-8b-instant fue retirado de Groq; el juez usa un modelo vigente por defecto."""
    from services.nlp.judge import JUDGE_MODELS

    _, model = JUDGE_MODELS["groq"]
    assert model == "qwen/qwen3.8-27b"
    assert "llama-3.1-8b-instant" not in model
