"""Ejecución de herramientas: web search/fetch, osu! y visión (Spec-020: extraído de nlp_service.py sin cambios de lógica)."""
from services.nlp._base import *  # noqa: F401,F403


class ToolExecMixin:
    async def _execute_web_search(self, query: str, ori_question: str = "") -> str:
        """
        Ejecuta una búsqueda web en vivo mediante la API nativa de DeepSeek (/v1/tools/search)
        y devuelve los 4 mejores resultados truncados de forma compacta (~350 tokens máx).
        """
        if not self.deepseek_api_key:
            return json.dumps({"error": "No hay clave de DeepSeek configurada para web_search."})

        clean_query = (query or "").strip()[:128]
        if not clean_query:
            return json.dumps({"error": "Consulta de búsqueda vacía."})

        url = "https://api.deepseek.com/v1/tools/search"
        headers = {
            "Authorization": f"Bearer {self.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "query": clean_query,
            "count": 5,
            "need_content": False,
        }
        if ori_question:
            payload["ori_question"] = ori_question.strip()[:128]

        try:
            resp = await self._http_client.post(url, headers=headers, json=payload, timeout=8.0)
            if resp.status_code != 200:
                logger.warning(f"DeepSeek /v1/tools/search HTTP {resp.status_code}: {resp.text[:200]}")
                return json.dumps({"error": f"Error HTTP {resp.status_code} en búsqueda web."})

            data = resp.json()
            raw_results = data.get("results", data if isinstance(data, list) else [])
            compact_results = []
            for item in raw_results[:4]:
                if not isinstance(item, dict):
                    continue
                summary_text = (item.get("summary") or item.get("snippet") or "").strip()
                if len(summary_text) > 350:
                    summary_text = summary_text[:347] + "..."
                compact_results.append({
                    "title": (item.get("title") or "")[:120],
                    "url": item.get("url") or "",
                    "summary": summary_text,
                })

            if not compact_results:
                return json.dumps({"status": "no_results", "query": clean_query})

            return json.dumps({"query": clean_query, "results": compact_results}, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Error ejecutando DeepSeek _execute_web_search ('{clean_query}'): {e}")
            return json.dumps({"error": f"Fallo al buscar en la web: {str(e)}"})

    async def _execute_web_fetch(self, target_url: str) -> str:
        """
        Lee el contenido Markdown de una URL mediante la API nativa de DeepSeek (/v1/tools/fetch),
        validando primero la URL contra vectores de SSRF y truncando el cuerpo a 2500 caracteres.
        """
        is_safe, reason_or_url = is_safe_public_url(target_url)
        if not is_safe:
            return json.dumps({"error": reason_or_url})

        if not self.deepseek_api_key:
            return json.dumps({"error": "No hay clave de DeepSeek configurada para web_fetch."})

        clean_url = reason_or_url

        url = "https://api.deepseek.com/v1/tools/fetch"
        headers = {
            "Authorization": f"Bearer {self.deepseek_api_key}",
            "Content-Type": "application/json",
        }
        payload = {"url": clean_url[:8192]}

        try:
            resp = await self._http_client.post(url, headers=headers, json=payload, timeout=10.0)
            if resp.status_code != 200:
                logger.warning(f"DeepSeek /v1/tools/fetch HTTP {resp.status_code}: {resp.text[:200]}")
                return json.dumps({"error": f"No se pudo leer la página (HTTP {resp.status_code})."})

            data = resp.json()
            title = (data.get("title") or "").strip()[:150]
            content = (data.get("content") or "").strip()
            if len(content) > 2500:
                content = content[:2500] + "\n...[contenido truncado]..."

            return json.dumps({
                "url": clean_url,
                "title": title,
                "content": content,
            }, ensure_ascii=False)
        except Exception as e:
            logger.error(f"Error ejecutando DeepSeek _execute_web_fetch ('{clean_url}'): {e}")
            return json.dumps({"error": f"Fallo al extraer contenido de la URL: {str(e)}"})

    async def _execute_osu_tool(self, name: str, args: dict, user_id: int = None) -> str:
        """Ejecuta una herramienta de osu! o de búsqueda/lectura web (DeepSeek Search & Fetch) y devuelve JSON compacto."""
        if name == "web_search":
            return await self._execute_web_search(
                query=str(args.get("query") or ""),
                ori_question=str(args.get("ori_question") or ""),
            )
        if name == "web_fetch":
            return await self._execute_web_fetch(
                target_url=str(args.get("url") or ""),
            )

        if not self.osu_service:
            return json.dumps({"error": "El servicio de osu! no está configurado en el bot."})

        raw_user = (args.get("username") or "").strip()
        self_terms = ("yo", "mi", "me", "conmigo", "mio", "mío", "my", "mine", "i", "self", "user", "usuario", "player", "jugador", "none", "null", "")
        linked = None
        if user_id and self.osu_repo:
            try:
                linked = await self.osu_repo.get_linked_username(user_id)
            except Exception as e:
                logger.warning(f"Error resolviendo cuenta osu enlazada para {user_id}: {e}")

        # Si el usuario no especificó nick o usó pronombres personales, usar cuenta enlazada
        if (not raw_user or raw_user.lower() in self_terms) and linked:
            raw_user = linked

        if name != "recommend_beatmaps" and not raw_user:
            return json.dumps({"error": "No se especificó un nombre de usuario en osu! y no tiene cuenta enlazada."})

        try:
            if name == "get_recent_osu_play":
                user_obj = await self.osu_service.get_user(raw_user)
                if (not user_obj or "id" not in user_obj) and linked and linked != raw_user:
                    raw_user = linked
                    user_obj = await self.osu_service.get_user(raw_user)
                if not user_obj or "id" not in user_obj:
                    return json.dumps({"error": f"No se encontró al jugador '{raw_user}' en osu!."})

                uid = user_obj["id"]
                scores = await self.osu_service.get_user_recent_scores(uid, limit=1)
                if not scores:
                    return json.dumps({"status": "no_recent_plays", "player": raw_user, "message": "No ha jugado nada en las últimas 24 horas."})

                s = scores[0]
                bm = s.get("beatmapset", {})
                title = bm.get("title", "Desconocido")
                artist = bm.get("artist", "Desconocido")
                version = s.get("beatmap", {}).get("version", "")
                rank = s.get("rank", "")
                acc = round(float(s.get("accuracy", 0.0)) * 100.0, 2)
                mods = "".join(s.get("mods", [])) or "None"
                pp = round(float(s.get("pp")), 1) if s.get("pp") else "0 (unranked/choke)"
                passed = s.get("passed", False)
                misses = s.get("statistics", {}).get("count_miss", 0)

                return json.dumps({
                    "player": user_obj.get("username", raw_user),
                    "beatmap": f"{artist} - {title} [{version}]",
                    "grade": rank,
                    "accuracy": f"{acc}%",
                    "mods": mods,
                    "pp": pp,
                    "misses": misses,
                    "passed": passed
                }, ensure_ascii=False)

            elif name == "get_top_osu_play":
                has_specific_index = "index" in args and args["index"] is not None and int(args.get("index", 0)) > 0
                idx = int(args.get("index", 1)) if has_specific_index else 1
                user_obj = await self.osu_service.get_user(raw_user)
                if (not user_obj or "id" not in user_obj) and linked and linked != raw_user:
                    raw_user = linked
                    user_obj = await self.osu_service.get_user(raw_user)
                if not user_obj or "id" not in user_obj:
                    return json.dumps({"error": f"No se encontró al jugador '{raw_user}' en osu!."})

                uid = user_obj["id"]
                scores = await self.osu_service.get_user_best_scores(uid, limit=5 if not has_specific_index else max(idx, 5))
                if not scores:
                    return json.dumps({"status": "no_top_plays", "player": raw_user, "message": "No tiene jugadas registradas en su top."})

                if has_specific_index:
                    if len(scores) < idx:
                        return json.dumps({"status": "no_top_plays", "player": raw_user, "message": f"No tiene jugadas registradas hasta el top #{idx}."})

                    s = scores[idx - 1]
                    bm = s.get("beatmapset", {})
                    title = bm.get("title", "Desconocido")
                    artist = bm.get("artist", "Desconocido")
                    version = s.get("beatmap", {}).get("version", "")
                    rank = s.get("rank", "")
                    acc = round(float(s.get("accuracy", 0.0)) * 100.0, 2)
                    mods = "".join(s.get("mods", [])) or "None"
                    pp = round(float(s.get("pp") or 0.0), 1)

                    return json.dumps({
                        "player": user_obj.get("username", raw_user),
                        "position": f"Top #{idx}",
                        "beatmap": f"{artist} - {title} [{version}]",
                        "grade": rank,
                        "accuracy": f"{acc}%",
                        "mods": mods,
                        "pp": f"{pp}pp"
                    }, ensure_ascii=False)
                else:
                    top_list = []
                    for i, s in enumerate(scores[:5], 1):
                        bm = s.get("beatmapset", {})
                        title = bm.get("title", "Desconocido")
                        artist = bm.get("artist", "Desconocido")
                        version = s.get("beatmap", {}).get("version", "")
                        acc = round(float(s.get("accuracy", 0.0)) * 100.0, 2)
                        mods = "".join(s.get("mods", [])) or "None"
                        pp = round(float(s.get("pp") or 0.0), 1)
                        top_list.append(f"#{i}: {artist} - {title} [{version}] ({mods}) {acc}% -> {pp}pp")

                    stats = user_obj.get("statistics", {})
                    return json.dumps({
                        "player": user_obj.get("username", raw_user),
                        "total_pp": f"{stats.get('pp', 0):,.0f}pp",
                        "global_rank": f"#{stats.get('global_rank', 0):,}",
                        "top_5_plays": top_list
                    }, ensure_ascii=False)

            elif name == "get_osu_user_profile":
                user_obj = await self.osu_service.get_user(raw_user)
                if (not user_obj or "id" not in user_obj) and linked and linked != raw_user:
                    raw_user = linked
                    user_obj = await self.osu_service.get_user(raw_user)
                if not user_obj or "id" not in user_obj:
                    return json.dumps({"error": f"No se encontró al jugador '{raw_user}' en osu!."})

                stats = user_obj.get("statistics", {}) or {}
                global_rank = stats.get("global_rank") or "N/A"
                country_rank = stats.get("country_rank") or "N/A"
                peak_rank = (user_obj.get("rank_highest") or {}).get("rank")
                pp = round(float(stats.get("pp", 0.0) or 0.0), 1)
                acc = round(float(stats.get("hit_accuracy", 0.0) or 0.0), 2)
                country = user_obj.get("country", {}).get("name", "Desconocido")
                play_time_sec = int(stats.get("play_time", 0) or 0)
                play_time_hours = round(play_time_sec / 3600.0, 1)
                play_count = int(stats.get("play_count", 0) or 0)
                total_hits = int(stats.get("total_hits", 0) or 0)
                avg_hits = round(total_hits / play_count, 1) if play_count > 0 and total_hits > 0 else 0.0
                pp_per_hour = round(pp / play_time_hours, 2) if play_time_hours >= 1.0 else 0.0
                max_combo = int(stats.get("maximum_combo", 0) or 0)
                level_cur = int((stats.get("level") or {}).get("current", 0) or 0)
                grades = stats.get("grade_counts", {}) or {}
                medals_count = len(user_obj.get("user_achievements") or [])
                replays_watched = int(stats.get("replays_watched_by_others", 0) or 0)

                return json.dumps({
                    "player": user_obj.get("username", raw_user),
                    "country": country,
                    "global_rank": f"#{global_rank:,}" if isinstance(global_rank, (int, float)) else str(global_rank),
                    "country_rank": f"#{country_rank:,}" if isinstance(country_rank, (int, float)) else str(country_rank),
                    "peak_rank": f"#{peak_rank:,}" if isinstance(peak_rank, (int, float)) else None,
                    "pp": f"{pp:,}pp",
                    "accuracy": f"{acc}%",
                    "level": level_cur,
                    "play_time_hours": play_time_hours,
                    "play_count": play_count,
                    "total_hits": total_hits,
                    "avg_hits_per_play": avg_hits,
                    "pp_per_hour": pp_per_hour,
                    "max_combo": max_combo,
                    "medals": medals_count,
                    "replays_watched": replays_watched,
                    "grades": {
                        "ss": int((grades.get("ssh", 0) or 0) + (grades.get("ss", 0) or 0)),
                        "s": int((grades.get("sh", 0) or 0) + (grades.get("s", 0) or 0)),
                        "a": int(grades.get("a", 0) or 0),
                    },
                }, ensure_ascii=False)

            elif name == "get_osu_skills":
                mode = args.get("mode") or "osu"
                user_obj = await self.osu_service.get_user(raw_user, mode=mode)
                if (not user_obj or "id" not in user_obj) and linked and linked != raw_user:
                    raw_user = linked
                    user_obj = await self.osu_service.get_user(raw_user, mode=mode)
                if not user_obj or "id" not in user_obj:
                    return json.dumps({"error": f"No se encontró al jugador '{raw_user}' en osu!."})


                uid = user_obj["id"]
                best_plays = await self.osu_service.get_user_best_scores(uid, mode=mode, limit=100)
                if not best_plays:
                    return json.dumps({"status": "no_plays", "player": raw_user, "message": f"No tiene jugadas registradas en su top para calcular skills en {mode}."})

                skills_data = OsuAnalyzer.calculate_skills(best_plays, mode=mode)
                active_skills = OsuAnalyzer.get_mode_skills(mode)
                breakdown = {sk: f"{skills_data.get(sk, {}).get('stars', 0.0)}★" for sk in active_skills}

                return json.dumps({
                    "player": user_obj.get("username", raw_user),
                    "mode": mode,
                    "dominant_skill": skills_data.get("dominant_skill"),
                    "weakest_skill": skills_data.get("weakest_skill"),
                    "overall_stars": f"{skills_data.get('overall_skill_stars', 0.0)}★",
                    "breakdown": breakdown
                }, ensure_ascii=False)

            elif name == "recommend_beatmaps":
                vibe = args.get("vibe", "auto")
                star_min = float(args["star_min"]) if args.get("star_min") else None
                star_max = float(args["star_max"]) if args.get("star_max") else None
                mode = args.get("mode") or "osu"
                mods_arg = args.get("mods")
                target_player = raw_user or linked

                rec_data = await self.osu_service.recommend_beatmaps_smart(
                    username=target_player,
                    mode=mode,
                    vibe=vibe,
                    mods=[mods_arg] if mods_arg else None,
                    star_min=star_min,
                    star_max=star_max,
                    limit=2,
                )
                recs = rec_data.get("recommendations") or []
                if not recs:
                    return json.dumps({
                        "status": "no_results",
                        "vibe": rec_data.get("vibe", vibe),
                        "mode": mode,
                        "message": f"No se encontraron beatmaps modernos para '{vibe}'."
                    }, ensure_ascii=False)

                return json.dumps({
                    "vibe": rec_data.get("vibe"),
                    "mode": mode,
                    "mods": rec_data.get("mods"),
                    "target_sr": rec_data.get("target_sr"),
                    "profile_summary": rec_data.get("profile_summary"),
                    "count": len(recs),
                    "recommendations": recs,
                }, ensure_ascii=False)

            elif name == "get_osu_most_played":
                limit = min(max(int(args.get("limit") or 5), 1), 10)
                user_obj = await self.osu_service.get_user(raw_user)
                if (not user_obj or "id" not in user_obj) and linked and linked != raw_user:
                    raw_user = linked
                    user_obj = await self.osu_service.get_user(raw_user)
                if not user_obj or "id" not in user_obj:
                    return json.dumps({"error": f"No se encontró al jugador '{raw_user}' en osu!."})

                uid = user_obj["id"]
                most_played = await self.osu_service.get_user_most_played(uid, limit=limit)
                if not most_played:
                    return json.dumps({"status": "no_plays", "player": raw_user, "message": "No tiene mapas más jugados registrados."})

                maps_data = []
                for item in most_played[:limit]:
                    bm = item.get("beatmap", {})
                    bset = item.get("beatmapset", {})
                    title = bset.get("title", "Desconocido")
                    version = bm.get("version", "")
                    count = item.get("count", 0)
                    stars = bm.get("difficulty_rating", 0.0)
                    maps_data.append({
                        "beatmap": f"{title} [{version}]",
                        "stars": f"{stars}★",
                        "plays": count
                    })

                return json.dumps({
                    "player": user_obj.get("username", raw_user),
                    "most_played": maps_data
                }, ensure_ascii=False)

            return json.dumps({"error": f"Herramienta desconocida: {name}"})
        except Exception as e:
            logger.error(f"Excepción ejecutando herramienta osu '{name}': {e}")
            return json.dumps({"error": f"Error consultando osu! API: {str(e)}"})

    async def _get_images_description(self, image_urls: list) -> str:
        """Describe una imagen usando el modelo principal con timeout estricto y caché en RAM."""
        if not self.gemini_api_key or not image_urls:
            return ""

        url = image_urls[0]
        url_hash = hashlib.md5(url.encode('utf-8')).hexdigest()
        if url_hash in self._vision_cache:
            logger.info("Caché hit para descripción de imagen.")
            return self._vision_cache[url_hash]

        try:
            raw_model = os.getenv("GEMINI_MODEL", "gemini-3.8-flash").strip()
            if raw_model in ("gemini-2.5-flash", "gemini-1.5-flash", "gemini-2.0-flash", "models/gemini-2.5-flash"):
                model_name = "gemini-3.8-flash"
            else:
                model_name = raw_model

            is_safe, ssrf_reason = is_safe_public_url(url)
            if not is_safe:
                logger.warning(f"[SSRF GUARD] Bloqueada descarga de imagen en visión ({ssrf_reason}) desde: {url[:80]}")
                return ""

            # Descarga de imagen con timeout de 5 segundos sin redirecciones a IPs internas
            resp = await self._http_client.get(url, timeout=5.0, follow_redirects=False)
            if resp.status_code != 200:
                logger.warning(f"No se pudo descargar imagen (HTTP {resp.status_code})")
                return ""

            raw_mime = resp.headers.get('Content-Type', 'image/jpeg').split(';')[0].strip()
            if not raw_mime.startswith('image/'):
                raw_mime = 'image/jpeg'

            import base64
            b64_img = base64.b64encode(resp.content).decode('utf-8')
            gem_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
            payload = {
                "contents": [{
                    "parts": [
                        {"text": "Describe brevemente esta imagen en 40 palabras o menos. Enfócate en el contenido principal y texto visible."},
                        {"inline_data": {"mime_type": raw_mime, "data": b64_img}}
                    ]
                }],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 100}
            }

            res = await self._http_client.post(gem_url, headers={"x-goog-api-key": self.gemini_api_key}, json=payload, timeout=8.0)
            if res.status_code == 404 and model_name != "gemini-3.8-flash":
                model_name = "gemini-3.8-flash"
                gem_url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
                res = await self._http_client.post(gem_url, headers={"x-goog-api-key": self.gemini_api_key}, json=payload, timeout=8.0)
            if res.status_code == 200:
                cand = res.json().get("candidates", [])
                if cand:
                    parts = cand[0].get("content", {}).get("parts", [])
                    if parts and "text" in parts[0]:
                        desc = parts[0]["text"].strip()
                        if len(self._vision_cache) > 50:
                            self._vision_cache.clear()
                        self._vision_cache[url_hash] = desc
                        return desc

            return ""

        except asyncio.TimeoutError:
            logger.warning("Timeout en análisis de visión (Gemini). Continuando sin descripción de imagen.")
            return ""
        except Exception as e:
            logger.error(f"Error en visión: {e}")
            return ""
