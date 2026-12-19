"""Búsqueda de mapas y recomendador por skills (Spec-034 fase 2: OsuService partido en mixins)."""

import asyncio
import random

from services.osu.common import logger


class OsuRecommendMixin:
    async def search_beatmaps(
        self,
        mode: str = "osu",
        min_stars: float = 0,
        max_stars: float = 10,
        keyword: str = "",
        status: str = "ranked",
        sort: str = "ranked_desc",
        min_bpm: float | None = None,
        max_bpm: float | None = None,
        ranked_after: int | None = None,
    ) -> list:
        """Busca beatmaps en osu! API v2 con filtros reales (SR, BPM, año, orden)."""
        q_parts = [f"status={status}"]
        if min_stars and min_stars > 0:
            q_parts.append(f"stars>={min_stars:.2f}")
        if max_stars and max_stars < 12:
            q_parts.append(f"stars<={max_stars:.2f}")
        if min_bpm and min_bpm > 0:
            q_parts.append(f"bpm>={int(min_bpm)}")
        if max_bpm and max_bpm > 0:
            q_parts.append(f"bpm<={int(max_bpm)}")
        if ranked_after and ranked_after >= 2007:
            q_parts.append(f"ranked>={int(ranked_after)}")
        if keyword:
            q_parts.append(keyword.strip())

        params = {
            "q": " ".join(q_parts),
            "m": {"osu": 0, "taiko": 1, "fruits": 2, "mania": 3}.get(mode, 0),
            "sort": sort or "ranked_desc",
        }
        res = await self._get("beatmapsets/search", params=params)
        sets = res.get("beatmapsets", []) if isinstance(res, dict) else []
        return [
            s
            for s in sets
            if any(
                min_stars <= float(b.get("difficulty_rating", 0) or 0) <= max_stars for b in (s.get("beatmaps") or [])
            )
        ]

    @staticmethod
    def _normalize_recommend_vibe(vibe: str | None) -> str:
        raw = (vibe or "auto").lower().strip()
        aliases = {
            "stamina_streams": "streams",
            "stream": "streams",
            "stamina": "streams",
            "tech_aim": "tech",
            "technical": "tech",
            "speed_farm": "farm",
            "jump": "aim",
            "jumps": "aim",
            "reading_chill": "chill",
            "reading": "tech",
            "warm": "warmup",
        }
        return aliases.get(
            raw, raw if raw in ("auto", "aim", "streams", "speed", "tech", "farm", "chill", "warmup") else "auto"
        )

    async def recommend_beatmaps_smart(
        self,
        username: str | None = None,
        mode: str = "osu",
        vibe: str = "auto",
        mods: list[str] | None = None,
        star_min: float | None = None,
        star_max: float | None = None,
        limit: int = 4,
        server: str = "bancho",
    ) -> dict:
        """
        Recomendador moderno basado en skills del jugador, filtros reales de osu! API v2
        y cálculo de PP estimado con rosu-pp (excluye mapas ya presentes en el Top 50).
        """
        from handlers.modules.dalet_osuanalyzer import OsuAnalyzer

        m_clean = (mode or "osu").lower().strip()
        clean_mods = self._clean_rosu_mods(mods or [])
        has_dt = any(m in ("DT", "NC") for m in clean_mods)
        has_ht = any(m in ("HT", "DC") for m in clean_mods)

        resolved_vibe = self._normalize_recommend_vibe(vibe)
        played_bm_ids: set[int] = set()
        played_set_ids: set[int] = set()
        profile_summary: dict | None = None
        base_sr_target: float | None = None

        if username:
            try:
                user_obj = await self.get_user(username, mode=m_clean, server=server)
                if user_obj and isinstance(user_obj, dict) and user_obj.get("id"):
                    top_scores = await self.get_user_best_scores(user_obj["id"], mode=m_clean, limit=50, server=server)
                    if isinstance(top_scores, list) and top_scores:
                        for sc in top_scores:
                            bm = sc.get("beatmap") or {}
                            if bm.get("id"):
                                played_bm_ids.add(int(bm["id"]))
                            if bm.get("beatmapset_id"):
                                played_set_ids.add(int(bm["beatmapset_id"]))

                        srs = sorted(
                            float((sc.get("beatmap") or {}).get("difficulty_rating") or 0.0)
                            for sc in top_scores[:25]
                            if (sc.get("beatmap") or {}).get("difficulty_rating")
                        )
                        if srs:
                            base_sr_target = srs[int(len(srs) * 0.65)]

                        skills = OsuAnalyzer.calculate_skills(top_scores, mode=m_clean)
                        weakest = str(skills.get("weakest_skill") or "").lower()
                        dominant = str(skills.get("dominant_skill") or "").lower()
                        if resolved_vibe == "auto":
                            if any(k in weakest for k in ("stamina", "stream")):
                                resolved_vibe = "streams"
                            elif "speed" in weakest:
                                resolved_vibe = "speed"
                            elif "aim" in weakest:
                                resolved_vibe = "aim"
                            elif "reading" in weakest or "tech" in weakest:
                                resolved_vibe = "tech"
                            else:
                                resolved_vibe = "farm"

                        profile_summary = {
                            "username": user_obj.get("username", username),
                            "pp": float((user_obj.get("statistics") or {}).get("pp") or 0.0),
                            "dominant": skills.get("dominant_skill"),
                            "weakest": skills.get("weakest_skill"),
                            "dominant_tag": dominant,
                        }
            except Exception as e:
                logger.debug(f"[Recommend] No se pudo cargar perfil/skills de {username}: {e}")

        if resolved_vibe == "auto":
            resolved_vibe = "farm"

        # Rango de SR objetivo
        if star_min is not None and star_max is not None and star_max >= star_min > 0:
            target_sr_min, target_sr_max = float(star_min), float(star_max)
        elif base_sr_target and base_sr_target > 0:
            if resolved_vibe == "warmup":
                target_sr_min = max(1.5, base_sr_target - 1.1)
                target_sr_max = max(2.2, base_sr_target - 0.3)
            elif resolved_vibe == "chill":
                target_sr_min = max(1.5, base_sr_target - 0.9)
                target_sr_max = max(2.5, base_sr_target - 0.1)
            elif resolved_vibe == "farm":
                target_sr_min = max(2.0, base_sr_target - 0.25)
                target_sr_max = base_sr_target + 0.55
            else:
                target_sr_min = max(2.0, base_sr_target - 0.4)
                target_sr_max = base_sr_target + 0.45
        else:
            target_sr_min, target_sr_max = 4.2, 5.8

        # Convertir SR objetivo a SR base del mapa si se pide +DT/+NC o +HT
        search_sr_min = target_sr_min
        search_sr_max = target_sr_max
        if has_dt:
            search_sr_min = max(1.2, target_sr_min / 1.42)
            search_sr_max = max(2.0, target_sr_max / 1.32)
        elif has_ht:
            search_sr_min = target_sr_min / 0.78
            search_sr_max = target_sr_max / 0.72

        # Filtros modernos según estilo
        vibe_cfg = {
            "aim": {"keyword": "", "min_bpm": 165, "max_bpm": 225, "ranked_after": 2021},
            "streams": {"keyword": "", "min_bpm": 170, "max_bpm": 220, "ranked_after": 2020},
            "speed": {"keyword": "", "min_bpm": 195, "max_bpm": 280, "ranked_after": 2021},
            "tech": {"keyword": "", "min_bpm": 130, "max_bpm": 200, "ranked_after": 2020},
            "farm": {"keyword": "", "min_bpm": 165, "max_bpm": 240, "ranked_after": 2021},
            "chill": {"keyword": "", "min_bpm": 110, "max_bpm": 175, "ranked_after": 2019},
            "warmup": {"keyword": "", "min_bpm": 140, "max_bpm": 190, "ranked_after": 2020},
        }.get(resolved_vibe, {"keyword": "", "min_bpm": None, "max_bpm": None, "ranked_after": 2021})

        min_bpm = vibe_cfg["min_bpm"]
        max_bpm = vibe_cfg["max_bpm"]
        if has_dt and min_bpm and max_bpm:
            min_bpm = max(90, int(min_bpm / 1.5))
            max_bpm = max(130, int(max_bpm / 1.5))

        sort_choice = random.choice(["rating_desc", "ranked_desc", "favourites_desc"])
        sets = await self.search_beatmaps(
            mode=m_clean,
            min_stars=search_sr_min,
            max_stars=search_sr_max,
            keyword=vibe_cfg["keyword"],
            sort=sort_choice,
            min_bpm=min_bpm,
            max_bpm=max_bpm,
            ranked_after=vibe_cfg["ranked_after"],
        )

        # Fallback más amplio si trajo muy pocos sets
        if len(sets) < max(3, limit):
            sets_broad = await self.search_beatmaps(
                mode=m_clean,
                min_stars=search_sr_min,
                max_stars=search_sr_max,
                sort="ranked_desc",
                ranked_after=None,
            )
            seen_s = {s.get("id") for s in sets if s.get("id")}
            for s in sets_broad:
                if s.get("id") not in seen_s:
                    sets.append(s)

        # Puntuar dificultades individuales excluyendo mapas ya jugados
        mid_sr = (search_sr_min + search_sr_max) / 2.0
        candidates = []
        for s in sets:
            sid = s.get("id")
            if not sid or int(sid) in played_set_ids:
                continue
            ranked_date = str(s.get("ranked_date") or "")[:4]
            ranked_year = int(ranked_date) if ranked_date.isdigit() else 0
            best_bm = None
            best_score = -1e9
            for b in s.get("beatmaps") or []:
                bid = b.get("id")
                if not bid or int(bid) in played_bm_ids:
                    continue
                sr = float(b.get("difficulty_rating") or 0.0)
                if not (search_sr_min <= sr <= search_sr_max):
                    continue
                bpm = float(b.get("bpm") or s.get("bpm") or 0.0)
                length_s = int(b.get("total_length") or 0)
                cs = float(b.get("cs") or 4.0)
                ar = float(b.get("ar") or 9.0)

                score_val = 10.0 - abs(sr - mid_sr) * 4.0
                if ranked_year >= 2022:
                    score_val += 2.5
                if resolved_vibe == "farm" and 55 <= length_s <= 170:
                    score_val += 2.0
                elif resolved_vibe == "streams" and length_s >= 140 and bpm >= 165:
                    score_val += 2.5
                elif resolved_vibe == "aim" and cs >= 3.8 and length_s <= 210:
                    score_val += 1.8
                elif resolved_vibe == "tech" and ar <= 9.5:
                    score_val += 1.5
                score_val += random.uniform(0.0, 1.8)  # Variedad entre consultas
                if score_val > best_score:
                    best_score = score_val
                    best_bm = b

            if best_bm:
                candidates.append((best_score, s, best_bm, ranked_year))

        candidates.sort(key=lambda x: x[0], reverse=True)
        chosen = candidates[: max(1, min(limit, 5))]

        # Simular PP real a 98% y 99% con rosu-pp en paralelo
        sim_tasks = [self.simulate_map_pp_table(int(bm["id"]), mode=m_clean, mods=clean_mods) for _, _, bm, _ in chosen]
        sims = await asyncio.gather(*sim_tasks, return_exceptions=True) if sim_tasks else []

        recs = []
        for idx, (_, s, bm, r_year) in enumerate(chosen):
            sim = sims[idx] if idx < len(sims) and isinstance(sims[idx], dict) else {}
            pp_dict = sim.get("pp") or {}
            cr = float(sim.get("clock_rate") or (1.5 if has_dt else (0.75 if has_ht else 1.0)))
            eff_sr = float(sim.get("stars") or bm.get("difficulty_rating") or 0.0)
            eff_bpm = float(bm.get("bpm") or s.get("bpm") or 0.0) * cr
            raw_len = int(bm.get("total_length") or 0)
            eff_len = int(raw_len / cr) if (raw_len and cr > 0) else raw_len

            recs.append(
                {
                    "beatmap_id": int(bm["id"]),
                    "beatmapset_id": int(s["id"]),
                    "title": s.get("title", "Desconocido"),
                    "artist": s.get("artist", ""),
                    "version": bm.get("version", "Normal"),
                    "creator": s.get("creator", "?"),
                    "stars": round(eff_sr, 2),
                    "bpm": round(eff_bpm, 0),
                    "length": eff_len,
                    "ar": round(float(sim.get("ar") or bm.get("ar") or 0.0), 1),
                    "cs": round(float(sim.get("cs") or bm.get("cs") or 0.0), 1),
                    "ranked_year": r_year or None,
                    "pp_98": round(float(pp_dict.get(98, 0.0)), 0) if pp_dict.get(98) else None,
                    "pp_99": round(float(pp_dict.get(99, 0.0)), 0) if pp_dict.get(99) else None,
                    "url": f"https://osu.ppy.sh/b/{bm['id']}",
                }
            )

        return {
            "vibe": resolved_vibe,
            "mode": m_clean,
            "mods": clean_mods,
            "target_sr": (round(target_sr_min, 2), round(target_sr_max, 2)),
            "profile_summary": profile_summary,
            "recommendations": recs,
        }
