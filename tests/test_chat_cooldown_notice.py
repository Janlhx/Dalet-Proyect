"""Aviso de cooldown en el chat: una vez por ventana y se borra solo."""
import asyncio
from unittest.mock import AsyncMock, MagicMock

from handlers.dalet_nlpchat import DaletNLPChat


def test_notice_sent_once_per_window_and_auto_deletes():
    cog = DaletNLPChat.__new__(DaletNLPChat)
    from cachetools import TTLCache
    cog._cooldown_notified = TTLCache(maxsize=10, ttl=3600)
    cog.bot = MagicMock()
    cog.bot.admin_repo.resolve_language = AsyncMock(return_value="es")

    msg = MagicMock()
    msg.guild.id = 1
    msg.author.id = 2
    msg.reply = AsyncMock()

    async def go():
        await cog._notify_cooldown(msg, "session", 120)
        await cog._notify_cooldown(msg, "session", 119)
        await cog._notify_cooldown(msg, "user", 3)

    asyncio.run(go())
    assert msg.reply.await_count == 1
    args, kwargs = msg.reply.await_args
    assert kwargs["delete_after"] == 10
    assert "2 min" in args[0] and "descanso" in args[0]
