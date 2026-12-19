"""Cálculo de pp local con rosu-pp (Spec-034 fase 2: OsuService partido en mixins)."""

import asyncio

import httpx

from services.osu.common import logger, rp


class OsuPpMixin:
    @staticmethod
    def _to_rosu_mode(mode: str):
        if rp is None:
            return None
        m = (mode or "osu").lower().strip()
        if m in ("taiko",):
            return rp.GameMode.Taiko
        if m in ("fruits", "ctb", "catch"):
            return rp.GameMode.Catch
        if m in ("mania",):
            return rp.GameMode.Mania
        return rp.GameMode.Osu

    @staticmethod
    def _clean_rosu_mods(mods) -> list[str]:
        if not mods:
            return []
        raw_list = []
        if isinstance(mods, str):
            clean = mods.upper().replace("+", "").replace(",", "").replace(" ", "").strip()
            raw_list = [clean[i : i + 2] for i in range(0, len(clean), 2) if len(clean[i : i + 2]) == 2]
        else:
            for m in mods:
                if isinstance(m, str) and m.strip():
                    raw_list.append(m.strip().upper())
                elif isinstance(m, dict) and m.get("acronym"):
                    raw_list.append(str(m["acronym"]).strip().upper())
        # V2/SV2 no altera el cálculo en rosu y algunos acrónimos pueden combinarse
        return [m for m in raw_list if m and m not in ("NM", "V2", "SV2")]

    async def get_osu_file_bytes(self, beatmap_id: int) -> bytes | None:
        """Descarga el archivo .osu público desde osu.ppy.sh/osu/<id> con caché LRU (sin cuota OAuth)."""
        if not beatmap_id:
            return None
        bid = int(beatmap_id)
        if bid in self._osu_file_cache:
            return self._osu_file_cache[bid]
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
                resp = await client.get(f"https://osu.ppy.sh/osu/{bid}")
                if resp.status_code == 200 and resp.content:
                    self._osu_file_cache[bid] = resp.content
                    return resp.content
        except Exception as e:
            logger.debug(f"No se pudo descargar .osu para beatmap {bid}: {e}")
        return None

    @staticmethod
    def _extract_clock_rate_and_lazer(score: dict, mods_raw) -> tuple[float | None, bool | None]:
        """Extrae speed_change personalizado (ej. 1.15x en +NC(1.15x)) y si el score es de osu!lazer."""
        clock_rate = None
        has_mod_settings = False
        if isinstance(mods_raw, (list, tuple)):
            for m in mods_raw:
                if isinstance(m, dict):
                    settings = m.get("settings")
                    if isinstance(settings, dict):
                        has_mod_settings = True
                        sc = settings.get("speed_change")
                        if sc is not None:
                            try:
                                sc_val = float(sc)
                                if 0.25 <= sc_val <= 3.0:
                                    clock_rate = sc_val
                            except (TypeError, ValueError):
                                pass
        is_lazer = None
        if isinstance(score, dict):
            if score.get("build_id") is not None or has_mod_settings:
                is_lazer = True
            elif "classic_total_score" in score and score.get("classic_total_score") is not None:
                is_lazer = True
        return clock_rate, is_lazer

    @classmethod
    def compute_rosu_score_pp(cls, osu_bytes: bytes, score: dict, mode: str = "osu") -> dict:
        """
        Calcula PP real alcanzado (incluidos fails y mapas unranked), PP 'if FC',
        SR y atributos ajustados a mods usando rosu-pp-py.
        """
        if rp is None or not osu_bytes:
            return {}
        try:
            bm = rp.Beatmap(bytes=osu_bytes)
            target_mode = cls._to_rosu_mode(mode)
            if target_mode is not None and bm.mode != target_mode:
                bm.convert(target_mode)

            mods = cls._clean_rosu_mods(score.get("mods", []))
            custom_clock_rate, is_lazer = cls._extract_clock_rate_and_lazer(score, score.get("mods", []))
            stats = cls._normalize_score_stats(score.get("statistics") or {})
            c300 = int(stats.get("count_300") or 0)
            c100 = int(stats.get("count_100") or 0)
            c50 = int(stats.get("count_50") or 0)
            miss = int(stats.get("count_miss") or 0)
            geki = int(stats.get("count_geki") or 0)
            katu = int(stats.get("count_katu") or 0)
            max_combo = int(score.get("max_combo") or 0)

            rank_str = str(score.get("rank") or "").upper()
            is_failed = (score.get("passed") is False) or (rank_str == "F")

            m_low = (mode or "osu").lower().strip()
            if m_low == "mania":
                total_hits = c300 + c100 + c50 + miss + geki + katu
            elif m_low == "taiko":
                total_hits = c300 + c100 + miss
            else:
                total_hits = c300 + c100 + c50 + miss

            acc_raw = float(score.get("accuracy") or 0.0)
            acc_pct = acc_raw * 100.0 if acc_raw <= 1.0 else acc_raw
            acc_pct = max(0.0, min(100.0, acc_pct))

            # Atributos reales del mapa con los mods y clock_rate aplicados
            attr_kwargs = {"map": bm, "mods": mods}
            diff_kwargs = {"mods": mods}
            if custom_clock_rate is not None:
                attr_kwargs["clock_rate"] = custom_clock_rate
                diff_kwargs["clock_rate"] = custom_clock_rate
            if is_lazer is not None:
                diff_kwargs["lazer"] = is_lazer

            attr_builder = rp.BeatmapAttributesBuilder(**attr_kwargs)
            b_attrs = attr_builder.build()
            diff_res = rp.Difficulty(**diff_kwargs).calculate(bm)
            bm_max_combo = int(getattr(diff_res, "max_combo", 0) or 0)
            full_stars = float(getattr(diff_res, "stars", 0.0) or 0.0)

            # PP actual: si la API ya devolvió PP positivo en pass, lo respetamos como oficial
            api_pp = score.get("pp")
            api_pp_val = float(api_pp) if api_pp is not None else None
            pp_is_simulated = False

            if api_pp_val is not None and api_pp_val > 0.0 and not is_failed:
                actual_pp = api_pp_val
            elif total_hits <= 0:
                actual_pp = 0.0
                pp_is_simulated = True
            else:
                perf_kwargs = dict(
                    mods=mods,
                    n300=c300,
                    n100=c100,
                    n50=c50,
                    misses=miss,
                    combo=max_combo,
                )
                if custom_clock_rate is not None:
                    perf_kwargs["clock_rate"] = custom_clock_rate
                if is_lazer is not None:
                    perf_kwargs["lazer"] = is_lazer
                if m_low == "mania":
                    perf_kwargs["n_geki"] = geki
                    perf_kwargs["n_katu"] = katu
                if is_failed and bm.n_objects > 0:
                    perf_kwargs["passed_objects"] = min(total_hits, bm.n_objects)
                res_actual = rp.Performance(**perf_kwargs).calculate(bm)
                actual_pp = float(getattr(res_actual, "pp", 0.0) or 0.0)
                pp_is_simulated = True

            # Simulación "if FC" si falló, tuvo misses o rompió combo notablemente
            needs_fc = is_failed or miss > 0 or (bm_max_combo > 0 and max_combo < int(bm_max_combo * 0.98))
            fc_pp = None
            if needs_fc and total_hits > 0:
                fc_kwargs = dict(
                    mods=mods,
                    accuracy=acc_pct if acc_pct > 0 else 95.0,
                    misses=0,
                    combo=bm_max_combo if bm_max_combo > 0 else None,
                )
                if custom_clock_rate is not None:
                    fc_kwargs["clock_rate"] = custom_clock_rate
                if is_lazer is not None:
                    fc_kwargs["lazer"] = is_lazer
                res_fc = rp.Performance(**fc_kwargs).calculate(bm)
                fc_val = float(getattr(res_fc, "pp", 0.0) or 0.0)
                if fc_val > 0:
                    fc_pp = max(fc_val, actual_pp)

            return {
                "actual_pp": actual_pp,
                "pp_is_simulated": pp_is_simulated,
                "fc_pp": fc_pp,
                "star_rating": full_stars,
                "max_combo": bm_max_combo,
                "ar": float(getattr(b_attrs, "ar", bm.ar)),
                "od": float(getattr(b_attrs, "od", bm.od)),
                "cs": float(getattr(b_attrs, "cs", bm.cs)),
                "hp": float(getattr(b_attrs, "hp", bm.hp)),
                "clock_rate": float(getattr(b_attrs, "clock_rate", 1.0) or 1.0),
                "n_circles": int(bm.n_circles),
                "n_sliders": int(bm.n_sliders),
                "n_spinners": int(bm.n_spinners),
                "n_objects": int(bm.n_objects),
            }
        except Exception as e:
            logger.debug(f"Error calculando rosu-pp para score: {e}")
            return {}

    async def enrich_scores_with_pp(self, scores: list, mode: str = "osu", max_maps: int = 5) -> list:
        """Descarga los .osu necesarios en paralelo y enriquece cada jugada con PP real (fails/unranked) + PP if FC."""
        if not scores or rp is None:
            return scores

        targets = scores[:max_maps]
        bm_ids = []
        for s in targets:
            bm = s.get("beatmap") or {}
            bid = bm.get("id")
            if bid:
                bm_ids.append(int(bid))

        if not bm_ids:
            return scores

        unique_ids = list(dict.fromkeys(bm_ids))
        files_list = await asyncio.gather(
            *(self.get_osu_file_bytes(bid) for bid in unique_ids),
            return_exceptions=True,
        )
        file_map = {bid: (data if isinstance(data, bytes) else None) for bid, data in zip(unique_ids, files_list)}

        for s in targets:
            bm = s.get("beatmap")
            if not isinstance(bm, dict):
                continue
            bid = bm.get("id")
            osu_bytes = file_map.get(int(bid)) if bid else None
            if not osu_bytes:
                continue
            sim = self.compute_rosu_score_pp(osu_bytes, s, mode=mode)
            if not sim:
                continue
            s["_pp_actual"] = sim["actual_pp"]
            s["_pp_is_simulated"] = sim["pp_is_simulated"]
            if sim.get("fc_pp") is not None:
                s["_pp_fc"] = sim["fc_pp"]
            if sim.get("star_rating"):
                s["official_sr"] = sim["star_rating"]
                bm["difficulty_rating"] = sim["star_rating"]
            if sim.get("max_combo") and not bm.get("max_combo"):
                bm["max_combo"] = sim["max_combo"]
            if sim.get("n_circles") and not bm.get("count_circles"):
                bm["count_circles"] = sim["n_circles"]
                bm["count_sliders"] = sim["n_sliders"]
                bm["count_spinners"] = sim["n_spinners"]
            s["beatmap_attributes"] = {
                **(s.get("beatmap_attributes") or {}),
                "star_rating": sim["star_rating"],
                "approach_rate": sim["ar"],
                "overall_difficulty": sim["od"],
                "cs": sim["cs"],
                "hp": sim["hp"],
                "clock_rate": sim["clock_rate"],
            }
        return scores

    async def simulate_map_pp_table(self, beatmap_id: int, mode: str = "osu", mods: list[str] | None = None) -> dict:
        """Calcula atributos con mods y tabla PP 95%/98%/99%/100% para d.m / /map."""
        if rp is None or not beatmap_id:
            return {}
        osu_bytes = await self.get_osu_file_bytes(int(beatmap_id))
        if not osu_bytes:
            return {}
        try:
            bm = rp.Beatmap(bytes=osu_bytes)
            target_mode = self._to_rosu_mode(mode)
            if target_mode is not None and bm.mode != target_mode:
                bm.convert(target_mode)
            clean_mods = self._clean_rosu_mods(mods)
            b_attrs = rp.BeatmapAttributesBuilder(map=bm, mods=clean_mods).build()
            diff_res = rp.Difficulty(mods=clean_mods).calculate(bm)
            max_combo = int(getattr(diff_res, "max_combo", 0) or 0)
            stars = float(getattr(diff_res, "stars", 0.0) or 0.0)
            pp_by_acc = {}
            for acc in (95, 98, 99, 100):
                res = rp.Performance(
                    mods=clean_mods,
                    accuracy=float(acc),
                    misses=0,
                    combo=max_combo if max_combo > 0 else None,
                ).calculate(bm)
                pp_by_acc[acc] = float(getattr(res, "pp", 0.0) or 0.0)
            return {
                "stars": stars,
                "max_combo": max_combo,
                "ar": float(getattr(b_attrs, "ar", bm.ar)),
                "od": float(getattr(b_attrs, "od", bm.od)),
                "cs": float(getattr(b_attrs, "cs", bm.cs)),
                "hp": float(getattr(b_attrs, "hp", bm.hp)),
                "clock_rate": float(getattr(b_attrs, "clock_rate", 1.0) or 1.0),
                "bpm": float(bm.bpm or 0.0),
                "n_circles": int(bm.n_circles),
                "n_sliders": int(bm.n_sliders),
                "n_spinners": int(bm.n_spinners),
                "n_objects": int(bm.n_objects),
                "pp": pp_by_acc,
            }
        except Exception as e:
            logger.debug(f"Error calculando tabla PP para beatmap {beatmap_id}: {e}")
            return {}

    @staticmethod
    def _normalize_score_stats(stats: dict | None) -> dict:
        """Normaliza estadísticas Lazer (great/ok/meh/miss) y Stable (count_300/...) a esquema unificado."""
        s = dict(stats or {})
        is_lazer_stats = any(
            k in s for k in ("great", "ok", "meh", "miss", "perfect", "good", "large_tick_hit", "slider_tail_hit")
        )
        if "count_300" not in s and ("great" in s or is_lazer_stats):
            s["count_300"] = int(s.get("great") or 0)
        if "count_100" not in s and ("ok" in s or is_lazer_stats):
            s["count_100"] = int(s.get("ok") or 0)
        if "count_50" not in s and ("meh" in s or is_lazer_stats):
            s["count_50"] = int(s.get("meh") or 0)
        if "count_miss" not in s and ("miss" in s or is_lazer_stats):
            s["count_miss"] = int(s.get("miss") or 0)
        if "count_geki" not in s and ("perfect" in s or is_lazer_stats):
            s["count_geki"] = int(s.get("perfect") or 0)
        if "count_katu" not in s and ("good" in s or is_lazer_stats):
            s["count_katu"] = int(s.get("good") or 0)
        return s
