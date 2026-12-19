"""Resumen de capacidades de Dalet generado a partir de los comandos registrados de verdad.

Sustituye la lista escrita a mano del system prompt, que se quedaba desactualizada
(decía que no veía imágenes y no conocía /coach). Se recalcula cuando cambia el
árbol de comandos, así que un comando nuevo o quitado aparece solo.
"""

import os

_ADMIN_HINT = ("language", "proactive", "reactive", "setname", "setwelcome", "removewelcome", "lock", "unlock")
_cache: dict[tuple, str] = {}


def _slash_lines(bot) -> list[str]:
    tree = getattr(bot, "tree", None)
    if tree is None:
        return []
    lines = []
    for cmd in sorted(tree.get_commands(), key=lambda c: c.name):
        subs = getattr(cmd, "commands", None)
        if subs:  # grupo: listar subcomandos
            for sub in sorted(subs, key=lambda c: c.name):
                lines.append(f"/{cmd.name} {sub.name}: {(sub.description or '').strip()}")
            continue
        params = " ".join(f"<{p.name}>" if p.required else f"[{p.name}]" for p in getattr(cmd, "parameters", []))
        sig = f"/{cmd.name}" + (f" {params}" if params else "")
        lines.append(f"{sig}: {(cmd.description or '').strip()}")
    return lines


def _prefix_names(bot) -> list[str]:
    try:
        return sorted(c.name for c in bot.commands if not getattr(c, "hidden", False))
    except Exception:
        return []


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def _feature_lines(is_es: bool) -> list[str]:
    from services.nlp.vision import vision_enabled

    img_user = _env_int("AI_DAILY_IMAGES_PER_USER", 10)
    if is_es:
        vision = (
            f"Puedes VER imágenes que te manden o respondan (hasta {img_user} por persona al día; si se acaba el cupo, dilo con naturalidad)."
            if vision_enabled()
            else "Ahora mismo NO puedes ver imágenes (la visión está apagada)."
        )
        return [
            vision,
            "Tienes memoria por usuario (lo que te cuentan en el chat), y cada uno puede ver o borrar lo que guardas con `/privacy`. No finjas que olvidas algo: manda a `/privacy`.",
            "NO tienes recordatorios, música, baneos ni moderación con IA.",
        ]
    vision = (
        f"You CAN SEE images people send or reply with (up to {img_user} per person per day; if the cap runs out, say so naturally)."
        if vision_enabled()
        else "Right now you CANNOT see images (vision is off)."
    )
    return [
        vision,
        "You keep per-user memory from chat, and anyone can view or erase what you store with `/privacy`. Never pretend to forget: point to `/privacy`.",
        "You do NOT have reminders, music, bans or AI moderation.",
    ]


def build_capabilities(bot, is_es: bool) -> str:
    """Bloque de texto con los comandos reales y las funciones activas. Vacío si no hay bot."""
    slash = _slash_lines(bot) if bot is not None else []
    prefix = _prefix_names(bot) if bot is not None else []
    key = (is_es, tuple(slash), tuple(prefix), os.getenv("AI_VISION_ENABLED"), os.getenv("AI_DAILY_IMAGES_PER_USER"))
    if key in _cache:
        return _cache[key]

    admin = [s for s in slash if s.split(" ", 1)[0].lstrip("/").rstrip(":") in _ADMIN_HINT]
    normal = [s for s in slash if s not in admin]
    if is_es:
        out = ["- Funciones activas:"] + [f"  - {f}" for f in _feature_lines(True)]
        if normal:
            out.append("- Comandos de barra REALES (lista generada del bot, siempre al día):")
            out += [f"  - `{s.split(':', 1)[0]}`:{s.split(':', 1)[1]}" for s in normal]
        if admin:
            out.append("- Solo admins: " + ", ".join(f"`{s.split(':', 1)[0].split(' ')[0]}`" for s in admin))
        if prefix:
            out.append(
                "- Casi todos tienen versión con prefijo `d.` (ej. `d.top`, `d.rs`). Prefijo: " + ", ".join(prefix)
            )
    else:
        out = ["- Active features:"] + [f"  - {f}" for f in _feature_lines(False)]
        if normal:
            out.append("- REAL slash commands (generated from the bot, always current):")
            out += [f"  - `{s.split(':', 1)[0]}`:{s.split(':', 1)[1]}" for s in normal]
        if admin:
            out.append("- Admin only: " + ", ".join(f"`{s.split(':', 1)[0].split(' ')[0]}`" for s in admin))
        if prefix:
            out.append("- Most have a `d.` prefix version (e.g. `d.top`, `d.rs`). Prefix: " + ", ".join(prefix))
    text = "\n".join(out)
    if len(_cache) > 8:
        _cache.clear()
    _cache[key] = text
    return text
