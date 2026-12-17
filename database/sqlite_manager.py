import asyncio
import logging
import os

import aiosqlite

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
try:
    import config as _config
    _DB_FILE = _config.sqlite_filename()
except Exception:
    _DB_FILE = "dalet_local.db"
DB_PATH = os.path.join(BASE_DIR, _DB_FILE)
logger = logging.getLogger("dalet.database.sqlite")


class SQLiteManager:
    _connection: aiosqlite.Connection | None = None
    _initialized: bool = False
    _lock: asyncio.Lock = asyncio.Lock()  # Lock global para serializar escrituras

    @classmethod
    async def get_connection(cls) -> aiosqlite.Connection | None:
        async with cls._lock:
            if cls._connection is None:
                try:
                    cls._connection = await aiosqlite.connect(DB_PATH)
                    cls._connection.row_factory = aiosqlite.Row
                    # WAL mode: mejor concurrencia para lecturas simultáneas
                    await cls._connection.execute("PRAGMA journal_mode=WAL")
                    await cls._connection.execute("PRAGMA synchronous=NORMAL")
                    await cls._connection.execute("PRAGMA cache_size=-8000")  # 8MB cache
                    if not cls._initialized:
                        await cls._initialize_schema()
                        cls._initialized = True
                    logger.info(f"Conexión SQLite establecida en {DB_PATH} (WAL mode)")
                except Exception as e:
                    logger.error(f"Error al conectar con SQLite: {e}")
                    cls._connection = None
                    return None
        return cls._connection

    @classmethod
    async def _initialize_schema(cls):
        """Crea las tablas si no existen. Se llama internamente con el lock activo."""
        queries = [
            # Usuarios base (compatibilidad con FK de OsuAccounts / OsuServerLinks)
            """
            CREATE TABLE IF NOT EXISTS Users (
                UserID INTEGER PRIMARY KEY,
                UserName TEXT NOT NULL,
                Language TEXT DEFAULT NULL
            )
            """,
            # Cuentas principales de osu! (Bancho)
            """
            CREATE TABLE IF NOT EXISTS OsuAccounts (
                UserID INTEGER PRIMARY KEY,
                OsuUsername TEXT NOT NULL,
                OsuUserID INTEGER,
                PlayMode TEXT DEFAULT 'osu',
                PP REAL,
                GlobalRank INTEGER,
                CountryRank INTEGER,
                Accuracy REAL,
                FOREIGN KEY (UserID) REFERENCES Users(UserID) ON DELETE CASCADE
            )
            """,
            # Vinculaciones multi-servidor de osu! (Bancho, Akatsuki, Gatari)
            """
            CREATE TABLE IF NOT EXISTS OsuServerLinks (
                UserID INTEGER NOT NULL,
                OsuServer TEXT NOT NULL DEFAULT 'bancho',
                OsuUsername TEXT NOT NULL,
                OsuUserID INTEGER,
                PlayMode TEXT DEFAULT 'osu',
                PP REAL DEFAULT 0.0,
                GlobalRank INTEGER,
                CountryRank INTEGER,
                Accuracy REAL DEFAULT 0.0,
                UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP,
                PRIMARY KEY (UserID, OsuServer)
            )
            """,
            # Mensajes — historial de chat para contexto de IA
            """
            CREATE TABLE IF NOT EXISTS Messages (
                MessageID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserID INTEGER NOT NULL,
                UserName TEXT NOT NULL,
                ServerID INTEGER NOT NULL,
                ServerName TEXT NOT NULL,
                ChannelID INTEGER NOT NULL,
                ChannelName TEXT NOT NULL,
                Content TEXT,
                Timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Uso de comandos
            """
            CREATE TABLE IF NOT EXISTS CommandUsage (
                UsageID INTEGER PRIMARY KEY AUTOINCREMENT,
                CommandName TEXT NOT NULL,
                UserID INTEGER NOT NULL,
                UserName TEXT,
                ServerID INTEGER NOT NULL,
                ChannelID INTEGER NOT NULL,
                Success BOOLEAN DEFAULT 1,
                ExecutedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Interacciones de IA
            """
            CREATE TABLE IF NOT EXISTS AIInteractions (
                InteractionID INTEGER PRIMARY KEY AUTOINCREMENT,
                ServerID INTEGER NOT NULL,
                ChannelID INTEGER NOT NULL,
                TriggerType TEXT NOT NULL,
                Provider TEXT,
                ResponseTimeMs INTEGER,
                Success BOOLEAN DEFAULT 1,
                InteractedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Errores del bot
            """
            CREATE TABLE IF NOT EXISTS BotErrors (
                ErrorID INTEGER PRIMARY KEY AUTOINCREMENT,
                ErrorType TEXT,
                ErrorMsg TEXT,
                Context TEXT,
                ServerID INTEGER,
                OccurredAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Recordatorios diarios/semanales
            """
            CREATE TABLE IF NOT EXISTS Reminders (
                ReminderID INTEGER PRIMARY KEY AUTOINCREMENT,
                ServerID INTEGER NOT NULL,
                ChannelID INTEGER NOT NULL,
                UserID INTEGER NOT NULL,
                ReminderTime TEXT NOT NULL,
                ReminderDays TEXT NOT NULL,
                Message TEXT DEFAULT '¡Es hora del mapa del día!',
                Timezone TEXT DEFAULT 'America/Bogota',
                Active BOOLEAN DEFAULT 1,
                CreatedBy INTEGER,
                CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Historial osu! (snapshots diarios)
            """
            CREATE TABLE IF NOT EXISTS OsuHistory (
                HistoryID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserID INTEGER NOT NULL,
                LogDate DATE NOT NULL,
                PP REAL,
                GlobalRank INTEGER,
                CountryRank INTEGER,
                Accuracy REAL,
                PlayMode TEXT,
                RecordedAt DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(UserID, LogDate)
            )
            """,
            # Totales persistentes de telemetría de IA
            """
            CREATE TABLE IF NOT EXISTS AITelemetryTotals (
                Provider TEXT PRIMARY KEY,
                Requests INTEGER DEFAULT 0,
                PromptTokens INTEGER DEFAULT 0,
                CompletionTokens INTEGER DEFAULT 0,
                CostUSD REAL DEFAULT 0.0,
                UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Buzón de Feedbacks enviados por usuarios
            """
            CREATE TABLE IF NOT EXISTS Feedbacks (
                FeedbackID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserID INTEGER NOT NULL,
                UserName TEXT NOT NULL,
                UserAvatar TEXT,
                ServerID INTEGER,
                ServerName TEXT,
                ChannelID INTEGER,
                ChannelName TEXT,
                Content TEXT NOT NULL,
                CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Configuración de moderación por servidor
            """
            CREATE TABLE IF NOT EXISTS ModerationConfig (
                ServerID INTEGER PRIMARY KEY,
                Enabled BOOLEAN DEFAULT 0,
                LogChannelID INTEGER,
                Action TEXT DEFAULT 'notify',
                AutoBanOnIllegal BOOLEAN DEFAULT 1,
                TimeoutMinutes INTEGER DEFAULT 10,
                ScanImages BOOLEAN DEFAULT 1,
                AntiFlood BOOLEAN DEFAULT 1,
                FilterLinks BOOLEAN DEFAULT 1,
                FilterScams BOOLEAN DEFAULT 1,
                IgnoredChannels TEXT DEFAULT '',
                UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Log de acciones de moderación
            """
            CREATE TABLE IF NOT EXISTS ModActions (
                ActionID INTEGER PRIMARY KEY AUTOINCREMENT,
                ServerID INTEGER NOT NULL,
                ChannelID INTEGER NOT NULL,
                UserID INTEGER NOT NULL,
                UserName TEXT,
                Severity TEXT NOT NULL,
                Method TEXT NOT NULL,
                Reason TEXT,
                ActionTaken TEXT NOT NULL,
                OccurredAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Recuerdos y conclusiones sobre los usuarios (Capa L1 - Átomos)
            """
            CREATE TABLE IF NOT EXISTS UserMemories (
                MemoryID INTEGER PRIMARY KEY AUTOINCREMENT,
                UserID INTEGER NOT NULL,
                Topic TEXT DEFAULT 'general',
                Content TEXT NOT NULL,
                UserMessage TEXT,
                DaletThought TEXT,
                Timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Pirámide Semántica de Memoria (Capas L2 Scenario y L3 Persona por usuario)
            """
            CREATE TABLE IF NOT EXISTS UserPersonas (
                UserID INTEGER PRIMARY KEY,
                UserName TEXT,
                PersonaL3 TEXT DEFAULT '',
                ScenarioL2 TEXT DEFAULT '',
                MemoryCount INTEGER DEFAULT 0,
                UpdatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Lista negra permanente de hashes de imágenes NSFW e ilícitas
            """
            CREATE TABLE IF NOT EXISTS ModImageHashes (
                ImageHash TEXT PRIMARY KEY,
                Flagged BOOLEAN NOT NULL DEFAULT 1,
                Severity TEXT NOT NULL,
                Reason TEXT,
                CreatedAt DATETIME DEFAULT CURRENT_TIMESTAMP
            )
            """,
            # Memoria ligera de servidor / chistes locales / memes recurrentes ($0 IA cost)
            """
            CREATE TABLE IF NOT EXISTS GuildCommunityLore (
                LoreID INTEGER PRIMARY KEY AUTOINCREMENT,
                ServerID INTEGER NOT NULL,
                Topic TEXT NOT NULL,
                LoreSummary TEXT NOT NULL,
                MentionCount INTEGER DEFAULT 1,
                LastSeen DATETIME DEFAULT CURRENT_TIMESTAMP,
                UNIQUE(ServerID, Topic)
            )
            """,
            # Índices de rendimiento para consultas concurrentes de contexto y telemetría
            "CREATE INDEX IF NOT EXISTS idx_msg_channel ON Messages(ChannelID)",
            "CREATE INDEX IF NOT EXISTS idx_msg_timestamp ON Messages(Timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_msg_channel_time ON Messages(ChannelID, Timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_cmd_time ON CommandUsage(ExecutedAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_ai_time ON AIInteractions(InteractedAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_ai_prov_time ON AIInteractions(Provider, InteractedAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_err_time ON BotErrors(OccurredAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_feedback_time ON Feedbacks(CreatedAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_modactions_server ON ModActions(ServerID, OccurredAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_modactions_user ON ModActions(UserID, OccurredAt DESC)",
            "CREATE INDEX IF NOT EXISTS idx_usermemories_user ON UserMemories(UserID, Timestamp DESC)",
            "CREATE INDEX IF NOT EXISTS idx_mod_imagehash ON ModImageHashes(ImageHash)",
            "CREATE INDEX IF NOT EXISTS idx_guild_lore_server ON GuildCommunityLore(ServerID, Topic)",
        ]

        try:
            for query in queries:
                await cls._connection.execute(query)
            await cls._connection.commit()

            # Migraciones incrementales de columnas
            try:
                await cls._connection.execute(
                    "ALTER TABLE Reminders ADD COLUMN CreatedBy INTEGER"
                )
                await cls._connection.execute(
                    "UPDATE Reminders SET CreatedBy = UserID WHERE CreatedBy IS NULL"
                )
                await cls._connection.commit()
            except Exception:
                pass

            try:
                await cls._connection.execute(
                    "ALTER TABLE Reminders ADD COLUMN Pings TEXT"
                )
                await cls._connection.commit()
            except Exception:
                pass

            # Migraciones de módulos y canales de moderación
            for mod_col, col_type in [
                ("ScanImages", "BOOLEAN DEFAULT 1"),
                ("AntiFlood", "BOOLEAN DEFAULT 1"),
                ("FilterLinks", "BOOLEAN DEFAULT 1"),
                ("FilterScams", "BOOLEAN DEFAULT 1"),
                ("IgnoredChannels", "TEXT DEFAULT ''"),
            ]:
                try:
                    await cls._connection.execute(
                        f"ALTER TABLE ModerationConfig ADD COLUMN {mod_col} {col_type}"
                    )
                    await cls._connection.commit()
                except Exception:
                    pass

            # Migraciones de recuerdos de usuario (mensaje y pensamiento de Dalet)
            for mem_col in ["UserMessage", "DaletThought"]:
                try:
                    await cls._connection.execute(
                        f"ALTER TABLE UserMemories ADD COLUMN {mem_col} TEXT"
                    )
                    await cls._connection.commit()
                except Exception:
                    pass

            logger.info("Esquema de SQLite inicializado correctamente.")
        except Exception as e:
            logger.error(f"Error al inicializar el esquema de SQLite: {e}")

    @classmethod
    async def execute(cls, query: str, *args) -> aiosqlite.Cursor | None:
        conn = await cls.get_connection()
        if not conn:
            return None
        async with cls._lock:
            try:
                cursor = await conn.execute(query, args)
                await conn.commit()
                return cursor
            except Exception as e:
                logger.error(f"SQLite Execute Error: {e} | Query: {query[:100]}")
                return None

    @classmethod
    async def executemany(cls, query: str, params_list: list) -> bool:
        """Inserción masiva eficiente — usa una sola transacción."""
        if not params_list:
            return True
        conn = await cls.get_connection()
        if not conn:
            return False
        async with cls._lock:
            try:
                await conn.executemany(query, params_list)
                await conn.commit()
                return True
            except Exception as e:
                logger.error(f"SQLite ExecuteMany Error: {e} | Query: {query[:100]}")
                return False

    @classmethod
    async def fetch_all(cls, query: str, *args) -> list:
        conn = await cls.get_connection()
        if not conn:
            return []
        try:
            async with conn.execute(query, args) as cursor:
                return await cursor.fetchall()
        except Exception as e:
            logger.error(f"SQLite FetchAll Error: {e}")
            return []

    @classmethod
    async def fetch_one(cls, query: str, *args):
        conn = await cls.get_connection()
        if not conn:
            return None
        try:
            async with conn.execute(query, args) as cursor:
                return await cursor.fetchone()
        except Exception as e:
            logger.error(f"SQLite FetchOne Error: {e}")
            return None

    @classmethod
    async def get_ai_telemetry_totals(cls) -> dict:
        """Obtiene los totales acumulados de telemetría para todos los proveedores de IA."""
        query = "SELECT Provider, Requests, PromptTokens, CompletionTokens, CostUSD FROM AITelemetryTotals"
        rows = await cls.fetch_all(query)
        result = {}
        for r in rows:
            row_dict = dict(r) if hasattr(r, "keys") else {}
            provider = row_dict.get("Provider") or (r[0] if len(r) > 0 else None)
            if provider:
                requests = row_dict.get("Requests", r[1] if len(r) > 1 else 0)
                prompt_tokens = row_dict.get("PromptTokens", r[2] if len(r) > 2 else 0)
                completion_tokens = row_dict.get("CompletionTokens", r[3] if len(r) > 3 else 0)
                cost_usd = row_dict.get("CostUSD", r[4] if len(r) > 4 else 0.0)
                result[str(provider).lower()] = {
                    "requests": int(requests or 0),
                    "prompt_tokens": int(prompt_tokens or 0),
                    "completion_tokens": int(completion_tokens or 0),
                    "cost_usd": float(cost_usd or 0.0)
                }
        return result

    @classmethod
    async def update_ai_telemetry_delta(
        cls,
        provider: str,
        requests: int,
        prompt_tokens: int,
        completion_tokens: int,
        cost_usd: float
    ):
        """Suma un delta a los totales acumulados de un proveedor de IA en SQLite."""
        query = """
            INSERT INTO AITelemetryTotals (Provider, Requests, PromptTokens, CompletionTokens, CostUSD, UpdatedAt)
            VALUES (?, ?, ?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(Provider) DO UPDATE SET
                Requests = Requests + excluded.Requests,
                PromptTokens = PromptTokens + excluded.PromptTokens,
                CompletionTokens = CompletionTokens + excluded.CompletionTokens,
                CostUSD = CostUSD + excluded.CostUSD,
                UpdatedAt = CURRENT_TIMESTAMP
        """
        await cls.execute(query, provider.lower(), requests, prompt_tokens, completion_tokens, cost_usd)

    @classmethod
    async def save_feedback(
        cls,
        user_id: int,
        user_name: str,
        user_avatar: str,
        server_id: int | None,
        server_name: str | None,
        channel_id: int | None,
        channel_name: str | None,
        content: str
    ) -> bool:
        """Guarda un feedback de usuario en la base de datos local SQLite."""
        query = """
            INSERT INTO Feedbacks (UserID, UserName, UserAvatar, ServerID, ServerName, ChannelID, ChannelName, Content)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """
        return await cls.execute(
            query,
            user_id,
            user_name,
            user_avatar,
            server_id,
            server_name,
            channel_id,
            channel_name,
            content
        )

    @classmethod
    async def get_feedbacks(cls, limit: int = 50) -> list[dict]:
        """Obtiene la lista de los feedbacks más recientes ordenados descendentemente."""
        query = """
            SELECT FeedbackID, UserID, UserName, UserAvatar, ServerID, ServerName, ChannelID, ChannelName, Content, CreatedAt
            FROM Feedbacks
            ORDER BY CreatedAt DESC
            LIMIT ?
        """
        rows = await cls.fetch_all(query, limit)
        feedbacks = []
        if rows:
            for r in rows:
                feedbacks.append({
                    "id": r[0],
                    "user_id": r[1],
                    "user_name": r[2],
                    "user_avatar": r[3] or "",
                    "server_id": r[4],
                    "server_name": r[5] or "Direct Message",
                    "channel_id": r[6],
                    "channel_name": r[7] or "DM",
                    "content": r[8],
                    "created_at": str(r[9])
                })
        return feedbacks

    @classmethod
    async def close(cls):
        async with cls._lock:
            if cls._connection:
                await cls._connection.close()
                cls._connection = None
                cls._initialized = False
                logger.info("Conexión SQLite cerrada.")
