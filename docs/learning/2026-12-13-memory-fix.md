# 2026-12-13 — La memoria de Dalet llevaba semanas sin guardar nada

## Qué estaba roto

Después de cada charla, `MemoryService` le pide a un modelo que "destile" la conversación en JSON:
recuerdos L1, escenario L2, perfil L3 y lecciones de estilo (`PersonaInsights`).
Esa destilación usaba una cascada fija:

1. **Gemini** → respondía `HTTP 402` (la cuenta no está pagada desde hace semanas).
2. **Groq con `llama-3.3-70b-versatile`** → respondía `HTTP 404`: ese modelo ya no existe en Groq.

Los dos fallaban, la función devolvía `None` y el bot seguía como si nada. El chat funcionaba
(usa DeepSeek), así que nadie lo notó: **Dalet dejó de aprender de la gente sin dar ninguna señal**.

Además había una fuga: la clave de Gemini iba en la URL (`...:generateContent?key=AIza...`) y la
librería `httpx` escribe cada URL de petición en el log a nivel INFO, así que la clave quedaba en texto plano
en `dalet.log` y en los logs de Render.

## Cómo se veía en los logs

```
[MEMORY] Gemini (gemini-2.5-flash) respondió status 402; intentando fallback...
[MEMORY] Groq fallback respondió status 404
HTTP Request: POST https://generativelanguage.googleapis.com/...:generateContent?key=AIza... "HTTP/1.1 402"
```

Solo eran `WARNING`, así que el webhook de alertas (Spec-018) no los mandaba.

## Qué cambió

- **Nueva cascada** en `services/memory_service.py`:
  1. **DeepSeek** (el mismo proveedor y modelo del chat, `DEEPSEEK_MODEL`, por defecto `deepseek-flash`), con salida JSON.
  2. **Groq** con un modelo que sí existe: `MEMORY_GROQ_MODEL`, por defecto `openai/gpt-oss-120b`
     (lo saqué del catálogo real: `GET https://api.groq.com/openai/v1/models`).
  3. **Gemini** solo si hay `GEMINI_API_KEY`, y siempre de último.
- Si un proveedor responde 200 pero con JSON inválido, también se pasa al siguiente.
- Los tokens de la memoria ahora se cuentan igual que el chat (telemetría del dashboard + presupuesto de IA, Spec-017).
- **Alerta**: si fallan *todos* los proveedores, se manda una alerta al webhook de Spec-018, máximo una por hora.
- **La clave de Gemini ya no va en ninguna URL**: se manda en el header `x-goog-api-key`
  (memoria, moderación de imágenes y descripción de imágenes en `tool_exec.py`).
- Los loggers `httpx` y `httpcore` quedan en `WARNING` (defensa en profundidad).
- El catálogo de modelos de Groq del chat (`services/nlp/providers/groq.py`) también tenía modelos muertos; ahora solo lista los vigentes.

## Código clave

```python
def _memory_providers(nlp_service) -> list[tuple[str, str]]:
    """Orden de la cascada de memoria: DeepSeek -> Groq -> Gemini (opcional)."""
    order = (
        ("deepseek", "deepseek_api_key", "DEEPSEEK_API_KEY"),
        ("groq", "groq_api_key", "GROQ_API_KEY"),
        ("gemini", "gemini_api_key", "GEMINI_API_KEY"),
    )
    ...

# La clave va en un header, no en la URL:
await http_client.post(
    f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
    headers={"x-goog-api-key": api_key},
    json=payload,
)
```

## Conceptos para llevarse

**1. Las cascadas de respaldo se pudren en silencio.**
Un *fallback* solo se ejecuta cuando algo falla, así que nadie lo ve funcionar (o dejar de funcionar).
Los proveedores retiran modelos, las tarjetas vencen, los planes gratis cambian. Si nadie mira,
el día que el respaldo hace falta ya está muerto. Por eso: nombres de modelo configurables por variable
de entorno, revisar el catálogo de vez en cuando y tests que fijen el orden esperado.

**2. Nunca pongas secretos en una URL.**
Las URLs se guardan en todas partes: logs de la app, logs del proxy, historial, herramientas de monitoreo.
Los headers normalmente no se registran. La regla: claves en headers (`Authorization`, `x-goog-api-key`),
nunca en `?key=`. Y si una clave ya salió en un log, hay que **rotarla**.

**3. Lo que falla en silencio necesita una alarma.**
Un error que no rompe nada visible es el más peligroso: el bot "funciona", pero perdió una capacidad.
La solución es avisar cuando *todo* el camino falla, con un límite (1 por hora) para no llenar el canal
de alertas y que la gente empiece a ignorarlas.

## Cómo comprobar en Render que funciona

Busca en los logs, después de que alguien charle un rato con Dalet:

```
[MEMORY] Destilación OK vía deepseek (deepseek-flash)
```

Si DeepSeek falla y entra el respaldo, verás `... vía groq (openai/gpt-oss-120b)`.
Si ves `[MEMORY] Destilación fallida: todos los proveedores fallaron (...)`, algo está mal
(y si `ALERT_WEBHOOK_URL` está configurado, te llegará la alerta a Discord).
