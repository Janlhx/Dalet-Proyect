"""Límites de Discord para embeds y helpers para no pasarse nunca.

Discord rechaza el mensaje entero (HTTP 400, código 50035 "Invalid Form Body")
si cualquier parte de un embed supera su límite. Estos helpers recortan o
reparten el texto antes de enviarlo.
"""

TITLE_MAX = 256
DESCRIPTION_MAX = 4096
FIELD_NAME_MAX = 256
FIELD_VALUE_MAX = 1024
FIELDS_MAX = 25
FOOTER_MAX = 2048
EMBED_TOTAL_MAX = 6000

ELLIPSIS = "…"
CONTINUATION_NAME = "​"  # nombre invisible para los campos de continuación


def truncate(text: str, limit: int) -> str:
    """Corta el texto a `limit` caracteres, terminando en '…' si se cortó."""
    text = text or ""
    if len(text) <= limit:
        return text
    return text[: max(0, limit - len(ELLIPSIS))] + ELLIPSIS


def split_text(text: str, limit: int = FIELD_VALUE_MAX) -> list[str]:
    """Reparte el texto en trozos de como mucho `limit` caracteres.

    Corta preferentemente en saltos de línea para no partir una viñeta por la
    mitad; una sola línea más larga que el límite se trunca con '…'.
    """
    chunks: list[str] = []
    current = ""
    for line in (text or "").split("\n"):
        line = truncate(line, limit)
        candidate = f"{current}\n{line}" if current else line
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                chunks.append(current)
            current = line
    if current:
        chunks.append(current)
    return chunks


def embed_size(embed) -> int:
    """Caracteres que Discord cuenta para el límite total de 6000."""
    return len(embed)


def add_long_field(embed, name: str, value: str, *, inline: bool = False) -> None:
    """Añade un campo; si `value` pasa de 1024, lo reparte en varios campos seguidos.

    Respeta el máximo de 25 campos y el total de 6000 caracteres: lo que no
    cabe se descarta en vez de romper el envío.
    """
    for i, chunk in enumerate(split_text(value, FIELD_VALUE_MAX)):
        if len(embed.fields) >= FIELDS_MAX:
            return
        field_name = truncate(name, FIELD_NAME_MAX) if i == 0 else CONTINUATION_NAME
        room = EMBED_TOTAL_MAX - embed_size(embed) - len(field_name)
        if room <= len(ELLIPSIS):
            return
        if len(chunk) > room:
            chunk = truncate(chunk, room)
        embed.add_field(name=field_name, value=chunk, inline=inline)


def fit_embed(embed):
    """Última red de seguridad antes de enviar: recorta título/descripción y
    quita campos del final hasta que el embed entra en los 6000 caracteres."""
    if embed.title:
        embed.title = truncate(embed.title, TITLE_MAX)
    if embed.description:
        embed.description = truncate(embed.description, DESCRIPTION_MAX)
    while embed_size(embed) > EMBED_TOTAL_MAX and embed.fields:
        embed.remove_field(len(embed.fields) - 1)
    return embed
