"""Groq plan gratis: las peticiones se mantienen bajo GROQ_TPM_LIMIT y un 413 no se reintenta."""
import asyncio
import logging
from unittest.mock import MagicMock

import pytest

from services.memory_service import MemoryService
from services.nlp import groq_limits
from services.nlp_service import NLPService
from tests.test_memory_provider_cascade import _FakeHTTP, _Resp, _gemini_ok, _nlp, _openai_ok


# -- helpers ----------------------------------------------------------------

def test_tpm_limit_default_and_env(monkeypatch):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    assert groq_limits.groq_tpm_limit() == 8000
    assert groq_limits.groq_request_budget() == 6000
    assert groq_limits.groq_request_budget(groq_limits.CHAT_SHARE) == 7600
    monkeypatch.setenv("GROQ_TPM_LIMIT", "30000")
    assert groq_limits.groq_request_budget() == 22500
    monkeypatch.setenv("GROQ_TPM_LIMIT", "nope")
    assert groq_limits.groq_tpm_limit() == 8000


def test_estimate_is_conservative():
    text = "hola que tal " * 300  # ~3900 caracteres, ~1000 tokens reales
    assert groq_limits.estimate_tokens(text) >= len(text) // 4


def test_keep_tail_keeps_most_recent():
    text = "\n".join(f"linea {i}" for i in range(2000))
    out = groq_limits.keep_tail(text, 100)
    assert out.endswith("linea 1999")
    assert groq_limits.estimate_tokens(out) <= 100 + 9
    assert groq_limits.keep_tail("corto", 100) == "corto"


# -- memoria ------------------------------------------------------------------

def test_memory_skips_groq_when_prompt_too_big(monkeypatch):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    http = _FakeHTTP(deepseek=_Resp(500), groq=_openai_ok(), gemini=_gemini_ok())
    mem = MemoryService(user_repo=MagicMock())
    big = "x" * 30000  # ~8600 tokens estimados
    result = asyncio.run(mem._call_memory_llm(http, big, nlp_service=_nlp(gemini="gem", http=http)))
    assert isinstance(result, dict)
    assert "api.groq.com" not in http.hosts()
    assert http.hosts()[-1] == "generativelanguage.googleapis.com"


def test_memory_groq_sends_max_tokens_under_budget(monkeypatch):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    http = _FakeHTTP(deepseek=_Resp(500), groq=_openai_ok())
    mem = MemoryService(user_repo=MagicMock())
    asyncio.run(mem._call_memory_llm(http, "prompt corto", nlp_service=_nlp(http=http)))
    groq_call = [c for c in http.calls if "api.groq.com" in c["url"]][0]
    assert groq_call["json"]["max_tokens"] == 1024


def test_memory_groq_413_is_warning_and_falls_through(caplog):
    http = _FakeHTTP(deepseek=_Resp(500), groq=_Resp(413), gemini=_gemini_ok())
    mem = MemoryService(user_repo=MagicMock())
    with caplog.at_level(logging.WARNING):
        result = asyncio.run(mem._call_memory_llm(http, "p", nlp_service=_nlp(gemini="gem", http=http)))
    assert isinstance(result, dict)
    assert http.hosts().count("api.groq.com") == 1
    assert any("413" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)


# -- chat -----------------------------------------------------------------------

class _ChatHTTP:
    def __init__(self, status=200):
        self.status = status
        self.calls = []

    async def post(self, url, headers=None, json=None, timeout=None):
        self.calls.append(json)
        if self.status != 200:
            return _Resp(self.status, {})
        return _Resp(200, {"choices": [{"message": {"content": "hola"}}], "usage": {"prompt_tokens": 10, "completion_tokens": 2}})


def _chat_nlp(http):
    nlp = NLPService()
    nlp.groq_api_key = "k"
    nlp._http_client = http
    return nlp


async def _noop(*a, **k):
    return None


def _run_groq(nlp, context):
    nlp._record_telemetry_delta = _noop
    return asyncio.run(nlp._generate_groq_reply("dalet hola", context, "kuro", "Dalet"))


def test_chat_groq_trims_long_context_under_budget(monkeypatch):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    http = _ChatHTTP()
    nlp = _chat_nlp(http)
    context = "\n".join(f"[usuario{i}]: mensaje viejo número {i}" for i in range(3000)) + "\n[kuro]: MENSAJE_RECIENTE"
    assert _run_groq(nlp, context) == "hola"
    sent = http.calls[0]
    total = groq_limits.estimate_tokens(*(m["content"] for m in sent["messages"])) + sent["max_tokens"]
    assert total <= groq_limits.groq_request_budget(groq_limits.CHAT_SHARE)
    assert "MENSAJE_RECIENTE" in sent["messages"][1]["content"]
    assert "número 0\n" not in sent["messages"][1]["content"]


def test_chat_groq_small_request_unchanged(monkeypatch):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    http = _ChatHTTP()
    nlp = _chat_nlp(http)
    _run_groq(nlp, "[kuro]: hola")
    system = http.calls[0]["messages"][0]["content"]
    total = groq_limits.estimate_tokens(*(m["content"] for m in http.calls[0]["messages"])) + http.calls[0]["max_tokens"]
    assert total <= groq_limits.groq_request_budget(groq_limits.CHAT_SHARE)
    assert http.calls[0]["max_tokens"] >= 600


def test_chat_groq_skipped_when_budget_tiny(monkeypatch):
    monkeypatch.setenv("GROQ_TPM_LIMIT", "2000")
    http = _ChatHTTP()
    nlp = _chat_nlp(http)
    assert _run_groq(nlp, "[kuro]: hola") is None
    assert http.calls == []


def test_chat_groq_413_not_retried_and_logged_as_warning(monkeypatch, caplog):
    monkeypatch.delenv("GROQ_TPM_LIMIT", raising=False)
    http = _ChatHTTP(status=413)
    nlp = _chat_nlp(http)
    with caplog.at_level(logging.WARNING):
        assert _run_groq(nlp, "[kuro]: hola") is None
    assert len(http.calls) == 1  # ningún otro modelo con el mismo contenido
    assert any("413" in r.getMessage() and r.levelno == logging.WARNING for r in caplog.records)
    assert not any(r.levelno >= logging.ERROR for r in caplog.records)
