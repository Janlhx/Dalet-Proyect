# Spec-027 paso a paso: un modo proactivo que no se puede abusar

Este documento explica lo que cambió en la rama `spec-027-proactive-hardening`. Cada sección sigue el mismo orden:

1. **Antes:** cómo funcionaba.
2. **Qué cambió:** archivos y un fragmento de código clave.
3. **El concepto:** la idea general, para que la reconozcas en otros proyectos.

Para ver todas las líneas cambiadas: `git diff origin/main...spec-027-proactive-hardening`.

---

## La idea de fondo: defensa por diseño

El modo proactivo deja que Dalet se meta sola en una conversación. Es lo más "vivo" que tiene, y también lo más fácil de abusar: nadie le pidió nada, pero cada intervención cuesta dinero.

La versión anterior funcionaba bien **si la gente se portaba bien**: si en el canal había una conversación normal entre varias personas. Pero un sistema no puede depender de eso. Una sola persona escribiendo 20 mensajes seguidos podía hacerla hablar; un canal muy activo podía gastarse el presupuesto de todo el servidor.

**Defensa por diseño** significa que el abuso no está prohibido por una regla que alguien tiene que respetar, sino que es *imposible* por cómo está construido el sistema. No se le pide al usuario que no haga spam: se hace que el spam no sirva para nada.

Todas las reglas nuevas viven en un archivo nuevo, `services/proactive.py`. Ese archivo solo decide; no habla con Discord ni con la IA. Eso permite probarlo con tests simples, sin bot.

---

## 1. Contar personas, no mensajes

### Antes
Cada mensaje sumaba 1 a un contador del canal. Con 6 mensajes (y 45 s desde la última vez) había un 30% de probabilidad de que hablara, y con 20 era seguro. No importaba quién escribía.

```python
state["count"] += 1
...
if state["count"] >= MAX_MESSAGES_WINDOW:
    return True
```

Una persona sola, escribiendo en un canal vacío, la hacía hablar.

### Qué cambió
El estado del canal ahora guarda también **quién** escribió (solo el ID y la hora, sin texto):

```python
def new_channel_state() -> dict:
    return {
        "count": 0,               # mensajes vistos (todas las personas)
        "carry": 0,               # crédito que queda tras un [PASS]
        "per_author": {},         # author_id -> mensajes desde la última intervención
        "authors": deque(),       # (timestamp, author_id) de la ventana activa
        "last_reply_time": 0.0,
    }
```

Y hay dos reglas nuevas en `ProactiveGate.observe`:

```python
def effective_count(self, state):
    cap = self.per_author_cap                     # 6 // 2 = 3
    return state["carry"] + sum(min(n, cap) for n in state["per_author"].values())
...
if self.effective_count(state) < MIN_MESSAGES_BETWEEN_REPLIES:
    return self._skip("few_messages")
...
if authors_now < self.settings.min_authors:       # 2 personas en los últimos 10 min
    return self._skip("few_authors")
```

1. Cada persona aporta **como máximo 3** mensajes al umbral de 6. Para llegar a 6 hacen falta al menos dos personas.
2. Esas personas tienen que haber escrito en los **últimos 10 minutos** (`PROACTIVE_ACTIVE_WINDOW_SEC`). Alguien que habló hace una hora no cuenta.

La simulación (`600 mensajes` en 2.5 horas) lo muestra: una persona sola, 0 intervenciones; dos personas, 18.

### El concepto: contar personas vs mensajes
Un contador de mensajes mide **actividad**; lo que queríamos medir era **conversación**. No son lo mismo: una persona sola puede generar mucha actividad sin que haya conversación. Cuando lo que te importa es "¿hay gente hablando entre sí?", la unidad correcta es la persona, y el tope por persona evita que una sola domine la cuenta. Es la misma idea que "un voto por persona" en vez de "un voto por cada vez que alguien aprieta el botón".

---

## 2. Su propia parte del presupuesto, cobrada al servidor

### Antes
El presupuesto de IA (Spec-017) tenía dos topes: por servidor (2M tokens al día) y por usuario (250k al día, sumando todos los servidores). El turno proactivo usaba el mismo "scope" que una mención: servidor **y el autor del último mensaje**.

Esto tenía dos problemas:
- **Cobrarle a la persona equivocada.** Si Dalet se metía en la conversación después de un mensaje de Ana, el costo se sumaba al presupuesto de Ana. Ana no le pidió nada. Con suficiente proactivo, Ana podía quedarse sin presupuesto y Dalet dejaba de contestarle cuando sí le hablaba.
- **Sin aislamiento.** El proactivo podía gastarse los 2M del servidor. Ahí dejaban de funcionar **todas** las menciones, que son lo importante.

### Qué cambió
`services/ai_budget.py`: el scope tiene un campo nuevo y un atajo sin usuario.

```python
@dataclass(frozen=True)
class AiScope:
    server_id: int | None = None
    user_id: int | None = None
    channel_id: int | None = None
    proactive: bool = False

def set_proactive_scope(server_id, channel_id) -> None:
    set_ai_scope(server_id, None, channel_id, proactive=True)
```

Al registrar el consumo, lo proactivo suma al total del servidor **y** a su propia "rebanada":

```python
if scope.proactive and scope.server_id:
    self.proactive_tokens[scope.server_id] += tokens
    self._add_pending(self._day, "proactive", scope.server_id, tokens, 1)
```

Y al comprobar, la rebanada solo bloquea turnos proactivos:

```python
if scope.proactive and self.proactive_exhausted(scope.server_id):
    return "proactive"
```

La rebanada es `PROACTIVE_BUDGET_SHARE` (20%) del presupuesto diario del servidor: 400.000 tokens con el valor por defecto. Se guarda en la misma tabla `AiUsageDaily` con `Kind = 'proactive'`, así que sobrevive reinicios y deploys sin cambiar el esquema.

### El concepto: aislamiento de presupuesto (bulkheads)
Un barco tiene **mamparos** (*bulkheads*): paredes que dividen el casco en compartimentos. Si entra agua en uno, los demás siguen secos y el barco no se hunde. En software es lo mismo: le das a cada función no esencial su propio compartimento de recursos, para que si se lo gasta entero no pueda dejar sin nada a lo esencial.

Aquí lo esencial es que Dalet conteste cuando le hablan. El proactivo es un extra simpático. Con el 20% como pared, el peor caso es "hoy ya no se mete sola", nunca "hoy no contesta a nadie".

### El concepto: cobrarle al dueño correcto
Cada costo debería ir a quien lo provocó. Una mención la pide una persona: le toca a ella. Una intervención proactiva la decide Dalet porque un admin activó el modo en ese canal: le toca al servidor. Si cobras al dueño equivocado, los límites protegen a la persona equivocada y castigan a quien no hizo nada.

---

## 3. Topes por hora en cada canal

### Antes
No había tope. Solo el cooldown de 45 s entre intervenciones y el de 180 s entre reacciones. En una hora muy activa podía hablar decenas de veces.

### Qué cambió
Primero se pensó un tope diario (20 líneas al día). jan eligió **por hora**: 6 líneas y 12 reacciones por canal en una **ventana móvil de 60 minutos**.

```python
def _window(self, channel_id, kind, now=None):
    hits = self._recent[channel_id][kind]          # deque de timestamps
    while hits and now - hits[0] >= self.CAP_WINDOW_SEC:
        hits.popleft()                             # lo de hace más de 1 h ya no cuenta
    return hits

def lines_capped(self, channel_id, now=None):
    return len(self._window(channel_id, "spoke", now)) >= self.settings.max_messages_per_hour
```

Si ya dijo 6 líneas en la última hora, ni siquiera se evalúa (`reason=cap`). Si ya reaccionó 12 veces, al modelo no se le ofrece reaccionar.

### El concepto: por qué una ventana móvil por hora
Una conversación tiene ritmo: hay ratos muy animados y ratos tranquilos. Con un tope diario, una hora animada a las 10 de la mañana gastaba el cupo y la dejaba callada hasta el día siguiente, justo cuando volvía la gente por la tarde. Con una ventana móvil de 60 minutos, en cuanto su intervención más vieja cumple una hora, vuelve a tener sitio. Se adapta al ritmo de la conversación en vez de al calendario.

El freno del día completo sigue existiendo: es la rebanada del 20% del presupuesto, que sí es persistente. Los topes por hora viven en memoria; si el bot se reinicia, como mucho se "regala" una hora.

---

## 4. Un pre-filtro barato antes de la llamada cara

### Antes
Cada vez que se cumplían las condiciones, se hacía la llamada completa al LLM: prompt de personalidad, memoria, historial... miles de tokens. Y muchas veces la respuesta era `[PASS]` (no decir nada). Se pagaba entero por un "no".

### Qué cambió
Antes de la llamada completa, `run_prefilter` le hace una pregunta de una letra al juez barato de Spec-026 (`NLPService.judge_short`):

```python
def build_prefilter_prompt(lines, bot_name="Dalet"):
    ...
    return (
        f"This is a group chat on Discord. {bot_name} is a witty member of the chat who was not addressed.\n"
        f"Recent messages:\n{chat}\n\n"
        "Would a witty friend naturally chime in right now? Answer Y or N."
    )
```

Con los últimos 6 mensajes, recortados a 160 caracteres, sin memorias personales. Solo una `Y` clara deja pasar a la llamada completa. Si dice `N`, falla, tarda más de 3 s o no hay presupuesto: silencio.

Y el orden completo en `DaletNLPChat._maybe_proactive` va de lo más barato a lo más caro:

```python
if not self._should_respond(...):           # reglas en memoria: gratis
    return
set_proactive_scope(message.guild.id, channel_id)
if ai_budget.check():                       # ¿queda rebanada?
    return gate.record_skip(state, channel_id, "budget")
if not self._check_rate_limit(...):         # rate limit
    return gate.record_skip(state, channel_id, "ratelimit")
if not await run_prefilter(...):            # ~unos cientos de tokens
    return gate.record_skip(state, channel_id, "prefilter_N")
await self.generate_response(...)           # miles de tokens
```

### El concepto: pre-filtro barato vs llamada cara
Es la misma **cascada** que en Spec-026 ("¿le están hablando a Dalet?"): primero las comprobaciones gratis, luego una pregunta barata, y la cara solo cuando todo lo anterior dijo que sí. La clave es que la mayoría de los casos se resuelven en los pasos baratos. Si el juez dice "no" en la mitad de los casos, te ahorras la mitad de las llamadas caras pagando una fracción pequeña por cada pregunta.

Y cuando hay duda (error, timeout), se elige lo seguro: callarse. Que no hable cuando podría no cuesta nada; que hable cuando no toca molesta y cuesta dinero.

---

## 5. Arreglos

### Antes
- `d.proactive debug` y `d.proactive list` no pedían ser admin. Cualquiera podía ver el estado interno.
- Si `debug` fallaba, mandaba al canal el texto de la excepción (`Error al obtener información de debug: {e}`). Un error puede llevar rutas, consultas o datos internos.
- Un canal nuevo empezaba con el `last_reply_time` **global** del cog. Si Dalet hablaba en #general, #memes quedaba en cooldown sin motivo.
- `debug` mostraba el contador global, no el del canal donde lo ejecutabas, y calculaba el rate limit con números que ya no eran los reales.

### Qué cambió
```python
@proactive.command(name="debug")
@commands.has_permissions(administrator=True)
async def proactive_debug(self, ctx):
    ...
    except Exception as e:
        logger.error(f"Error in proactive_debug: {e}", exc_info=e)   # el detalle, al log
        await ctx.send(f"{DaletAtoms.GLYPH_CROSS} Error al obtener información de debug.")
```

```python
def _proactive_state(self, channel_id):
    state = self.proactive_channels.get(channel_id)
    if state is None:
        state = new_channel_state()          # last_reply_time = 0, no el global
```

`debug` ahora muestra el estado de **ese** canal, las personas activas, las líneas y reacciones de la última hora y cuánta rebanada proactiva le queda al servidor hoy. `/proactive` y `d.proactive add` responden con la misma línea (EN/ES) que explica los límites.

### El concepto
Los errores se **registran** para quien los puede arreglar (el log y las alertas de Spec-018), y al usuario se le dice solo que algo falló. Y el estado compartido entre cosas que deberían ser independientes (los canales) es una fuente clásica de bugs raros: cada canal tiene que empezar limpio.

---

## 6. Observabilidad: saber por qué se quedó callada

### Antes
Si Dalet no hablaba en un canal proactivo, no había forma de saber por qué. ¿Pocos mensajes? ¿Cooldown? ¿El modelo eligió `[PASS]`? ¿Rate limit? Todo se veía igual: silencio.

### Qué cambió
Cada decisión que pasó las reglas baratas deja **una** línea INFO con el motivo:

```
[PROACTIVE] skip reason=few_authors channel=123
[PROACTIVE] skip reason=prefilter_N channel=123
[PROACTIVE] pass channel=123
[PROACTIVE] spoke channel=123
```

Los motivos de cada mensaje (`cooldown`, `few_messages`, `not_meaningful`, `chance`) van a DEBUG para no inundar el log.

Y el Dashboard tiene una tabla nueva, **"Proactive today"**: mensajes vistos en canales proactivos, cuántas veces el pre-filtro dijo sí y no, cuántas habló, reaccionó o pasó, y cuántas se saltó por cada motivo.

### El concepto: si no ves por qué, no puedes ajustarlo
Un sistema con muchas condiciones (personas, cooldown, topes, presupuesto, pre-filtro, el modelo) es imposible de afinar a ciegas. Si mañana alguien dice "Dalet ya no habla nunca", con estos contadores ves en un vistazo si es que el pre-filtro dice "N" casi siempre (y conviene cambiar la pregunta), si se está gastando la rebanada (y conviene subir el 20%) o si en ese canal casi nunca hablan dos personas a la vez. Medir el **motivo** de cada "no" es lo que convierte un comportamiento misterioso en algo que puedes ajustar con datos.

---

## Valores por defecto (variables de entorno)

| Variable | Valor | Qué controla |
| :--- | :--- | :--- |
| `PROACTIVE_MIN_AUTHORS` | `2` | Personas distintas hablando |
| `PROACTIVE_ACTIVE_WINDOW_SEC` | `600` | Ventana para contarlas |
| `PROACTIVE_BUDGET_SHARE` | `0.2` | Parte del presupuesto diario del servidor |
| `PROACTIVE_MAX_MESSAGES_PER_CHANNEL_HOUR` | `6` | Líneas por canal por hora |
| `PROACTIVE_MAX_REACTIONS_PER_CHANNEL_HOUR` | `12` | Reacciones por canal por hora |

Tests: `tests/test_proactive_hardening.py`.
