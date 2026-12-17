"""Regresión: editar la tarjeta de d.top / d.rb no debe sacar la gráfica fuera del embed."""
import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import discord

from handlers.modules import osu_card_voice
from ui.embed_edit import reattach_embed_images

CDN = "https://cdn.discordapp.com/attachments/111/222/pp_distribution.png?ex=abc&is=def&hm=123"


def _sent_message():
    """Así devuelve Discord el mensaje: el embed ya trae la URL del CDN, no attachment://."""
    sent = discord.Embed(title="Top Plays")
    sent.set_image(url=CDN)
    att = SimpleNamespace(filename="pp_distribution.png",
                          url="https://cdn.discordapp.com/attachments/111/222/pp_distribution.png?ex=zzz")
    return SimpleNamespace(embeds=[sent], attachments=[att], edit=AsyncMock(), id=1,
                           channel=SimpleNamespace(id=2))


def test_reattach_points_image_back_to_attachment():
    msg = _sent_message()
    out = reattach_embed_images(msg, msg.embeds[0])
    assert out.image.url == "attachment://pp_distribution.png"


def test_reattach_leaves_foreign_images_alone():
    msg = _sent_message()
    e = discord.Embed()
    e.set_image(url="https://assets.ppy.sh/beatmaps/1/covers/cover.jpg")
    e.set_thumbnail(url="https://a.ppy.sh/123")
    reattach_embed_images(msg, e)
    assert e.image.url.startswith("https://assets.ppy.sh")
    assert e.thumbnail.url == "https://a.ppy.sh/123"


def test_reattach_without_attachments_is_noop():
    e = discord.Embed()
    e.set_image(url=CDN)
    assert reattach_embed_images(SimpleNamespace(attachments=[]), e).image.url == CDN


def test_voice_edit_keeps_chart_inside_embed():
    """La línea de Dalet edita el mensaje: la imagen tiene que seguir siendo el adjunto."""
    msg = _sent_message()
    asyncio.run(osu_card_voice._apply(msg, discord.Embed(), [], "buena esa.", "es"))
    edited = msg.edit.await_args.kwargs["embed"]
    assert edited.image.url == "attachment://pp_distribution.png"
    # Discord solo enlaza attachment:// con un adjunto que viene en la edición
    assert msg.edit.await_args.kwargs["attachments"] == msg.attachments


def test_edit_kwargs_without_attachments_sends_only_embed():
    from ui.embed_edit import edit_kwargs
    e = discord.Embed()
    assert edit_kwargs(SimpleNamespace(attachments=[]), e) == {"embed": e}


def test_voice_edit_uses_sent_attachment_even_if_cdn_url_is_unknown():
    """Aunque Discord devuelva una URL rara, se usa la imagen attachment:// que se envió."""
    msg = _sent_message()
    msg.embeds[0].set_image(url="https://media.discordapp.net/otra/cosa.png")
    sent = discord.Embed()
    sent.set_image(url="attachment://pp_distribution.png")
    asyncio.run(osu_card_voice._apply(msg, sent, [], "buena esa.", "es"))
    assert msg.edit.await_args.kwargs["embed"].image.url == "attachment://pp_distribution.png"


def test_reattach_media_proxy_url_with_single_image_attachment():
    """El aviso de logros relee el mensaje del historial: la imagen puede venir del proxy de medios."""
    msg = _sent_message()
    e = discord.Embed()
    e.set_image(url="https://media.discordapp.net/attachments/111/999/image.png?width=800&height=400")
    assert reattach_embed_images(msg, e).image.url == "attachment://pp_distribution.png"


def test_usage_achievement_edit_keeps_chart_inside_embed():
    """'Con Dalet' (logros de uso, típicos de quien usa el comando por primera vez) también edita."""
    from services import command_telemetry
    msg = _sent_message()
    bot = SimpleNamespace(admin_repo=SimpleNamespace(resolve_language=AsyncMock(return_value="es")))

    async def card():
        return msg

    asyncio.run(command_telemetry.announce_usage_achievements(bot, ["first_day"], SimpleNamespace(id=5), 1, card))
    kwargs = msg.edit.await_args.kwargs
    assert kwargs["embed"].image.url == "attachment://pp_distribution.png"
    assert kwargs["attachments"] == msg.attachments


def test_usage_achievement_edit_keeps_progress_chart_inside_embed():
    """/progress y d.progress: el aviso 'Logro: ...' tampoco debe sacar progress.png del embed."""
    from services import command_telemetry
    sent = discord.Embed(title="Progreso")
    sent.set_image(url="https://media.discordapp.net/attachments/111/333/progress.png?ex=1&width=900")
    att = SimpleNamespace(filename="progress.png", url="https://cdn.discordapp.com/attachments/111/333/progress.png?ex=2")
    msg = SimpleNamespace(embeds=[sent], attachments=[att], edit=AsyncMock())
    bot = SimpleNamespace(admin_repo=SimpleNamespace(resolve_language=AsyncMock(return_value="es")))

    async def card():
        return msg

    asyncio.run(command_telemetry.announce_usage_achievements(bot, ["osu_variety_5"], SimpleNamespace(id=5), 1, card))
    kwargs = msg.edit.await_args.kwargs
    assert kwargs["embed"].image.url == "attachment://progress.png"
    assert kwargs["attachments"] == [att]
