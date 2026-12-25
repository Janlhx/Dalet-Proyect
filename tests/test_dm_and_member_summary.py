import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import discord

from handlers.dalet_nlpchat import DaletNLPChat
from handlers.slash.general import GeneralSlashMixin
from services.cooldowns import osu_cooldowns
from services.nlp.prompting import PromptMixin


class _DummyGeneralSlash(GeneralSlashMixin):
    def __init__(self, bot):
        self.bot = bot


class TestDMAndMemberSummary(unittest.IsolatedAsyncioTestCase):
    def test_dm_prompt_includes_privacy_boundary_es_and_en(self):
        pm = PromptMixin()
        es_prompt = pm._format_user_prompt_with_context("hola", "chat previo", "Litxe", language="es", is_dm=True)
        self.assertIn("[CHAT PRIVADO (DM)]", es_prompt)
        self.assertIn("no reveles, inventes ni comentes recuerdos", es_prompt)

        en_prompt = pm._format_user_prompt_with_context("hi", "prev chat", "Litxe", language="en", is_dm=True)
        self.assertIn("[PRIVATE CHAT (DM)]", en_prompt)
        self.assertIn("never reveal, invent, or discuss memories", en_prompt)

    async def test_on_message_accepts_dm_without_guild_calls(self):
        bot = MagicMock()
        bot.admin_repo = MagicMock(get_server_custom_name=AsyncMock())
        bot.user_repo = MagicMock(
            get_server_reply_mode=AsyncMock(),
            is_channel_proactive=AsyncMock(),
        )
        cog = DaletNLPChat(bot)
        cog.generate_response = AsyncMock()
        cog._paused = lambda: False

        dm_channel = MagicMock(spec=discord.DMChannel)
        dm_channel.id = 999001
        author = SimpleNamespace(id=42, bot=False, display_name="Litxe")
        msg = SimpleNamespace(
            author=author,
            guild=None,
            channel=dm_channel,
            content="hola dalet",
            mentions=[],
        )

        await cog.on_message(msg)

        cog.generate_response.assert_awaited_once_with(
            msg,
            is_direct_mention=True,
            trigger_type="dm",
            bot_name="Dalet",
            is_reactive=True,
        )
        bot.admin_repo.get_server_custom_name.assert_not_awaited()
        bot.user_repo.is_channel_proactive.assert_not_awaited()

    async def test_public_member_context_skipped_in_dm(self):
        bot = MagicMock()
        bot.user = SimpleNamespace(id=1)
        bot.user_repo = MagicMock(get_user_public_messages_in_server=AsyncMock())
        cog = DaletNLPChat(bot)
        msg = SimpleNamespace(
            author=SimpleNamespace(id=42, display_name="Litxe"),
            mentions=[SimpleNamespace(id=77, display_name="Jeiden", bot=False)],
        )

        result = await cog._build_mentioned_users_public_context(msg, server_id=None)
        self.assertEqual(result, "")
        bot.user_repo.get_user_public_messages_in_server.assert_not_awaited()

    async def test_public_member_context_uses_server_messages_and_respects_opt_out(self):
        bot = MagicMock()
        bot.user = SimpleNamespace(id=1)
        bot.user_repo = MagicMock(
            get_user_public_messages_in_server=AsyncMock(
                return_value=[{"username": "Jeiden", "content": "me encanta touhou", "timestamp": "2026-12-25"}]
            ),
            get_user_social_stats=AsyncMock(return_value={"total_messages": 12}),
            get_user_persona=AsyncMock(),
        )
        cog = DaletNLPChat(bot)
        msg = SimpleNamespace(
            author=SimpleNamespace(id=42, display_name="Litxe"),
            mentions=[
                SimpleNamespace(id=77, display_name="Jeiden", bot=False),
                SimpleNamespace(id=88, display_name="Privado", bot=False),
            ],
        )

        async def _fake_can_store(uid, sid):
            return uid != 88

        with patch("services.privacy_service.privacy.can_store", side_effect=_fake_can_store):
            ctx = await cog._build_mentioned_users_public_context(msg, server_id=555)

        self.assertIn("Resumen público de Jeiden en ESTE servidor", ctx)
        self.assertIn("me encanta touhou", ctx)
        self.assertIn("12 mensajes registrados", ctx)
        self.assertIn("desactivó el registro de mensajes", ctx)
        # Nunca debe consultar UserPersonas/UserMemories de terceros
        bot.user_repo.get_user_persona.assert_not_awaited()
        bot.user_repo.get_user_public_messages_in_server.assert_awaited_once_with(77, 555, limit=6)

    async def test_slash_dm_opens_channel_with_greeting(self):
        osu_cooldowns.release(101, "dm")
        dm_channel = SimpleNamespace(id=777, send=AsyncMock())
        user = SimpleNamespace(
            id=101,
            display_name="Litxe",
            dm_channel=dm_channel,
            create_dm=AsyncMock(return_value=dm_channel),
        )
        interaction = SimpleNamespace(
            user=user,
            locale="es-419",
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        nlp_cog = SimpleNamespace(dm_languages={})
        bot = MagicMock()
        bot.get_cog = MagicMock(return_value=nlp_cog)
        handler = _DummyGeneralSlash(bot)

        await handler.slash_dm.callback(handler, interaction, message=None)

        self.assertEqual(nlp_cog.dm_languages[101], "es")
        dm_channel.send.assert_awaited_once()
        interaction.followup.send.assert_awaited_once()
        osu_cooldowns.release(101, "dm")

    async def test_slash_dm_handles_forbidden_closed_dms(self):
        osu_cooldowns.release(202, "dm")
        user = SimpleNamespace(
            id=202,
            display_name="Litxe",
            dm_channel=None,
            create_dm=AsyncMock(side_effect=discord.Forbidden(MagicMock(status=403), "Cannot send messages")),
        )
        interaction = SimpleNamespace(
            user=user,
            locale="en-US",
            response=SimpleNamespace(defer=AsyncMock(), send_message=AsyncMock()),
            followup=SimpleNamespace(send=AsyncMock()),
        )
        bot = MagicMock()
        bot.get_cog = MagicMock(return_value=None)
        handler = _DummyGeneralSlash(bot)

        await handler.slash_dm.callback(handler, interaction, message=None)

        sent_text = interaction.followup.send.call_args.args[0]
        self.assertIn("DMs are closed", sent_text)
        # El cooldown se libera si no se pudo abrir el DM
        self.assertEqual(osu_cooldowns.hit(202, "dm"), 0.0)
        osu_cooldowns.release(202, "dm")

    async def test_log_interaction_handles_dm_without_guild(self):
        bot = MagicMock()
        bot.analytics_repo = MagicMock(log_ai_interaction=AsyncMock())
        cog = DaletNLPChat(bot)
        dm_channel = MagicMock(spec=discord.DMChannel)
        dm_channel.id = 999002
        msg = SimpleNamespace(guild=None, channel=dm_channel)

        await cog._log_interaction(msg, "dm", "deepseek", "hola")

        bot.analytics_repo.log_ai_interaction.assert_awaited_once_with(0, 999002, "dm", "deepseek", 0, True)


if __name__ == "__main__":
    unittest.main()
