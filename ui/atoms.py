import discord
from datetime import datetime, timezone

class DaletAtomsMeta(type):
    @property
    def VERSION(cls) -> str:
        try:
            from services.changelog_service import ChangelogService
            return ChangelogService.get_version()
        except Exception:
            return "v5.1.0"


class DaletAtoms(metaclass=DaletAtomsMeta):
    """Design Tokens e Identidad Visual de Dalet."""

    # --- Versión de Dalet (Fallback estático) ---
    VERSION = "v5.1.0"

    # --- Apoyo (Ko-fi): solo se muestra si alguien lo busca, nada queda tras un pago ---
    KOFI_URL = "https://ko-fi.com/daletproyect"
    SUPPORT_INVITE_URL = "https://discord.gg/J6UTSP8gz"  # Spec-031: servidor de soporte de Dalet

    # --- Paleta de Colores ---
    COLOR_PRIMARY = discord.Color.from_rgb(255, 105, 180)  # #FF69B4 (Dalet Pink)
    COLOR_DARK = discord.Color.from_rgb(24, 24, 27)        # #18181B (Zinc Dark)
    COLOR_SUCCESS = discord.Color.from_rgb(34, 197, 94)    # #22C55E (Emerald Green)
    COLOR_WARNING = discord.Color.from_rgb(245, 158, 11)   # #F59E0B (Amber Gold)
    COLOR_ERROR = discord.Color.from_rgb(239, 68, 68)      # #EF4444 (Coral Red)
    COLOR_INFO = discord.Color.from_rgb(14, 165, 233)      # #0EA5E9 (Sky Blue)
    COLOR_PURPLE = discord.Color.from_rgb(168, 85, 247)    # #A855F7 (Amethyst)

    # --- Colores por Rango / Grade ---
    GRADE_COLORS = {
        "XH": discord.Color.from_rgb(0, 229, 255),   # Platinum Diamond (Silver SS)
        "X": discord.Color.from_rgb(255, 215, 0),    # Pure Gold (Gold SS)
        "SH": discord.Color.from_rgb(0, 229, 255),   # Platinum Diamond (Silver S)
        "S": discord.Color.from_rgb(255, 215, 0),    # Pure Gold (Gold S)
        "A": discord.Color.from_rgb(34, 197, 94),    # Emerald Green
        "B": discord.Color.from_rgb(59, 130, 246),   # Royal Blue
        "C": discord.Color.from_rgb(168, 85, 247),   # Purple
        "D": discord.Color.from_rgb(239, 68, 68),    # Coral Red
        "F": discord.Color.from_rgb(113, 113, 122)   # Zinc Slate
    }

    GRADE_BADGES = {
        "XH": "SS",
        "X": "SS",
        "SH": "S",
        "S": "S",
        "A": "A",
        "B": "B",
        "C": "C",
        "D": "D",
        "F": "F"
    }

    # --- Símbolos y Marcadores Geométricos ---
    GLYPH_POINTER = "▸"
    GLYPH_SUB = "▫"
    GLYPH_PIPE = "│"
    GLYPH_STAR = "★"
    GLYPH_CORNER = "└"
    GLYPH_CHECK = "✓"
    GLYPH_CROSS = "✕"
    GLYPH_UP = "▲"
    GLYPH_DOWN = "▼"
    DIVIDER_MAIN = "─────────────────────────"
    DIVIDER_LIGHT = "┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄┄"

    # --- Glifos Tipográficos de Habilidades y Métricas ---
    GLYPH_AIM = "⌖"
    GLYPH_SPEED = "»"
    GLYPH_ACCURACY = "◎"
    GLYPH_STAMINA = "▰"
    GLYPH_READING = "⟡"
    GLYPH_PATTERNING = "◈"
    GLYPH_AGILITY = "»"
    GLYPH_PRECISION = "⊹"
    GLYPH_CHORDJACK = "▮"
    GLYPH_LN = "▥"
    GLYPH_STREAM = "≋"
    GLYPH_TECH = "⬡"
    GLYPH_VERDICT = "✦"

    # --- Glifos Funcionales (Cero Emojis) ---
    EMOJI_DALET = "✦"
    EMOJI_SUCCESS = "✓"
    EMOJI_WARNING = "▲"
    EMOJI_ERROR = "✕"
    EMOJI_INFO = "▫"

    # --- Estilos de Texto ---
    @staticmethod
    def bold(text):
        return f"**{text}**"

    @staticmethod
    def italic(text):
        return f"*{text}*"

    @staticmethod
    def code(text):
        return f"`{text}`"

    @staticmethod
    def quote(text):
        return f"> {text}"

    @staticmethod
    def badge(text):
        return f"`{text}`"

    @staticmethod
    def get_rank_color(rank: int) -> discord.Color:
        """Devuelve un color de acento basado en el rango global numérico."""
        if not rank or rank <= 0:
            return DaletAtoms.COLOR_PRIMARY
        if rank <= 1000:
            return discord.Color.from_rgb(255, 215, 0)      # Gold
        if rank <= 10000:
            return discord.Color.from_rgb(0, 229, 255)     # Diamond
        if rank <= 50000:
            return discord.Color.from_rgb(192, 192, 192)   # Silver
        if rank <= 100000:
            return discord.Color.from_rgb(205, 127, 50)    # Bronze
        return DaletAtoms.COLOR_PRIMARY

    @staticmethod
    def get_grade_color(grade: str) -> discord.Color:
        """Devuelve el color correspondiente al grade de osu!."""
        return DaletAtoms.GRADE_COLORS.get(grade.upper(), DaletAtoms.COLOR_PRIMARY)

    @staticmethod
    def format_duration(seconds: int | float) -> str:
        """Convierte segundos a formato MM:SS."""
        if not seconds or seconds < 0:
            return "0:00"
        m = int(seconds) // 60
        s = int(seconds) % 60
        return f"{m}:{s:02d}"

    @staticmethod
    def parse_timestamp_relative(iso_str: str) -> str:
        """Convierte una fecha ISO a formato Discord timestamp relativo."""
        if not iso_str:
            return ""
        try:
            clean_str = iso_str.replace("Z", "+00:00")
            dt = datetime.fromisoformat(clean_str)
            unix_ts = int(dt.timestamp())
            return f"<t:{unix_ts}:R>"
        except Exception:
            return iso_str[:10]

    # --- Application Custom Emojis (Auto-cargados al iniciar el bot) ---
    CUSTOM_EMOJIS: dict[str, str] = {}

    @classmethod
    def load_application_emojis(cls, emojis) -> int:
        """Mapea los Application Emojis de Discord en RAM por nombre en minúsculas."""
        cls.CUSTOM_EMOJIS.clear()
        for emoji in (emojis or []):
            name = getattr(emoji, "name", None)
            if name:
                emoji_id = getattr(emoji, "id", None)
                if emoji_id is not None:
                    prefix = "a" if getattr(emoji, "animated", False) else ""
                    cls.CUSTOM_EMOJIS[str(name).lower().strip()] = f"<{prefix}:{name}:{emoji_id}>"
                else:
                    cls.CUSTOM_EMOJIS[str(name).lower().strip()] = str(emoji)
        return len(cls.CUSTOM_EMOJIS)

    @classmethod
    def resolve_custom_emoji(cls, name: str) -> str | None:
        """Resuelve un nombre de emoji custom (ej. 'dalet_stare') a '<:dalet_stare:ID>'."""
        if not name:
            return None
        return cls.CUSTOM_EMOJIS.get(str(name).lower().strip())

    @classmethod
    def get_grade_emoji(cls, grade: str, suffix: str = "") -> str:
        """Devuelve el emoji custom del grade ('grade_s') o hace fallback al badge limpio."""
        g = (grade or "?").upper().strip()
        custom = cls.CUSTOM_EMOJIS.get(f"grade_{g.lower()}")
        if custom:
            return f"{custom} ({suffix})" if suffix else custom
        badge_txt = cls.GRADE_BADGES.get(g, g)
        return f"{badge_txt} ({suffix})" if suffix else f"`{badge_txt}`"

    @classmethod
    def get_mode_emoji(cls, mode: str) -> str:
        """Devuelve el emoji custom del modo de osu! ('mode_osu') si está disponible."""
        m = (mode or "osu").lower().strip()
        alias_map = {"std": "osu", "standard": "osu", "catch": "fruits", "ctb": "fruits"}
        m = alias_map.get(m, m)
        return cls.CUSTOM_EMOJIS.get(f"mode_{m}", "")

    @classmethod
    def get_dalet_reaction_emojis(cls) -> list[str]:
        """Devuelve la lista ordenada de nombres de emojis propios de Dalet ('dalet_*')."""
        return sorted(name for name in cls.CUSTOM_EMOJIS if name.startswith("dalet_"))
