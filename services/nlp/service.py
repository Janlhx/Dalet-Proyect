"""NLPService: orquestador (Spec-020). La lógica vive en los mixins de services/nlp/."""

from services.nlp._base import *  # noqa: F401,F403
from services.nlp.judge import JudgeMixin
from services.nlp.prompting import PromptMixin
from services.nlp.providers.deepseek import DeepSeekMixin
from services.nlp.providers.gemini import GeminiMixin
from services.nlp.providers.groq import GroqMixin
from services.nlp.providers.openrouter import OpenRouterMixin
from services.nlp.routing import RoutingMixin
from services.nlp.telemetry import TelemetryMixin
from services.nlp.text import TextMixin
from services.nlp.tool_exec import ToolExecMixin
from services.nlp.vision import (
    fetch_image_data_url,
    max_images_per_message,
    seen_image_note,
    unseen_image_note,
    vision_enabled,
)


class NLPService(
    TelemetryMixin,
    TextMixin,
    PromptMixin,
    RoutingMixin,
    ToolExecMixin,
    DeepSeekMixin,
    GeminiMixin,
    GroqMixin,
    OpenRouterMixin,
    JudgeMixin,
):
    """
    Servicio de Procesamiento de Lenguaje Natural para Dalet con Smart LLM Load Balancer.
    - Intent Routing: imágenes a DeepSeek (Spec-028, visión en la misma llamada); osu!/web a DeepSeek.
    - Quota Balancing: Distribuye chat casual entre Groq (ultra rápido) y Gemini.
    - Circuit Breaker: Auto-recuperación ante 429 Rate Limits sin interrupción de servicio.
    """

    def __init__(self, gemini_api_key: str = None, user_repo=None, osu_service=None, osu_repo=None):
        load_dotenv(override=True)

        self.gemini_api_key = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip()
        self.client = None
        if self.gemini_api_key:
            try:
                self.client = genai.Client(api_key=self.gemini_api_key, http_options={'api_version': 'v1beta'})
            except Exception as e:
                logger.error(f"Error inicializando cliente Gemini: {e}")

        self.deepseek_api_key = (os.getenv("DEEPSEEK_API_KEY") or "").strip()
        self.groq_api_key = (os.getenv("GROQ_API_KEY") or "").strip()
        self.openrouter_api_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()
        self.typesafe_api_key = (os.getenv("TYPESAFE_API_KEY") or "").strip()
        self.repo = user_repo or UserRepository()
        self.osu_service = osu_service
        self.osu_repo = osu_repo

        # Modo de enrutamiento: "auto" / "deepseek" (default), "gemini", "groq" o "openrouter"
        raw_mode = os.getenv("AI_ROUTING_MODE") or os.getenv("AI_PROVIDER") or "auto"
        self.routing_mode = raw_mode.strip().lower()
        self.active_provider = self.routing_mode

        # Estado del Circuit Breaker (timestamps hasta cuando está en cooldown cada proveedor)
        self._deepseek_cooldown_until = 0.0
        self._gemini_cooldown_until = 0.0
        self._groq_cooldown_until = 0.0
        self._openrouter_cooldown_until = 0.0
        self._request_counter = 0

        # Telemetría de tokens y latencia en RAM
        self.telemetry = {
            "start_time": time.time(),
            "deepseek": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "errors": 0, "latencies_ms": []},
            "gemini": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "errors": 0, "latencies_ms": []},
            "groq": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "errors": 0, "latencies_ms": []},
            "openrouter": {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "errors": 0, "latencies_ms": []},
            "recent_interactions": [],  # Últimas 20 interacciones con detalle
        }

        # Cargar métricas acumuladas desde disco si existen
        self._load_file_telemetry()

        # Cliente HTTP persistente
        self._http_client = httpx.AsyncClient(timeout=25.0)
        self._db_synced = False

        try:
            loop = asyncio.get_running_loop()
            loop.create_task(self._sync_persisted_telemetry())
        except RuntimeError:
            pass

        logger.info(f"NLPService iniciado con Smart Load Balancer (DeepSeek Core). Modo: '{self.routing_mode}'")

    async def close(self):
        """Cierra recursos del cliente HTTP."""
        if self._http_client:
            await self._http_client.aclose()

    async def _prepare_images(self, image_urls, username: str, language: str = "en"):
        """Spec-028: descarga hasta AI_VISION_MAX_IMAGES imágenes que quepan en el tope diario.
        Devuelve (data_urls, nota) donde la nota avisa de las imágenes que no se pudieron ver por límite."""
        from services.ai_budget import ai_budget

        urls = [u for u in (image_urls or []) if u]
        if not urls:
            return [], ""
        if not vision_enabled() or not self.deepseek_api_key:
            return [], unseen_image_note(
                min(len(urls), max(1, max_images_per_message())), username, "unavailable", language
            )
        wanted = urls[: max_images_per_message()]
        allowed = ai_budget.images_allowed(len(wanted))
        data_urls = []
        for url in wanted[:allowed]:
            data_url = await fetch_image_data_url(self._http_client, url)
            if data_url:
                data_urls.append(data_url)
        skipped = len(wanted) - allowed
        if skipped:
            logger.info(f"[VISION] Tope diario de imágenes alcanzado: {skipped} imagen(es) sin leer")
        return data_urls, unseen_image_note(skipped, username, "limit", language)

    async def generate_reply(
        self,
        trigger: str,
        context: str,
        username: str,
        bot_name: str = "Dalet",
        image_urls: list = None,
        is_reactive: bool = False,
        **kwargs,
    ):
        # Spec-017: presupuesto diario por servidor/usuario y límite de respuestas por canal
        from services.ai_budget import ai_budget, get_ai_scope, over_budget_message

        is_chat_turn = bool(kwargs.get("channel_id")) and not kwargs.get("system_prompt_override")
        budget_block = ai_budget.check(count_channel_reply=is_chat_turn)
        if kwargs.get("quick_line"):
            # Spec-029: frase corta y barata (sin Jev, sin herramientas, sin memoria). Sin presupuesto: nada.
            if budget_block:
                return None
            quick_extra = {"no_thinking": True} if kwargs.get("quick_no_thinking") else {}
            return await self._quick_line(
                trigger,
                system=kwargs.get("system_prompt_override") or "You are Dalet.",
                max_tokens=int(kwargs.get("max_tokens_override") or 50),
                temperature=float(kwargs.get("quick_temperature", 0.9)),
                timeout=float(kwargs.get("quick_timeout", 4.0)),  # Spec-032: el coach escribe más de una línea
                **quick_extra,
            )
        if budget_block:
            scope = get_ai_scope()
            logger.warning(
                f"Presupuesto de IA agotado ({budget_block}) en servidor {scope.server_id}, "
                f"usuario {scope.user_id}, canal {scope.channel_id}; respuesta omitida."
            )
            if kwargs.get("is_proactive") or budget_block == "channel":
                return None
            return over_budget_message(kwargs.get("language", "en"), bot_name)

        trigger, context = self.sanitize_prompt_input(trigger, context)

        search_keywords = (
            "busca",
            "googlea",
            "noticias",
            "noticia",
            "precio",
            "resultado",
            "quién es",
            "quien es",
            "clima",
            "actualmente",
            "hoy en día",
            "partido",
            "http://",
            "https://",
        )
        needs_web_search = any(kw in trigger.lower() for kw in search_keywords)
        is_proactive = bool(kwargs.get("is_proactive", False))
        if is_proactive:
            needs_web_search = False
            image_urls = None  # Spec-028: en modo proactivo nunca se leen imágenes

        # Spec-028: imágenes que DeepSeek verá en esta misma llamada (con topes por mensaje y por día)
        image_data_urls, image_skip_note = await self._prepare_images(
            image_urls, username, kwargs.get("language", "en")
        )
        has_images = bool(image_data_urls)
        image_description = ""

        if is_reactive:
            context = self._trim_context_smart(context, trigger)

        # 1. Resolver cuenta de osu! vinculada si tenemos user_id
        caller_user_id = kwargs.get("user_id")
        linked_osu_username = None
        if caller_user_id and self.osu_repo and not is_proactive:
            try:
                linked_osu_username = await self.osu_repo.get_linked_username(caller_user_id)
            except Exception as e:
                logger.debug(f"Error resolviendo cuenta enlazada en generate_reply para {caller_user_id}: {e}")

        # 2. Clasificación semántica rápida con TypeSafe Jev (System One) — solo en modo reactivo/mención
        if not is_proactive:
            jev_analysis = await self._classify_with_jev(trigger)
            is_opinion_req = jev_analysis.get("is_opinion", 0.0) >= 0.5
            topic = jev_analysis.get("topic", "general")
            direct_action = jev_analysis.get("direct_osu_action", "none")
            user_mood = jev_analysis.get("user_mood", "casual")
            player_scope = jev_analysis.get("player_scope", "none")

            # 2b. Enrutamiento directo (Shortcut): si el usuario pide ver datos propios concretos y está vinculado
            if (
                direct_action != "none"
                and not has_images  # Spec-028: con imagen, que la mire en vez de ir al atajo
                and player_scope == "self"
                and linked_osu_username
                and self.osu_service
            ):
                shortcut_reply = await self._shortcut_osu_reply(
                    action=direct_action,
                    osu_username=linked_osu_username,
                    discord_username=username,
                    user_id=caller_user_id,
                    bot_name=bot_name,
                    language=kwargs.get("language", "en"),
                    context=context,
                    trigger=trigger,
                )
                if shortcut_reply:
                    return shortcut_reply

            trigger_lower = trigger.lower()
            has_osu_kw = any(kw in trigger_lower for kw in OSU_TRIGGER_KEYWORDS)
            needs_tools = bool(
                self.osu_service
                and topic != "other_game"
                and (has_osu_kw or topic == "beatmap_request" or (is_opinion_req and linked_osu_username))
            )
        else:
            is_opinion_req = False
            topic = "general"
            user_mood = "casual"
            player_scope = "none"
            needs_tools = False

        kwargs["linked_osu_username"] = linked_osu_username
        kwargs["topic"] = topic
        kwargs["is_opinion_req"] = is_opinion_req
        kwargs["needs_tools"] = needs_tools
        kwargs["user_mood"] = user_mood
        kwargs["player_scope"] = player_scope

        chosen_provider = self._select_provider(has_images, needs_web_search, trigger, needs_tools=needs_tools)
        logger.info(
            f"Load Balancer enrutó a '{chosen_provider}' para {username} (proactive={is_proactive}, web_search={needs_web_search}, imgs={has_images}, tools={needs_tools}, topic={topic}, mood={user_mood})"
        )

        # Cadena de proveedores a probar en orden
        provider_chain = [chosen_provider]
        for p in ("deepseek", "groq", "gemini", "openrouter"):
            if p not in provider_chain:
                provider_chain.append(p)

        # Spec-028: notas para el prompt. DeepSeek recibe las imágenes; los demás proveedores no ven
        # imágenes, así que se les avisa para que no finjan haberlas visto.
        lang = kwargs.get("language", "en")
        seen_note = seen_image_note(len(image_data_urls), username, lang)
        unseen_note = unseen_image_note(len(image_data_urls), username, "unavailable", lang)
        deepseek_kwargs = dict(
            kwargs, image_data_urls=image_data_urls, image_note=" ".join(n for n in (seen_note, image_skip_note) if n)
        )
        other_kwargs = dict(kwargs, image_note=" ".join(n for n in (unseen_note, image_skip_note) if n))

        reply = None
        for provider in provider_chain:
            if provider == "deepseek" and (provider == chosen_provider or self._is_deepseek_healthy()):
                reply = await self._generate_deepseek_reply(
                    trigger,
                    context,
                    username,
                    bot_name,
                    image_description,
                    is_fallback=(provider != chosen_provider),
                    is_reactive=is_reactive,
                    **deepseek_kwargs,
                )
                if reply and image_data_urls:
                    ai_budget.record_images(len(image_data_urls))
            elif provider == "groq" and (provider == chosen_provider or self._is_groq_healthy()):
                reply = await self._generate_groq_reply(
                    trigger,
                    context,
                    username,
                    bot_name,
                    image_description,
                    is_fallback=(provider != chosen_provider),
                    is_reactive=is_reactive,
                    **other_kwargs,
                )
            elif provider == "gemini" and (provider == chosen_provider or self._is_gemini_healthy()):
                reply = await self._generate_gemini_reply(
                    trigger,
                    context,
                    username,
                    bot_name,
                    image_description,
                    needs_web_search=needs_web_search,
                    is_reactive=is_reactive,
                    is_fallback=(provider != chosen_provider),
                    **other_kwargs,
                )
            elif provider == "openrouter" and (provider == chosen_provider or self._is_openrouter_healthy()):
                reply = await self._generate_openrouter_reply(
                    trigger,
                    context,
                    username,
                    bot_name,
                    image_description,
                    is_fallback=(provider != chosen_provider),
                    is_reactive=is_reactive,
                    **other_kwargs,
                )

            if reply:
                self.active_provider = provider
                break
            logger.warning(f"Proveedor '{provider}' no pudo generar respuesta. Pasando al siguiente en la cadena...")

        return reply
