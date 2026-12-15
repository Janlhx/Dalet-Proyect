"""Spec-030 (parte B): opiniones que Dalet mantiene en el tiempo.

1. Base: `data/dalet_opinions.json`, las escribe jan. Nunca cambian desde el chat.
2. Aprendidas (por servidor): cuando alguien le pide su opinión sobre algo que no cubre la base,
   su respuesta queda guardada y la próxima vez dice lo mismo. Solo bajan de fuerza cuando
   3 personas distintas le llevan la contraria en al menos 2 días distintos. Una persona que
   insiste 20 veces no cambia nada.

Todo es de $0: coincidencia de palabras, sin llamadas extra. La única señal de IA (si alguien le
llevó la contraria) viaja dentro del análisis de memoria que ya corre después de cada respuesta.
"""
import json
import logging
import os
import re
import unicodedata

from cachetools import TTLCache

logger = logging.getLogger("dalet.services.persona.opinions")

_BASE_DIR = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OPINIONS_PATH = os.path.join(_BASE_DIR, "data", "dalet_opinions.json")

_OPINION_QUESTION = (
    "que opinas", "qué opinas", "que piensas de", "qué piensas de", "que piensas sobre", "qué piensas sobre",
    "te gusta", "te gustan", "prefieres", "cual prefieres", "cuál prefieres", "que te parece", "qué te parece",
    "what do you think", "do you like", "your opinion", "thoughts on", "do you prefer", "which do you prefer",
    "how do you feel about",
)
_QUESTION_WORDS = {
    "opinas", "piensas", "gusta", "gustan", "prefieres", "parece", "think", "like", "opinion", "thoughts",
    "prefer", "feel", "dalet", "que", "qué", "the", "you", "your", "about", "sobre", "los", "las", "del",
}


def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").lower())
    return "".join(c for c in text if not unicodedata.combining(c))


def _env_int(name: str, default: int) -> int:
    try:
        return int((os.getenv(name) or "").strip() or default)
    except ValueError:
        return default


def is_opinion_question(text: str) -> bool:
    low = _fold(text)
    return any(_fold(p) in low for p in _OPINION_QUESTION)


def keyword_hit(keyword: str, folded_text: str) -> bool:
    kw = _fold(keyword).strip()
    return bool(kw) and re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", folded_text) is not None


def topic_keywords(question: str) -> str:
    """Hasta 3 palabras con carga del tema preguntado (sin las palabras de la pregunta)."""
    from services.memory_service import _extract_meaningful_words
    words = [w for w in re.findall(r"[a-záéíóúüñ0-9]{3,}", (question or "").lower())]
    meaningful = _extract_meaningful_words(question)
    out = []
    for w in words:
        if w in meaningful and w not in _QUESTION_WORDS and w not in out:
            out.append(w)
    return " ".join(out[:3])


def first_sentence(text: str, limit: int = 160) -> str:
    clean = " ".join((text or "").split())
    m = re.search(r"(.+?[.!?])(\s|$)", clean)
    sent = m.group(1) if m else clean
    return sent[:limit].strip()


class OpinionService:
    def __init__(self, repo=None, path: str = OPINIONS_PATH):
        if repo is None:
            from database.repositories.moments_repository import moments_repo
            repo = moments_repo
        self.repo = repo
        self.base = self._load(path)
        self._learned_cache: TTLCache = TTLCache(maxsize=2000, ttl=300)

    @staticmethod
    def _load(path: str) -> list[dict]:
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
            return [o for o in data.get("opinions", []) if o.get("id") and o.get("keywords")]
        except Exception as e:
            logger.warning(f"No se pudieron cargar las opiniones base ({path}): {e}")
            return []

    def match_base(self, text: str) -> dict | None:
        folded = _fold(text)
        best = None
        for o in self.base:
            hits = [k for k in o["keywords"] if keyword_hit(k, folded)]
            if hits:
                score = max(len(k) for k in hits)
                if best is None or score > best[0]:
                    best = (score, o)
        return best[1] if best else None

    async def learned(self, server_id: int) -> list[dict]:
        if server_id not in self._learned_cache:
            self._learned_cache[server_id] = await self.repo.list_opinions(server_id)
        return self._learned_cache[server_id]

    async def match_learned(self, server_id: int, text: str) -> dict | None:
        if not server_id:
            return None
        folded = _fold(text)
        for o in await self.learned(server_id):
            kws = (o.get("keywords") or "").split()
            if kws and sum(keyword_hit(k, folded) for k in kws) >= min(2, len(kws)):
                return o
        return None

    async def opinion_for(self, server_id: int | None, text: str, lang: str = "es") -> dict | None:
        """{'kind': 'base'|'learned', 'id', 'stance', 'line'} o None. Como mucho una por respuesta."""
        base = self.match_base(text)
        if base:
            stance = base["stance_es"] if str(lang).lower().startswith("es") else base["stance_en"]
            return {"kind": "base", "id": base["id"], "stance": stance, "line": self.line(stance)}
        try:
            learned = await self.match_learned(server_id, text) if server_id else None
        except Exception:
            learned = None
        if learned:
            return {"kind": "learned", "id": learned["id"], "stance": learned["stance"], "line": self.line(learned["stance"])}
        return None

    @staticmethod
    def line(stance: str) -> str:
        return (
            f"[Tu opinión, mantenla aunque te lleven la contraria] {stance} "
            "Puedes matizar, no cambiar de bando."
        )

    async def maybe_form(self, server_id: int | None, user_id: int, question: str, reply: str,
                         mentions_member: bool, already_matched: bool) -> int | None:
        """Guarda su respuesta como opinión aprendida si fue una pregunta de opinión sin cubrir."""
        if not server_id or already_matched or mentions_member or not reply:
            return None
        if not is_opinion_question(question):
            return None
        keywords = topic_keywords(question)
        stance = first_sentence(reply)
        if not keywords or len(stance) < 8:
            return None
        try:
            from services.privacy_service import privacy
            if not await privacy.can_store(user_id, server_id):
                return None
        except Exception:
            return None
        oid = await self.repo.add_opinion(
            server_id, keywords, stance, user_id, max_per_server=_env_int("OPINIONS_MAX_PER_SERVER", 30),
        )
        self._learned_cache.pop(server_id, None)
        if oid:
            logger.info(f"[OPINION] nueva en servidor {server_id}: {keywords} -> {stance}")
        return oid

    async def note_used(self, opinion: dict | None) -> None:
        if opinion and opinion.get("kind") == "learned":
            try:
                await self.repo.mark_opinion_used(opinion["id"])
            except Exception:
                pass

    async def record_pushback(self, opinion: dict | None, user_id: int, server_id: int | None, day: str | None = None) -> int | None:
        """Una persona le llevó la contraria. Devuelve la fuerza nueva si cambió, None si no."""
        if not opinion or opinion.get("kind") != "learned":
            return None  # las base solo las cambia jan
        try:
            from services.privacy_service import privacy
            if not await privacy.can_store(user_id, server_id):
                return None
        except Exception:
            return None
        await self.repo.add_pushback(opinion["id"], user_id, day)
        people, days = await self.repo.pushback_stats(opinion["id"])
        if people >= _env_int("OPINION_MIN_PEOPLE", 3) and days >= 2:
            strength = await self.repo.weaken_opinion(opinion["id"])
            self._learned_cache.pop(server_id, None)
            logger.info(f"[OPINION] {opinion['id']} perdió fuerza ({people} personas, {days} días) -> {strength}")
            return strength
        return None


_shared: OpinionService | None = None


def get_opinion_service() -> OpinionService:
    global _shared
    if _shared is None:
        _shared = OpinionService()
    return _shared
