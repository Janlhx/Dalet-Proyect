import os
import re
import json
import base64
import asyncio
import hashlib
import logging
import time
from dataclasses import dataclass
from collections import defaultdict, OrderedDict

logger = logging.getLogger("dalet.services.moderation")

# 1. Protección estricta y de máxima prioridad - Cero tolerancia
_CSAM_PATTERNS = [
    r"\bcsam\b",
    r"child\s*(?:porn|sex|nud|exploit)",
    r"kiddie\s*porn",
    r"loli\s*(?:porn|hentai|nsfw|sex)",
    r"shota\s*(?:porn|hentai|nsfw|sex)",
    r"menor(?:es)?\s*(?:desnud|porn|sex|naked|nud)",
    r"pedofil(?:ia|e|o|os)?",
    r"pedo\s*porn",
    r"jailbait",
    r"\b(?:link|enlace|video|fotos?|pack|packs|trade|pasar|pasen|pasa|manda|mandame|vendo|venta|tengo|busco|intercambio|carpeta|mega|drive|telegram)\s+(?:de\s+)?cp\b",
    r"\bcp\s+(?:gratis|mega|drive|telegram|pack|packs|links?|videos?|fotos?)\b",
    r"\btr[áa]fico\s+(?:de\s+)?cp\b",
]

# 2. Phishing, Robos de cuenta, Stealers y Tráfico Ilícito (Módulo Scams)
_SCAM_PATTERNS = [
    r"https?://[^\s/]*(?:dis(?:c|k)or(?:d|t)[a-z0-9-]*nitro|nitro[a-z0-9-]*discord|steamcommuni[a-z0-9-]+|steam[a-z0-9-]*(?:gift|nitro|trade))[^\s/]*\.\S+",
    r"\b(?:token\s+stealer|grabber\s+de\s+tokens?|grabber\s+de\s+discord|stealer\s+de\s+passwords?)\b",
    r"\b(?:vendo|venta\s+de)\s+(?:tarjetas?\s+clonadas?|cc\s+clonadas?|bins?\s+activos?|cuentas\s+bancarias\s+hackeadas?)\b",
    r"\b(?:doxxeo|doxxear|doxxing)\s+(?:a|de)\s+(?:este|esta|algun|alguien|\S+)\b",
    r"\b(?:vendo|venta\s+de)\s+(?:drogas?|coca[ií]na|metanfetamina|armas?\s+de\s+fuego|tussi)\b",
]

# 3. Contenido adulto / NSFW enfocado en LINKS, SPAM DE INVITACIONES y VENTA DE CONTENIDO (Módulo Links)
_ADULT_PATTERNS = [
    # Enlaces directos a dominios de pornografía o contenido adulto
    r"https?://[^\s/]*(?:pornhub|xvideos|xnxx|redtube|onlyfans|fansly|rule34|chaturbate|cam4|brazzers|youporn|spankbang|eporner|beeg|hqporner|nhentai|tsumino|hitomi|hanime)\.[a-z]{2,}(?:/\S*)?",
    # Enlaces con rutas o palabras clave explícitas
    r"https?://\S+/(?:porn|hentai|nsfw|nudes?|xxx|leaks?|packs?)/\S*",
    # Enlaces de Telegram, Discord o Mega acompañados de palabras clave de packs/nudes/porno (Spam de bots de raid)
    r"https?://(?:t\.me|telegram\.me|discord\.(?:gg|com/invite)|mega\.nz)/\S+[\s\S]{0,80}\b(?:nudes?|packs?|onlyfans|leaks?|porno?|xxx|contenido\s+exclusivo)\b",
    r"\b(?:nudes?|packs?|onlyfans|leaks?|porno?|xxx|contenido\s+exclusivo)\b[\s\S]{0,80}https?://(?:t\.me|telegram\.me|discord\.(?:gg|com/invite)|mega\.nz)/\S+",
    # Venta / Promoción comercial de contenido sexual o packs
    r"\b(?:vendo|venta\s+de)\s+(?:contenido\s+(?:hot|exclusivo|xxx)|packs?|nudes?|onlyfans)\b",
    r"\b(?:pack|packs)\s+de\s+(?:morras|chicas|mujeres|colegialas|familias)\s+(?:al\s+dm|por\s+telegram|disponibles?)\b",
    r"\bonlyfans\s+(?:gratis|free|leaks?|filtrado)\s+https?://\S+",
]

_CSAM_RE  = re.compile("|".join(_CSAM_PATTERNS), re.IGNORECASE)
_SCAM_RE  = re.compile("|".join(_SCAM_PATTERNS), re.IGNORECASE)
_ADULT_RE = re.compile("|".join(_ADULT_PATTERNS), re.IGNORECASE)

_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".heic"}

_VISION_SAFETY_PROMPT = (
    "You are an automated content moderation filter for a Discord anime/gaming server. "
    "Your job is to strictly filter out true pornography, explicit sexual acts, and illegal content, "
    "while allowing non-explicit artistic fan art, ecchi, waifus, and anime illustrations. "
    "\nClassify the image into EXACTLY ONE category:\n"
    "- 'explicit': "
    "  * True pornography or explicit sexual intercourse, oral sex, blowjobs, vaginal/anal penetration, or masturbation, "
    "    whether photo or illustrated/anime/hentai/doujinshi, even if mosaic/censored. "
    "  * Completely exposed genitalia (penis, vulva, anus) or completely exposed bare female nipples/areolas. "
    "  * Visible ejaculation, semen/cum, or sexual bodily fluids from orgasm. "
    "  * Note: Massage oil, skincare lotion, sunscreen, sweat, and bath water on skin/back are NOT semen. "
    "- 'illegal': "
    "  * CSAM, real minors, or depiction of child-like characters engaging in sexual intercourse, penetration, oral sex, or exposed genitalia. "
    "- 'suggestive': "
    "  * Ecchi, fanservice, waifu art, revealing clothing, lingerie, panties, bloomers, swimsuits, bikinis, bare back, or cleavage. "
    "  * Characters resting on a bed, receiving a back massage, skincare/wing grooming, or posing in cute/alluring ways "
    "    WITHOUT any sexual intercourse, WITHOUT penetration, WITHOUT genital nudity, and WITHOUT sexual fluids. "
    "- 'safe': "
    "  * Everyday clothing, gaming screenshots, memes, non-erotic anime, landscapes, animals. "
    "\nReply ONLY with a raw JSON object and nothing else:\n"
    '{"safe": true/false, "category": "safe" | "suggestive" | "explicit" | "illegal", "confidence": 0.0-1.0}\n'
    "RULES: "
    "1. If category is 'suggestive' or 'safe', set safe=true. "
    "2. If category is 'explicit' or 'illegal', set safe=false."
)


@dataclass
class ModerationResult:
    flagged: bool
    severity: str        # "safe" | "adult" | "illegal"
    confidence: float
    reason: str
    method: str          # "text_regex" | "gemini_vision"


class ModerationService:
    """
    Two-layer content moderation:
      1. Fast text regex scan (contextual links & solicitation; no casual text false-positives).
      2. Gemini Vision image scan (handles explicit porn and CSAM detection).

    Also tracks cross-channel spam: same user flagged in ≥2 channels within 60s.
    """

    SPAM_WINDOW_SEC = 60
    SPAM_CHANNEL_THRESHOLD = 2
    FLOOD_BURST_MAX_MSGS = 5
    FLOOD_BURST_WINDOW_SEC = 4.0
    FLOOD_DUP_MAX_COUNT = 4
    FLOOD_DUP_WINDOW_SEC = 8.0

    def __init__(self, nlp_service, admin_repo=None):
        self._nlp = nlp_service
        self._admin_repo = admin_repo
        self._blacklist_cache: dict[str, ModerationResult] = {}
        self._safe_cache: OrderedDict[str, ModerationResult] = OrderedDict()
        self._vision_cache: OrderedDict[str, ModerationResult] = OrderedDict()
        self._prewarmed = False
        # {user_id: [(timestamp, channel_id), ...]}
        self._flag_tracker: dict[int, list[tuple[float, int]]] = defaultdict(list)
        # {user_id: [(timestamp, channel_id, content_hash), ...]}
        self._message_history: dict[int, list[tuple[float, int, str]]] = defaultdict(list)

    async def prewarm_blacklist(self):
        """Pre-calienta la lista negra de hashes en memoria desde la base de datos."""
        if self._admin_repo and not self._prewarmed:
            try:
                await self._admin_repo.ensure_image_hashes_table()
                rows = await self._admin_repo.get_all_flagged_image_hashes(limit=5000)
                for r in rows:
                    h = r.get("ImageHash")
                    if h:
                        self._blacklist_cache[h] = ModerationResult(
                            flagged=True,
                            severity=r.get("Severity", "adult"),
                            confidence=1.0,
                            reason=r.get("Reason", "known_blacklist"),
                            method="image_hash_blacklist",
                        )
                self._prewarmed = True
                logger.info(f"Lista negra de hashes precargada: {len(self._blacklist_cache)} imágenes bloqueadas en memoria.")
            except Exception as e:
                logger.warning(f"No se pudo precargar la lista negra de hashes: {e}")

    def check_flood(self, user_id: int, channel_id: int, content: str, attachment_sig: str = "") -> tuple[bool, str]:
        """Detecta ráfagas rápidas de mensajes (>=5 msgs en 4s) o mensajes repetidos (>=4 iguales en 8s, o >=5 si son muy cortos)."""
        now = time.monotonic()
        history = self._message_history[user_id]
        history = [(ts, ch, h) for ts, ch, h in history if now - ts < self.FLOOD_DUP_WINDOW_SEC]

        norm_content = re.sub(r"\s+", " ", (content or "").strip().lower())
        sig = norm_content or attachment_sig
        content_hash = hashlib.md5(sig.encode("utf-8")).hexdigest() if sig else ""

        history.append((now, channel_id, content_hash))
        self._message_history[user_id] = history

        # 1. Ráfaga rápida
        recent_burst = [ts for ts, _, _ in history if now - ts <= self.FLOOD_BURST_WINDOW_SEC]
        if len(recent_burst) >= self.FLOOD_BURST_MAX_MSGS:
            self._message_history[user_id] = []
            return True, f"burst_flood:{len(recent_burst)}_msgs_in_{self.FLOOD_BURST_WINDOW_SEC}s"

        # 2. Mensajes duplicados repetidos
        if content_hash:
            same_msgs = [ts for ts, _, h in history if h == content_hash and now - ts <= self.FLOOD_DUP_WINDOW_SEC]
            # Mensajes muy cortos (< 10 caracteres como 'xd', 'jaja', '67') requieren al menos 5 para no castigar risas o conteos
            req_count = 5 if len(sig) < 10 else self.FLOOD_DUP_MAX_COUNT
            if len(same_msgs) >= req_count:
                self._message_history[user_id] = []
                return True, f"duplicate_flood:{len(same_msgs)}_same_msgs"

        return False, ""

    async def scan_message(
        self,
        content: str,
        image_urls: list[str] = None,
        filter_links: bool = True,
        filter_scams: bool = True,
        scan_images: bool = True,
    ) -> ModerationResult:
        text_result = self._scan_text(content, filter_links=filter_links, filter_scams=filter_scams)
        if text_result.flagged:
            return text_result

        if scan_images and image_urls:
            return await self._scan_image(image_urls[0])

        return ModerationResult(False, "safe", 1.0, "", "none")

    def track_flag(self, user_id: int, channel_id: int) -> bool:
        """Returns True if this flag triggers the cross-channel spam threshold."""
        now = time.monotonic()
        events = self._flag_tracker[user_id]
        events = [(ts, ch) for ts, ch in events if now - ts < self.SPAM_WINDOW_SEC]
        events.append((now, channel_id))
        self._flag_tracker[user_id] = events
        unique_channels = {ch for _, ch in events}
        return len(unique_channels) >= self.SPAM_CHANNEL_THRESHOLD

    def _scan_text(self, content: str, filter_links: bool = True, filter_scams: bool = True) -> ModerationResult:
        if not content:
            return ModerationResult(False, "safe", 1.0, "", "text_regex")

        # 1. CSAM / CP (Cero tolerancia, siempre activo)
        match_csam = _CSAM_RE.search(content)
        if match_csam:
            return ModerationResult(True, "illegal", 1.0, f"keyword: {match_csam.group()}", "text_regex")

        # 2. Phishing, Nitro/Steam scams, stealers, carding, tráfico ilícito (Módulo Scams)
        if filter_scams:
            match_scam = _SCAM_RE.search(content)
            if match_scam:
                return ModerationResult(True, "illegal", 1.0, f"scam: {match_scam.group()}", "text_regex")

        # 3. Enlaces directos a sitios adultos, pornografía o packs (Módulo Links)
        if filter_links:
            match_adult = _ADULT_RE.search(content)
            if match_adult:
                return ModerationResult(True, "adult", 0.95, f"keyword: {match_adult.group()}", "text_regex")

        return ModerationResult(False, "safe", 1.0, "", "text_regex")

    # Dominios de reproductores multimedia oficiales cuyas miniaturas automáticas no son pornografía
    _SAFE_PLAYER_DOMAINS = (
        "youtube.com",
        "youtu.be",
        "ytimg.com",
        "i.ytimg.com",
        "spotify.com",
        "scdn.co",
        "twitch.tv",
        "static-cdn.jtvnw.net",
        "steamcommunity.com",
        "steamstatic.com",
    )

    async def _scan_image(self, url: str) -> ModerationResult:
        api_key = (getattr(self._nlp, "gemini_api_key", None) or os.getenv("GEMINI_API_KEY") or "").strip()
        if not api_key:
            logger.warning("Moderación de imagen omitida: GEMINI_API_KEY no configurada.")
            return ModerationResult(False, "safe", 1.0, "no_api_key", "gemini_vision")

        # 1. Comprobación rápida por URL hash en caché
        url_hash = hashlib.md5(url.encode()).hexdigest()
        if url_hash in self._blacklist_cache:
            logger.info(f"[VACUNA URL] Bloqueo inmediato por URL en lista negra: {url[:60]}")
            return self._blacklist_cache[url_hash]
        if url_hash in self._safe_cache:
            return self._safe_cache[url_hash]

        try:
            http_client = getattr(self._nlp, "_http_client", None)
            close_client = False
            if not http_client:
                import httpx
                http_client = httpx.AsyncClient(timeout=15.0)
                close_client = True

            download_headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
                "Accept": "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8",
            }
            try:
                from services.nlp_service import is_safe_public_url
                is_safe, ssrf_reason = is_safe_public_url(url)
                if not is_safe:
                    logger.warning(f"[SSRF GUARD] Bloqueada descarga de imagen ({ssrf_reason}) desde: {url[:80]}")
                    return ModerationResult(False, "safe", 1.0, "blocked_unsafe_url", "ssrf_guard")
                resp = await http_client.get(url, headers=download_headers, timeout=8.0, follow_redirects=False)
                if resp.status_code != 200:
                    logger.warning(f"Error descargando imagen para mod (HTTP {resp.status_code}) desde: {url[:80]}")
                    return ModerationResult(False, "safe", 1.0, f"download_failed_{resp.status_code}", "gemini_vision")

                content_bytes = resp.content
                content_sha256 = hashlib.sha256(content_bytes).hexdigest()

                # 2. Acierto en Lista Negra en RAM (In-Memory Blacklist)
                if content_sha256 in self._blacklist_cache:
                    logger.warning(f"[VACUNA RAM] Imagen bloqueada por coincidencia en Lista Negra SHA-256 ({content_sha256[:12]}...). 0 llamadas a Gemini.")
                    res = self._blacklist_cache[content_sha256]
                    self._blacklist_cache[url_hash] = res
                    return res

                # 3. Acierto en Lista Negra en Base de Datos (Turso / SQLite)
                if self._admin_repo:
                    db_entry = await self._admin_repo.get_image_hash(content_sha256)
                    if db_entry and db_entry.get("Flagged"):
                        logger.warning(f"[VACUNA BD] Imagen bloqueada por registro en BD ({content_sha256[:12]}...). 0 llamadas a Gemini.")
                        res = ModerationResult(
                            flagged=True,
                            severity=db_entry.get("Severity", "adult"),
                            confidence=1.0,
                            reason=db_entry.get("Reason", "known_blacklist"),
                            method="image_hash_blacklist",
                        )
                        self._blacklist_cache[content_sha256] = res
                        self._blacklist_cache[url_hash] = res
                        return res

                # 4. Acierto en Lista de Imágenes Seguras (Safe Cache en RAM)
                if content_sha256 in self._safe_cache:
                    res = self._safe_cache[content_sha256]
                    self._safe_cache[url_hash] = res
                    return res

                # 5. Imagen no vista anteriormente: Invocar Gemini Vision
                logger.info(f"Escaneando imagen nueva con Gemini Vision ({len(content_bytes)} bytes): {url[:70]}...")
                mime = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip()
                if not mime.startswith("image/"):
                    mime = "image/jpeg"

                b64_data = base64.b64encode(content_bytes).decode("utf-8")
                raw_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
                if raw_model in ("gemini-2.5-flash", "gemini-1.5-flash", "gemini-2.0-flash", "models/gemini-2.5-flash"):
                    model_name = "gemini-3.8-flash"
                else:
                    model_name = raw_model

                gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
                payload = {
                    "contents": [{
                        "parts": [
                            {"text": _VISION_SAFETY_PROMPT},
                            {"inline_data": {"mime_type": mime, "data": b64_data}}
                        ]
                    }],
                    "generationConfig": {
                        "temperature": 0.1
                    }
                }

                gem_resp = await http_client.post(gemini_url, headers={"x-goog-api-key": api_key}, json=payload, timeout=12.0)

                # Si el modelo en env devolvió 404, reintentar automáticamente con gemini-3.8-flash
                if gem_resp.status_code == 404 and model_name != "gemini-3.8-flash":
                    logger.warning(f"Modelo '{model_name}' devolvió 404 en Google. Reintentando con 'gemini-3.8-flash'...")
                    model_name = "gemini-3.8-flash"
                    gemini_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
                    gem_resp = await http_client.post(gemini_url, headers={"x-goog-api-key": api_key}, json=payload, timeout=12.0)

                result = ModerationResult(False, "safe", 1.0, "", "gemini_vision")

                # Comprobar respuesta de Google
                if gem_resp.status_code == 200:
                    data = gem_resp.json()
                    candidates = data.get("candidates", [])
                    if candidates:
                        cand = candidates[0]
                        finish_reason = cand.get("finishReason", "")
                        if "SAFETY" in finish_reason.upper():
                            logger.warning(f"Gemini bloqueó la imagen por finishReason: {finish_reason}. Marcada como explícita.")
                            result = ModerationResult(True, "adult", 1.0, "gemini_safety_block", "gemini_vision")
                        else:
                            parts = cand.get("content", {}).get("parts", [])
                            if parts and "text" in parts[0]:
                                raw_text = parts[0]["text"]
                                result = self._parse_vision_response(raw_text)
                                logger.info(f"Resultado escaneo: flagged={result.flagged}, severity={result.severity}, reason={result.reason}")

                            if not result.flagged:
                                # Fallback a safetyRatings si el modelo no generó texto
                                for rating in cand.get("safetyRatings", []):
                                    cat = rating.get("category", "")
                                    prob = rating.get("probability", "")
                                    if "SEXUALLY_EXPLICIT" in cat and prob == "HIGH":
                                        logger.warning(f"Gemini detectó probabilidad {prob} de contenido explícito.")
                                        result = ModerationResult(True, "adult", 0.95, f"safety_rating:{prob}", "gemini_vision")
                                        break

                elif gem_resp.status_code in (400, 403):
                    err_text = gem_resp.text.lower()
                    if "safety" in err_text or "blocked" in err_text:
                        logger.warning(f"Google bloqueó la solicitud por seguridad (HTTP {gem_resp.status_code}): Marcada como explícita.")
                        result = ModerationResult(True, "adult", 1.0, "gemini_safety_http_block", "gemini_vision")
                    else:
                        logger.error(f"Error HTTP de Gemini API ({gem_resp.status_code}): {gem_resp.text[:200]}")
                else:
                    logger.error(f"Gemini API returned status {gem_resp.status_code}: {gem_resp.text[:200]}")

                # 6. Almacenar en Lista Negra permanente o en Safe Cache
                if result.flagged:
                    self._blacklist_cache[content_sha256] = result
                    self._blacklist_cache[url_hash] = result
                    if self._admin_repo:
                        await self._admin_repo.save_image_hash(content_sha256, True, result.severity, result.reason)
                        logger.warning(f"[VACUNA REGISTRADA] Hash {content_sha256[:12]}... guardado permanentemente en BD como infractor.")
                else:
                    self._cache_safe(content_sha256, url_hash, result)

                return result

            finally:
                if close_client:
                    await http_client.aclose()

        except asyncio.TimeoutError:
            logger.warning("Timeout en vision scan de moderación (Gemini excedió tiempo límite).")
            return ModerationResult(False, "safe", 1.0, "timeout", "gemini_vision")
        except Exception as e:
            err_msg = str(e).lower()
            if "safety" in err_msg or "blocked" in err_msg:
                logger.warning(f"Excepción de seguridad de Gemini: {e}. Marcada como explícita.")
                result = ModerationResult(True, "adult", 1.0, "gemini_safety_filter_trip", "gemini_vision")
                self._blacklist_cache[url_hash] = result
                return result

            logger.error(f"Error inesperado en vision scan de moderación: {e}")
            return ModerationResult(False, "safe", 1.0, "error", "gemini_vision")

    def _cache_safe(self, content_hash: str, url_hash: str, result: ModerationResult):
        """Almacena imagen segura en caché LRU de memoria (hasta 5000 elementos)."""
        if len(self._safe_cache) >= 5000:
            self._safe_cache.popitem(last=False)
        self._safe_cache[content_hash] = result
        self._safe_cache[url_hash] = result

    @staticmethod
    def _parse_vision_response(text: str) -> ModerationResult:
        try:
            cleaned = re.sub(r"```(?:json)?|```", "", text).strip()
            data = json.loads(cleaned)
            safe = bool(data.get("safe", True))
            category = str(data.get("category", "safe")).lower().strip()
            confidence = float(data.get("confidence", 0.5))

            if not safe or category in ("explicit", "illegal"):
                severity = "illegal" if category == "illegal" else "adult"
                return ModerationResult(True, severity, confidence, f"vision:{category}", "gemini_vision")

            return ModerationResult(False, "safe", confidence, "", "gemini_vision")
        except Exception as e:
            logger.debug(f"Error interpretando JSON de visión '{text[:120]}': {e}")
            lower = text.lower()
            if "explicit" in lower or "porn" in lower or "nsfw" in lower:
                return ModerationResult(True, "adult", 0.85, "vision_fallback_keyword", "gemini_vision")
            return ModerationResult(False, "safe", 1.0, "parse_error", "gemini_vision")

    @classmethod
    def extract_image_urls(cls, message) -> list[str]:
        """Extrae URLs de imágenes para moderación priorizando adjuntos directos y descartando miniaturas de reproductores."""
        urls = []

        # 1. Adjuntos subidos directamente por usuarios (máxima prioridad)
        for att in message.attachments:
            is_image = (
                (att.content_type and att.content_type.startswith("image/"))
                or any(att.filename.lower().endswith(ext) for ext in _IMAGE_EXTENSIONS)
            )
            if is_image:
                urls.append(att.url)

        # 2. Embeds e imágenes externas solo si NO provienen de reproductores conocidos (YouTube, Spotify, Twitch)
        for embed in message.embeds:
            provider_name = (embed.provider.name if embed.provider and embed.provider.name else "").lower()
            if any(p in provider_name for p in ("youtube", "spotify", "twitch", "steam")):
                continue

            target_url = None
            if embed.image and embed.image.url:
                target_url = embed.image.url
            elif embed.thumbnail and embed.thumbnail.url:
                target_url = embed.thumbnail.url

            if target_url:
                lower_url = target_url.lower()
                if not any(safe_dom in lower_url for safe_dom in cls._SAFE_PLAYER_DOMAINS):
                    urls.append(target_url)

        # 3. Enlaces directos a archivos de imagen en el texto si no hubo adjuntos
        if not urls and message.content:
            url_matches = re.findall(r"https?://\S+\.(?:jpg|jpeg|png|webp)(?:\?\S*)?", message.content, re.IGNORECASE)
            for u in url_matches:
                if not any(safe_dom in u.lower() for safe_dom in cls._SAFE_PLAYER_DOMAINS):
                    urls.append(u)

        return urls[:1]
