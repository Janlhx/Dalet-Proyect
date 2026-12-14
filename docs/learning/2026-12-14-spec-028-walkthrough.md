# Spec-028 paso a paso: Dalet ve imágenes

Este documento explica lo que cambió en la rama `spec-028-image-vision`. Cada sección sigue el mismo orden:

1. **Antes:** cómo funcionaba.
2. **Qué cambió:** archivos y un fragmento de código clave.
3. **El concepto:** la idea general, para que la reconozcas en otros proyectos.

Para ver todas las líneas cambiadas: `git diff origin/main...spec-028-image-vision`.

---

## 1. De "dos llamadas" a "una llamada"

**Antes.** `handlers/dalet_nlpchat.py` ya juntaba los links de las imágenes. Después `_get_images_description()` descargaba la imagen, se la mandaba a **Gemini** pidiéndole "descríbela en 40 palabras", y ese texto se pegaba en el prompt de DeepSeek. Eran dos llamadas a IA por mensaje. Como Gemini no tiene clave en producción, la función devolvía `""` y Dalet respondía a ciegas.

**Qué cambió.** El modelo de chat (`deepseek-flash`) ahora acepta imágenes. El mensaje del usuario deja de ser un texto y pasa a ser una lista de bloques (`services/nlp/vision.py`):

```python
def build_user_content(text, data_urls, detail=None):
    if not data_urls:
        return text
    blocks = [{"type": "text", "text": text}]
    for url in data_urls:
        blocks.append({"type": "image_url", "image_url": {"url": url, "detail": "low"}})
    return blocks
```

`services/nlp/providers/deepseek.py` usa esa función al armar `messages`. La imagen viaja en la misma petición que escribe la respuesta.

**El concepto: mensajes multimodales.** En la API estilo OpenAI, `content` puede ser un texto o una lista de "partes" (texto, imagen, audio...). El modelo ve todas las partes a la vez. Es más barato y más preciso que pedir una descripción primero: una descripción de 40 palabras pierde detalles (el número de PP, el combo) que el modelo sí ve en la imagen.

---

## 2. Descargar nosotros en vez de pasar el link

**Qué cambió.** `fetch_image_data_url()` descarga la imagen y la convierte en un `data:` URL (`data:image/png;base64,....`). Tres protecciones:

- **Anti-SSRF:** `is_safe_public_url()` bloquea IPs privadas (que alguien no te haga descargar `http://169.254.169.254/`).
- **Tamaño:** se lee por trozos (`stream`) y se corta si pasa de 5 MB, sin cargar todo en memoria antes.
- **Magic bytes:** `sniff_image_mime()` mira los primeros bytes del archivo. Un PNG siempre empieza con `\x89PNG`, un JPEG con `\xff\xd8\xff`. Así no nos fiamos del nombre `.png`, que cualquiera puede poner.

**El concepto: no confiar en lo que dice el cliente.** El nombre del archivo y el `Content-Type` los decide quien sube el archivo. Los bytes no mienten.

---

## 3. Solo cuando le hablan, y nunca en proactivo

**Qué cambió.** En el handler:

```python
image_urls = collect_image_urls(message) if is_direct_mention else []
```

`is_direct_mention` es `True` solo si la cascada de la Spec-026 dijo que el mensaje es para ella. Y en `NLPService.generate_reply`, por si acaso:

```python
if is_proactive:
    image_urls = None  # Spec-028: en modo proactivo nunca se leen imágenes
```

**El concepto: defensa en profundidad.** Dos candados independientes. Si mañana alguien cambia el handler y se olvida de la regla, el servicio sigue sin gastar dinero en imágenes del modo proactivo.

---

## 4. Topes diarios que sobreviven a los deploys

**Qué cambió.** `services/ai_budget.py` gana dos contadores (`user_images`, `server_images`) y dos funciones:

- `images_allowed(n)`: cuántas imágenes de las `n` caben hoy.
- `record_images(n)`: suma las imágenes, **solo** si DeepSeek respondió de verdad.

Se guardan en la misma tabla `AiUsageDaily` que ya existía, con `Kind = 'img_user'` y `'img_server'`. No hubo que crear tablas ni migraciones: la tabla ya tenía una columna `Kind` justo para distinguir tipos de uso.

**El concepto: reutilizar un esquema genérico.** Cuando diseñas una tabla con una columna "tipo", agregar un nuevo tipo de dato es gratis. Es lo que permitió esto sin tocar la base de datos.

---

## 5. Honestidad cuando no puede ver

Si se acabó el tope del día, o DeepSeek falla y responde Groq (que no ve imágenes), el prompt lleva una nota `[IMAGEN NO VISTA: ...]` para que ella diga, con su estilo, que no la puede ver. Sin esa nota, el modelo a veces inventa lo que "hay" en la imagen.

---

## Costo

Cada imagen cuesta como máximo 1024 tokens de entrada. A $0.30 por millón (hora pico), son unos $0.0003 por imagen. El tope de 40 imágenes por servidor al día cuesta como mucho 1 centavo por servidor. Los tokens de imagen también cuentan dentro del presupuesto de tokens de la Spec-017.

## Variables de entorno (Render)

Ninguna es obligatoria; los valores por defecto ya son los baratos. `AI_VISION_ENABLED=0` apaga todo sin tocar código.
