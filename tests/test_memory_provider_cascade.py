"""Cascada de proveedores de la destilación de memoria: DeepSeek -> Groq -> Gemini (opcional)."""

import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

import services.memory_service as memory_module
from services.memory_service import DEFAULT_MEMORY_GROQ_MODEL, MemoryService

_VALID = {"save": False, "lesson_type": "", "critique": "", "style_lesson": ""}


class _Resp:
    def __init__(self, status_code, payload=None):
        self.status_code = status_code
        self._payload = payload or {}

    def json(self):
        return self._payload


def _openai_ok(content=None):
    return _Resp(
        200,
        {
            "choices": [{"message": {"content": json.dumps(content or _VALID)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 30},
        },
    )


def _gemini_ok():
    return _Resp(200, {"candidates": [{"content": {"parts": [{"text": json.dumps(_VALID)}]}}]})


class _FakeHTTP:
    """Responde según el host y registra cada llamada (url, headers, json)."""

    def __init__(self, deepseek=None, groq=None, gemini=None):
        self.routes = {"api.deepseek.com": deepseek, "api.groq.com": groq, "generativelanguage.googleapis.com": gemini}
        self.calls = []

    async def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append({"url": url, "headers": headers or {}, "json": json})
        for host, resp in self.routes.items():
            if host in url:
                if isinstance(resp, Exception):
                    raise resp
                return resp or _Resp(500)
        return _Resp(500)

    def hosts(self):
        out = []
        for c in self.calls:
            for host in self.routes:
                if host in c["url"]:
                    out.append(host)
        return out


def _nlp(deepseek="ds-key", groq="groq-key", gemini="", http=None):
    return SimpleNamespace(
        deepseek_api_key=deepseek,
        groq_api_key=groq,
        gemini_api_key=gemini,
        _http_client=http,
    )


@pytest.fixture(autouse=True)
def _reset_alert_clock():
    memory_module._last_memory_alert_ts = 0.0
    yield
    memory_module._last_memory_alert_ts = 0.0


@pytest.mark.asyncio
async def test_deepseek_is_primary_and_uses_chat_model():
    http = _FakeHTTP(deepseek=_openai_ok(), groq=_openai_ok(), gemini=_gemini_ok())
    mem = MemoryService(user_repo=MagicMock())
    with patch.dict("os.environ", {"DEEPSEEK_MODEL": "deepseek-flash"}):
        result = await mem._call_memory_llm(http, "prompt json", nlp_service=_nlp(gemini="gem-key", http=http))

    assert result == _VALID
    assert http.hosts() == ["api.deepseek.com"]
    body = http.calls[0]["json"]
    assert body["model"] == "deepseek-flash"
    assert body["response_format"] == {"type": "json_object"}
    assert http.calls[0]["headers"]["Authorization"] == "Bearer ds-key"


@pytest.mark.asyncio
async def test_groq_fallback_uses_current_configurable_model():
    http = _FakeHTTP(deepseek=_Resp(402), groq=_openai_ok())
    mem = MemoryService(user_repo=MagicMock())

    with patch.dict("os.environ", {}, clear=False) as env:
        env.pop("MEMORY_GROQ_MODEL", None)
        result = await mem._call_memory_llm(http, "p", nlp_service=_nlp(http=http))
    assert result == _VALID
    assert http.hosts() == ["api.deepseek.com", "api.groq.com"]
    assert http.calls[1]["json"]["model"] == DEFAULT_MEMORY_GROQ_MODEL
    assert "llama-3.3-70b-versatile" not in json.dumps(http.calls)

    http2 = _FakeHTTP(deepseek=_Resp(500), groq=_openai_ok())
    with patch.dict("os.environ", {"MEMORY_GROQ_MODEL": "openai/gpt-oss-20b"}):
        await mem._call_memory_llm(http2, "p", nlp_service=_nlp(http=http2))
    assert http2.calls[1]["json"]["model"] == "openai/gpt-oss-20b"


@pytest.mark.asyncio
async def test_invalid_json_from_deepseek_falls_back():
    bad = _Resp(200, {"choices": [{"message": {"content": "no soy json"}}]})
    http = _FakeHTTP(deepseek=bad, groq=_openai_ok())
    mem = MemoryService(user_repo=MagicMock())
    result = await mem._call_memory_llm(http, "p", nlp_service=_nlp(http=http))
    assert result == _VALID
    assert http.hosts() == ["api.deepseek.com", "api.groq.com"]


@pytest.mark.asyncio
async def test_gemini_is_optional_and_last():
    # Sin clave de Gemini: nunca se llama a Google.
    http = _FakeHTTP(deepseek=_Resp(402), groq=_Resp(404), gemini=_gemini_ok())
    mem = MemoryService(user_repo=MagicMock())
    with patch("services.alerts.notify"):
        assert await mem._call_memory_llm(http, "p", nlp_service=_nlp(gemini="", http=http)) is None
    assert "generativelanguage.googleapis.com" not in http.hosts()

    # Con clave: se usa solo al final, con la clave en header.
    http2 = _FakeHTTP(deepseek=_Resp(402), groq=_Resp(404), gemini=_gemini_ok())
    result = await mem._call_memory_llm(http2, "p", nlp_service=_nlp(gemini="gem-secret", http=http2))
    assert result == _VALID
    assert http2.hosts()[-1] == "generativelanguage.googleapis.com"
    assert http2.hosts()[:2] == ["api.deepseek.com", "api.groq.com"]
    assert http2.calls[-1]["headers"]["x-goog-api-key"] == "gem-secret"


@pytest.mark.asyncio
async def test_no_request_url_contains_key():
    http = _FakeHTTP(deepseek=_Resp(500), groq=_Resp(500), gemini=_Resp(500))
    mem = MemoryService(user_repo=MagicMock())
    with patch("services.alerts.notify"):
        await mem._call_memory_llm(http, "p", nlp_service=_nlp(gemini="gem-secret", http=http))
    assert len(http.calls) >= 3
    for call in http.calls:
        assert "key=" not in call["url"]
        assert "gem-secret" not in call["url"]


@pytest.mark.asyncio
async def test_all_providers_failing_alerts_at_most_once_per_hour():
    http = _FakeHTTP(deepseek=_Resp(402), groq=RuntimeError("boom"))
    mem = MemoryService(user_repo=MagicMock())
    with patch("services.alerts.notify") as notify:
        assert await mem._call_memory_llm(http, "p", nlp_service=_nlp(http=http)) is None
        assert await mem._call_memory_llm(http, "p", nlp_service=_nlp(http=http)) is None
        assert notify.call_count == 1
        title, desc = notify.call_args.args[:2]
        assert "deepseek" in desc and "groq" in desc

        # Pasada la hora, vuelve a avisar.
        memory_module._last_memory_alert_ts -= 3601
        await mem._call_memory_llm(http, "p", nlp_service=_nlp(http=http))
        assert notify.call_count == 2


@pytest.mark.asyncio
async def test_success_records_tokens_like_chat_providers():
    http = _FakeHTTP(deepseek=_openai_ok())
    nlp = _nlp(http=http)
    nlp.telemetry = {"deepseek": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "latencies_ms": []}}
    nlp._record_telemetry_delta = AsyncMock()
    mem = MemoryService(user_repo=MagicMock())

    await mem._call_memory_llm(http, "p", nlp_service=nlp)
    import asyncio

    await asyncio.sleep(0)

    assert nlp.telemetry["deepseek"]["requests"] == 1
    assert nlp.telemetry["deepseek"]["prompt_tokens"] == 120
    assert nlp.telemetry["deepseek"]["completion_tokens"] == 30
    nlp._record_telemetry_delta.assert_awaited_once()
    provider, reqs, p_tok, c_tok, cost = nlp._record_telemetry_delta.call_args.args
    assert (provider, reqs, p_tok, c_tok) == ("deepseek", 1, 120, 30)
    assert cost > 0


@pytest.mark.asyncio
async def test_analyze_runs_with_only_deepseek_configured():
    repo = SimpleNamespace(
        get_user_persona=AsyncMock(return_value=None),
        add_persona_insight=AsyncMock(),
    )
    content = {"save": False, "lesson_type": "positive", "critique": "risa", "style_lesson": "remates cortos"}
    http = _FakeHTTP(deepseek=_openai_ok(content))
    mem = MemoryService(user_repo=repo)
    with patch.object(MemoryService, "_privacy_allows", AsyncMock(return_value=True)):
        await mem.analyze_and_record_memory(
            user_id=1,
            user_name="Tester",
            user_message="jajaja buenísima esa, sigue así de seca",
            dalet_reply="ni con HD pasas eso",
            nlp_service=_nlp(groq="", http=http),
        )
    repo.add_persona_insight.assert_awaited_once()
    assert http.hosts() == ["api.deepseek.com"]


def test_no_gemini_url_in_codebase_carries_key_param():
    """Ninguna URL de Gemini en el código debe llevar la clave como query param (?key=)."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parents[1]
    offenders = []
    for path in list((root / "services").rglob("*.py")) + list((root / "handlers").rglob("*.py")):
        text = path.read_text(encoding="utf-8")
        if re.search(r"generativelanguage\.googleapis\.com[^\"'\n]*[?&]key=", text):
            offenders.append(str(path.relative_to(root)))
    assert offenders == []
