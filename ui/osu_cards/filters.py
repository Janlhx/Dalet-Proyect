"""Filtros y orden de scores (mods, pass, recientes) (Spec-034 fase 2: OsuPresenter partido en mixins)."""


class OsuScoreFilters:
    @staticmethod
    def _extract_score(play: dict) -> str:
        """Obtiene el puntaje formateado tanto para scores de Lazer como Classic/Bancho y fallidos."""
        for key in ("classic_total_score", "total_score", "legacy_total_score", "score"):
            val = play.get(key)
            if val is not None and val > 0:
                return f"{val:,}"

        # Si el score viene en 0 por ser jugada en osu! Lazer (solo_score)
        if play.get("passed", True) and (not play.get("score") or play.get("score") == 0):
            stats = play.get("statistics", {})
            c300 = stats.get("count_300", 0) or 0
            c100 = stats.get("count_100", 0) or 0
            c50 = stats.get("count_50", 0) or 0
            miss = stats.get("count_miss", 0) or 0
            total_hits = c300 + c100 + c50 + miss
            acc = float(play.get("accuracy", 0.0) or 0.0)
            max_combo = int(play.get("max_combo", 0) or 0)
            bm = play.get("beatmap", {})
            bm_max = bm.get("max_combo") or total_hits or 1
            combo_portion = (max_combo / max(1, bm_max)) * 700000
            acc_portion = (acc**2) * 300000
            lazer_score = int(combo_portion + acc_portion)
            if lazer_score > 0:
                return f"{lazer_score:,}"

        # Si el score viene en 0 de Bancho por ser jugada fallida (F)
        if not play.get("passed", True) or str(play.get("rank", "")).upper() == "F":
            stats = play.get("statistics", {})
            c300 = stats.get("count_300", 0)
            c100 = stats.get("count_100", 0)
            c50 = stats.get("count_50", 0)
            base_score = (c300 * 300) + (c100 * 100) + (c50 * 50)
            if base_score > 0:
                return f"~{base_score:,}"
            return "Fallido"

        return "0"

    @staticmethod
    def matches_mods(play: dict, mods_filter: str | None) -> bool:
        """
        Verifica si una jugada coincide con el filtro de mods especificado (ej. 'DT', 'HDDT', 'NM').
        Soporta equivalencias estándar de osu! (NC cuenta como DT, PF cuenta como SD).
        """
        if not mods_filter or not str(mods_filter).strip():
            return True

        clean_req = str(mods_filter).upper().replace("+", "").replace("-", "").replace(" ", "").strip()
        if not clean_req or clean_req in ("ALL", "ANY"):
            return True

        raw_mods = play.get("mods", []) or []
        play_mods = []
        for m in raw_mods:
            if isinstance(m, str):
                play_mods.append(m.upper())
            elif isinstance(m, dict) and "acronym" in m:
                play_mods.append(str(m["acronym"]).upper())

        effective_play_mods = [m for m in play_mods if m != "CL"]

        if clean_req in ("NM", "NOMOD"):
            return len(effective_play_mods) == 0

        req_acronyms = [clean_req[i : i + 2] for i in range(0, len(clean_req), 2) if len(clean_req[i : i + 2]) == 2]
        if not req_acronyms:
            return True

        normalized_play_set = set(effective_play_mods)
        if "NC" in normalized_play_set:
            normalized_play_set.add("DT")
        if "PF" in normalized_play_set:
            normalized_play_set.add("SD")

        return all(req in normalized_play_set for req in req_acronyms)

    @staticmethod
    def filter_recent_scores(scores: list, filter_by: str = "last", mods_filter: str | None = None) -> list:
        """
        Filtra y ordena la lista de jugadas recientes (últimas 24h en Bancho):
        - filter_by='last': orden cronológico (la más reciente primero).
        - filter_by='pass': solo jugadas completadas sin fallar (passed=True y rank != 'F').
        - filter_by='best': la mejor jugada reciente por PP / precisión / score.
        """
        if not scores:
            return []

        mode_filter = (filter_by or "last").lower().strip()
        filtered = []
        for idx, s in enumerate(scores):
            if not isinstance(s, dict):
                continue
            if not OsuScoreFilters.matches_mods(s, mods_filter):
                continue
            passed = s.get("passed", True) and str(s.get("rank", "")).upper() != "F"
            if mode_filter == "pass" and not passed:
                continue
            s_copy = dict(s)
            if "_recent_index" not in s_copy:
                s_copy["_recent_index"] = idx + 1
            filtered.append(s_copy)

        if mode_filter == "best":

            def _best_key(play_item: dict):
                is_pass = 1 if (play_item.get("passed", True) and str(play_item.get("rank", "")).upper() != "F") else 0
                pp_val = float(play_item.get("pp") or 0.0)
                acc_val = float(play_item.get("accuracy") or 0.0)
                score_val = int(
                    play_item.get("classic_total_score") or play_item.get("total_score") or play_item.get("score") or 0
                )
                return (is_pass, pp_val, acc_val, score_val)

            filtered.sort(key=_best_key, reverse=True)

        return filtered

    @staticmethod
    def filter_and_sort_top_scores(scores: list, sort_by: str = "pp", mods_filter: str | None = None) -> list:
        """
        Anota cada jugada con su posición real (#1..#100) en el Top del jugador,
        aplica filtro de mods opcional y ordena según sort_by:
        - 'pp': Mayor PP (orden original).
        - 'recent': Más recientes primero ('Recent Best').
        - 'acc': Mayor precisión primero.
        """
        if not scores:
            return []

        annotated = []
        for idx, s in enumerate(scores):
            if not isinstance(s, dict):
                continue
            s_copy = dict(s)
            if "_top_rank" not in s_copy:
                s_copy["_top_rank"] = idx + 1
            if OsuScoreFilters.matches_mods(s_copy, mods_filter):
                annotated.append(s_copy)

        sort_mode = (sort_by or "pp").lower().strip()
        if sort_mode in ("recent", "rb", "recent_best", "date"):
            annotated.sort(key=lambda x: str(x.get("ended_at") or x.get("created_at") or ""), reverse=True)
        elif sort_mode in ("acc", "accuracy"):
            annotated.sort(
                key=lambda x: (float(x.get("accuracy") or 0.0), float(x.get("pp") or 0.0)),
                reverse=True,
            )

        return annotated
