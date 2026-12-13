# Spec-026 paso a paso: dejar que Dalet sea Dalet

Este documento explica lo que cambió en la rama `spec-026-focus-cleanup`. Cada sección sigue el mismo orden:

1. **Antes:** cómo funcionaba.
2. **Qué cambió:** archivos y un fragmento de código clave.
3. **El concepto:** la idea general, para que la reconozcas en otros proyectos.

Para ver todas las líneas cambiadas: `git diff origin/main...spec-026-focus-cleanup`, o la pestaña Source Control de VS Code.

---

## La idea de fondo: el costo de una función

Cada función que tiene un bot tiene un costo aunque nadie la use: hay que leerla cuando cambias algo cerca, mantener sus tests, explicarla en `/help` y en los README, y cuidar que no se rompa con una actualización de `discord.py`. Algunas además cuestan dinero (como Gemini Vision).

Los datos de Turso del 13 de diciembre lo dejaron claro:

| Qué | Cuánto |
| :--- | :--- |
| Usuarios con recuerdos | 66 |
| Cuentas de osu! vinculadas | 73 |
| Servidores con moderación configurada | 3 de 27 |
| Recordatorios | 0 |

La gente le habla a Dalet y vincula osu!. Casi nadie usa moderación y nadie usa recordatorios. Cuando decides que el centro del proyecto es su personalidad, lo que no ayuda a eso pasa a ser costo puro. Eso es "foco": no es hacer menos por hacer menos, es gastar tu tiempo (y tu dinero) donde está lo que hace distinto al proyecto.

---

## 1. El mensaje al entrar a un servidor

### Antes
`on_guild_join` mandaba un embed tipo folleto: "your high-precision osu! analytics companion, cynical conversational AI, and community utility bot", seguido de listas de comandos. Se leía como cualquier otro bot. El botón "Cambiar a Español" cambiaba el idioma del servidor, pero el mensaje seguía en inglés.

### Qué cambió
`handlers/dalet_events_handlers.py` ahora tiene los textos en un diccionario `_JOIN_TEXT` (EN y ES) y una función que arma el embed:

```python
def build_join_embed(bot, lang: str = "en") -> discord.Embed:
    """Presentación de Dalet con su propia voz al entrar a un servidor (EN por defecto, ES con el botón)."""
    txt = _JOIN_TEXT["es" if lang == "es" else "en"]
    embed = discord.Embed(
        title=f"{DaletAtoms.EMOJI_DALET} {txt['title']}",
        description=f'> *"{txt["quote"]}"*\n\n{txt["intro"]}',
        color=DaletAtoms.COLOR_PRIMARY,
    )
    ...
```

El botón de español ahora reescribe el mismo mensaje:

```python
await interaction.response.edit_message(embed=build_join_embed(self.bot, "es"), view=self)
```

La lógica para elegir el canal, la miniatura y el footer no cambiaron. La presencia rotativa ahora mezcla su voz ("the chat, pretending not to read it", "people who didn't ask me") con pistas de osu!.

### El concepto
**Separar el contenido de la lógica.** Antes el texto estaba pegado dentro de llamadas a `embed.add_field(...)`. Ahora el texto vive en datos (`_JOIN_TEXT`) y una sola función lo convierte en embed. Eso permite tener dos idiomas sin duplicar código, y cambiar una frase sin tocar la lógica. Es la misma idea que hay detrás de `ui/locales.py`.

Y una idea de producto: el primer mensaje es la primera impresión. Si dice "soy un bot de utilidades", la gente la trata como uno. Si habla como ella, la gente entiende desde el principio que puede hablarle.

---

## 2. Moderación: recortada y congelada

### Antes
La moderación tenía cuatro capas: anti-flood, filtros regex, una lista negra de hashes SHA-256 de imágenes y escaneo de imágenes con Gemini Vision. Además podía **banear** (con `/mod action ban` o `auto_ban_on_illegal`).

### Qué cambió
- `services/moderation_service.py`: se fueron `_scan_image`, `_parse_vision_response`, `prewarm_blacklist`, `extract_image_urls`, el prompt de visión y las cachés. El servicio ya no necesita `nlp_service` ni `admin_repo`: `ModerationService()` no recibe nada. `scan_message` ahora es solo texto.
- `handlers/dalet_moderation.py`: las opciones de `/mod setup` y `/mod action` son solo `notify | timeout`; el módulo `images` desapareció de `/mod toggle`, `/mod ignore` y `/mod status`; `_apply_action` ya no tiene la rama de ban.
- La decisión de qué acción tomar se movió a una función pequeña y testeable:

```python
def _effective_action(config: dict, severity: str, is_cross_channel_spam: bool) -> str:
    stored = config.get("action") or "notify"
    if stored == "ban":
        stored = "timeout"
    if severity == "flood":
        return "timeout"
    if severity == "illegal" and config.get("auto_ban_on_illegal", False):
        return "timeout"
    if is_cross_channel_spam and stored == "notify":
        return "timeout"
    return stored if stored in ("notify", "timeout") else "notify"
```

- `AGENTS.md` ahora dice que la moderación está congelada: solo bug fixes.

### El concepto
**Congelar no es lo mismo que borrar.** El anti-flood con timeout te gusta y funciona, y 3 servidores lo usan. Borrarlo les rompería algo que usan. Pero tampoco vale la pena seguir haciéndolo crecer. "Congelado" es una decisión explícita: se mantiene vivo, se arreglan bugs, no se agregan funciones. Escribirlo en `AGENTS.md` sirve para que nadie (ni tú en tres meses, ni un agente) le agregue cosas por inercia.

**Compatibilidad con datos viejos.** Algún servidor puede tener guardado `action = "ban"` en la base de datos. En vez de migrar esos datos, el código los interpreta como `timeout`. Así el cambio es seguro aunque la base tenga valores que el código nuevo ya no ofrece.

**Por qué extraer `_effective_action`:** antes la decisión estaba en medio de `_handle_violation`, mezclada con borrar mensajes y llamar a Discord. Para probarla había que simular todo eso. Ahora es una función pura (recibe datos, devuelve un texto) y el test es una lista de `assert`.

---

## 3. Recordatorios: eliminados

### Antes
`handlers/dalet_reminders.py` (un cog con `/reminder add|list|edit|toggle|remove` y un loop que revisaba la hora), `database/repositories/reminder_repository.py`, sus tests, su categoría en `/help`, una fila en `/privacy me` y menciones en el prompt de chat.

### Qué cambió
Se borraron el cog, el repositorio y los tests, y se quitaron todas las menciones (help EN/ES, locales, prompts, README, política de privacidad). En `dalet_main.py` no hubo que tocar nada: los cogs se cargan recorriendo la carpeta `handlers/`, así que al borrar el archivo deja de cargarse.

Lo que **no** se tocó: la tabla `Reminders` en Turso y SQLite.

### El concepto
**Por qué no hay una migración destructiva.** Borrar código es reversible: está en git, y `git revert` lo trae de vuelta. Borrar una tabla (`DROP TABLE`) no: si algo salió mal, los datos no vuelven. Aunque hoy la tabla tiene 0 filas, dejarla cuesta casi nada (una tabla vacía) y te deja la puerta abierta. La regla práctica: **el código se puede borrar con confianza; los datos se borran solo cuando estás seguro, en un paso aparte y con respaldo.**

Fíjate también en que la carga automática de cogs hizo que quitar una función fuera solo borrar un archivo. Ese diseño (descubrir los módulos en vez de listarlos a mano) hace que agregar y quitar cosas sea barato.

---

## 4. `/say` y `d.say`: eliminados

### Antes
Un comando que repetía tu mensaje con las menciones desactivadas.

### Qué cambió
Se borraron `slash_say` en `handlers/dalet_slash_commands.py` y `say` en `handlers/dalet_commands_handlers.py`, su línea en `/help` y en los README, y el test que lo probaba. El test de paridad ahora comprueba que ya **no** existe:

```python
assert "say" not in slash_names
assert bot.get_command("say") is None
```

### El concepto
**Los tests también documentan decisiones.** Antes el test decía "`/say` debe existir". Ahora dice "`/say` no debe existir". Si alguien lo vuelve a agregar sin querer, un test falla y explica por qué. `/say` además no tiene nada de Dalet: hace hablar al bot con palabras de otra persona, que es justo lo contrario de que tenga voz propia.

---

## 5. Telemetría de comandos

### Antes
`AnalyticsRepository.log_command()` existía y la tabla `CommandUsage` también, pero nadie llamaba a la función. No había forma de saber qué comandos se usan.

### Qué cambió
Un archivo nuevo, `services/command_telemetry.py`. La pieza central:

```python
_pending: set[asyncio.Task] = set()

def track_command(bot, command_name, user, server_id, channel_id, success=True) -> None:
    repo = getattr(bot, "analytics_repo", None)
    if not command_name or repo is None:
        return

    async def _run():
        try:
            await record_command(repo, command_name, user, server_id, channel_id, success)
        except Exception as e:
            logger.debug(f"No se pudo registrar el uso de {command_name}: {e}")

    try:
        task = asyncio.get_running_loop().create_task(_run())
    except RuntimeError:
        return
    _pending.add(task)
    task.add_done_callback(_pending.discard)
```

En `handlers/dalet_events_handlers.py` hay dos listeners nuevos (`on_app_command_completion` y `on_command_completion`) que registran éxitos, y los manejadores de errores de Spec-018 registran fallos con `Success = 0`. Los cooldowns, canales bloqueados y falta de permisos no cuentan como fallo: son el bot funcionando bien.

Privacidad: si `privacy.can_store()` dice que no (el usuario hizo `/privacy optout` o el servidor apagó la memoria), la fila se guarda sin identidad:

```python
if not allowed:
    user_id, user_name = 0, None
```

El dashboard muestra una tabla "Top commands, last 7 days" en Overview, con usos, personas distintas, fallos y porcentaje. Los datos salen del archivo SQLite local del entorno (`dalet_local.db` en prod, `dalet_dev.db` en dev).

### El concepto
**Fire-and-forget.** Registrar un comando no es parte del comando. Si la escritura en la base tarda o falla, el usuario no debe notarlo. Por eso no se hace `await` dentro del comando: se lanza una tarea aparte (`create_task`) y el comando sigue. La tarea atrapa sus propios errores, así que nunca llegan al usuario.

Un detalle importante: asyncio guarda solo una referencia débil a las tareas. Si nadie más guarda la tarea, Python puede recolectarla antes de que termine. Por eso se guarda en el set `_pending` y se quita sola al terminar (`add_done_callback(_pending.discard)`).

**Privacidad por diseño.** La pregunta "¿cuántas veces se usó `/skills`?" no necesita saber quién lo usó. Guardar la fila sin ID para quien hizo optout responde la pregunta sin guardar datos de esa persona.

**Medir antes de decidir.** Esta spec usó números de Turso para decidir qué quitar. A partir de ahora vas a tener también qué comandos se usan de verdad, así la próxima decisión de este tipo es más fácil.

---

## 6. Documentación sincronizada

### Qué cambió
- `/help` (EN y ES): la primera categoría ahora es "IA & Chat", con un subtítulo que dice que eso es lo principal. La moderación pasó a una categoría "Extras" al final. Ya no hay "Recordatorios" ni `/say`.
- `services/changelog_service.py`: entrada de Spec-026.
- `README.md` y `README_ES.md`: la lista de características empieza por su personalidad y su memoria; la moderación es una sección "Extras" corta; se fueron recordatorios, `/say` y el permiso `Ban Members` (ya no lo necesita).
- `docs/specs/Spec-026-focus-cleanup.md` (nuevo) y el índice `docs/specs/README.md`.

### El concepto
La documentación es parte del producto. Si el README dice "auto-moderación con Gemini Vision" y el bot ya no lo hace, alguien va a invitar a Dalet por algo que no existe. Y el orden también comunica: lo primero que lee la gente es lo que cree que el proyecto es.

---

## 7. Cuándo responde Dalet

### Antes
En `handlers/dalet_nlpchat.py`, `on_message` decidía así si un mensaje era para ella:

```python
name_mentioned = (
    self.bot.user.mentioned_in(message)
    or "dalet" in content_lower
    or custom_name.lower() in content_lower
)
```

Eso tenía cuatro problemas:
- Respondía cuando la gente hablaba **de** ella ("dalet está rota otra vez" o "le pregunté a dalet ayer"). Cada una de esas respuestas gasta presupuesto de IA e interrumpe.
- `in` busca texto dentro de texto: "daleth" la activaba, y un nombre personalizado corto o común (por ejemplo "Sol") la activaba todo el tiempo.
- `mentioned_in()` de discord.py devuelve `True` con `@everyone` y `@here`. Cada anuncio del servidor le parecía una mención.
- Un servidor no podía decir "solo cuando le hagan @".

### Qué cambió
- **`services/persona/addressing.py` (nuevo).** Lógica pura, sin Discord ni red. `decide()` devuelve `"yes"`, `"no"` o `"ambiguous"` siguiendo una cascada:
  1. Mención real a Dalet o respuesta a un mensaje suyo: sí.
  2. `@everyone` / `@here` sin mención real: no.
  3. El nombre como **palabra completa** (sin mayúsculas ni tildes; "dalet" siempre y el nombre personalizado si tiene 3 letras o más) en las 2 primeras o las 2 últimas palabras: sí.
  4. Si Dalet le respondió a esa persona en ese canal hace menos de 120 s, el nombre en cualquier parte basta: sí.
  5. El nombre en medio de la frase: duda. Para eso, y solo para eso, se pregunta a un juez de IA.
  6. Sin nombre: no (la proactividad va por separado y no cambió).
- **`services/nlp/judge.py` (nuevo).** `NLPService.judge_short()` manda una pregunta de una letra ("A: le hablan a ella, B: hablan de ella") al proveedor más barato que esté sano (Groq `qwen/qwen3.8-27b`, configurable con `GROQ_JUDGE_MODEL`; si no DeepSeek), con `max_tokens=3`, `temperature=0` y 3 s de timeout. Antes de llamar mira `ai_budget.check()` y lo que gasta se suma al presupuesto del servidor y del usuario. Si falla, tarda, no hay presupuesto o la respuesta no es una "A" limpia: no responde. El veredicto se guarda por id de mensaje para no preguntar dos veces.
- **`handlers/dalet_nlpchat.py`.** Tres ayudantes nuevos: `_is_bot_mentioned()` (mira `message.mentions` y `<@id>`, nunca `@everyone`), `_is_reply_to_bot()` (usa el mensaje ya resuelto por Discord o la caché del bot, sin llamadas extra) y `_is_addressed()` (corre la cascada y, si queda en duda, el juez). Después de responderle a alguien se guarda `(canal, usuario) -> hora` para la regla 4.
- **Modo "solo mención".** `/reactive` ahora recibe `mode`: `all` (por defecto, la cascada), `mention` (solo `@Dalet` o respuestas a ella) u `off`. El gemelo de prefijo es `d.reactive all|mention|off|status` (`on` sigue funcionando como alias de `all`). `/channelstatus` y `d.cs` muestran el modo. Se guarda en una columna nueva `Servers.ReplyMode`, creada con `ALTER TABLE ... ADD COLUMN` solo si `PRAGMA table_info` dice que falta (el mismo patrón que `Servers.Language`). No se borra nada, `IsReactive` sigue valiendo (`off` lo pone en 0) y el valor vive 5 minutos en la caché en RAM del repositorio.

### Código clave

```python
# services/persona/addressing.py
if bot_mentioned or reply_to_bot:
    return YES
if mode == MODE_MENTION:
    return NO
if mention_everyone:
    return NO
tokens = tokenize(content)
hits = find_name(tokens, name_variants(custom_name))
if not hits:
    return NO
for start, end in hits:
    if start < EDGE_TOKENS or end > len(tokens) - EDGE_TOKENS:
        return YES
if recent_conversation:
    return YES
return AMBIGUOUS
```

### Los conceptos

**Cascada: reglas baratas primero, juez caro al final.** La mayoría de los mensajes se deciden con reglas que no cuestan nada y tardan microsegundos: ¿hay @?, ¿es una respuesta?, ¿está el nombre?, ¿en qué posición? Solo lo que queda en duda (el nombre en medio de una frase larga, sin conversación reciente) llega a la IA. Así el juez se usa poco y cada uso cuesta unos 100 tokens, no una respuesta completa.

**El costo de equivocarse no es simétrico.** Hay dos errores posibles. Si Dalet no responde cuando sí le hablaban, la persona le hace @ y listo: cuesta un segundo. Si responde cuando no le hablaban, interrumpe una conversación ajena y gasta presupuesto. Como el segundo error es peor, ante la duda (juez caído, timeout, respuesta rara) la regla es callarse.

**Por qué `@everyone` era un bug.** `mentioned_in()` responde a la pregunta "¿este mensaje notifica a este usuario?", y un `@everyone` notifica a todos, incluida Dalet. Pero la pregunta que nos importa es otra: "¿este mensaje es para Dalet?". Un anuncio no es una conversación con ella. Por eso ahora solo cuenta su id en `message.mentions` o `<@id>` en el texto.

**Por qué la posición le gana a una lista de frases.** Hacer una lista de "oye dalet", "dalet ayúdame", "verdad dalet"... nunca termina, y cambia con cada idioma y cada servidor. En cambio, cuando le hablas a alguien por su nombre casi siempre lo pones al principio ("dalet, mira esto") o al final ("¿no, dalet?"): es el vocativo. Cuando hablas de alguien, el nombre suele quedar en medio ("le pregunté a dalet ayer"). Una regla de posición cubre miles de frases que nadie escribió en una lista.

**Contrapartida aceptada.** "dalet está rota otra vez" tiene el nombre al principio, así que la regla dice que sí y Dalet contesta, aunque hablen de ella. No se le pregunta al juez en esos casos a propósito: el caso común (nombre al principio o al final) se queda gratis y rápido. Si en un servidor eso molesta, el admin pone `/reactive mode:mention`.

---

## Qué falta y cómo probarlo

1. Corre los tests: `python -m pytest tests/ -q` (246 pasan en esta rama).
2. Prueba en el bot dev (`DALET_ENV=dev`, prefijo `dd.`):
   - Invítala a un servidor de prueba y mira el mensaje nuevo; toca "Cambiar a Español".
   - `/mod action` debería ofrecer solo `notify` y `timeout`.
   - Usa unos comandos y abre el dashboard: deberían aparecer en "Top commands, last 7 days".
   - Escribe "dalet, hola" (responde), "le pregunté a dalet ayer y no sabía" (normalmente no responde) y un `@everyone` (no responde).
   - `dd.reactive mention`: ahora "dalet, hola" no responde y "@Dalet hola" sí. `dd.reactive status` y `dd.cs` muestran el modo. Vuelve con `dd.reactive all`.
3. Abre el PR desde `spec-026-focus-cleanup` hacia `main`.
