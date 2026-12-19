import asyncio
import os
import time

import httpx

from services.osu.beatmaps import OsuBeatmapsMixin
from services.osu.common import (  # noqa: F401  (re-export: imports existentes siguen funcionando)
    _DEFAULT_SPEED,
    MOD_BITFLAGS,
    OsuRateLimitedError,
    OsuUserNotFoundError,
    TTLCache,
    _RateLimiter,
    _retry_after_seconds,
    decode_mods_bitmask,
    logger,
    mods_text,
    parse_song_name,
    rp,
)
from services.osu.pp import OsuPpMixin
from services.osu.recommend import OsuRecommendMixin
from services.osu.users import OsuUsersMixin


class OsuService(OsuUsersMixin, OsuBeatmapsMixin, OsuPpMixin, OsuRecommendMixin):
    """Wrapper multi-servidor para la API pública de osu! v2 (Bancho), Akatsuki y Gatari."""

    def __init__(self, client_id: int, client_secret: str):
        self.client_id = client_id
        self.client_secret = client_secret
        self.token: str | None = None
        self.token_expiry: float = 0
        self._auth_lock = asyncio.Lock()
        self.base_url = "https://osu.ppy.sh/api/v2"
        self._attr_cache: dict = {}
        self._bm_cache: dict[int, dict] = {}
        self._osu_file_cache: TTLCache = TTLCache(maxsize=128, ttl=3600)
        self._channel_last_beatmap: TTLCache = TTLCache(maxsize=500, ttl=86400)
        # Spec-016: un solo cliente HTTP reutilizado (keep-alive) + limitador global
        self._http: httpx.AsyncClient | None = None
        self._limiter = _RateLimiter(
            per_minute=int(os.getenv("OSU_API_MAX_PER_MINUTE", "60") or 60),
            burst=int(os.getenv("OSU_API_BURST", "20") or 20),
        )
        self.max_429_retries = 3

    def _client(self) -> httpx.AsyncClient:
        """Cliente compartido para osu.ppy.sh (se crea al primer uso dentro del event loop)."""
        if self._http is None or self._http.is_closed:
            self._http = httpx.AsyncClient(
                timeout=20.0,
                limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                headers={"User-Agent": "DaletBot (discord bot; osu! stats)"},
            )
        return self._http

    async def close(self):
        """Cierra el cliente HTTP compartido (llamar al apagar el bot)."""
        if self._http is not None and not self._http.is_closed:
            try:
                await self._http.aclose()
            except Exception:
                pass
        self._http = None

    def remember_channel_map(self, channel_id: int | None, beatmap_id: int | None, mode: str = "osu"):
        """Guarda en memoria el último beatmap mostrado en el canal para `d.m` / `/map` sin argumentos."""
        if channel_id and beatmap_id:
            try:
                self._channel_last_beatmap[int(channel_id)] = (int(beatmap_id), (mode or "osu").lower())
            except Exception:
                pass

    def get_channel_map(self, channel_id: int | None) -> tuple[int, str] | None:
        if not channel_id:
            return None
        return self._channel_last_beatmap.get(int(channel_id))

    # ------------------------------------------------------------------
    # Auth
    # ------------------------------------------------------------------

    async def _authenticate(self, force: bool = False):
        async with self._auth_lock:
            if not force and self.token and time.time() <= self.token_expiry:
                return
            # Si osu! nos devolvió 429 en /oauth/token, no volver a pedir token hasta que pase la espera:
            # reintentar en cada comando alarga el bloqueo (cada intento cuenta para su límite).
            blocked_for = getattr(self, "_auth_blocked_until", 0.0) - time.time()
            if blocked_for > 0:
                raise OsuRateLimitedError("oauth/token", retry_after=round(blocked_for, 1))
            try:
                client = self._client()
                resp = await client.post(
                    "https://osu.ppy.sh/oauth/token",
                    json={
                        "client_id": self.client_id,
                        "client_secret": self.client_secret,
                        "grant_type": "client_credentials",
                        "scope": "public",
                    },
                    timeout=15.0,
                )
                if resp.status_code == 429:
                    raw = resp.headers.get("Retry-After")
                    try:
                        wait = float(raw) if raw else 60.0
                    except ValueError:
                        wait = 60.0
                    self._auth_blocked_until = time.time() + min(max(wait, 30.0), 600.0)
                    logger.warning(f"[OsuAuth] 429 en oauth/token: sin pedir token por {wait:.0f}s")
                resp.raise_for_status()
                data = resp.json()
                self._auth_blocked_until = 0.0
                self.token = data["access_token"]
                self.token_expiry = time.time() + data["expires_in"] - 60
            except Exception:
                self.token = None
                self.token_expiry = 0
                raise

    async def _get_token(self) -> str:
        if not self.token or time.time() > self.token_expiry:
            await self._authenticate()
        return self.token

    async def _request(
        self,
        method: str,
        endpoint: str,
        *,
        params: dict = None,
        json: dict = None,
        timeout: float = 20.0,
    ) -> httpx.Response:
        token = await self._get_token()
        url = f"{self.base_url}/{endpoint}"
        client = self._client()

        async def _send(tok: str) -> httpx.Response:
            await self._limiter.acquire()
            return await client.request(
                method,
                url,
                headers={"Authorization": f"Bearer {tok}", "x-api-version": "20220705"},
                params=params,
                json=json,
                timeout=timeout,
            )

        resp = await _send(token)
        if resp.status_code == 401:
            logger.warning("osu! API v2 devolvió 401 Unauthorized; invalidando token y re-autenticando.")
            if self.token == token:
                self.token = None
                self.token_expiry = 0
            await self._authenticate(force=True)
            resp = await _send(self.token)

        # Spec-016: respetar Retry-After en 429 con un número acotado de reintentos
        attempt = 0
        while resp.status_code == 429:
            attempt += 1
            wait = _retry_after_seconds(resp, attempt)
            if attempt > self.max_429_retries:
                logger.error(f"osu! API 429 persistente en '{endpoint}' tras {self.max_429_retries} reintentos.")
                raise OsuRateLimitedError(endpoint, retry_after=wait)
            logger.warning(
                f"osu! API 429 en '{endpoint}'. Reintentando en {wait:.1f}s (intento {attempt}/{self.max_429_retries})."
            )
            await asyncio.sleep(wait)
            resp = await _send(self.token or token)

        resp.raise_for_status()
        return resp

    async def _get(self, endpoint: str, params: dict = None) -> dict | list:
        resp = await self._request("GET", endpoint, params=params, timeout=20.0)
        return resp.json()

    # ------------------------------------------------------------------
    # Usuarios (Bancho / Akatsuki / Gatari)
    # ------------------------------------------------------------------

    @staticmethod
    def _mode_to_int(mode: str) -> int:
        return {"osu": 0, "taiko": 1, "fruits": 2, "mania": 3}.get((mode or "osu").lower(), 0)

    @staticmethod
    def _mode_to_akatsuki_key(mode: str) -> str:
        return {"osu": "std", "taiko": "taiko", "fruits": "ctb", "mania": "mania"}.get((mode or "osu").lower(), "std")

    @staticmethod
    def _server_rx_flag(server: str) -> int:
        s = (server or "bancho").lower().strip()
        if s in ("akatsuki_rx", "rx", "relax"):
            return 1
        if s in ("akatsuki_ap", "ap", "autopilot"):
            return 2
        return 0

    # ------------------------------------------------------------------
    # Scores del usuario (Bancho / Akatsuki / Gatari)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Beatmaps
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Descarga .osu, Simulación rosu-pp (Fails / If-FC / d.m) y Beatmap Resolve
    # ------------------------------------------------------------------
