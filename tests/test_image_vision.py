"""Spec-028: Dalet ve imágenes con DeepSeek (solo cuando le hablan, con topes baratos)."""

import asyncio
import base64
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

import services.nlp.vision as vision
from services.ai_budget import AiBudget, AiScope

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


# -- helpers -----------------------------------------------------------------
class _FakeStream:
    def __init__(self, status=200, chunks=(PNG,), headers=None):
        self.status_code = status
        self._chunks = chunks
        self.headers = headers or {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def aiter_bytes(self):
        for c in self._chunks:
            yield c


class _FakeClient:
    def __init__(self, resp):
        self.resp = resp
        self.calls = 0

    def stream(self, method, url, **kw):
        self.calls += 1
        return self.resp


@pytest.fixture(autouse=True)
def _public_urls(monkeypatch):
    monkeypatch.setattr(vision, "is_safe_public_url", lambda url: (True, ""))


def _budget(monkeypatch, **env):
    base = {"AI_DAILY_IMAGES_PER_USER": "2", "AI_DAILY_IMAGES_PER_SERVER": "3", "AI_UNLIMITED_SERVERS": ""}
    base.update(env)
    for k, v in base.items():
        monkeypatch.setenv(k, v)
    return AiBudget()


# -- presupuesto de imágenes ---------------------------------------------------
def test_daily_image_caps_per_user_and_server(monkeypatch):
    b = _budget(monkeypatch)
    me = AiScope(server_id=1, user_id=10)
    assert b.images_allowed(1, me) == 1
    b.record_images(2, me)
    assert b.images_allowed(1, me) == 0  # el usuario llegó a 2
    other = AiScope(server_id=1, user_id=11)
    assert b.images_allowed(3, other) == 1  # al servidor le queda 1 de 3
    assert b.images_allowed(1, AiScope(server_id=2, user_id=11)) == 1


def test_unlimited_server_skips_image_caps(monkeypatch):
    b = _budget(monkeypatch, AI_UNLIMITED_SERVERS="1")
    s = AiScope(server_id=1, user_id=10)
    b.record_images(50, s)
    assert b.images_allowed(2, s) == 2


def test_image_usage_is_persisted_and_reloaded(monkeypatch):
    b = _budget(monkeypatch)
    b.record_images(1, AiScope(server_id=1, user_id=10))
    rows = b.drain_pending()
    kinds = {(k, i): r for (_d, k, i, _t, r) in rows}
    assert kinds == {("img_server", 1): 1, ("img_user", 10): 1}

    fresh = _budget(monkeypatch)
    fresh.load(fresh.day, [("img_user", 10, 0, 2), ("img_server", 1, 0, 2)])
    assert fresh.images_allowed(1, AiScope(server_id=1, user_id=10)) == 0


# -- descarga y formato --------------------------------------------------------
def test_sniff_only_real_images():
    assert vision.sniff_image_mime(PNG) == "image/png"
    assert vision.sniff_image_mime(b"\xff\xd8\xff\xe0rest") == "image/jpeg"
    assert vision.sniff_image_mime(b"GIF89a....") == "image/gif"
    assert vision.sniff_image_mime(b"RIFF\x00\x00\x00\x00WEBPVP8 ") == "image/webp"
    assert vision.sniff_image_mime(b"<html>not an image</html>") is None


def test_fetch_returns_data_url():
    client = _FakeClient(_FakeStream())
    data_url = asyncio.run(vision.fetch_image_data_url(client, "https://cdn.discordapp.com/a.png"))
    assert data_url == "data:image/png;base64," + base64.b64encode(PNG).decode()


def test_fetch_skips_big_and_fake_images():
    big = _FakeClient(_FakeStream(chunks=(PNG, b"\x00" * 100)))
    assert asyncio.run(vision.fetch_image_data_url(big, "https://x/a.png", max_bytes=50)) is None
    declared = _FakeClient(_FakeStream(headers={"Content-Length": "999"}))
    assert asyncio.run(vision.fetch_image_data_url(declared, "https://x/a.png", max_bytes=50)) is None
    html = _FakeClient(_FakeStream(chunks=(b"<html></html>",)))
    assert asyncio.run(vision.fetch_image_data_url(html, "https://x/a.png")) is None


def test_fetch_blocks_private_urls(monkeypatch):
    monkeypatch.setattr(vision, "is_safe_public_url", lambda url: (False, "private"))
    client = _FakeClient(_FakeStream())
    assert asyncio.run(vision.fetch_image_data_url(client, "http://169.254.169.254/")) is None
    assert client.calls == 0


def test_user_content_blocks_use_low_detail(monkeypatch):
    monkeypatch.delenv("AI_VISION_DETAIL", raising=False)
    assert vision.build_user_content("hola", []) == "hola"
    blocks = vision.build_user_content("hola", ["data:image/png;base64,AAA"])
    assert blocks[0] == {"type": "text", "text": "hola"}
    assert blocks[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAA", "detail": "low"}}


def test_max_images_has_hard_cap(monkeypatch):
    monkeypatch.setenv("AI_VISION_MAX_IMAGES", "50")
    assert vision.max_images_per_message() == vision.HARD_MAX_IMAGES
    monkeypatch.delenv("AI_VISION_MAX_IMAGES")
    assert vision.max_images_per_message() == 1


def test_collect_image_urls_filters_type_and_size():
    att = lambda name, ctype, size: SimpleNamespace(
        filename=name, content_type=ctype, size=size, url=f"https://cdn/{name}"
    )
    msg = SimpleNamespace(
        attachments=[
            att("a.png", "image/png", 10),
            att("b.txt", "text/plain", 10),
            att("c.jpg", None, 10),
            att("huge.png", "image/png", 10_000),
        ],
        embeds=[SimpleNamespace(image=SimpleNamespace(url="https://cdn/e.webp"))],
    )
    assert vision.collect_image_urls(msg, max_bytes=100) == [
        "https://cdn/a.png",
        "https://cdn/c.jpg",
        "https://cdn/e.webp",
    ]
    assert vision.collect_image_urls(msg, include_embeds=False, max_bytes=100) == [
        "https://cdn/a.png",
        "https://cdn/c.jpg",
    ]


# -- flujo completo en NLPService ------------------------------------------------
def _nlp(monkeypatch):
    import services.ai_budget as ai_budget_mod
    from services.nlp_service import NLPService

    monkeypatch.setattr(ai_budget_mod, "ai_budget", _budget(monkeypatch))
    nlp = NLPService()
    nlp.deepseek_api_key = "ds-test"
    nlp.groq_api_key = ""
    nlp.openrouter_api_key = ""
    nlp._classify_with_jev = AsyncMock(return_value={})
    nlp._http_client = _FakeClient(_FakeStream())
    nlp._http_client.post = AsyncMock()
    ok = MagicMock(status_code=200)
    ok.json.return_value = {
        "choices": [{"message": {"content": "qué buen play"}}],
        "usage": {"prompt_tokens": 900, "completion_tokens": 10},
    }
    nlp._http_client.post.return_value = ok
    nlp._record_telemetry_delta = AsyncMock()
    return nlp, ai_budget_mod


def test_mention_with_image_sends_image_block_to_deepseek(monkeypatch):
    nlp, mod = _nlp(monkeypatch)
    mod.set_ai_scope(1, 10, 100)

    async def run():
        return await nlp.generate_reply("mira mi play", "", "jan", image_urls=["https://cdn/a.png"], language="es")

    assert asyncio.run(run()) == "qué buen play"
    payload = nlp._http_client.post.call_args.kwargs["json"]
    content = payload["messages"][1]["content"]
    assert content[0]["type"] == "text" and "IMAGEN ADJUNTA" in content[0]["text"]
    assert content[1]["type"] == "image_url" and content[1]["image_url"]["detail"] == "low"
    assert content[1]["image_url"]["url"].startswith("data:image/png;base64,")
    assert mod.ai_budget.user_images[10] == 1


def test_proactive_turn_never_reads_images(monkeypatch):
    nlp, mod = _nlp(monkeypatch)
    mod.set_ai_scope(1, 10, 100)

    async def run():
        return await nlp.generate_reply("lol", "", "jan", image_urls=["https://cdn/a.png"], is_proactive=True)

    asyncio.run(run())
    assert nlp._http_client.calls == 0  # ni siquiera descarga
    content = nlp._http_client.post.call_args.kwargs["json"]["messages"][1]["content"]
    assert isinstance(content, str)
    assert mod.ai_budget.user_images.get(10, 0) == 0


def test_over_daily_cap_sends_text_with_not_seen_note(monkeypatch):
    nlp, mod = _nlp(monkeypatch)
    mod.set_ai_scope(1, 10, 100)
    mod.ai_budget.record_images(2)  # tope del usuario = 2

    async def run():
        return await nlp.generate_reply("mira", "", "jan", image_urls=["https://cdn/a.png"], language="es")

    asyncio.run(run())
    assert nlp._http_client.calls == 0
    content = nlp._http_client.post.call_args.kwargs["json"]["messages"][1]["content"]
    assert isinstance(content, str) and "IMAGEN NO VISTA" in content


def test_images_route_to_deepseek_not_gemini():
    from services.nlp_service import NLPService

    nlp = NLPService()
    nlp.deepseek_api_key = "ds"
    nlp._deepseek_cooldown_until = 0
    nlp._is_gemini_healthy = lambda: True
    assert nlp._select_provider(has_images=True, needs_web_search=False, trigger="mira") == "deepseek"
