import matplotlib

matplotlib.use("Agg")  # Backend no interactivo sin GUI

from ui.osu_cards.charts import OsuCharts
from ui.osu_cards.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    _calc_effective_sr,
    _format_acc,
    _format_mods,
    _format_play_pp,
    _format_stat_num,
    _get_country_flag,
    _get_skill_glyph,
    _mode_title,
    _profile_url,
    _server_title,
)
from ui.osu_cards.compare import OsuCompareCards
from ui.osu_cards.filters import OsuScoreFilters
from ui.osu_cards.maps import OsuMapCards
from ui.osu_cards.plays import OsuPlayCards
from ui.osu_cards.profile import OsuProfileCards


class OsuPresenter(OsuScoreFilters, OsuPlayCards, OsuCharts, OsuProfileCards, OsuCompareCards, OsuMapCards):
    """Presentador de UI para osu! con la identidad visual única de Dalet."""

    format_mods = staticmethod(_format_mods)
    format_acc = staticmethod(_format_acc)
    mode_title = staticmethod(_mode_title)
    server_title = staticmethod(_server_title)


async def setup(bot):
    pass
