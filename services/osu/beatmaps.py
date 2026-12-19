"""Beatmaps: atributos, búsqueda por link/ID/mensaje y scores en un mapa (Spec-034 fase 2: OsuService partido en mixins)."""

import asyncio
import re

import httpx

from services.osu.common import logger


class OsuBeatmapsMixin:
    async def get_beatmap(self, beatmap_id: int) -> dict:
        """Información de un beatmap específico."""
        return await self._get(f"beatmaps/{beatmap_id}")

    async def get_beatmap_scores(self, beatmap_id: int, mode: str = "osu") -> dict:
        """Top scores globales de un beatmap."""
        return await self._get(f"beatmaps/{beatmap_id}/scores", params={"mode": mode})

    async def get_beatmap_attributes(self, beatmap_id: int, ruleset_id: int = 0, mods: list = None) -> dict:
        """Obtiene atributos de dificultad de la API v2 (Lazer/Bancho): aim_difficulty, speed_difficulty, etc."""
        clean_mods_key = tuple(sorted(self._clean_rosu_mods(mods)))
        cache_key = f"{beatmap_id}_{ruleset_id}_{clean_mods_key}"
        if cache_key in self._attr_cache:
            return self._attr_cache[cache_key]

        endpoint = f"beatmaps/{beatmap_id}/attributes"
        payload = {"ruleset_id": ruleset_id}
        if mods:
            payload["mods"] = mods

        try:
            resp = await self._request("POST", endpoint, json=payload, timeout=10.0)
            attrs = resp.json().get("attributes", {})
            self._attr_cache[cache_key] = attrs
            return attrs
        except Exception as e:
            logger.debug(f"No se pudieron obtener atributos de dificultad para {beatmap_id}: {e}")

        return {}

    async def enrich_scores_with_attributes(self, scores: list, mode: str = "osu") -> list:
        """Enriquece una lista de jugadas con atributos oficiales de dificultad de Bancho (Star Rating oficial con mods)."""
        if not scores:
            return scores

        mode_int = {"osu": 0, "taiko": 1, "fruits": 2, "mania": 3}.get((mode or "osu").lower(), 0)
        tasks = []
        indices_to_fetch = []

        for idx, p in enumerate(scores):
            bm = p.get("beatmap", {})
            b_id = bm.get("id")
            raw_mods = p.get("mods", [])
            # Filtrar RX/AP para el endpoint de Bancho attributes que solo acepta mods estándar de dificultad
            clean_mods = [
                m
                for m in raw_mods
                if (isinstance(m, str) and m.upper() not in ("RX", "AP", "V2"))
                or (isinstance(m, dict) and str(m.get("acronym", "")).upper() not in ("RX", "AP", "V2"))
            ]
            base_sr = float(bm.get("difficulty_rating", 0.0) or 0.0)
            if b_id and (clean_mods or base_sr <= 0):
                tasks.append(self.get_beatmap_attributes(b_id, ruleset_id=mode_int, mods=clean_mods))
                indices_to_fetch.append(idx)
            elif base_sr > 0:
                p["official_sr"] = base_sr

        if tasks:
            results = await asyncio.gather(*tasks, return_exceptions=True)
            for idx, attrs in zip(indices_to_fetch, results):
                if isinstance(attrs, dict) and attrs.get("star_rating"):
                    scores[idx]["official_sr"] = attrs["star_rating"]
                    scores[idx]["beatmap_attributes"] = attrs
                    bm_ref = scores[idx].get("beatmap")
                    if isinstance(bm_ref, dict) and not bm_ref.get("difficulty_rating"):
                        bm_ref["difficulty_rating"] = attrs["star_rating"]

        return scores

    @classmethod
    def parse_map_args(cls, raw_args: str | None) -> tuple[str, list[str], str | None]:
        """Extrae query/URL/ID, lista de mods (+HDDT) y override de modo (-mania) para d.m."""
        mode_map = {
            "osu": "osu",
            "std": "osu",
            "o": "osu",
            "taiko": "taiko",
            "t": "taiko",
            "fruits": "fruits",
            "ctb": "fruits",
            "catch": "fruits",
            "c": "fruits",
            "mania": "mania",
            "m": "mania",
        }
        mods_list: list[str] = []
        mode_override: str | None = None
        query_tokens: list[str] = []

        if raw_args:
            for part in raw_args.split():
                low = part.lower().strip()
                stripped = low.lstrip("-")
                if low.startswith("-") and stripped in mode_map:
                    mode_override = mode_map[stripped]
                elif low.startswith("+") and len(low) >= 3:
                    mods_list.extend(cls._clean_rosu_mods(low))
                else:
                    query_tokens.append(part)

        # Mantener unicidad preservando orden
        dedup_mods = list(dict.fromkeys(mods_list))
        return " ".join(query_tokens).strip(), dedup_mods, mode_override

    @staticmethod
    def parse_beatmap_reference(text: str) -> tuple[int | None, int | None, str | None]:
        """Extrae (beatmap_id, beatmapset_id, mode) desde URLs (Bancho/Akatsuki/Gatari) o IDs numéricos."""
        if not text:
            return None, None, None
        s = str(text).strip()
        # https://osu.ppy.sh/beatmapsets/12345#osu/67890 (o akatsuki/gatari)
        m_full = re.search(r"beatmapsets/(\d+)(?:#(osu|taiko|fruits|mania)/(\d+))?", s, re.IGNORECASE)
        if m_full:
            set_id = int(m_full.group(1))
            mode = m_full.group(2).lower() if m_full.group(2) else None
            bm_id = int(m_full.group(3)) if m_full.group(3) else None
            return bm_id, set_id, mode
        # https://osu.ppy.sh/b/67890, /beatmaps/67890, akatsuki.gg/b/67890, osu.gatari.pw/b/67890
        m_bm = re.search(
            r"(?:osu\.ppy\.sh|osu\.direct|akatsuki\.gg|osu\.gatari\.pw|ripple\.moe)/(?:b|beatmaps)/(\d+)",
            s,
            re.IGNORECASE,
        )
        if m_bm:
            return int(m_bm.group(1)), None, None
        # Fallback ruta genérica /b/<id> o /beatmaps/<id>
        m_bm_gen = re.search(r"/(?:b|beatmaps)/(\d+)", s, re.IGNORECASE)
        if m_bm_gen:
            return int(m_bm_gen.group(1)), None, None
        # https://assets.ppy.sh/beatmaps/12345/covers/...
        m_cov = re.search(r"assets\.ppy\.sh/beatmaps/(\d+)", s, re.IGNORECASE)
        if m_cov:
            return None, int(m_cov.group(1)), None
        # https://osu.ppy.sh/s/12345
        m_set = re.search(r"/s/(\d+)", s, re.IGNORECASE)
        if m_set:
            return None, int(m_set.group(1)), None
        if s.isdigit():
            return int(s), None, None
        return None, None, None

    @classmethod
    def extract_beatmap_from_message(cls, msg) -> tuple[int | None, int | None, str | None]:
        """
        Extrae (beatmap_id, beatmapset_id, mode) desde cualquier mensaje o embed de Discord
        (Bathbot, owo, TinyBot, Dalet o enlaces directos de usuarios).
        """
        if msg is None:
            return None, None, None

        candidates: list[str] = []
        embeds = getattr(msg, "embeds", None) or []
        for emb in embeds:
            if getattr(emb, "url", None):
                candidates.append(str(emb.url))
            author = getattr(emb, "author", None)
            if author and getattr(author, "url", None):
                candidates.append(str(author.url))
            if getattr(emb, "title", None):
                candidates.append(str(emb.title))
            if getattr(emb, "description", None):
                candidates.append(str(emb.description))
            for fld in getattr(emb, "fields", None) or []:
                if getattr(fld, "name", None):
                    candidates.append(str(fld.name))
                if getattr(fld, "value", None):
                    candidates.append(str(fld.value))
            footer = getattr(emb, "footer", None)
            if footer and getattr(footer, "text", None):
                candidates.append(str(footer.text))
            thumb = getattr(emb, "thumbnail", None)
            if thumb and getattr(thumb, "url", None):
                candidates.append(str(thumb.url))
            img = getattr(emb, "image", None)
            if img and getattr(img, "url", None):
                candidates.append(str(img.url))

        content = getattr(msg, "content", None)
        if content:
            candidates.append(str(content))

        fallback_set: tuple[int | None, int | None, str | None] | None = None
        for text in candidates:
            # No tratar un ID numérico suelto en prosa normal como beatmap ID si vino de texto libre
            if text.strip().isdigit():
                continue
            bid, bsid, mode = cls.parse_beatmap_reference(text)
            if bid:
                return bid, bsid, mode
            if bsid and fallback_set is None:
                fallback_set = (None, bsid, mode)

        return fallback_set or (None, None, None)

    async def detect_beatmap_from_discord(
        self,
        channel,
        ref_message=None,
        skip_message_id: int | None = None,
        history_limit: int = 25,
    ) -> tuple[int | None, int | None, str | None]:
        """
        Cascada bajo demanda para detectar un beatmap en Discord sin escucha pasiva:
        1) Mensaje respondido (Reply directo, ej. al recent play de Bathbot/owo/Dalet).
        2) Escaneo de los últimos mensajes/embeds del canal.
        3) Último mapa recordado en memoria del canal (get_channel_map).
        """
        if ref_message is not None:
            bid, bsid, m_hint = self.extract_beatmap_from_message(ref_message)
            if bid or bsid:
                return bid, bsid, m_hint

        if channel is not None and hasattr(channel, "history"):
            try:
                async for hist_msg in channel.history(limit=history_limit):
                    if skip_message_id and getattr(hist_msg, "id", None) == skip_message_id:
                        continue
                    bid, bsid, m_hint = self.extract_beatmap_from_message(hist_msg)
                    if bid or bsid:
                        return bid, bsid, m_hint
            except Exception as e:
                logger.debug(f"No se pudo leer historial reciente del canal: {e}")

        ch_id = getattr(channel, "id", None)
        if ch_id:
            cached = self.get_channel_map(ch_id)
            if cached:
                return cached[0], None, cached[1]

        return None, None, None

    async def get_user_beatmap_scores(
        self,
        beatmap_id: int,
        user_id: int,
        mode: str = "osu",
        server: str = "bancho",
        beatmap_data: dict | None = None,
    ) -> list:
        """
        Obtiene todas las jugadas guardadas de un jugador en un beatmap específico
        (Bancho v2 /all para todos los mods; Akatsuki/Gatari vía cruce best+recent).
        """
        if not beatmap_id or not user_id:
            return []
        bid = int(beatmap_id)
        uid = int(user_id)
        srv = (server or "bancho").lower().strip()
        raw_scores: list[dict] = []

        if srv == "bancho":
            try:
                res = await self._get(
                    f"beatmaps/{bid}/scores/users/{uid}/all",
                    params={"mode": mode},
                )
                raw_scores = res.get("scores") or [] if isinstance(res, dict) else []
            except httpx.HTTPStatusError as e:
                if e.response is not None and e.response.status_code in (404, 422):
                    raw_scores = []
                else:
                    raise
        else:
            best_res, recent_res = await asyncio.gather(
                self.get_user_best_scores(uid, mode=mode, limit=100, server=srv),
                self.get_user_recent_scores(uid, mode=mode, limit=50, include_fails=1, server=srv),
                return_exceptions=True,
            )
            seen_keys = set()
            for batch in (best_res, recent_res):
                if not isinstance(batch, list):
                    continue
                for s in batch:
                    s_bm_id = int((s.get("beatmap") or {}).get("id") or 0)
                    if s_bm_id != bid:
                        continue
                    mods_key = tuple(str(m) for m in (s.get("mods") or []))
                    dedup_key = (
                        int(s.get("classic_total_score") or s.get("total_score") or s.get("score") or 0),
                        mods_key,
                        str(s.get("ended_at") or s.get("created_at") or ""),
                    )
                    if dedup_key not in seen_keys:
                        seen_keys.add(dedup_key)
                        raw_scores.append(s)

        bm_meta = beatmap_data or {}
        bms_meta = bm_meta.get("beatmapset") or {}
        normalized: list[dict] = []
        for item in raw_scores:
            s = dict(item)
            s["statistics"] = self._normalize_score_stats(s.get("statistics"))
            if "total_score" not in s and "legacy_total_score" in s:
                s["total_score"] = s["legacy_total_score"]
            if not s.get("beatmap") and bm_meta:
                s["beatmap"] = bm_meta
            if not s.get("beatmapset") and bms_meta:
                s["beatmapset"] = bms_meta
            s.setdefault("_server", srv)
            normalized.append(s)

        normalized.sort(
            key=lambda x: (
                1 if (x.get("passed", True) and str(x.get("rank", "")).upper() != "F") else 0,
                float(x.get("pp") or 0.0),
                int(x.get("classic_total_score") or x.get("total_score") or x.get("score") or 0),
            ),
            reverse=True,
        )
        return normalized

    async def resolve_beatmap(
        self, query: str | None = None, preferred_id: int | None = None, mode_hint: str = "osu"
    ) -> dict | None:
        """Resuelve un beatmap completo desde ID, URL de osu!, último mapa del canal o búsqueda en Bancho."""
        bm_id, set_id, url_mode = self.parse_beatmap_reference(query or "")
        effective_mode = url_mode or mode_hint or "osu"

        if not bm_id and not set_id and not (query and query.strip()) and preferred_id:
            bm_id = int(preferred_id)

        if bm_id:
            if bm_id in self._bm_cache:
                cached = self._bm_cache[bm_id]
                return {"beatmap": cached, "mode": url_mode or cached.get("mode") or effective_mode}
            try:
                bm = await self.get_beatmap(bm_id)
                if isinstance(bm, dict) and bm.get("id"):
                    self._bm_cache[int(bm["id"])] = bm
                    return {"beatmap": bm, "mode": url_mode or bm.get("mode") or effective_mode}
            except httpx.HTTPStatusError as e:
                if e.response is not None and e.response.status_code == 404:
                    return None
                raise

        if set_id:
            try:
                bmset = await self._get(f"beatmapsets/{set_id}")
                bms = bmset.get("beatmaps") or []
                if bms:
                    chosen = max(bms, key=lambda b: float(b.get("difficulty_rating") or 0.0))
                    chosen["beatmapset"] = bmset
                    return {"beatmap": chosen, "mode": url_mode or chosen.get("mode") or effective_mode}
            except Exception:
                return None

        if query and query.strip():
            params = {
                "q": query.strip(),
                "m": self._mode_to_int(effective_mode),
                "sort": "relevance_desc",
            }
            res = await self._get("beatmapsets/search", params=params)
            sets = res.get("beatmapsets") or []
            if not sets:
                return None
            bmset = sets[0]
            bms = bmset.get("beatmaps") or []
            if not bms:
                return None
            q_low = query.lower()
            chosen = next((b for b in bms if str(b.get("version", "")).lower() in q_low), None)
            if chosen is None:
                chosen = max(bms, key=lambda b: float(b.get("difficulty_rating") or 0.0))
            chosen["beatmapset"] = bmset
            return {"beatmap": chosen, "mode": chosen.get("mode") or effective_mode}

        return None
