import re
import hashlib
import logging
import time
from dataclasses import dataclass
from collections import defaultdict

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

@dataclass
class ModerationResult:
    flagged: bool
    severity: str        # "safe" | "adult" | "illegal"
    confidence: float
    reason: str
    method: str          # "text_regex" | "anti_flood"


class ModerationService:
    """
    Moderación ligera y sin costo de IA (Spec-026: congelada, solo bug fixes):
      1. Anti-flood en memoria (ráfagas y mensajes repetidos).
      2. Filtros regex de texto: CSAM (siempre activo), scams/phishing y enlaces adultos.

    También detecta spam cross-canal: mismo usuario marcado en >=2 canales en 60s.
    No hay escaneo de imágenes ni llamadas a Gemini: se retiraron por costo.
    """

    SPAM_WINDOW_SEC = 60
    SPAM_CHANNEL_THRESHOLD = 2
    FLOOD_BURST_MAX_MSGS = 5
    FLOOD_BURST_WINDOW_SEC = 4.0
    FLOOD_DUP_MAX_COUNT = 4
    FLOOD_DUP_WINDOW_SEC = 8.0

    def __init__(self):
        # {user_id: [(timestamp, channel_id), ...]}
        self._flag_tracker: dict[int, list[tuple[float, int]]] = defaultdict(list)
        # {user_id: [(timestamp, channel_id, content_hash), ...]}
        self._message_history: dict[int, list[tuple[float, int, str]]] = defaultdict(list)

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
        filter_links: bool = True,
        filter_scams: bool = True,
    ) -> ModerationResult:
        return self._scan_text(content, filter_links=filter_links, filter_scams=filter_scams)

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
