"""Editar una tarjeta que ya lleva una imagen adjunta (gráfica de PP, progreso) sin duplicarla.

Cuando Discord devuelve el mensaje enviado, `message.embeds[0].image.url` ya no es
`attachment://pp_distribution.png` sino la URL del CDN de ese adjunto. Si editamos el mensaje con
ese embed, la imagen del embed deja de "reclamar" el adjunto y Discord muestra la imagen dos
veces: una dentro del embed (por la URL del CDN) y otra como archivo suelto debajo.

`reattach_embed_images` vuelve a apuntar la imagen (y la miniatura) a `attachment://<archivo>`
cuando esa URL es la de uno de los adjuntos del propio mensaje, así la edición conserva una sola.
"""

from urllib.parse import urlparse


def _path(url) -> str:
    try:
        return urlparse(str(url or "")).path
    except Exception:
        return ""


def _match_attachment(url, attachments):
    """El nombre del adjunto del mensaje al que apunta esta URL del CDN, o None."""
    if not url or str(url).startswith("attachment://"):
        return None
    path = _path(url)
    if not path:
        return None
    last = path.rsplit("/", 1)[-1].lower()
    images = []
    for att in attachments or []:
        filename = getattr(att, "filename", None)
        if not filename:
            continue
        att_path = _path(getattr(att, "url", None))
        if (att_path and att_path == path) or last == filename.lower():
            return filename
        if filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            images.append(filename)
    # Discord sirve la imagen de un adjunto desde su CDN o su proxy de medios. Si el mensaje tiene una
    # sola imagen adjunta y el embed apunta a Discord, es esa: mejor reengancharla que dejarla suelta.
    host = urlparse(str(url)).netloc.lower()
    if len(images) == 1 and host.endswith(("discordapp.com", "discordapp.net", "discord.com")):
        return images[0]
    return None


def reattach_embed_images(message, embed):
    """Devuelve el mismo embed, con imagen/miniatura apuntando de nuevo a sus adjuntos."""
    attachments = getattr(message, "attachments", None) or []
    if embed is None or not attachments:
        return embed
    try:
        name = _match_attachment(getattr(embed.image, "url", None), attachments)
        if name:
            embed.set_image(url=f"attachment://{name}")
        name = _match_attachment(getattr(embed.thumbnail, "url", None), attachments)
        if name:
            embed.set_thumbnail(url=f"attachment://{name}")
    except Exception:
        pass
    return embed


def edit_kwargs(message, embed) -> dict:
    """Argumentos para `message.edit` que conservan la gráfica dentro del embed.

    Además de volver a apuntar la imagen a `attachment://`, se mandan los adjuntos actuales en
    `attachments=`: sin esa lista Discord no vuelve a enlazar el `attachment://` con el archivo que
    ya existe y lo deja suelto encima del embed.
    """
    kwargs = {"embed": reattach_embed_images(message, embed)}
    attachments = list(getattr(message, "attachments", None) or [])
    if attachments:
        kwargs["attachments"] = attachments
    return kwargs
