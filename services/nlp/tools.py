"""Esquemas de herramientas (function calling) y keywords de enrutamiento (Spec-020)."""

from services.nlp._imports import *  # noqa: F401,F403

# Herramientas osu! expuestas a DeepSeek V3 vía Function Calling
OSU_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "get_recent_osu_play",
            "description": "Obtiene la jugada o score más reciente de un jugador en osu! (mapa, dificultad, mods, precisión, combo, misses, rango, si pasó o falló, y pp).",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Nombre de usuario o nick en osu! del jugador."}
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_top_osu_play",
            "description": "Obtiene las mejores jugadas (top plays) o una posición específica en el top de un jugador en osu! (mapas, precisión, mods, combo y pp). Si index se omite o es 0, devuelve el resumen de sus mejores 5 jugadas.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "Nombre de usuario o nick en osu! del jugador. Si el usuario pregunta por sí mismo ('yo', 'mi', etc.), se puede omitir o poner 'yo'.",
                    },
                    "index": {
                        "type": "integer",
                        "description": "Posición en el top de mejores jugadas (1 para top 1, 2 para top 2, etc.). Omitir para obtener sus top 5 plays.",
                    },
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_osu_user_profile",
            "description": "Obtiene estadísticas del perfil de osu! de un jugador: rango global, rango por país, pp totales, precisión promedio y nivel.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {"type": "string", "description": "Nombre de usuario o nick en osu! del jugador."}
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_osu_skills",
            "description": "Calcula el desglose técnico de habilidades (Aim, Speed, Accuracy, Stamina, Reading para standard, o habilidades específicas de taiko, catch/fruits y mania) basado en las mejores jugadas del jugador.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "Nombre de usuario o nick en osu! del jugador. Si el usuario pregunta por sí mismo ('yo', 'mi', etc.), se puede omitir o poner 'yo'.",
                    },
                    "mode": {
                        "type": "string",
                        "enum": ["osu", "taiko", "fruits", "mania"],
                        "description": "Modo de juego: 'osu' (standard), 'taiko', 'fruits' (catch) o 'mania'. Default: 'osu'.",
                    },
                },
                "required": ["username"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "recommend_beatmaps",
            "description": "Recomienda 1 o 2 beatmaps modernos de osu! adaptados a las skills del jugador, estilo deseado y mods (con PP estimado).",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "Usuario de osu! para adaptar las recomendaciones a sus skills y excluir mapas ya jugados (opcional si ya está vinculado).",
                    },
                    "vibe": {
                        "type": "string",
                        "enum": ["auto", "aim", "streams", "speed", "tech", "farm", "chill", "warmup"],
                        "description": "Estilo de mapa deseado. Usa 'auto' para elegir según su perfil/debilidad.",
                    },
                    "mods": {"type": "string", "description": "Mods opcionales (ej. 'HDDT', 'HR', 'NM')."},
                    "star_min": {"type": "number", "description": "Dificultad mínima en estrellas (opcional)."},
                    "star_max": {"type": "number", "description": "Dificultad máxima en estrellas (opcional)."},
                    "mode": {
                        "type": "string",
                        "enum": ["osu", "taiko", "fruits", "mania"],
                        "description": "Modo de juego. Default: 'osu'.",
                    },
                },
                "required": ["vibe"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_osu_most_played",
            "description": "Obtiene los beatmaps más jugados (most played beatmaps) o con más reintentos de un jugador en osu!, con título, dificultad en estrellas y cantidad de veces jugado.",
            "parameters": {
                "type": "object",
                "properties": {
                    "username": {
                        "type": "string",
                        "description": "Nombre de usuario o nick en osu! del jugador. Si el usuario pregunta por sí mismo ('yo', 'mi', etc.), se puede omitir o poner 'yo'.",
                    },
                    "limit": {
                        "type": "integer",
                        "description": "Cantidad de mapas más jugados a consultar (default: 5, máx 10).",
                    },
                },
                "required": ["username"],
            },
        },
    },
]

# Olvidar un recuerdo concreto de quien habla (nunca de otra persona)
MEMORY_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "forget_memory",
            "description": (
                "Borra de tu memoria los recuerdos sobre la PERSONA QUE TE HABLA que mencionen un tema concreto. "
                "Úsala SOLO cuando esa persona te pida explícitamente olvidar o borrar algo suyo (\"olvida lo de WoW\", \"borra que juego LoL\"). "
                "Solo afecta a sus propios recuerdos. Confirma el borrado únicamente si el resultado dice que se borró algo."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "about": {
                        "type": "string",
                        "description": "Palabra o frase corta del tema a olvidar (ej. 'WoW', 'League of Legends').",
                    }
                },
                "required": ["about"],
            },
        },
    },
]


# Herramientas de Búsqueda Web y Lectura de URLs nativas de DeepSeek (/v1/tools/search y /v1/tools/fetch)
WEB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "web_search",
            "description": (
                "Busca información en vivo en internet usando el motor de búsqueda nativo de DeepSeek. "
                "Úsala SOLO cuando el usuario pregunte por noticias, eventos recientes, precios, clima, parches o actualizaciones de juegos, "
                "o cuando mencionen un término, juego, personaje, meme o tema específico que NO conozcas con certeza. "
                "NO la uses para charla casual, saludos, bromas internas del servidor o cosas que ya están en el contexto."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {
                        "type": "string",
                        "description": "Consulta de búsqueda concisa (máx 128 caracteres). Soporta operadores como site: o comillas.",
                    }
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "web_fetch",
            "description": (
                "Extrae y lee el contenido principal en Markdown de una página web específica (http/https). "
                "Úsala SOLO cuando el usuario comparta un enlace URL en su mensaje y pida tu opinión/resumen, "
                "o cuando necesites leer el detalle completo de un resultado de web_search."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "url": {
                        "type": "string",
                        "description": "URL completa (http:// o https://) de la página web a leer.",
                    }
                },
                "required": ["url"],
            },
        },
    },
]

# Palabras clave para activar Function Calling de osu! y análisis de jugador
OSU_TRIGGER_KEYWORDS = (
    "osu",
    "osu!",
    "play",
    "plays",
    "score",
    "scores",
    "choke",
    "chokeó",
    "chokeo",
    "pp",
    "farm",
    "farmeo",
    "perfil",
    "top 1",
    "top play",
    "top score",
    "rank",
    "rango",
    "global rank",
    "mrekk",
    "lifeline",
    "whitecat",
    "akolibed",
    "vaxei",
    "baryon",
    "shigetora",
    "cookiezi",
    "beatmap",
    "mapa",
    "skill",
    "skills",
    "skillset",
    "destaco",
    "destaca",
    "destacar",
    "fuerte",
    "debil",
    "débil",
    "accuracy",
    "mi juego",
    "cómo juego",
    "como juego",
    "mi rendimiento",
    "mis jugadas",
    "mis scores",
    "mi top",
    "mis skills",
    "más jugados",
    "mas jugados",
    "most played",
    "mis retries",
    "reintentos",
    "más juego",
    "mas juego",
    "opina de mi",
    "opina de mis",
    "opinas de mi",
    "opinas de mis",
    "califica mi",
    "critica mi",
    "cómo me ves",
    "como me ves",
    "qué tal juego",
    "que tal juego",
)

# Mapa de acción directa (clasificada por Jev como direct_osu_action) a nombre de herramienta osu!.
# Centraliza el enrutamiento del shortcut path para evitar if/elif en cascada y facilitar extensión.
ACTION_TO_TOOL_MAP: dict[str, str] = {
    "recent_play": "get_recent_osu_play",
    "top_plays": "get_top_osu_play",
    "skills": "get_osu_skills",
    "profile": "get_osu_user_profile",
    "most_played": "get_osu_most_played",
}

# Mapa de "vibes" de usuario a keywords de búsqueda en la API osu! (beatmapsets/search?q=...).
# La API no expone clasificación semántica de patrones; este mapa es la mejor aproximación
# con los parámetros de query disponibles. Modificar aquí actualiza tanto el tool como la búsqueda.
BEATMAP_VIBE_KEYWORDS: dict[str, str] = {
    "stamina_streams": "stream stamina",
    "tech_aim": "tech aim",
    "speed_farm": "speed farm alt",
    "reading_chill": "reading low ar",
    "warmup": "easy warmup",
}

# Personalidad de Dalet en Inglés (Default)
