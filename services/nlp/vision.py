"""
Spec-028: Dalet ve imágenes con DeepSeek (visión barata).

Por qué así:
- DeepSeek (`deepseek-flash`) acepta imágenes en el mismo formato de Chat Completions que ya usamos:
  el `content` del mensaje del usuario pasa de texto a una lista de bloques
  `[{"type": "text", ...}, {"type": "image_url", "image_url": {"url": ..., "detail": "low"}}]`.
  Así la imagen va en la MISMA llamada que escribe la respuesta (antes había una llamada extra a Gemini).
- Descargamos la imagen nosotros y la mandamos como `data:` URL en base64 en vez de pasar el link de
  Discord: los links del CDN están firmados y caducan, y descargar nos deja limitar el tamaño y
  comprobar que los bytes son de verdad una imagen.
- `detail: "low"` hace que DeepSeek la reduzca a 512x512: más barato y suficiente para un chat.

Variables de entorno:
    AI_VISION_ENABLED    (default 1; 0 apaga la lectura de imágenes)
    AI_VISION_DETAIL     (default low; low | high | original | auto)
    AI_VISION_MAX_IMAGES (default 1, tope duro 3) imágenes por mensaje
    AI_VISION_MAX_BYTES  (default 5000000) tamaño máximo por imagen
"""

import base64
import logging
import os

from services.nlp.safety import is_safe_public_url

logger = logging.getLogger("dalet.services.nlp.vision")

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp")
HARD_MAX_IMAGES = 3
_DETAILS = ("low", "high", "original", "auto")


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def vision_enabled() -> bool:
    return (os.getenv("AI_VISION_ENABLED") or "1").strip().lower() not in ("0", "false", "no", "off")


def vision_detail() -> str:
    raw = (os.getenv("AI_VISION_DETAIL") or "low").strip().lower()
    return raw if raw in _DETAILS else "low"


def max_images_per_message() -> int:
    return max(0, min(HARD_MAX_IMAGES, _env_int("AI_VISION_MAX_IMAGES", 1)))


def max_image_bytes() -> int:
    return max(1, _env_int("AI_VISION_MAX_BYTES", 5_000_000))


def looks_like_image_attachment(filename: str, content_type: str | None) -> bool:
    if content_type and content_type.lower().startswith("image/"):
        return True
    return (filename or "").lower().endswith(IMAGE_EXTENSIONS)


def sniff_image_mime(data: bytes) -> str | None:
    """Mira los primeros bytes ("magic bytes") para saber si es JPEG, PNG, GIF o WebP.
    No nos fiamos del nombre del archivo ni del Content-Type."""
    if not data:
        return None
    if data[:3] == b"\xff\xd8\xff":
        return "image/jpeg"
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:6] in (b"GIF87a", b"GIF89a"):
        return "image/gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def fetch_image_data_url(http_client, url: str, max_bytes: int | None = None) -> str | None:
    """Descarga una imagen pública y la devuelve como `data:<mime>;base64,...`, o None si no sirve."""
    max_bytes = max_bytes or max_image_bytes()
    is_safe, reason = is_safe_public_url(url)
    if not is_safe:
        logger.warning(f"[SSRF GUARD] Imagen bloqueada ({reason}): {url[:80]}")
        return None
    try:
        async with http_client.stream("GET", url, timeout=5.0, follow_redirects=False) as resp:
            if resp.status_code != 200:
                logger.info(f"[VISION] No se pudo descargar la imagen (HTTP {resp.status_code})")
                return None
            declared = resp.headers.get("Content-Length")
            if declared and declared.isdigit() and int(declared) > max_bytes:
                logger.info(f"[VISION] Imagen demasiado grande ({declared} bytes), se omite")
                return None
            chunks, total = [], 0
            async for chunk in resp.aiter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    logger.info("[VISION] La descarga pasó el límite de tamaño, se omite")
                    return None
                chunks.append(chunk)
    except Exception as e:
        logger.info(f"[VISION] Error descargando imagen: {e}")
        return None

    data = b"".join(chunks)
    mime = sniff_image_mime(data)
    if not mime:
        logger.info("[VISION] Los bytes no son JPEG/PNG/GIF/WebP, se omite")
        return None
    return f"data:{mime};base64,{base64.b64encode(data).decode('ascii')}"


def build_user_content(text: str, data_urls: list[str], detail: str | None = None):
    """Devuelve el `content` del mensaje del usuario: texto solo, o lista de bloques si hay imágenes."""
    if not data_urls:
        return text
    detail = detail or vision_detail()
    blocks = [{"type": "text", "text": text}]
    for url in data_urls:
        blocks.append({"type": "image_url", "image_url": {"url": url, "detail": detail}})
    return blocks


def unseen_image_note(count: int, username: str, reason: str, language: str = "en") -> str:
    """Nota para el prompt cuando hay imágenes que ella NO pudo ver (para que no finja que las vio)."""
    if count <= 0:
        return ""
    if str(language).lower().startswith("es"):
        why = "ya viste demasiadas imágenes hoy" if reason == "limit" else "ahora mismo no puedes abrir imágenes"
        return (
            f"[IMAGEN NO VISTA: {username} mandó {count} imagen(es) pero {why}. "
            "No describas ni inventes lo que hay en ella; si viene al caso, dilo con tu estilo.]"
        )
    why = "you've already looked at too many images today" if reason == "limit" else "you can't open images right now"
    return (
        f"[IMAGE NOT SEEN: {username} sent {count} image(s) but {why}. "
        "Don't describe or invent what's in it; if it matters, say so in your own style.]"
    )


def seen_image_note(count: int, username: str, language: str = "en") -> str:
    """Nota para el prompt cuando las imágenes SÍ van adjuntas en la petición."""
    if count <= 0:
        return ""
    if str(language).lower().startswith("es"):
        return (
            f"[IMAGEN ADJUNTA: {username} te mandó {count} imagen(es) con este mensaje. Mírala(s) y "
            "responde a lo que muestran con tu estilo de siempre; no la describas como un catálogo.]"
        )
    return (
        f"[IMAGE ATTACHED: {username} sent you {count} image(s) with this message. Look at it and "
        "react to what it shows in your usual style; don't describe it like a catalog.]"
    )


def collect_image_urls(message, include_embeds: bool = True, max_bytes: int | None = None) -> list[str]:
    """URLs de imágenes de un mensaje de Discord: adjuntos de imagen (que no pasen el tamaño
    máximo, Discord ya nos da `attachment.size`) y, si se pide, `embed.image`."""
    max_bytes = max_bytes or max_image_bytes()
    urls = []
    for att in getattr(message, "attachments", None) or []:
        if not looks_like_image_attachment(getattr(att, "filename", ""), getattr(att, "content_type", None)):
            continue
        size = getattr(att, "size", 0) or 0
        if size > max_bytes:
            logger.info(f"[VISION] Adjunto de {size} bytes supera AI_VISION_MAX_BYTES, se omite")
            continue
        urls.append(att.url)
    if include_embeds:
        for embed in getattr(message, "embeds", None) or []:
            image = getattr(embed, "image", None)
            if image and getattr(image, "url", None):
                urls.append(image.url)
    return urls
