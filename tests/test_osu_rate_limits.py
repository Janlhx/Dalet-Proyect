"""Spec-016: 429 + Retry-After en la API de osu!, cliente compartido y cooldowns por usuario."""

from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest

from services.cooldowns import BUCKET_SECONDS, PREFIX_COMMAND_BUCKETS, SLASH_COMMAND_BUCKETS, CooldownStore
from services.osu_service import OsuRateLimitedError, OsuService, _retry_after_seconds


def _resp(status, json_data=None, headers=None):
    req = httpx.Request("GET", "https://osu.ppy.sh/api/v2/users/x/osu")
    return httpx.Response(status_code=status, json=json_data or {}, headers=headers or {}, request=req)


def _service():
    s = OsuService(client_id=1, client_secret="s")
    s.token = "tok"
    s.token_expiry = 9999999999.0
    s._limiter.acquire = AsyncMock()  # sin esperas del limitador en tests
    return s


@pytest.mark.asyncio
async def test_429_respects_retry_after_then_succeeds():
    s = _service()
    client = MagicMock(is_closed=False)
    client.request = AsyncMock(side_effect=[_resp(429, headers={"Retry-After": "2"}), _resp(200, {"id": 1})])
    s._http = client
    with patch("services.osu_service.asyncio.sleep", new=AsyncMock()) as sleep:
        data = await s._get("users/x/osu")
    assert data == {"id": 1}
    sleep.assert_awaited_once_with(2.0)


@pytest.mark.asyncio
async def test_429_gives_up_after_max_retries():
    s = _service()
    client = MagicMock(is_closed=False)
    client.request = AsyncMock(return_value=_resp(429))
    s._http = client
    with patch("services.osu_service.asyncio.sleep", new=AsyncMock()) as sleep:
        with pytest.raises(OsuRateLimitedError):
            await s._get("users/x/osu")
    assert client.request.await_count == 1 + s.max_429_retries
    assert [c.args[0] for c in sleep.await_args_list] == [1.0, 2.0, 4.0]


def test_retry_after_is_capped():
    assert _retry_after_seconds(_resp(429, headers={"Retry-After": "600"}), 1) == 30.0
    assert _retry_after_seconds(_resp(429, headers={"Retry-After": "bad"}), 2) == 2.0


@pytest.mark.asyncio
async def test_shared_client_is_reused():
    s = _service()
    created = []

    def factory(*a, **kw):
        c = MagicMock(is_closed=False)
        c.request = AsyncMock(return_value=_resp(200, {"ok": True}))
        c.aclose = AsyncMock()
        created.append(c)
        return c

    with patch("services.osu_service.httpx.AsyncClient", side_effect=factory):
        await s._get("a")
        await s._get("b")
        await s._get("c")
    assert len(created) == 1
    await s.close()
    created[0].aclose.assert_awaited_once()


def test_cooldown_store_blocks_then_releases():
    store = CooldownStore()
    assert store.hit(1, "osu_card", now=100.0) == 0
    remaining = store.hit(1, "osu_card", now=101.0)
    assert remaining == pytest.approx(BUCKET_SECONDS["osu_card"] - 1)
    # otro usuario no se ve afectado
    assert store.hit(2, "osu_card", now=101.0) == 0
    # buckets independientes
    assert store.hit(1, "osu_heavy", now=101.0) == 0
    # tras expirar, vuelve a permitir
    assert store.hit(1, "osu_card", now=100.0 + BUCKET_SECONDS["osu_card"] + 0.1) == 0


def test_heavy_commands_share_bucket_between_slash_and_prefix():
    assert PREFIX_COMMAND_BUCKETS["rec"] == SLASH_COMMAND_BUCKETS["recommend"] == "osu_heavy"
    assert PREFIX_COMMAND_BUCKETS["skills"] == SLASH_COMMAND_BUCKETS["skills"] == "osu_heavy"
    assert PREFIX_COMMAND_BUCKETS["orecent"] == SLASH_COMMAND_BUCKETS["recent"] == "osu_card"


def test_cooldown_notice_only_once_per_window():
    store = CooldownStore()
    store.hit(1, "osu_card", now=0)
    assert store.hit(1, "osu_card", now=1) > 0
    assert store.should_notify(1, "osu_card")
    assert not store.should_notify(1, "osu_card")
    # nueva ventana -> se puede avisar otra vez
    store.hit(1, "osu_card", now=100)
    store.hit(1, "osu_card", now=101)
    assert store.should_notify(1, "osu_card")
