"""Piezas compartidas de handlers/dalet_osucommands.py (Spec-034 fase 2)."""

import logging

logger = logging.getLogger("dalet.handlers.osu")


# Spec-029: un comando por acción. Los atajos por modo (d.rsm, d.topt, d.opc...) son alias
# del comando principal; el alias que escribiste decide el modo por defecto.
RECENT_MODE_ALIASES = {
    "rsm": "mania",
    "rsmania": "mania",
    "recentmania": "mania",
    "rm": "mania",
    "rst": "taiko",
    "rstaiko": "taiko",
    "recenttaiko": "taiko",
    "rt": "taiko",
    "rsc": "fruits",
    "rsctb": "fruits",
    "recentctb": "fruits",
    "rc": "fruits",
}


TOP_MODE_ALIASES = {
    "topm": "mania",
    "topmania": "mania",
    "otopm": "mania",
    "topt": "taiko",
    "toptaiko": "taiko",
    "otopt": "taiko",
    "topc": "fruits",
    "topctb": "fruits",
    "otopc": "fruits",
}


PROFILE_MODE_ALIASES = {
    "opm": "mania",
    "opmania": "mania",
    "mania": "mania",
    "opt": "taiko",
    "optaiko": "taiko",
    "taiko": "taiko",
    "opc": "fruits",
    "opctb": "fruits",
    "ctb": "fruits",
    "catch": "fruits",
}


def mode_from_alias(invoked_with: str | None, table: dict, default: str = "osu") -> str:
    return table.get((invoked_with or "").lower(), default)


# Modos de juego válidos
VALID_MODES = {"osu", "taiko", "fruits", "mania"}


MODE_FLAG_ALIASES = {
    "osu": "osu",
    "std": "osu",
    "standard": "osu",
    "o": "osu",
    "taiko": "taiko",
    "tko": "taiko",
    "t": "taiko",
    "fruits": "fruits",
    "ctb": "fruits",
    "catch": "fruits",
    "c": "fruits",
    "mania": "mania",
    "mna": "mania",
    "m": "mania",
}


SERVER_FLAG_ALIASES = {
    "bancho": "bancho",
    "official": "bancho",
    "akatsuki": "akatsuki",
    "aka": "akatsuki",
    "vn": "akatsuki",
    "rx": "akatsuki_rx",
    "relax": "akatsuki_rx",
    "akatsuki_rx": "akatsuki_rx",
    "akarx": "akatsuki_rx",
    "aka-rx": "akatsuki_rx",
    "ap": "akatsuki_ap",
    "autopilot": "akatsuki_ap",
    "akatsuki_ap": "akatsuki_ap",
    "akaap": "akatsuki_ap",
    "aka-ap": "akatsuki_ap",
    "gatari": "gatari",
    "gat": "gatari",
}


SERVER_PRIMARY_FLAG = {
    "bancho": "",
    "akatsuki": " -aka",
    "akatsuki_rx": " -rx",
    "akatsuki_ap": " -ap",
    "gatari": " -gatari",
}


FILTER_FLAG_ALIASES = {
    "best": "best",
    "-b": "best",
    "-best": "best",
    "recent": "recent",
    "-r": "recent",
    "-recent": "recent",
    "rb": "recent",
    "pass": "pass",
    "passes": "pass",
    "-p": "pass",
    "-pass": "pass",
    "acc": "acc",
    "accuracy": "acc",
    "-a": "acc",
    "-acc": "acc",
    "pp": "pp",
    "-pp": "pp",
    "last": "last",
}
