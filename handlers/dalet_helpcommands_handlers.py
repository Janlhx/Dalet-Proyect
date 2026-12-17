"""
Handler (Cog) para el Comando de Ayuda Personalizado de Dalet.

Sistema interactivo y paginado con botones, categorías de slash commands,
comandos de prefijo y un banner visual en la portada.
"""
import os
import discord
from discord.ext import commands
from discord.ui import View, Button, Modal, TextInput, Select
from ui.organisms import DaletOrganisms
from ui.molecules import DaletMolecules
from ui.atoms import DaletAtoms

# ─── URL pública del banner (Dibujo original en Paint de Dalet) ──────────────
BANNER_URL: str | None = "https://raw.githubusercontent.com/Janlhx/Dalet-Proyect/main/assets/bannersito.png"
BANNER_FILE_PATH = "assets/bannersito.png"

# ─── Definición de categorías del menú ──────────────────────────────────────

# Spanish categories
SLASH_CATEGORIES_ES = {
    "IA & Chat": {
        "color": discord.Color.from_rgb(139, 92, 246),  # #8B5CF6 Violeta Amatista
        "card_desc": "Charla, resúmenes y lore.\n`@Dalet` `/resumir` `/lore`",
        "subtitle": "Lo principal: háblale como a alguien del chat. Recuerda a la gente, aprende cómo es cada uno y busca en la web.",
        "commands": [
            ("@Dalet / Dalet",    "Habla con Dalet (memoria L0–L3 + `PersonaInsights`), busca en la web o mándale una imagen para que la vea"),
            ("/resumir",          "Resumen rápido de lo hablado en el canal"),
            ("/lore",             "Busca momentos o temas pasados del chat"),
            ("/moments",          "Bromas internas: nacen cuando varias personas se ríen de algo que dije (`d.moments`)"),
            ("/opinions",         "`Admin` Mis opiniones: las de siempre y las que aprendí hablando (las mismas en todos los servidores) (`d.opinions`)"),
            ("/proactive",        "`Admin` Activa respuestas espontáneas en el canal"),
            ("/reactive",         "`Admin` Cuándo responde: `all`, `mention` (solo @ o respuestas) u `off` (`d.reactive`)"),
        ]
    },
    "osu!": {
        "color": discord.Color.from_rgb(255, 94, 158),  # #FF5E9E Rosa osu!
        "card_desc": "Bancho, Akatsuki & Gatari.\n`/op` `/recent` `/top` `/map`",
        "subtitle": "Estadísticas multi-servidor (Bancho, Akatsuki Vanilla/Relax, Gatari) y 4 modos (`-std`, `-mania`, `-taiko`, `-ctb`).",
        "commands": [
            ("/op",               "Perfil general, rango y PP (`d.op`, `d.op mania`, `-aka`, `-rx`, `-gatari`)"),
            ("/recent",           "Última jugada con PP en fail, `if FC` y un comentario mío (`d.rs`, `d.rs mania`, `d.rp`, `best`, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`)"),
            ("/top",              "Top 5 plays con `if FC` y mi opinión (`d.top`, `d.top taiko`, `d.rb`, `acc`, `+mods`, `-aka`, `-rx`, `-gatari`)"),
            ("/map",              "Info técnica de beatmap + tabla PP `95/98/99/100%` (`d.m`, funciona sobre embeds de otros bots)"),
            ("/recommend",        "Mapas modernos recomendados según tus skills y `+mods` (`d.rec`, `aim`, `streams`, `farm`, `tech`)"),
            ("/skills",           "Radar 5D y veredicto consciente de nivel (`APEX`, `ALL-ROUNDER`, `SPECIALIST`, `+mods`)"),
            ("/compare",          "Tus mejores jugadas en un mapa (`d.c`, `d.mapcompare`, `d.compareplay`, lee Bathbot/owo)"),
            ("/usercompare",      "Comparativa Head-to-Head 1v1 entre dos jugadores (`d.usercompare`, `d.vs`, `d.uc`)"),
            ("/progress",         "Gráfico histórico de progreso de PP (`d.prog`)"),
            ("/achievements",     "Tus logros por páginas: resumen y una por categoría (`d.logros`, `d.ach jugadas`)"),
            ("/coach",            "Analiza tu replay `.osr`: timing, misses y lo que hiciste bien (`d.coach` adjunto o respondiendo, 5 al día)"),
            ("/firsts",           "Récords #1 globales del jugador (`d.op1s`, `-aka`, `-rx`, `-gatari`)"),
            ("/rank",             "Ranking osu! del servidor filtrable por modo (`d.rank -mania`)"),
            ("/link",             "Vincular cuenta por servidor (`d.link <user> [-aka|-rx|-gatari]`)"),
            ("/unlink",           "Desvincular tu cuenta de osu! (`d.unlink [-aka|-rx|-gatari|all]`)"),
        ]
    },
    "Servidor": {
        "color": discord.Color.from_rgb(56, 189, 248),  # #38BDF8 Cyan Cielo
        "card_desc": "Info, actividad y buzón.\n`/info` `/stats` `/feedback`",
        "subtitle": "Información del bot, actividad social y sugerencias.",
        "commands": [
            ("/info",             "Estado y versión actual de Dalet"),
            ("/changelog",        "Últimas novedades y cambios"),
            ("/stats",            "Actividad de mensajes de un usuario"),
            ("/userinfo",         "Datos y antigüedad de una cuenta"),
            ("/serverinfo",       "Información general del servidor"),
            ("/ping",             "Latencia del bot en milisegundos (`d.ping`, `d.ms`)"),
            ("/feedback",         "Envía sugerencias o bugs en privado a Litxe"),
            ("/donate",           "Enlace de Ko-fi por si quieres apoyar a Dalet (`d.donate`). Todo sigue siendo gratis"),
            ("/supporter",        "Membresía de Ko-fi: tu estado o qué incluye (`d.supporter`). Lo gratis no cambia"),
            ("/privacy me",       "Ver qué guarda Dalet sobre ti (`d.privacy`)"),
            ("/privacy forget",   "Borrar tus mensajes, recuerdos y perfil (`d.forget`)"),
            ("/privacy optout",   "Que Dalet deje de recordarte (`optin` para volver)"),
        ]
    },
    "Admin": {
        "color": discord.Color.from_rgb(244, 63, 94),   # #F43F5E Carmesí Admin
        "card_desc": "Idioma, bienvenida y canales.\n`/language` `/lock`",
        "subtitle": "Preferencia de idioma personal o ajustes generales del servidor.",
        "commands": [
            ("/language",         "Cambiar tu idioma personal (`d.lang es|en|auto`) o el del servidor (`Admin`)"),
            ("/setname",          "`Admin` Cambiar el apodo al que responde Dalet"),
            ("/setwelcome",       "`Admin` Definir canal de bienvenidas"),
            ("/removewelcome",    "`Admin` Desactivar mensajes de bienvenida"),
            ("/lock",             "`Admin` Bloquear comandos de Dalet en este canal"),
            ("/unlock",           "`Admin` Desbloquear comandos en este canal"),
            ("/channelstatus",    "Ver estado de bloqueo e IA del canal (`d.cs`)"),
            ("/privacy server",   "`Admin` Activar/desactivar registro de mensajes y memoria de IA"),
        ]
    },
    "Extras": {
        "color": discord.Color.from_rgb(16, 185, 129),  # #10B981 Esmeralda Seguridad
        "card_desc": "Moderación ligera.\n`/mod setup` `status`",
        "subtitle": "Moderación ligera y opcional: anti-flood con timeout y filtros de enlaces adultos y scams. Sin IA.",
        "commands": [
            ("/mod setup",        "`Admin` Configuración rápida de moderación"),
            ("/mod status",       "Ver módulos activos y estado actual"),
            ("/mod toggle",       "`Admin` Encender o apagar un filtro"),
            ("/mod ignore",       "`Admin` Eximir un canal de la moderación"),
            ("/mod action",       "`Admin` Castigo por defecto (`notify` o `timeout`)"),
            ("/mod timeout",      "`Admin` Duración del aislamiento en minutos"),
            ("/mod channel",      "`Admin` Canal para alertas de moderación"),
            ("/mod off",          "`Admin` Apagar toda la auto-moderación"),
        ]
    },
}

# English categories (Default)
SLASH_CATEGORIES_EN = {
    "AI & Chat": {
        "color": discord.Color.from_rgb(139, 92, 246),  # #8B5CF6 Amethyst Violet
        "card_desc": "Chat, digests & channel lore.\n`@Dalet` `/resumir` `/lore`",
        "subtitle": "The main thing: talk to her like anyone else in chat. She remembers people, learns how each one is, and can search the web.",
        "commands": [
            ("@Dalet / Dalet",    "Chat with Dalet (L0–L3 memory + `PersonaInsights`), search the web, or send her an image to look at"),
            ("/resumir",          "Quick summary of recent channel chat"),
            ("/lore",             "Search past topics and server moments"),
            ("/moments",          "Inside jokes: born when several people laugh at something I said (`d.moments`)"),
            ("/opinions",         "`Admin` My opinions: the ones I always have and the ones I learned talking (same in every server) (`d.opinions`)"),
            ("/proactive",        "`Admin` Toggle spontaneous replies in this channel"),
            ("/reactive",         "`Admin` When she answers: `all`, `mention` (only @ or replies) or `off` (`d.reactive`)"),
        ]
    },
    "osu!": {
        "color": discord.Color.from_rgb(255, 94, 158),  # #FF5E9E osu! Pink
        "card_desc": "Bancho, Akatsuki & Gatari.\n`/op` `/recent` `/top` `/map`",
        "subtitle": "Multi-server stats (Bancho, Akatsuki Vanilla/Relax, Gatari) across all 4 game modes (`-std`, `-mania`, `-taiko`, `-ctb`).",
        "commands": [
            ("/op",               "Profile card, rank, and PP (`d.op`, `d.op mania`, `-aka`, `-rx`, `-gatari`)"),
            ("/recent",           "Recent play with Fail PP, `if FC` and a line from me (`d.rs`, `d.rs mania`, `d.rp`, `best`, `pass`, `+mods`, `-aka`, `-rx`, `-gatari`)"),
            ("/top",              "Top 5 scores with `if FC` and my take (`d.top`, `d.top taiko`, `d.rb`, `acc`, `+mods`, `-aka`, `-rx`, `-gatari`)"),
            ("/map",              "Beatmap info & `95/98/99/100%` PP table (`d.m`, works on other bots' embeds too)"),
            ("/recommend",        "Modern beatmap recommendations tailored to your skills & `+mods` (`d.rec`, `aim`, `streams`, `farm`, `tech`)"),
            ("/skills",           "5D skill radar and level-aware verdict (`APEX`, `ALL-ROUNDER`, `SPECIALIST`, `+mods`)"),
            ("/compare",          "Your best scores on a beatmap (`d.c`, `d.mapcompare`, `d.compareplay`, reads Bathbot/owo)"),
            ("/usercompare",      "1v1 Head-to-head player comparison & duels (`d.usercompare`, `d.vs`, `d.uc`)"),
            ("/progress",         "Historical PP progress chart (`d.prog`)"),
            ("/achievements",     "Your achievements in pages: a summary plus one per category (`d.achievements`, `d.ach plays`)"),
            ("/coach",            "Analyzes your `.osr` replay: timing, misses and what you did well (`d.coach` attached or as a reply, 5 a day)"),
            ("/firsts",           "Global #1 scores for a player (`d.op1s`, `-aka`, `-rx`, `-gatari`)"),
            ("/rank",             "Server osu! leaderboard filterable by mode (`d.rank -mania`)"),
            ("/link",             "Link your osu! account per server (`d.link <user> [-aka|-rx|-gatari]`)"),
            ("/unlink",           "Unlink your osu! account (`d.unlink [-aka|-rx|-gatari|all]`)"),
        ]
    },
    "Server": {
        "color": discord.Color.from_rgb(56, 189, 248),  # #38BDF8 Sky Cyan
        "card_desc": "Bot info, stats & feedback.\n`/info` `/stats` `/feedback`",
        "subtitle": "Bot status, member activity, and feedback.",
        "commands": [
            ("/info",             "Dalet's status and current version"),
            ("/changelog",        "Latest updates and release notes"),
            ("/stats",            "Message activity for a member"),
            ("/userinfo",         "Account and join details"),
            ("/serverinfo",       "Server overview and member count"),
            ("/ping",             "Bot latency in milliseconds (`d.ping`, `d.ms`)"),
            ("/feedback",         "Send private suggestions or bugs to Litxe"),
            ("/donate",           "Ko-fi link if you want to support Dalet (`d.donate`). Everything stays free"),
            ("/supporter",        "Ko-fi membership: your status or what it includes (`d.supporter`). Free stays the same"),
            ("/privacy me",       "See what Dalet stores about you (`d.privacy`)"),
            ("/privacy forget",   "Delete your messages, memories and profile (`d.forget`)"),
            ("/privacy optout",   "Stop Dalet from remembering you (`optin` to undo)"),
        ]
    },
    "Admin": {
        "color": discord.Color.from_rgb(244, 63, 94),   # #F43F5E Admin Crimson
        "card_desc": "Language, welcome & locks.\n`/language` `/lock`",
        "subtitle": "Personal language preference and general server settings.",
        "commands": [
            ("/language",         "Set your personal language (`d.lang es|en|auto`) or server default (`Admin`)"),
            ("/setname",          "`Admin` Change the nickname Dalet responds to"),
            ("/setwelcome",       "`Admin` Set the welcome message channel"),
            ("/removewelcome",    "`Admin` Disable welcome messages"),
            ("/lock",             "`Admin` Lock Dalet commands in this channel"),
            ("/unlock",           "`Admin` Unlock commands in this channel"),
            ("/channelstatus",    "View lock and AI status for this channel (`d.cs`)"),
            ("/privacy server",   "`Admin` Turn message logging and AI memory on or off"),
        ]
    },
    "Extras": {
        "color": discord.Color.from_rgb(16, 185, 129),  # #10B981 Safety Emerald
        "card_desc": "Light moderation.\n`/mod setup` `status`",
        "subtitle": "Light, optional moderation: anti-flood with timeout plus adult-link and scam filters. No AI.",
        "commands": [
            ("/mod setup",        "`Admin` Quick auto-moderation setup"),
            ("/mod status",       "View active filters and status"),
            ("/mod toggle",       "`Admin` Enable or disable a filter"),
            ("/mod ignore",       "`Admin` Exempt a channel from moderation"),
            ("/mod action",       "`Admin` Default penalty (`notify` or `timeout`)"),
            ("/mod timeout",      "`Admin` Timeout duration in minutes"),
            ("/mod channel",      "`Admin` Channel for moderation alerts"),
            ("/mod off",          "`Admin` Disable all auto-moderation"),
        ]
    },
}

# Default backwards-compatible alias
SLASH_CATEGORIES = SLASH_CATEGORIES_EN


# ─── Modal para saltar a página ──────────────────────────────────────────────

class PageInputModal(Modal):
    """Modal emergente que pide un número de categoría."""
    def __init__(self, pages_view, lang: str = "en"):
        self.pages_view = pages_view
        self.lang = lang
        title = "Ir a Categoría" if lang == "es" else "Go to Category"
        super().__init__(title=title)
        total = len(self.pages_view.pages) - 1
        label = "Número de Categoría" if lang == "es" else "Category Number"
        ph = f"Escribe el número (1-{total})" if lang == "es" else f"Enter number (1-{total})"
        self.page_number = TextInput(
            label=label,
            placeholder=ph,
            required=True,
            max_length=2,
        )
        self.add_item(self.page_number)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            num = int(self.page_number.value)
            total = len(self.pages_view.pages) - 1
            if 1 <= num <= total:
                self.pages_view.index = num
                await self.pages_view.update_page(interaction)
            else:
                err_msg = f"Número fuera de rango. Usa entre 1 y {total}." if self.lang == "es" else f"Out of range. Please enter 1 to {total}."
                await interaction.response.send_message(err_msg, ephemeral=True)
        except ValueError:
            err_val = "Eso no es un número válido." if self.lang == "es" else "That is not a valid number."
            await interaction.response.send_message(err_val, ephemeral=True)


# ─── Select menu de categorías ───────────────────────────────────────────────

class CategorySelect(Select):
    """Menú desplegable para saltar directamente a una categoría."""
    def __init__(self, pages_view, category_names: list[str], lang: str = "en"):
        self.pages_view = pages_view
        self.lang = lang
        home_lbl = "Portada" if lang == "es" else "Overview"
        home_desc = "Volver a la portada principal" if lang == "es" else "Return to main overview"
        placeholder = "Ir a una categoría..." if lang == "es" else "Select a category..."
        options = [
            discord.SelectOption(label=home_lbl, value="0", description=home_desc)
        ]
        for i, name in enumerate(category_names, start=1):
            desc = f"Ver comandos de {name}" if lang == "es" else f"View {name} commands"
            options.append(
                discord.SelectOption(label=name, value=str(i), description=desc)
            )
        super().__init__(
            placeholder=placeholder,
            options=options,
            custom_id="help_category_select"
        )

    async def callback(self, interaction: discord.Interaction):
        self.pages_view.index = int(self.values[0])
        await self.pages_view.update_page(interaction)


# ─── Vista principal del paginador ───────────────────────────────────────────

class HelpPaginator(View):
    """Vista con botones de navegación y select menu de categorías."""
    def __init__(self, pages: list[discord.Embed], category_names: list[str], lang: str = "en"):
        super().__init__(timeout=300)
        self.pages = pages
        self.index = 0
        self.lang = lang
        if lang == "es":
            self.previous_button.label = "Anterior"
            self.home_button.label = "Portada"
            self.goto_button.label = "Ir a..."
            self.next_button.label = "Siguiente"
        else:
            self.previous_button.label = "Previous"
            self.home_button.label = "Overview"
            self.goto_button.label = "Go to..."
            self.next_button.label = "Next"

        self.select = CategorySelect(self, category_names, lang=lang)
        self.add_item(self.select)
        self.update_buttons()

    def update_buttons(self):
        self.previous_button.disabled = self.index == 0
        self.home_button.disabled = self.index == 0
        self.next_button.disabled = self.index == len(self.pages) - 1

    async def update_page(self, interaction: discord.Interaction):
        self.update_buttons()
        if not interaction.response.is_done():
            await interaction.response.edit_message(embed=self.pages[self.index], view=self)
        else:
            await interaction.edit_original_response(embed=self.pages[self.index], view=self)

    @discord.ui.button(label="Anterior", style=discord.ButtonStyle.grey, row=1)
    async def previous_button(self, interaction: discord.Interaction, button: Button):
        if self.index > 0:
            self.index -= 1
            await self.update_page(interaction)
        else:
            await interaction.response.defer()

    @discord.ui.button(label="Portada", style=discord.ButtonStyle.blurple, row=1)
    async def home_button(self, interaction: discord.Interaction, button: Button):
        self.index = 0
        await self.update_page(interaction)

    @discord.ui.button(label="Ir a...", style=discord.ButtonStyle.green, row=1)
    async def goto_button(self, interaction: discord.Interaction, button: Button):
        modal = PageInputModal(self, lang=self.lang)
        await interaction.response.send_modal(modal)

    @discord.ui.button(label="Siguiente", style=discord.ButtonStyle.grey, row=1)
    async def next_button(self, interaction: discord.Interaction, button: Button):
        if self.index < len(self.pages) - 1:
            self.index += 1
            await self.update_page(interaction)
        else:
            await interaction.response.defer()

    async def on_timeout(self):
        """Deshabilitar todos los componentes al vencer el timeout."""
        for item in self.children:
            item.disabled = True


# ─── Constructor de páginas de ayuda ─────────────────────────────────────────

def build_help_pages(bot, user, server_lang: str = "en") -> tuple[list[discord.Embed], list[str]]:
    """Construye las páginas del menú de ayuda según el idioma efectivo."""
    categories = SLASH_CATEGORIES_ES if server_lang == "es" else SLASH_CATEGORIES_EN
    pages = []
    category_names = []

    for cat_name, cat_data in categories.items():
        category_names.append(cat_name)
        embed = discord.Embed(
            title=cat_name,
            color=cat_data["color"],
        )
        subtitle = cat_data.get("subtitle", "")
        header = f"*{subtitle}*\n\n" if subtitle else ""
        cmd_lines = [
            f"{DaletAtoms.GLYPH_POINTER} **`{cmd}`** — {desc}"
            for cmd, desc in cat_data["commands"]
        ]
        embed.description = header + "\n".join(cmd_lines)

        footer_txt = (
            f"Dalet · Página {len(pages)+1} de {len(categories)}  │  Escribe / para autocompletar"
            if server_lang == "es"
            else f"Dalet · Page {len(pages)+1} of {len(categories)}  │  Type / to autocomplete"
        )
        embed.set_footer(
            text=footer_txt,
            icon_url=bot.user.avatar.url if bot.user and bot.user.avatar else None
        )
        pages.append(embed)

    version = DaletAtoms.VERSION
    if server_lang == "es":
        portada_desc = (
            f"Hola, **{user.display_name}**. Soy **Dalet {version}**.\n"
            f"Elige una categoría en el menú de abajo para ver sus comandos:"
        )
        footer_cover = f"Dalet {version}  │  osu! skin: miketakular  │  /changelog • /feedback • /donate"
    else:
        portada_desc = (
            f"Hello, **{user.display_name}**. I'm **Dalet {version}**.\n"
            f"Pick a category from the menu below to see its commands:"
        )
        footer_cover = f"Dalet {version}  │  osu! skin: miketakular  │  /changelog • /feedback • /donate"

    portada = discord.Embed(
        title=f"{DaletAtoms.EMOJI_DALET} Dalet {version} {DaletAtoms.GLYPH_PIPE} {'Guía de Comandos' if server_lang == 'es' else 'Command Guide'}",
        description=portada_desc,
        color=DaletAtoms.COLOR_PRIMARY,
    )
    for i, name in enumerate(category_names, start=1):
        card_text = categories[name].get("card_desc", categories[name].get("subtitle", ""))
        portada.add_field(
            name=f"`{i}.` {name}",
            value=card_text,
            inline=True,
        )

    portada.set_footer(
        text=footer_cover,
        icon_url=bot.user.avatar.url if bot.user and bot.user.avatar else None
    )
    if BANNER_URL:
        portada.set_image(url=BANNER_URL)

    pages.insert(0, portada)
    return pages, category_names


# ─── Apoyo / Ko-fi (/donate y d.donate comparten este embed) ─────────────────

_DONATE_TEXT = {
    "en": {
        "title": "Support Dalet",
        "body": (
            "I'm free and I'm staying free. Nothing of mine is locked behind a payment.\n\n"
            "If you still want to help pay for the servers and the AI that keep me awake, "
            "Litxe has a Ko-fi: [ko-fi.com/daletproyect]({url})\n\n"
            "Not required. Talking to me is already enough."
        ),
        "button": "Ko-fi",
    },
    "es": {
        "title": "Apoyar a Dalet",
        "body": (
            "Soy gratis y lo voy a seguir siendo. Nada mío queda bloqueado detrás de un pago.\n\n"
            "Si igual quieres ayudar a pagar los servidores y la IA que me mantienen despierta, "
            "Litxe tiene un Ko-fi: [ko-fi.com/daletproyect]({url})\n\n"
            "No es obligatorio. Con que me hables ya está bien."
        ),
        "button": "Ko-fi",
    },
}


def build_donate_embed(bot, lang: str = "en") -> discord.Embed:
    """Tarjeta discreta con el enlace de Ko-fi. Solo aparece cuando alguien usa /donate o d.donate."""
    txt = _DONATE_TEXT["es" if lang == "es" else "en"]
    embed = discord.Embed(
        title=f"{DaletAtoms.GLYPH_VERDICT} {txt['title']}",
        description=txt["body"].format(url=DaletAtoms.KOFI_URL),
        color=DaletAtoms.COLOR_PRIMARY,
    )
    if bot.user and bot.user.display_avatar:
        embed.set_thumbnail(url=bot.user.display_avatar.url)
    DaletMolecules.add_standard_footer(embed, context_text=f"{DaletAtoms.VERSION} │ Litxe")
    return embed


def build_donate_view(lang: str = "en") -> View:
    """Botón de enlace (sin callback, Discord abre la URL directamente)."""
    txt = _DONATE_TEXT["es" if lang == "es" else "en"]
    view = View(timeout=None)
    view.add_item(Button(label=txt["button"], style=discord.ButtonStyle.link, url=DaletAtoms.KOFI_URL))
    return view


# ─── Help Command ─────────────────────────────────────────────────────────────

class CustomHelpCommand(commands.HelpCommand):
    """Reemplaza el comando de ayuda por defecto con un panel visual e interactivo."""

    async def send_bot_help(self, mapping):
        ctx = self.context
        server_lang = "en"
        if hasattr(ctx.bot, "admin_repo"):
            guild_id = ctx.guild.id if ctx.guild else None
            server_lang = await ctx.bot.admin_repo.resolve_language(ctx.author.id, guild_id, default="en")

        pages, category_names = build_help_pages(ctx.bot, ctx.author, server_lang=server_lang)
        view = HelpPaginator(pages, category_names, lang=server_lang)

        if BANNER_URL:
            await ctx.send(embed=pages[0], view=view)
        elif os.path.exists(BANNER_FILE_PATH):
            banner_file = discord.File(BANNER_FILE_PATH, filename="dalet_help_banner.jpg")
            pages[0].set_image(url="attachment://dalet_help_banner.jpg")
            await ctx.send(embed=pages[0], view=view, file=banner_file)
        else:
            if ctx.bot.user and ctx.bot.user.avatar:
                pages[0].set_thumbnail(url=ctx.bot.user.avatar.url)
            await ctx.send(embed=pages[0], view=view)


async def setup(bot):
    bot.help_command = CustomHelpCommand()
