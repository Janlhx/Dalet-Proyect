# Spec-029 y Spec-030 paso a paso: osu! con su voz, bromas internas y opiniones

Este documento explica dos ramas:

- `spec-029-osu-voice`: Dalet comenta tus jugadas y se acuerda de tus hitos de osu!.
- `spec-030-inside-jokes`: bromas internas que vuelven y opiniones que mantiene. Está hecha **encima** de la 029, así que contiene las dos.

Cada sección sigue el mismo orden: **Antes**, **Qué cambió** (con un fragmento clave) y **El concepto**.

Para ver todo: `git diff origin/main...spec-029-osu-voice` y `git diff spec-029-osu-voice...spec-030-inside-jokes`.

---

# Parte 1 · Spec-029: osu! con su voz

## 1. Una línea suya en `/recent` y `/top`

**Antes.** `/recent` y `/top` eran tablas. Solo `/skills` y `/usercompare` tenían una frase de Dalet, y usaban `generate_reply` completo: Jev, herramientas, el prompt grande de personalidad. Eso son miles de tokens por una frase.

**Qué cambió.** `services/osu_voice.py` decide **sin IA** qué tan interesante es la jugada:

```python
def classify(facts, top_threshold_pp=None, total_pp=None):
    if not facts.get("passed"):
        if facts.get("completion", 0) >= 85.0:
            return NOTABLE, "near_miss"      # falló al 85% o más
        return MILD, "fail"
    if top_threshold_pp is not None and pp >= top_threshold_pp:
        return NOTABLE, "top_play"           # entra a su top 10
    if misses == 0 and acc >= 98.0 and stars >= 5.0:
        return NOTABLE, "fc"
    ...
    return PLAIN, "plain"
```

- `notable` → una frase de IA (si el tope diario lo permite).
- `mild` → una frase **gratis** de `data/osu_voice_lines.json` (las escribí en su voz; edítalas cuando quieras).
- `plain` → frase gratis 1 de cada 3 veces, o nada. Una tarjeta callada está bien.

**El concepto: cascada de costo.** Primero decide lo barato (reglas, $0). La IA cara solo se usa cuando de verdad aporta. Es la misma idea que la cascada de la Spec-026 para saber si le hablan.

## 2. El camino barato: `quick_line=True`

**Qué cambió.** En `services/nlp/service.py`, justo **después** del control de presupuesto:

```python
budget_block = ai_budget.check(count_channel_reply=is_chat_turn)
if kwargs.get("quick_line"):
    if budget_block:
        return None
    return await self._quick_line(trigger, system=..., max_tokens=50)
```

`_quick_line` (en `services/nlp/judge.py`) manda un system de 4 líneas y los datos de la jugada al modelo más barato (DeepSeek, Groq de respaldo), con `max_tokens=50`. Son ~300 tokens por línea: unos 5 a 10 centavos de dólar cada 1.000 líneas.

Además hay topes propios: `AI_DAILY_OSU_LINES_PER_USER=15` y `AI_DAILY_OSU_LINES_PER_SERVER=120`, guardados en `AiUsageDaily` como las imágenes de la Spec-028, así que sobreviven a los deploys.

**El concepto: reutilizar la puerta, no saltársela.** La regla de AGENTS.md dice "toda IA pasa por `generate_reply`". En vez de crear otra puerta, se agregó un modo dentro de la misma, después del control de presupuesto. Así es imposible gastar sin que se cuente.

## 3. La tarjeta no espera a la IA

**Qué cambió.** `handlers/modules/osu_card_voice.py`: primero se envía la tarjeta, después se pide la línea y se **edita** el mensaje.

```python
msg = await ctx.send(embed=embed)
await finish_recent_card(self.bot, msg, embed, ...)   # hitos + línea, luego msg.edit(...)
```

Si la IA falla, tarda o responde algo raro (con emoji, muy largo, vacío), `clean_line()` lo rechaza y se usa la frase gratis. La línea se guarda en caché por id del score: pedir la misma jugada dos veces no cuesta nada.

**El concepto: degradación elegante.** La función principal (la tarjeta) nunca depende de la opcional (la línea). Si lo opcional falla, el usuario ni se entera.

## 4. Hitos de osu! que recuerda

**Antes.** `OsuHistory` guardaba snapshots de pp, pero su memoria (L1-L3) no sabía nada de osu!.

**Qué cambió.** Tabla nueva en Turso, `OsuMilestones`, y detección pura en `services/osu_milestones.py`: `near_miss` (fail al 90% o más), `top_play`, `pp_record` (nuevo #1), `rank_jump` (pasaste 10k, 1k...) y `pp_mark` (cada 1.000pp). Reglas:

- Solo de **tu** cuenta vinculada de Bancho, y solo con datos que el comando ya pidió (cero llamadas extra a osu!).
- Máximo uno por tipo al día, 30 por persona, borrado a los 60 días.
- Respeta `/privacy` (opt-out y memoria del servidor) y `/privacy forget` los borra.

Cuando le hablas, `MemoryService.get_relevant_context` puede agregar **una** línea:

```
[osu! de jan, reciente] near_miss: failed Blue Zenith [FOUR DIMENSIONS] +DT at 97.4% (hace 3 días). Puedes sacarlo si encaja; si no, ignóralo.
```

Cada hito sale una sola vez, y como mucho uno al día. Si el mensaje es de osu!, puede ver hasta 3.

**El concepto: una tabla para cada tipo de recuerdo.** L1 tiene tope de 20 y DeepSeek la resume; los hitos de osu! la habrían llenado o se habrían convertido en "le gusta osu!". Una tabla propia guarda los números exactos.

## 5. Un comando por acción

`d.rsm`, `d.topt`, `d.opc` ya no son funciones aparte: son alias de `d.rs`, `d.top`, `d.op`. El alias que escribes decide el modo:

```python
mode = mode_from_alias(ctx.invoked_with, RECENT_MODE_ALIASES)   # "rsm" -> "mania"
```

Nadie pierde su costumbre, y hay 9 funciones menos que mantener.

---

# Parte 2 · Spec-030: bromas internas y opiniones

## 6. Un momento nace de las risas, no de un pedido

**Qué cambió.** `services/persona/moments.py` guarda en RAM, durante 15 minutos, cada mensaje de Dalet y **quién se rió** (solo IDs). Una risa es una reacción 😂 🤣 💀 😭 (o un emoji del servidor llamado `kekw`, `lol`...) o una **respuesta** a su mensaje que sea solo risa (`jajaja`, `xd`, `lmao`).

Cuántas personas hacen falta (lo que decidiste):

```python
def moment_threshold(active_people_7d, log_age_days):
    big = max(2, MOMENT_MIN_PEOPLE)                  # 3 por defecto, nunca menos de 2
    if active_people_7d is None or log_age_days < 3:
        return big                                   # el log se borra en cada deploy: no confiar
    return 2 if active_people_7d < 15 else big
```

No cuentan los bots, quienes hicieron opt-out, ni cuentas con menos de 3 días en el servidor.

Cuando se llega al número, una llamada barata (`quick_line`, cobrada al **servidor**) resume el chiste en una línea o responde `SKIP` si se burla de algo sensible de alguien. Máximo 3 momentos nuevos por servidor al día y 20 guardados.

**El concepto: defensa por diseño.** No confiamos en que la gente se porte bien. Un troll solo no puede crear un chiste (hacen falta varias personas reales), no puede pedirlo ("acuérdate de que X es manco" no hace nada) y la IA tiene permiso de decir que no.

## 7. Callbacks raros

**Qué cambió.** Al armar el contexto (en el chat y en lo proactivo), `pick_callback` elige **como mucho un** momento si:

- comparte palabras con lo que se está hablando (sin IA, igual que L1);
- no se usó en este canal en las últimas 24 h;
- ese momento no salió en los últimos 3 días, ni nació hace menos de 1 día.

Aunque no lo use, cuenta para el límite. Así no se puede "farmear" repitiendo la palabra clave.

**El concepto: la escasez es la gracia.** Un chiste interno funciona porque vuelve de vez en cuando. Si sale cada hora, es un bot.

## 8. Opiniones que no se le pueden "enseñar"

**Qué cambió.**

- **Base:** `data/dalet_opinions.json`, 24 opiniones que **escribió ella misma**: `tools/generate_opinions.py` le manda su prompt de personalidad real a DeepSeek y le pide su postura sobre cada tema, más 10 temas que elige ella. Tú las aprobaste tal cual; solo quité palabras clave demasiado generales. Nunca cambian desde el chat.
- **Aprendidas (globales):** si le preguntan "¿qué opinas de X?" y X no tiene opinión, su respuesta queda guardada y la próxima vez dice lo mismo **en cualquier servidor**: Dalet es una sola persona. Nunca se guarda algo propio de un servidor: si la pregunta menciona a alguien o un rol, o nombra el servidor, un canal, un rol o una de sus bromas internas, no se guarda.
- **Cambiar de opinión:** el análisis de memoria que ya corre después de cada respuesta ahora devuelve también `opinion_pushback: true/false` (sin llamada extra). Una opinión aprendida solo pierde fuerza cuando **3 personas distintas**, de **al menos 2 servidores**, le llevaron la contraria en **2 días distintos**:

```python
people, days, servers = await self.repo.pushback_stats(opinion["id"])
if people >= OPINION_MIN_PEOPLE and days >= 2 and servers >= OPINION_MIN_SERVERS:
    strength = await self.repo.weaken_opinion(opinion["id"])   # 2 -> 1 -> borrada
```

Una persona insistiendo 20 veces no cambia nada (la tabla tiene clave `(opinión, persona, día)`), y un solo servidor de trolls tampoco (hace falta un segundo servidor).

**Más humana:** la línea de opinión que recibe le permite reconocer un argumento de verdad bueno ("ok, me hiciste dudar", "buen punto, lo voy a pensar") sin cambiar de bando. Es solo tono: la opinión guardada y la regla de 3 personas / 2 servidores / 2 días no cambian.

**El concepto: señales independientes.** Para cambiar algo importante, exige que la señal venga de varias fuentes distintas y en momentos distintos. Es la misma idea que usan los sistemas de reputación para resistir cuentas falsas.

## 9. Control y privacidad

- `/moments list|forget` (`d.moments`): cualquiera ve las bromas; las borran los admins o quien aparezca en ellas.
- `/opinions list` (`d.opinions`): solo admins. `forget`: solo el dueño del bot, porque borrar una opinión global la cambia en todos los servidores.
- `/privacy me` muestra cuántas bromas e hitos tienes; `/privacy forget` los borra junto con las opiniones formadas con tus preguntas.
- Si el servidor apagó la memoria, no hay momentos ni se forman opiniones nuevas ahí; las opiniones base y las aprendidas siguen (son su personalidad, no datos del servidor).

---

## Cómo probarlo en el bot dev (`DALET_ENV=dev`, prefijo `dd.`)

1. `dd.rs` con tu cuenta: la tarjeta sale y la línea aparece un segundo después. `dd.rsm` sigue mostrando mania.
2. Falla un mapa cerca del final, haz `dd.rs`, y al día siguiente háblale: puede mencionarlo (una vez).
3. Que tres cuentas (dos si el servidor de pruebas es chico y tiene log de 3+ días) se rían de una respuesta suya: `dd.moments` debería mostrar la broma.
4. "dalet, ¿qué opinas de los mapas de farm?" dos días distintos: misma postura.

Pendiente: `graphify update .` (no está instalado en esta máquina) y la prueba en el bot dev.
