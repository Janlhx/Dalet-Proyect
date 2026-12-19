"""Jugadores y sus scores: Bancho, Akatsuki y Gatari (Spec-034 fase 2: OsuService partido en mixins)."""

import asyncio
from datetime import datetime, timezone
from urllib.parse import quote

import httpx

from services.osu.common import OsuUserNotFoundError, decode_mods_bitmask, parse_song_name


class OsuUsersMixin:
    async def get_user(self, username: str, mode: str = "osu", server: str = "bancho") -> dict:
        """Perfil completo de un usuario normalizado al esquema Bancho v2."""
        srv = (server or "bancho").lower().strip()
        if srv.startswith("akatsuki") or srv in ("rx", "ap"):
            return await self._get_akatsuki_user(username, mode=mode, rx=self._server_rx_flag(srv))
        if srv == "gatari":
            return await self._get_gatari_user(username, mode=mode)
        encoded_user = quote(str(username).strip(), safe="")
        try:
            data = await self._get(f"users/{encoded_user}/{mode}")
        except httpx.HTTPStatusError as e:
            if e.response is not None and e.response.status_code == 404:
                raise OsuUserNotFoundError(f"Bancho user '{username}' not found") from e
            raise
        if isinstance(data, dict):
            data["_server"] = "bancho"
        return data

    async def get_user_by_id(self, user_id: int, mode: str = "osu", server: str = "bancho") -> dict:
        """Perfil de un usuario por ID numérico."""
        srv = (server or "bancho").lower().strip()
        if srv.startswith("akatsuki") or srv in ("rx", "ap"):
            return await self._get_akatsuki_user(str(user_id), mode=mode, rx=self._server_rx_flag(srv), by_id=True)
        if srv == "gatari":
            return await self._get_gatari_user(str(user_id), mode=mode, by_id=True)
        try:
            data = await self._get(f"users/{user_id}/{mode}", params={"key": "id"})
        except httpx.HTTPStatusError as e:
            if e.response is not None and e.response.status_code == 404:
                raise OsuUserNotFoundError(f"Bancho user id '{user_id}' not found") from e
            raise
        if isinstance(data, dict):
            data["_server"] = "bancho"
        return data

    async def _get_akatsuki_user(
        self, username_or_id: str, mode: str = "osu", rx: int = 0, by_id: bool = False
    ) -> dict:
        target = str(username_or_id).strip()
        params = {"id": target} if (by_id or target.isdigit()) else {"name": target}
        async with httpx.AsyncClient(timeout=15.0) as client:
            resp = await client.get("https://akatsuki.gg/api/v1/users/full", params=params)
            if resp.status_code != 200 and "id" in params:
                resp = await client.get("https://akatsuki.gg/api/v1/users/full", params={"name": target})
            if resp.status_code == 404:
                raise OsuUserNotFoundError(f"Akatsuki user '{target}' not found")
            resp.raise_for_status()
            raw = resp.json()
        if not isinstance(raw, dict) or not raw.get("id"):
            raise OsuUserNotFoundError(f"Akatsuki user '{target}' not found")

        uid = raw.get("id", 0)
        uname = raw.get("username", str(username_or_id))
        country_code = (raw.get("country") or "").upper()
        stats_arr = raw.get("stats") or []
        rx_idx = min(max(0, rx), len(stats_arr) - 1) if stats_arr else 0
        mode_key = self._mode_to_akatsuki_key(mode)
        st = (stats_arr[rx_idx] if stats_arr else {}).get(mode_key, {}) or {}

        lvl_float = float(st.get("level") or 0.0)
        lvl_curr = int(lvl_float)
        lvl_prog = int(round((lvl_float - lvl_curr) * 100))
        grades = st.get("grades") or {}

        srv_tag = "akatsuki_rx" if rx == 1 else ("akatsuki_ap" if rx == 2 else "akatsuki")
        return {
            "id": uid,
            "username": uname,
            "playmode": mode,
            "_server": srv_tag,
            "profile_url": f"https://akatsuki.gg/u/{uid}",
            "avatar_url": f"https://a.akatsuki.gg/{uid}",
            "country_code": country_code,
            "country": {"code": country_code, "name": country_code},
            "rank_highest": {"rank": st.get("global_leaderboard_rank")},
            "statistics": {
                "pp": float(st.get("pp") or 0.0),
                "global_rank": st.get("global_leaderboard_rank"),
                "country_rank": st.get("country_leaderboard_rank"),
                "hit_accuracy": float(st.get("accuracy") or 0.0),
                "play_count": int(st.get("playcount") or 0),
                "play_time": int(st.get("playtime") or 0),
                "maximum_combo": int(st.get("max_combo") or 0),
                "ranked_score": int(st.get("ranked_score") or 0),
                "total_score": int(st.get("total_score") or 0),
                "level": {"current": lvl_curr, "progress": lvl_prog},
                "grade_counts": {
                    "ssh": int(grades.get("xh_count") or 0),
                    "ss": int(grades.get("x_count") or 0),
                    "sh": int(grades.get("sh_count") or 0),
                    "s": int(grades.get("s_count") or 0),
                    "a": int(grades.get("a_count") or 0),
                },
            },
        }

    async def _get_gatari_user(self, username_or_id: str, mode: str = "osu", by_id: bool = False) -> dict:
        target = str(username_or_id).strip()
        mode_int = self._mode_to_int(mode)
        user_params = {"id": target} if by_id else {"u": target}
        stats_params = {"id": target, "mode": mode_int} if by_id else {"u": target, "mode": mode_int}
        async with httpx.AsyncClient(timeout=15.0) as client:
            u_resp, s_resp = await asyncio.gather(
                client.get("https://api.gatari.pw/users/get", params=user_params),
                client.get("https://api.gatari.pw/user/stats", params=stats_params),
            )
            if u_resp.status_code == 404:
                raise OsuUserNotFoundError(f"Gatari user '{target}' not found")
            u_resp.raise_for_status()
            u_json = u_resp.json()
            s_json = s_resp.json() if s_resp.status_code == 200 else {}

        users_list = u_json.get("users") or []
        if not users_list:
            raise OsuUserNotFoundError(f"Gatari user '{target}' not found")
        u_raw = users_list[0]
        st = s_json.get("stats") or {}

        uid = u_raw.get("id", 0)
        uname = u_raw.get("username", str(username_or_id))
        country_code = (u_raw.get("country") or "").upper()

        return {
            "id": uid,
            "username": uname,
            "playmode": mode,
            "_server": "gatari",
            "profile_url": f"https://osu.gatari.pw/u/{uid}",
            "avatar_url": f"https://a.gatari.pw/{uid}",
            "country_code": country_code,
            "country": {"code": country_code, "name": country_code},
            "rank_highest": {"rank": st.get("rank")},
            "statistics": {
                "pp": float(st.get("pp") or 0.0),
                "global_rank": st.get("rank"),
                "country_rank": st.get("country_rank"),
                "hit_accuracy": float(st.get("avg_accuracy") or 0.0),
                "play_count": int(st.get("playcount") or 0),
                "play_time": int(st.get("playtime") or 0),
                "maximum_combo": int(st.get("max_combo") or 0),
                "ranked_score": int(st.get("ranked_score") or 0),
                "total_score": int(st.get("total_score") or 0),
                "level": {
                    "current": int(st.get("level") or 0),
                    "progress": int(st.get("level_progress") or 0),
                },
                "grade_counts": {
                    "ssh": int(st.get("xh_count") or 0),
                    "ss": int(st.get("x_count") or 0),
                    "sh": int(st.get("sh_count") or 0),
                    "s": int(st.get("s_count") or 0),
                    "a": int(st.get("a_count") or 0),
                },
            },
        }

    @staticmethod
    def _normalize_private_score(raw: dict, server: str) -> dict:
        bm = raw.get("beatmap") or {}
        song_name = bm.get("song_name", "")
        artist_parsed, title_parsed, ver_parsed = parse_song_name(song_name)
        artist = bm.get("artist") or artist_parsed
        title = bm.get("title") or title_parsed
        version = bm.get("version") or ver_parsed
        b_id = bm.get("beatmap_id") or bm.get("id") or 0
        bset_id = bm.get("beatmapset_id") or 0

        diff_2 = bm.get("difficulty2") or {}
        sr = float(bm.get("difficulty") or diff_2.get("std") or 0.0)
        max_c_bm = bm.get("max_combo") or bm.get("fc") or 0

        raw_time = raw.get("time")
        if isinstance(raw_time, (int, float)) and raw_time > 0:
            created_at = datetime.fromtimestamp(raw_time, tz=timezone.utc).isoformat()
        else:
            created_at = str(raw_time or "")

        acc_raw = float(raw.get("accuracy") or 0.0)
        acc_norm = acc_raw / 100.0 if acc_raw > 1.0 else acc_raw
        completed_val = int(raw.get("completed", 3) or 0)
        rank_str = str(raw.get("rank") or raw.get("ranking") or "F").upper()
        passed = completed_val >= 2 and rank_str != "F"

        mods_list = decode_mods_bitmask(raw.get("mods", 0))
        if server == "akatsuki_rx" and "RX" not in mods_list:
            mods_list.append("RX")
        elif server == "akatsuki_ap" and "AP" not in mods_list:
            mods_list.append("AP")

        return {
            "id": raw.get("id"),
            "_server": server,
            "score": int(raw.get("score") or 0),
            "total_score": int(raw.get("score") or 0),
            "max_combo": int(raw.get("max_combo") or 0),
            "accuracy": acc_norm,
            "pp": float(raw.get("pp") or 0.0) if raw.get("pp") is not None else None,
            "rank": rank_str,
            "passed": passed,
            "mods": mods_list,
            "created_at": created_at,
            "statistics": {
                "count_300": int(raw.get("count_300") or 0),
                "count_100": int(raw.get("count_100") or 0),
                "count_50": int(raw.get("count_50") or 0),
                "count_miss": int(raw.get("count_miss") or 0),
            },
            "beatmap": {
                "id": b_id,
                "beatmapset_id": bset_id,
                "version": version,
                "difficulty_rating": sr,
                "ar": float(bm.get("ar") or 9.0),
                "accuracy": float(bm.get("od") or 8.0),
                "cs": float(bm.get("cs") or 4.0),
                "drain": float(bm.get("hp") or 5.0),
                "bpm": float(bm.get("bpm") or 180.0),
                "hit_length": int(bm.get("hit_length") or 180),
                "total_length": int(bm.get("hit_length") or 180),
                "max_combo": int(max_c_bm) if max_c_bm else None,
            },
            "beatmapset": {
                "id": bset_id,
                "title": title,
                "artist": artist,
                "covers": {
                    "list": f"https://assets.ppy.sh/beatmaps/{bset_id}/covers/list.jpg" if bset_id else None,
                    "cover": f"https://assets.ppy.sh/beatmaps/{bset_id}/covers/cover.jpg" if bset_id else None,
                },
            },
        }

    async def get_user_best_scores(
        self, user_id: int, mode: str = "osu", limit: int = 10, server: str = "bancho"
    ) -> list:
        """Top plays del usuario (soporta Bancho, Akatsuki y Gatari)."""
        srv = (server or "bancho").lower().strip()
        mode_int = self._mode_to_int(mode)
        if srv.startswith("akatsuki") or srv in ("rx", "ap"):
            rx_flag = self._server_rx_flag(srv)
            srv_tag = "akatsuki_rx" if rx_flag == 1 else ("akatsuki_ap" if rx_flag == 2 else "akatsuki")
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://akatsuki.gg/api/v1/users/scores/best",
                    params={"id": user_id, "mode": mode_int, "rx": rx_flag, "l": min(limit, 100)},
                )
                resp.raise_for_status()
                scores = resp.json().get("scores") or []
                return [self._normalize_private_score(s, srv_tag) for s in scores]

        if srv == "gatari":
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.gatari.pw/user/scores/best",
                    params={"id": user_id, "mode": mode_int, "l": min(limit, 100), "p": 1},
                )
                resp.raise_for_status()
                scores = resp.json().get("scores") or []
                return [self._normalize_private_score(s, "gatari") for s in scores]

        return await self._get(f"users/{user_id}/scores/best", params={"mode": mode, "limit": limit})

    async def get_user_recent_scores(
        self, user_id: int, mode: str = "osu", limit: int = 10, include_fails: int = 1, server: str = "bancho"
    ) -> list:
        """Jugadas recientes del usuario (soporta Bancho, Akatsuki y Gatari)."""
        srv = (server or "bancho").lower().strip()
        mode_int = self._mode_to_int(mode)
        if srv.startswith("akatsuki") or srv in ("rx", "ap"):
            rx_flag = self._server_rx_flag(srv)
            srv_tag = "akatsuki_rx" if rx_flag == 1 else ("akatsuki_ap" if rx_flag == 2 else "akatsuki")
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://akatsuki.gg/api/v1/users/scores/recent",
                    params={"id": user_id, "mode": mode_int, "rx": rx_flag, "l": min(limit, 50)},
                )
                resp.raise_for_status()
                scores = resp.json().get("scores") or []
                norm = [self._normalize_private_score(s, srv_tag) for s in scores]
                if not include_fails:
                    norm = [s for s in norm if s.get("passed", True)]
                return norm

        if srv == "gatari":
            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.get(
                    "https://api.gatari.pw/user/scores/recent",
                    params={"id": user_id, "mode": mode_int, "l": min(limit, 50), "p": 1, "f": include_fails},
                )
                resp.raise_for_status()
                scores = resp.json().get("scores") or []
                return [self._normalize_private_score(s, "gatari") for s in scores]

        return await self._get(
            f"users/{user_id}/scores/recent", params={"mode": mode, "limit": limit, "include_fails": include_fails}
        )

    async def get_user_pinned_scores(self, user_id: int, mode: str = "osu") -> list:
        """Scores anclados en el perfil del usuario."""
        return await self._get(f"users/{user_id}/scores/pinned", params={"mode": mode, "limit": 10})

    async def get_user_firsts(self, user_id: int, mode: str = "osu", limit: int = 10, server: str = "bancho") -> list:
        """#1s globales del usuario."""
        srv = (server or "bancho").lower().strip()
        mode_int = self._mode_to_int(mode)
        if srv.startswith("akatsuki") or srv in ("rx", "ap"):
            rx_flag = self._server_rx_flag(srv)
            srv_tag = "akatsuki_rx" if rx_flag == 1 else ("akatsuki_ap" if rx_flag == 2 else "akatsuki")
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(
                        "https://akatsuki.gg/api/v1/users/scores/first",
                        params={"id": user_id, "mode": mode_int, "rx": rx_flag, "l": min(limit, 20)},
                    )
                    if resp.status_code == 200:
                        scores = resp.json().get("scores") or []
                        return [self._normalize_private_score(s, srv_tag) for s in scores]
            except Exception:
                return []
            return []
        if srv == "gatari":
            try:
                async with httpx.AsyncClient(timeout=15.0) as client:
                    resp = await client.get(
                        "https://api.gatari.pw/user/scores/first",
                        params={"id": user_id, "mode": mode_int, "l": min(limit, 20), "p": 1},
                    )
                    if resp.status_code == 200:
                        scores = resp.json().get("scores") or []
                        return [self._normalize_private_score(s, "gatari") for s in scores]
            except Exception:
                return []
            return []
        return await self._get(f"users/{user_id}/scores/firsts", params={"mode": mode, "limit": limit})

    async def get_user_most_played(self, user_id: int, limit: int = 5) -> list:
        """Mapas más jugados / con más reintentos por el usuario."""
        return await self._get(f"users/{user_id}/beatmapsets/most_played", params={"limit": limit})
