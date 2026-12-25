import logging
import os
import re
import subprocess
import time

logger = logging.getLogger("dalet.services.changelog")


class ChangelogService:
    """
    Servicio de control de versiones y registro de cambios dinámico para Dalet.
    Calcula versiones semánticas automáticamente y lee los últimos commits desde Git.
    """

    BASE_VERSION = "v5.1"
    # Commit base del hito v5.1 (merge de #50, 2026-12-16): osu! con su voz, logros, bromas internas.
    # El parche cuenta los PRs mergeados a main después de este commit, sin contar el PR del release:
    # al mergear el release se ve v5.1.0 y cada PR siguiente sube uno (v5.1.1, v5.1.2, ...).
    BASE_MILESTONE_COMMIT = "3877437"
    FALLBACK_PATCH = 0
    REPO_URL = "https://github.com/Janlhx/Dalet-Proyect"

    _FALLBACK_COMMITS = [
        (
            "spec-035",
            "feat(memory): selective L1 memory pruning inside single-pass distillation (contradiction, dead_joke, expired) with shadow mode by default, daily per-user cap, and protection for explicit manual memories (Spec-035)",
            "✦",
        ),
        (
            "dm-chat",
            "feat(chat): /dm [message] opens a private conversation with Dalet in DMs (fully isolated per user, sharing the global daily AI limit), and @mentions inside servers can now summarize what a member has publicly said in that same server while respecting privacy opt-outs",
            "✦",
        ),
        (
            "autolog",
            "feat(changelog): /changelog builds itself from the PRs merged on GitHub, and /stats keeps per-server counters in Turso so they survive deploys",
            "✦",
        ),
        (
            "spec-031",
            "feat(support): Ko-fi supporter membership: /supporter (d.supporter) shows your status or how to join; members get x2 daily chat and images, the Supporter role in her support server and a one-time thanks she remembers; the extra comes from a separate capped pool, so free and server limits stay the same (Spec-031)",
            "✦",
        ),
        (
            "spec-032-coach",
            "feat(osu): /coach (d.coach) analyzes your .osr replay: she replays it against the map, checks her simulation against the replay's own score, and only then talks about every note (miss types with editor timestamps, patterns, overshoot on jumps); otherwise timing only (real-time UR, early/late with a 95% interval, thirds and stretches), plus keys and life bar, what you did well, a comparison with your own past replays and an AI comment where every number is checked; 5 a day per person, coach achievements only for verified scores (Spec-032)",
            "✦",
        ),
        (
            "v5.1.0",
            "feat(release): Dalet v5.1: she comments your osu! plays, /achievements with 17 osu! and 13 With Dalet achievements, inside jokes (/moments) and opinions she wrote herself (/opinions), plus quieter notices and fixes for lazer mods, missing permissions and Groq limits",
            "✦",
        ),
        (
            "ach-pages",
            "feat(osu): /achievements pages by category: a summary page (totals, per-category counts, latest and rarest) plus one page each for Progress, Plays, With Dalet and Secrets, with a category menu and Previous/Next buttons only the person who opened it can use; `category` on slash or `d.ach plays` opens straight on a page; ties for rarest go to the harder one, and with fewer than 10 players to compare it shows 'Hardest you have' with no %; 'With Dalet' ones never count as rarest or hardest while you have any other",
            "✦",
        ),
        (
            "usage-ach",
            "feat(osu): achievements for using Dalet, with daily streaks: a new With Dalet category in /achievements (first /recent, /top, /op, /usercompare and /skills, linked account, first chat, 5 different osu! commands, 7 and 30 different days, and streaks for /progress, /recent and chatting with her), counted in distinct UTC days so spam earns nothing, and visible even without a linked osu! account",
            "✦",
        ),
        (
            "spec-032",
            "feat(osu): /achievements (d.logros, d.ach) collects your osu! achievements from official data only (pp and rank marks, first FCs by stars with mods, big plays, the 'Almost' fail streak and a few secrets), checks your past top plays once, shows rarity among linked players, and /progress shows your latest three (Spec-032)",
            "✦",
        ),
        (
            "spec-030",
            "feat(persona): inside jokes that come back (saved only when several people laugh at something she said, brought back rarely) and opinions she keeps (a base set she wrote herself plus opinions she learns, the same in every server, that only change when 3 people from 2 servers disagree on 2 days); /moments and /opinions to see and delete them (Spec-030)",
            "✦",
        ),
        (
            "spec-029",
            "feat(osu): she comments your /recent and /top in one short line (AI only for notable plays, cheap and capped, free lines otherwise), remembers your osu! milestones to bring them up later in chat, and d.rsm/d.topt/d.opc become aliases of d.rs/d.top/d.op (Spec-029)",
            "✦",
        ),
        (
            "groqtpm",
            "fix(memory): Groq requests stay under the free-tier tokens-per-minute limit (GROQ_TPM_LIMIT); long chat history is trimmed to the most recent part, and a 413 moves on to the next provider instead of retrying",
            "▪",
        ),
        (
            "noperm403",
            "fix(chat): after Discord refuses a message for missing permissions she stops writing in that channel for 10 minutes, never retries the same message another way, and also respects locked threads",
            "▪",
        ),
        (
            "lazermods",
            "fix(nlp): asking her about a recent or top osu! play no longer fails when the score uses lazer mods; rate changes show up as DT(1.2x)",
            "▪",
        ),
        (
            "noticespam",
            "fix(chat): budget, cooldown and repeat notices are sent once instead of on every message; after that she reacts at most once every 5 minutes and otherwise stays quiet, with a few in-character variants in English and Spanish",
            "▪",
        ),
        (
            "sendguard",
            "fix(chat): replies over 2000 characters are split instead of failing, every module stays quiet during a Discord IP block, she checks channel permissions before writing, and Discord API requests are counted per route on the dashboard",
            "▪",
        ),
        (
            "embedfix",
            "fix(changelog): /changelog no longer fails with Discord's 1024-character field limit; long sections are split across fields and every embed is kept under 6000 characters",
            "▪",
        ),
        (
            "ipblock",
            "fix(chat): Discord 429s are treated as a temporary IP block; she pauses replies and 'dalet on' respects the pause instead of hammering the API",
            "▪",
        ),
        (
            "kofi",
            "feat(support): /donate (d.donate, d.kofi) shows Dalet's Ko-fi link, also listed in /help, the join message and the READMEs; she only shares it when someone asks how to support her, and nothing is paywalled",
            "✦",
        ),
        (
            "spec-028",
            "feat(vision): she sees images you send her when you talk to her, read by DeepSeek in the same request (low detail, 1 image per message, daily caps per user and server, never in proactive mode); the unused Gemini caption step is gone (Spec-028)",
            "✦",
        ),
        (
            "spec-026c",
            "fix(chat): her name only counts as talking to her when it is vocative (first word, or at the end after a comma or before a ?); after a/con/to/the it goes to the AI judge, and a recent chat is now a hint for the judge instead of an automatic yes (Spec-026)",
            "✦",
        ),
        (
            "spec-026b",
            "feat(chat): she answers when you talk TO her, not when people talk ABOUT her (whole-word name at the start or end, recent context, a tiny AI judge only for doubtful cases), @everyone no longer triggers her, and /reactive gains a mention-only mode (Spec-026)",
            "✦",
        ),
        (
            "budget",
            "feat(ai): the daily AI budget survives restarts, limits per server are realistic, and the dashboard shows the top users (Spec-017)",
            "✦",
        ),
        (
            "spec-026",
            "refactor(focus): her own voice when joining a server, lighter moderation (no ban, no paid image scan), reminders and /say removed, and command usage telemetry on the dashboard (Spec-026)",
            "✦",
        ),
        (
            "memfix",
            "fix(memory): distill L1-L3 memories and PersonaInsights with DeepSeek first, a current Groq model as fallback, optional Gemini, and an hourly alert if all fail",
            "✦",
        ),
        ("deps", "chore(deps): security updates for pinned dependencies", "▫"),
        ("spec-022", "fix(main): back off on Cloudflare 429 at login instead of retrying in a loop (Spec-022)", "▪"),
        (
            "spec-025",
            "feat(dashboard): redesign the web dashboard with real provider health, 24h service history, per-server AI budgets and a conversation feed (Spec-025)",
            "✦",
        ),
        (
            "spec-024",
            "feat(persona): adaptive tone dial per user, server-scoped style lessons, fresh chat context, and anti-repeat replies (Spec-024)",
            "✦",
        ),
        (
            "spec-020",
            "refactor(nlp): split nlp_service.py into the services/nlp/ package with no behavior change (Spec-020)",
            "✦",
        ),
        (
            "spec-019",
            "feat(privacy): add /privacy me|forget|optout|optin|server, message retention, and opt-out aware memory (Spec-019)",
            "✦",
        ),
        (
            "spec-018",
            "feat(ops): add Discord webhook error alerts, slash command error handler, and resilient background tasks (Spec-018)",
            "✦",
        ),
        (
            "spec-017",
            "feat(ai): add per-server and per-user daily AI token budgets and per-channel reply limits (Spec-017)",
            "✦",
        ),
        (
            "spec-016",
            "feat(osu): add shared per-user osu! cooldowns, a shared HTTP client, global rate limiter, and Retry-After handling (Spec-016)",
            "✦",
        ),
        (
            "spec-015",
            "chore(release): pin dependencies, add DALET_ENV=dev test bot mode, and dev requirements for CI (Spec-015)",
            "✦",
        ),
        (
            "HEAD",
            "feat(osu): add modern skill-based beatmap recommender (/recommend, d.rec) and lite chat tool (Spec-014)",
            "✦",
        ),
        (
            "e4aa027",
            "feat(osu,ux): support osu!lazer rate change (clock_rate) in rosu-pp, enrich /op & AI profile stats, and clarify /progress (Spec-013)",
            "✦",
        ),
        ("d02501f", "security: remove d.restart, d.reload, d.dbstats and restrict d.sync to bot owner", "✦"),
        (
            "71a1772",
            "feat(memory,ui): add bidirectional PersonaInsights, Multi-LLM memory fallback, Turso OsuHistory, and crisp mode icons (Spec-011)",
            "✦",
        ),
        (
            "006da51",
            "fix(osu,db): persist OsuHistory snapshots in Turso Cloud and capture intraday PP changes for /progress",
            "✦",
        ),
        (
            "0f011d1",
            "feat(ux,agents): redesign osu! embeds for mobile-first readability and persist 4 specialized .agents/ subagents & updated skills",
            "✦",
        ),
        (
            "44661fb",
            "feat(persona,memory): add organic Discord personality calibration, Litxe origin lore, multi-user speaker attribution, and GuildCommunityLore",
            "✦",
        ),
        (
            "e6c19d2",
            "feat(osu,compare): add d.c / /compare beatmap score comparison with Bathbot/owo embed detection and /usercompare",
            "✦",
        ),
        (
            "298c27a",
            "feat(osu,pp): integrate rosu-pp fail/if-fc simulation, enhanced play cards, and d.m / /map command",
            "✦",
        ),
        ("7f14f28", "fix(osu,link): enforce strict composite key isolation for multi-server linking and unlink", "✦"),
        (
            "7919495",
            "feat(commands,ui): implement Spec-006 legacy cleanup, glyph UI standardization, and slash parity",
            "✦",
        ),
        ("9454526", "fix(commands): resolve prefix alias collision between d.language and d.lang", "✦"),
        (
            "bffa5ff",
            "feat(security,tests): implement Spec-005 SSRF guard, constant-time auth, OWASP headers, and security test suite",
            "✦",
        ),
        (
            "74f88f7",
            "feat(osu,ux): add Akatsuki/Gatari multi-server support, user language cascade, spacious cards, and adaptive verdicts",
            "✦",
        ),
        (
            "0458106",
            "feat(osu): overhaul legacy commands data accuracy, add /progress, /firsts, /unlink, and skills v2",
            "✦",
        ),
        ("42e78ed", "feat(persona,chat): add PersonaInsights self-calibration and 180s reaction cooldown", "✦"),
        (
            "f4c84ec",
            "feat(osu,memory): add /top & /recent filters (d.rb, d.rp) and selective memory with 14d L2 decay",
            "✦",
        ),
        (
            "v4.0.0",
            "feat(v4): integrate DeepSeek native Web Search & Fetch, overhaul /proactive & emoji reactions, and redesign /help",
            "✦",
        ),
        ("4815b25", "feat(memory): implement L0-L3 Semantic Pyramid memory architecture and dashboard view", "✦"),
    ]

    _MILESTONES_ES = {
        "v5.1": (
            "Hito v5.1: Dalet también juega osu! contigo",
            "**Nuevo**\n"
            "▫ **Comenta tus jugadas**: una línea suya en `/recent` y `/top`, y se acuerda de tus hitos de osu! para sacarlos luego en el chat (Spec-029).\n"
            "▫ **`/achievements`**: 17 logros de osu! verificados con datos oficiales (3 son secretos) y 13 de **Con Dalet** con rachas diarias, en páginas por categoría (Spec-032).\n"
            "▫ **Bromas internas** que vuelven cuando varias personas se rieron de algo suyo (`/moments`), y **opiniones propias**: las escribió ella y son las mismas en todos los servidores (`/opinions`) (Spec-030).\n"
            "**Mejoras**\n"
            "▫ Logros con nombres que dicen qué miden (\"1,000 pp totales\"), el más raro y el más difícil elegidos con más criterio, y `d.rsm`, `d.topt` y `d.opc` como atajos por modo.\n"
            "**Arreglos**\n"
            "▫ Los avisos de presupuesto y cooldown llegan una vez, no en cada mensaje; deja de insistir en canales donde no puede escribir; entiende los mods de lazer en el chat y Groq ya no falla con mensajes largos.",
        )
    }

    _MILESTONES_EN = {
        "v5.1": (
            "Milestone v5.1: Dalet plays osu! with you too",
            "**New**\n"
            "▫ **She comments your plays**: one line from her on `/recent` and `/top`, and she remembers your osu! milestones to bring them up later in chat (Spec-029).\n"
            "▫ **`/achievements`**: 17 osu! achievements checked against official data (3 are secret) and 13 **With Dalet** ones with daily streaks, in pages by category (Spec-032).\n"
            "▫ **Inside jokes** that come back when several people laughed at something she said (`/moments`), and **opinions of her own**: she wrote them herself and they are the same in every server (`/opinions`) (Spec-030).\n"
            "**Improved**\n"
            "▫ Achievement names that say what they measure (\"1,000 total pp\"), smarter picks for rarest and hardest, and `d.rsm`, `d.topt` and `d.opc` as per-mode shortcuts.\n"
            "**Fixes**\n"
            "▫ Budget and cooldown notices arrive once, not on every message; she stops insisting in channels where she cannot write; lazer mods work in chat and Groq no longer fails on long messages.",
        )
    }

    _cached_version: str | None = None
    _cached_commits: list[dict] | None = None
    _last_cache_time: float = 0.0
    _CACHE_TTL: float = 60.0  # 1 minuto de caché en memoria

    # --- Changelog automático desde los PRs mergeados en GitHub ---
    # El repo es público: la API no necesita token (60 peticiones/hora por IP) y lo cacheamos 1 hora.
    GITHUB_API_PRS = "https://api.github.com/repos/Janlhx/Dalet-Proyect/pulls"
    _GITHUB_TTL: float = 3600.0
    _GITHUB_RETRY_AFTER_FAIL: float = 600.0
    _github_entries: list[dict] | None = None
    _github_fetched_at: float = 0.0
    _github_failed_at: float = 0.0

    _CATEGORIES = (
        ("feat", "✦"),
        ("fix", "▪"),
        ("perf", "»"),
        ("docs", "◈"),
        ("refactor", "⟡"),
        ("test", "◎"),
    )
    _CONVENTIONAL_PREFIX = re.compile(r"^[a-z]+(\([^)]*\))?!?:\s*", re.IGNORECASE)

    @classmethod
    def _classify(cls, message: str) -> tuple[str, str]:
        """Glifo y categoría según el prefijo Conventional Commits (feat, fix, ...)."""
        lower = (message or "").lower()
        for category, glyph in cls._CATEGORIES:
            if lower.startswith(category):
                return glyph, category
        return "▫", "chore"

    @classmethod
    def _clean_title(cls, message: str) -> str:
        """Quita el prefijo 'feat(scope):' para mostrar solo la frase."""
        text = cls._CONVENTIONAL_PREFIX.sub("", (message or "").strip(), count=1)
        return text[:1].upper() + text[1:] if text else (message or "")

    @classmethod
    async def refresh_from_github(cls, limit: int = 10, timeout: float = 2.5) -> bool:
        """Trae los últimos PRs mergeados a main. Usa caché de 1 h y, si GitHub falla,
        espera 10 min antes de reintentar. Devuelve True si hay datos de GitHub para usar."""
        now = time.time()
        if cls._github_entries is not None and now - cls._github_fetched_at < cls._GITHUB_TTL:
            return True
        if now - cls._github_failed_at < cls._GITHUB_RETRY_AFTER_FAIL:
            return cls._github_entries is not None

        import httpx

        params = {"state": "closed", "base": "main", "sort": "updated", "direction": "desc", "per_page": 30}
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Dalet-Discord-Bot"}
        token = os.getenv("GITHUB_TOKEN")
        if token:
            headers["Authorization"] = f"Bearer {token}"
        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                resp = await client.get(cls.GITHUB_API_PRS, params=params, headers=headers)
            resp.raise_for_status()
            entries = cls._parse_github_prs(resp.json(), limit)
        except Exception as e:
            logger.warning(f"No se pudo leer el changelog desde GitHub: {e}")
            cls._github_failed_at = now
            return cls._github_entries is not None

        if entries:
            cls._github_entries = entries
            cls._github_fetched_at = now
        return cls._github_entries is not None

    @classmethod
    def _parse_github_prs(cls, payload, limit: int) -> list[dict]:
        merged = [pr for pr in (payload or []) if isinstance(pr, dict) and pr.get("merged_at")]
        merged.sort(key=lambda pr: pr["merged_at"], reverse=True)
        entries = []
        for pr in merged[:limit]:
            title = (pr.get("title") or "").strip()
            glyph, category = cls._classify(title)
            entries.append(
                {
                    "hash": f"#{pr.get('number')}",
                    "url": pr.get("html_url") or f"{cls.REPO_URL}/pulls",
                    "message": title,
                    "date": pr["merged_at"][:10],
                    "glyph": glyph,
                    "category": category,
                }
            )
        return entries

    @classmethod
    def get_entries(cls, limit: int = 10) -> list[dict]:
        """Entradas del changelog: PRs de GitHub si ya se trajeron; si no, git local o la lista de respaldo."""
        if cls._github_entries:
            return cls._github_entries[:limit]
        return cls.get_recent_commits(limit=limit)

    @classmethod
    def get_version(cls) -> str:
        """Calcula la versión (v5.1.<patch>): PRs mergeados desde el hito, sin contar el del release."""
        now = time.time()
        if cls._cached_version and (now - cls._last_cache_time < cls._CACHE_TTL):
            return cls._cached_version

        patch_number = cls.FALLBACK_PATCH
        try:
            cmd = ["git", "rev-list", "--count", "--first-parent", f"{cls.BASE_MILESTONE_COMMIT}..HEAD"]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0)
            if res.returncode == 0 and res.stdout.strip().isdigit():
                patch_number = max(0, int(res.stdout.strip()) - 1)
        except Exception as e:
            logger.debug(f"No se pudo consultar conteo de git: {e}")

        version = f"{cls.BASE_VERSION}.{patch_number}"
        cls._cached_version = version
        cls._last_cache_time = now
        return version

    @classmethod
    def get_recent_commits(cls, limit: int = 6) -> list[dict]:
        """Obtiene los últimos commits de Git formateados con su categoría Conventional Commits."""
        now = time.time()
        if cls._cached_commits is not None and (now - cls._last_cache_time < cls._CACHE_TTL):
            return cls._cached_commits[:limit]

        commits = []
        try:
            # --first-parent: solo un commit por PR mergeado (sin los commits internos de la rama).
            # %x1f separa campos y %x1e separa commits, porque el cuerpo puede tener saltos de línea.
            cmd = [
                "git",
                "log",
                "--first-parent",
                "-n",
                str(limit),
                "--pretty=format:%h%x1f%s%x1f%cd%x1f%b%x1e",
                "--date=short",
            ]
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=3.0)
            if res.returncode == 0 and res.stdout.strip():
                for record in res.stdout.split("\x1e"):
                    parts = record.strip().split("\x1f")
                    if len(parts) >= 2:
                        chash = parts[0].strip()
                        raw_msg = parts[1].strip()
                        date_str = parts[2].strip() if len(parts) > 2 else ""
                        body = parts[3].strip() if len(parts) > 3 else ""
                        # En un merge de GitHub el asunto es "Merge pull request #N from ..."
                        # y el título real del PR es la primera línea del cuerpo.
                        if raw_msg.startswith("Merge pull request") and body:
                            raw_msg = body.splitlines()[0].strip()

                        glyph, category = cls._classify(raw_msg)

                        commits.append(
                            {
                                "hash": chash,
                                "url": f"{cls.REPO_URL}/commit/{chash}",
                                "message": raw_msg,
                                "date": date_str,
                                "glyph": glyph,
                                "category": category,
                            }
                        )
        except Exception as e:
            logger.debug(f"No se pudieron leer commits desde git: {e}")

        if not commits:
            commits = cls._get_fallback_commits()

        cls._cached_commits = commits
        cls._last_cache_time = now
        return commits[:limit]

    @classmethod
    def _get_fallback_commits(cls) -> list[dict]:
        """Commits de respaldo si el entorno de ejecución no tiene acceso al binario de git."""
        return [
            {
                "hash": h,
                "url": f"{cls.REPO_URL}/commit/{h}",
                "message": msg,
                "date": "2026-11-05",
                "glyph": glyph,
                "category": cls._classify(msg)[1],
            }
            for h, msg, glyph in cls._FALLBACK_COMMITS
        ]

    @classmethod
    def build_embed(cls, server_lang: str = "es", custom_banner: str | None = None):
        """Construye un Embed enriquecido de Discord con el hito mayor y los últimos commits usando glifos tipográficos."""
        import discord

        from ui.atoms import DaletAtoms
        from ui.embed_limits import DESCRIPTION_MAX, add_long_field, fit_embed, truncate
        from ui.molecules import DaletMolecules

        version = cls.get_version()
        entries = cls.get_entries(limit=10)
        is_es = server_lang == "es"

        title = f"{DaletAtoms.EMOJI_DALET} Dalet {version} {DaletAtoms.GLYPH_PIPE} {'Novedades y Registro de Cambios' if is_es else 'Updates & Changelog'}"
        embed = discord.Embed(title=title, color=DaletAtoms.COLOR_PRIMARY)

        if custom_banner:
            embed.description = truncate(f'> *"{custom_banner}"*\n', DESCRIPTION_MAX)

        # Sección del Hito Mayor (v5.1)
        if is_es:
            m_title, m_desc = cls._MILESTONES_ES["v5.1"]
            milestone_title = f"{DaletAtoms.GLYPH_POINTER} {m_title}"
            milestone_desc = m_desc
            group_names = {"feat": "Lo nuevo", "fix": "Arreglos", "other": "Mantenimiento"}
        else:
            m_title, m_desc = cls._MILESTONES_EN["v5.1"]
            milestone_title = f"{DaletAtoms.GLYPH_POINTER} {m_title}"
            milestone_desc = m_desc
            group_names = {"feat": "What's new", "fix": "Fixes", "other": "Maintenance"}

        # Discord limita cada field a 1024 caracteres: el hito se reparte en varios fields.
        add_long_field(embed, milestone_title, milestone_desc)

        # Últimos PRs agrupados: lo nuevo, arreglos y el resto.
        groups: dict[str, list[str]] = {"feat": [], "fix": [], "other": []}
        for c in entries:
            glyph = c.get("glyph") or c.get("icon") or DaletAtoms.GLYPH_SUB
            category = c.get("category")
            key = category if category in ("feat", "fix") else "other"
            groups[key].append(f"{glyph} [`{c['hash']}`]({c['url']}) {cls._clean_title(c['message'])}")

        for key in ("feat", "fix", "other"):
            if groups[key]:
                add_long_field(embed, f"{DaletAtoms.GLYPH_POINTER} {group_names[key]}", "\n".join(groups[key]))

        footer_text = f"Dalet {version} {DaletAtoms.GLYPH_PIPE} github.com/Janlhx/Dalet-Proyect"
        DaletMolecules.add_standard_footer(embed, context_text=footer_text)
        return fit_embed(embed)
