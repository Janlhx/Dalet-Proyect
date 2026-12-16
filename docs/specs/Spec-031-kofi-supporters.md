# Spec-031 · Membresía Ko-fi: supporters de Dalet

**Estado:** Aprobada por jan el 2026-12-16 (precio 3 USD/mes, servidor de soporte https://discord.gg/J6UTSP8gz). Fase 1 construida en la rama `spec-031-kofi-supporters`. Fase 2 (webhook) no construida.
**Rama prevista:** `spec-031-kofi-supporters` · **Depende de:** Spec-017 / ai-budget-persistence (`AiUsageDaily`), Spec-019 (privacidad), Spec-028 (imágenes)

> Aviso: lo legal y de pagos de esta spec es un resumen de las páginas públicas de Discord y Ko-fi (consultadas el 15 dic 2026). **No es asesoría legal.** Los impuestos en Colombia no se investigaron.

---

## 0. Lo que cambió al construirla (fase 1)

- **Gracias sin IA:** en vez de una llamada a `quick_line`, elige una de 3 frases escritas en su voz (EN/ES). Cuesta $0 y nunca falla.
- **Imágenes como multiplicador:** `SUPPORTER_IMAGE_MULTIPLIER=2` (gratis x2) en vez de "+10", para que crezca solo si sube el tope gratis (regla 13.2).
- **Comandos de dueño solo con prefijo:** `d.supporter grant @usuario [días]`, `revoke @usuario`, `check @usuario`, `stats`. Así no aparece un slash de administración que nadie más puede usar. `/supporter` y `d.supporter` (lo que ve todo el mundo) tienen paridad.
- **`revoke` bloquea el rol:** tras un reembolso, aunque el rol tarde en quitarse, Dalet no da beneficios hasta un nuevo `grant`.
- **Quien no es supporter no se guarda en la BD:** la última verificación negativa vive solo en RAM (6 h), para no preguntar a Discord en cada mensaje.
- **`d.supporter` responde por DM** (si están cerrados, en el canal) porque que alguien pague es privado.
- **Dashboard:** una línea en la tarjeta "AI usage by user" con supporters activos y uso de la bolsa de hoy.
- **Fase 2 (webhook) y la regla de reinversión automática no se construyeron.** La reinversión se hace a mano subiendo `AI_DAILY_TOKENS_PER_USER`; el supporter sube solo.

## 1. Problema y objetivo

jan quiere vender una **membresía mensual en Ko-fi** (no una donación suelta) que dé a quien apoye:
- privilegios dentro de Dalet,
- un **rol de supporter**, también en el servidor de soporte de Dalet.

Condiciones de jan y del proyecto:
1. **La experiencia gratis no empeora.** Nada que hoy es gratis pasa a ser de pago, y lo que gasta un supporter no se le quita a los demás.
2. **Que se sienta de Dalet, no un muro de pago.** Ella agradece con su voz y lo recuerda.
3. **Barato de mantener.** El dinero es justo: el costo de IA extra nunca puede superar lo que entra.
4. **Honesto y sin spam.** Nunca manda links de pago por DM ni los mete en conversaciones.

## 2. Contexto legal y de plataformas (resumen, no asesoría legal)

- **Discord Premium Apps** (la tienda oficial de Discord para bots) solo funciona para desarrolladores en EE. UU., UE y Reino Unido (vía Stripe). Colombia no está soportada, así que jan **puede cobrar por fuera (Ko-fi)**. Si algún día Colombia entra, Discord pide ofrecer los mismos beneficios también dentro de Discord a un precio igual o menor.
- Reglas que aplican igual: no cobrar por seguridad/moderación, describir el beneficio con honestidad, no enviar links de pago por DM ni spam.
- **Comisiones de Ko-fi:** 5 % en membresías (plan gratis), más la comisión de PayPal (en Colombia Ko-fi cobra vía PayPal). Fuente: help.ko-fi.com "Does Ko-fi take a fee?".
- **Bot oficial de Ko-fi para Discord:** el supporter conecta su Discord en Ko-fi y el bot de Ko-fi le pone el rol en el servidor de jan. **Si la membresía se cancela o un pago se atrasa, el bot quita el rol solo** (y lo devuelve si el pago entra). Requiere que jan sea "Contributor" en Ko-fi. Fuente: help.ko-fi.com "Setting up Discord rewards with Ko-fi".
- **Webhook de Ko-fi:** manda un POST con un campo `data` (JSON) con `verification_token`, `message_id`, `type`, `amount`, `from_name`, `email`, `tier_name`, `is_subscription_payment`, etc. **No trae el ID de Discord** y **no avisa cuando la membresía termina**. Reintenta con el mismo `message_id` si no recibe 200.

## 3. Idea central: el rol es la fuente de verdad

**Concepto (para aprender): "fuente de verdad" (source of truth).** Cuando dos sistemas guardan el mismo dato (¿esta persona paga?), hay que elegir uno como el que manda y que el otro solo lo lea. Si no, se desincronizan.

Aquí el que manda es **el rol de supporter en el servidor de soporte**, y lo maneja el bot de Ko-fi:

```
Persona paga en Ko-fi ─▶ conecta su Discord en Ko-fi ─▶ bot de Ko-fi le da el rol "Supporter"
                                                                       │
Dalet (también está en ese servidor) lee el rol ─▶ activa los beneficios en TODOS los servidores
Membresía se cancela ─▶ bot de Ko-fi quita el rol ─▶ Dalet lo nota y quita los beneficios
```

Por qué esto y no códigos de canje:
- **Sin códigos que se comparten o se filtran.** El vínculo Ko-fi ↔ Discord lo verifica Ko-fi (OAuth).
- **La caducidad sale gratis.** Ko-fi quita el rol cuando se cancela; no hay que adivinar con "30 días desde el último pago".
- **Ayuda a la comunidad:** para tener el beneficio hay que estar en el servidor de soporte.
- **Menos código** y nada de manejar emails.

El webhook queda como **parte opcional (Fase 2)** solo para agradecer en el servidor y para estadísticas del dashboard, no para dar beneficios.

## 4. Beneficios (pocos y claros)

| # | Beneficio | Gratis hoy | Supporter |
|---|---|---|---|
| 1 | Límite diario de charla con IA | 250k tokens/día | **500k tokens/día** (x2) |
| 2 | Imágenes que Dalet puede ver al día | 10 | **20** |
| 3 | Rol "Supporter" + canal privado en el servidor de soporte | no | sí (lo da el bot de Ko-fi; el canal lo crea jan) |
| 4 | Dalet lo sabe y lo agradece con su voz | no | sí (ver sección 6) |
| 5 | Línea "Supporter" en su perfil/`/supporter` (texto, sin emojis de color) | no | sí |

**Lo que NUNCA es de pago:** memoria, osu!, moderación/anti-spam, privacidad, comandos, prioridad de respuesta, que ella te conteste. Todo eso sigue igual para todos.

Ideas que dejo fuera a propósito (se pueden agregar después): elegir la personalidad/tono (va contra Spec-024: el tono se adapta solo), modelos más caros (sube costo), prioridad en la cola (empeora a los gratis).

## 5. Cómo funciona el límite x2 sin perjudicar a nadie

Hoy cada mensaje suma a **dos** contadores: el del usuario (250k/día) y el del servidor (2M/día). Si un supporter usara 500k contra el contador del servidor, se comería el 25 % del presupuesto del servidor y los demás se quedarían sin Dalet antes. Eso rompe la regla 1.

**Solución: una "bolsa" aparte para el extra.**
- Los primeros 250k del supporter cuentan **igual que hoy** (usuario + servidor).
- Del token 250.001 al 500.000, el gasto va a una bolsa global nueva `supporter_pool`, **no** al servidor.
- La bolsa tiene su propio tope diario (`SUPPORTER_POOL_DAILY_TOKENS`, por defecto 2M para todos los supporters juntos). Si se llena, el supporter vuelve a su límite normal ese día. Esto pone **un techo duro al gasto extra de jan**.
- Si el **servidor** ya llegó a 2M, el supporter también para ahí en ese servidor (no se salta el límite del servidor; así el servidor no se queda sin Dalet por culpa de nadie).
- Imágenes: las 10 extra también se cobran a la bolsa y no al tope de 40/servidor.

Se guarda en `AiUsageDaily` como un `Kind` nuevo (`supporter_pool`), igual que Spec-027 hizo con `proactive`. Persistente, se reinicia a las 00:00 UTC.

**Concepto: "aislar el costo".** Cuando das algo extra a unos pocos, el costo de ese extra debe salir de un lugar separado y con tope, para que un pico de uso no le quite recursos a nadie más.

## 6. Que se sienta de Dalet

- **Gracias en su voz, una sola vez:** la primera vez que Dalet detecta el rol, en la siguiente interacción con esa persona (o al usar `/supporter`) dice una línea de agradecimiento generada con el camino barato `quick_line` (Spec-029, ~300 tokens), sarcástica pero sincera. Ejemplo de tono: "ok, so you're literally paying for my coffee now. i'll pretend that doesn't make me happy."
- **Lo recuerda:** se guarda un hecho de memoria tipo "apoya a Dalet en Ko-fi desde dic 2026", **solo si la persona permite memoria** (`privacy.can_store`).
- **Discreción (importante):** que alguien pague es un dato personal. Dalet **no lo menciona en público por iniciativa propia** ni en otros servidores. Solo lo usa si la persona lo saca a la conversación. El agradecimiento va como respuesta efímera (solo la ve esa persona) si viene de `/supporter`, o como respuesta normal solo si la persona habló de Ko-fi.
- Si la membresía termina: no dice nada (nada de "te extraño, vuelve a pagar"). El hecho de memoria se actualiza a "apoyó a Dalet en Ko-fi" (pasado) para que no hable como si siguiera.

## 7. Comando `/supporter` (y `d.supporter`)

Regla del repo: todo slash command tiene su `d.`; sin emojis de color en embeds.

- **Si eres supporter:** embed con tu estado ("Supporter activo"), tus límites de hoy (charla usada / 500k, imágenes / 20), y un agradecimiento.
- **Si no lo eres:** explica en 3 líneas qué incluye, el link de Ko-fi de la membresía y la invitación al servidor de soporte. Recalca que es opcional y que Dalet es gratis. Solo aparece porque la persona lo pidió.
- **Si pagaste pero no ves beneficios:** checklist corto: 1) conecta tu Discord en Ko-fi, 2) entra al servidor de soporte, 3) espera unos minutos y usa `/supporter` otra vez (fuerza re-verificación).
- **Subcomandos de dueño (solo jan, `OWNER_ID`):** `/supporter grant @usuario días` y `/supporter revoke @usuario` para casos manuales (p. ej. alguien pagó por PayPal directo, regalos, pruebas). Con `d.supporter grant` / `d.supporter revoke`.

## 8. Cómo Dalet sabe si alguien tiene el rol (sin permisos extra)

**Concepto: "intents privilegiados".** Para recibir eventos de cambios de miembros (`on_member_update`) un bot verificado necesita pedirle a Discord el intent `GUILD_MEMBERS`. No lo necesitamos: preguntamos por REST solo cuando hace falta.

- Variables: `SUPPORT_GUILD_ID`, `SUPPORTER_ROLE_ID`.
- Verificación: `guild.fetch_member(user_id)` en el servidor de soporte y miro si tiene el rol. Es una llamada REST barata.
- **Cuándo se verifica** (perezoso, "lazy"):
  - al usar `/supporter`, siempre;
  - cuando un usuario llega a su límite gratis de 250k o 10 imágenes y su estado guardado tiene más de 6 h;
  - nunca en cada mensaje (eso sería miles de llamadas).
- Resultado en caché: tabla `Supporters` en Turso (abajo) + caché en RAM de 10 min.
- Si la persona se sale del servidor de soporte o Ko-fi le quita el rol, en la siguiente verificación (máx. 6 h) pierde los beneficios. Si Discord falla al verificar, se mantiene el último estado conocido (no castigamos por un error de red).
- Si el bot de Ko-fi no está configurado aún, `grant` manual sirve igual.

## 9. Datos (Turso)

```sql
CREATE TABLE IF NOT EXISTS Supporters (
    UserID          INTEGER PRIMARY KEY,
    Source          TEXT NOT NULL,      -- 'kofi_role' | 'manual'
    Active          INTEGER NOT NULL,   -- 1/0
    Since           TEXT,               -- primera vez que se detectó
    LastVerifiedAt  TEXT,
    ManualUntil     TEXT,               -- solo para grants manuales
    ThankedAt       TEXT                -- para agradecer una sola vez
);
```

Fase 2 (webhook, opcional):
```sql
CREATE TABLE IF NOT EXISTS KofiEvents (
    MessageID   TEXT PRIMARY KEY,       -- dedupe de reintentos
    Type        TEXT,                   -- Donation | Subscription | Shop Order
    TierName    TEXT,
    Amount      TEXT,
    Currency    TEXT,
    IsFirstSub  INTEGER,
    ReceivedAt  TEXT DEFAULT CURRENT_TIMESTAMP
);
```
**No se guardan** email, nombre ni mensaje del pagador (minimizar datos). El webhook no tiene ID de Discord, así que esta tabla no está ligada a ningún usuario.

## 10. Fase 2 (opcional): webhook de Ko-fi

Solo si jan quiere agradecimientos públicos y estadísticas:
- Ruta `POST /kofi` en la app Flask que ya corre en Render.
- Compara `verification_token` con `KOFI_VERIFICATION_TOKEN` usando `hmac.compare_digest` (**concepto:** comparación en tiempo constante, evita adivinar el token midiendo cuánto tarda la respuesta).
- Responde 200 rápido; si `message_id` ya existe, ignora (**concepto: idempotencia**: procesar el mismo evento dos veces da el mismo resultado que una).
- Si `is_public` es true, Dalet publica en `KOFI_THANKS_CHANNEL_ID` (servidor de soporte) un gracias corto en su voz usando solo `from_name`. Si es privado, un gracias genérico sin nombre.
- No da beneficios (eso es el rol).

## 11. Dashboard

Tarjeta nueva "Supporters": activos hoy, nuevos este mes, uso de la bolsa `supporter_pool` hoy (tokens / tope) y, con Fase 2, pagos del mes. Sin nombres ni IDs completos en la vista general.

## 12. Abusos y casos raros

| Caso | Qué pasa |
|---|---|
| Comparte un código | No hay códigos. El vínculo lo verifica Ko-fi. |
| Cuenta alt | Ko-fi conecta una sola cuenta de Discord por cuenta de Ko-fi. Pagar dos veces = dos supporters, está bien. |
| Reembolso / contracargo | La membresía se cancela en Ko-fi → el bot quita el rol → pierde beneficios en ≤ 6 h. jan puede usar `revoke` al instante. |
| Pago atrasado | Ko-fi quita el rol al momento y lo devuelve al pagar. |
| Donación suelta (no membresía) | El bot de Ko-fi da roles de donación que **no caducan**. Recomiendo que solo el rol del **tier de membresía** dé beneficios; jan puede dar `grant` manual a quien done (p. ej. 30 días). |
| Supporter que quema 500k todos los días | Tope de la bolsa global + tope del servidor. El costo máximo está acotado (sección 13). |
| Falla el webhook o Discord | Los beneficios no dependen del webhook. Si Discord falla, se usa el último estado. |
| Alguien finge ser jan | `grant/revoke` solo con `OWNER_ID`. |

## 13. Costos vs precio (estimado)

Precio de `deepseek-flash` (api-docs.deepseek.com, dic 2026), por millón de tokens: entrada sin caché $0.15–0.30, con caché $0.003–0.006, salida $0.60–1.20. Una respuesta de Dalet usa ~3–6k tokens, casi todo entrada. Estimo **~$0.25 por millón** en promedio (conservador).

- **Peor caso por supporter:** usa los 250k extra **todos los días** del mes = 7,5M tokens ≈ **$1.90/mes**. Lo normal es mucho menos (hoy casi nadie llega a 250k).
- **Techo global:** con `SUPPORTER_POOL_DAILY_TOKENS=2M` el extra nunca pasa de ~$0.50/día ≈ **$15/mes**, sin importar cuántos supporters haya. jan puede bajarlo.
- **Lo que llega de una membresía de $3/mes:** −5 % Ko-fi (≈ $0.15) − PayPal (aprox. 5 % + tarifa fija, revisa tu tabla de PayPal) ≈ **$2.40 netos**.

Conclusión: a **$3/mes** cada supporter cubre su peor caso con margen, y el techo global evita sorpresas. Recomiendo un solo tier al principio.

### 13.1 Cuánta ganancia daría (escenarios a $3/mes)

Supuestos (estimados, se corrigen con datos reales del dashboard):
- Neto por supporter ≈ **$2.40** (−5 % Ko-fi, −~5 % + $0.30 PayPal).
- Costo IA ≈ **$0.25 por millón** de tokens.
- Uso **realista** del extra: 50k tokens/día por supporter (≈ $0.38/mes). **Peor caso:** 250k/día (≈ $1.88/mes), pero la bolsa global corta en 2M/día (≈ $15/mes en total).

| Supporters | Entra (neto) | Costo extra realista | Ganancia realista | Costo extra peor caso | Ganancia peor caso |
|---|---|---|---|---|---|
| 1 | $2.40 | $0.38 | **$2.02** | $1.88 | $0.52 |
| 5 | $12.00 | $1.90 | **$10.10** | $9.40 | $2.60 |
| 20 | $48.00 | $7.50 | **$40.50** | $15.00 (tope bolsa) | $33.00 |

Ojo: esto es **antes** de tus costos fijos que ya pagas (Render, DeepSeek del uso gratis, etc.). La ganancia real es "Ganancia − costos fijos". En ningún escenario pierdes plata por los supporters, gracias al tope de la bolsa.

### 13.2 Regla de reinversión: si entra plata, lo gratis también mejora

**Concepto: beneficios relativos (multiplicadores).** En vez de fijar "supporter = 500k", se define "supporter = gratis × 2". Así, si subes el límite gratis, el de supporter sube solo y la diferencia se mantiene. Nadie gratis siente que pierde, y el supporter sigue teniendo claramente más.

| Límite | Gratis | Supporter |
|---|---|---|
| Charla por día | `F` (hoy 250k) | `F × 2` |
| Imágenes por día | `I` (hoy 10) | `I × 2` |
| Servidor por día | `S` (hoy 2M) | (no cambia: el extra va a la bolsa) |

Variables: `AI_DAILY_TOKENS_PER_USER` (= F), `SUPPORTER_TOKEN_MULTIPLIER` (= 2), y la de imágenes pasa a ser multiplicador (`SUPPORTER_IMAGE_MULTIPLIER = 2`) en vez de "+10".

**Regla mensual (la aplica jan a mano, 1 vez al mes, con el dashboard):**
1. `Sobrante = neto Ko-fi − costos fijos − costo de la bolsa supporter`.
2. Si hubo sobrante **2 meses seguidos**, usa hasta el **50 %** del sobrante para subir `F` (y `S` en la misma proporción). El otro 50 % queda de colchón para ti.
3. Costo de subir `F`: `usuarios que llegan al tope por día × tokens extra × 30 × $0.25 / 1.000.000`. Ejemplo: si 10 personas al día llegan al tope y subes F en +50k → 10 × 50k × 30 = 15M tokens ≈ **$3.75/mes**.
4. Sube en pasos de +50k. **Nunca bajes de 250k** (el piso de hoy). Si los ingresos caen, primero se congela (no se sube más), después se baja la bolsa supporter, y solo como último recurso se regresa `F` al nivel anterior, avisándolo en el changelog.
5. Ejemplo: con 20 supporters (~$40 de ganancia realista) y $10 de costos fijos, sobran ~$30; el 50 % ($15) alcanza para subir F en unos +200k si ~10 personas al día llegan al tope. Gratis quedaría en 450k y supporter en 900k.

El dashboard debería mostrar cuántas personas tocan el tope por día, para poder hacer el cálculo del punto 3 con datos reales (se agrega a la tarjeta "Supporters").

## 14. Privacidad

- `/privacy forget` borra la fila de `Supporters` y el hecho de memoria. Si el rol sigue activo, los beneficios vuelven en la siguiente verificación (porque sigue pagando) y Dalet podría agradecer una vez más; es aceptable.
- `/privacy` (resumen de datos) muestra "estado de supporter" si existe.
- Actualizar `docs/PRIVACY_POLICY.md`: qué se guarda (ID, estado, fechas), que no se guarda email ni monto ligado a la persona.

## 15. Variables de entorno nuevas

| Variable | Default | Para qué |
|---|---|---|
| `SUPPORT_GUILD_ID` | (vacío = función apagada) | Servidor de soporte |
| `SUPPORTER_ROLE_ID` | (vacío) | Rol del tier de membresía |
| `SUPPORTER_TOKEN_MULTIPLIER` | `2` | x2 límite de charla |
| `SUPPORTER_EXTRA_IMAGES` | `10` | +10 imágenes/día |
| `SUPPORTER_POOL_DAILY_TOKENS` | `2000000` | Techo global del extra |
| `SUPPORTER_RECHECK_HOURS` | `6` | Cada cuánto re-verificar |
| `KOFI_URL` | `https://ko-fi.com/daletproyect` | Link en `/supporter` |
| `KOFI_VERIFICATION_TOKEN` | (Fase 2) | Webhook |
| `KOFI_THANKS_CHANNEL_ID` | (Fase 2) | Canal de agradecimientos |

Sin `SUPPORT_GUILD_ID`, todo queda apagado y Dalet se comporta como hoy (seguro para el bot de desarrollo).

## 16. Archivos que se tocarían (estimado)

- `services/supporters.py` (nuevo): verificar rol, caché, grant/revoke, gracias única.
- `services/ai_budget.py`: límite efectivo por usuario + bolsa `supporter_pool`.
- `services/nlp/vision.py`: +10 imágenes cobradas a la bolsa.
- `handlers/dalet_supporter.py` (nuevo): `/supporter` + `d.supporter` + grant/revoke.
- `services/privacy_service.py`, `services/dashboard_service.py`, `ui/locales.py`, help, README/README_ES, PRIVACY_POLICY, `.env.example`, `docs/07_VARIABLES_ENVIRONMENT.md`.
- Fase 2: ruta `/kofi` en la app Flask.

## 17. Pruebas

- Usuario normal: límites idénticos a hoy (250k, 10 imágenes) y cuenta al servidor igual.
- Supporter: 250k normales + 250k a la bolsa; el contador del servidor no sube por el extra.
- Bolsa llena → supporter vuelve a 250k ese día.
- Servidor en 2M → supporter también para.
- Rol quitado → tras re-verificación, beneficios fuera; error de Discord → mantiene último estado.
- Agradece una sola vez; no agradece si memoria está apagada (pero sí da beneficios).
- `grant/revoke` solo dueño; `d.` y slash dan lo mismo.
- `/privacy forget` borra la fila.
- Fase 2: token inválido → 403; `message_id` repetido → ignorado; payload raro → 200 sin crash.

## 18. Lo que jan tiene que hacer fuera del código

1. En Ko-fi: crear el tier de membresía (precio y nombre), activar Discord rewards (ser Contributor), agregar el bot de Ko-fi al servidor de soporte y ligar el tier al rol "Supporter".
2. En el servidor de soporte: crear el rol (debajo del rol del bot de Ko-fi en la jerarquía) y, si quiere, un canal privado para supporters.
3. En Render: poner `SUPPORT_GUILD_ID` y `SUPPORTER_ROLE_ID` cuando todo esté listo.

## 19. Preguntas abiertas para jan

1. **Precio del tier:** recomiendo **$3/mes**, un solo tier. ¿Otro precio?
2. **Beneficios:** ¿te sirven los 5 de la tabla? ¿x2 está bien o prefieres x1.5?
3. **¿Ya existe el servidor de soporte de Dalet?** Si no, hay que crearlo antes.
4. **Donaciones sueltas:** ¿solo la membresía da beneficios (recomendado) o también donaciones con `grant` manual?
5. **Fase 2 (webhook):** ¿la hacemos ahora o después? (Recomiendo después; la Fase 1 ya funciona sin ella.)
6. **Techo de la bolsa:** ¿$15/mes de peor caso (2M/día) te parece bien o lo bajamos?
