# Por qué quitamos `?key=` del Dashboard y cómo funciona el login nuevo

## El problema con `?key=`
Una URL no es un lugar secreto. Cuando abrías `https://dalet.../dashboard?key=MI_CLAVE`:

- **Historial y autocompletar:** la clave queda guardada en el navegador y aparece al escribir la dirección.
- **Logs:** Render, cualquier proxy y el propio servidor de Flask (Werkzeug) escriben la URL
  completa de cada petición. La clave quedaba en texto plano en esos logs.
- **Referer:** al salir de la página a otro sitio, el navegador puede mandar la URL de origen.
- **Capturas y copiar/pegar:** compartir el link es compartir la contraseña.
- Además la página la guardaba en `localStorage`, que cualquier script de la página puede leer.

Es la misma lección que con la clave de Gemini en `docs/learning/2026-12-13-memory-fix.md`:
los secretos van en el cuerpo de la petición o en cabeceras, nunca en la URL.

## Cómo funciona ahora
1. Entras a `/dashboard`. Si no tienes sesión, te manda a `/login`.
2. Escribes la contraseña en un formulario. Viaja en el **cuerpo de un POST**: no queda
   en la URL, ni en el historial, ni en los logs.
3. El servidor la compara con `DASHBOARD_SECRET` usando `hmac.compare_digest`. Esa función
   tarda lo mismo acierte uno o diez caracteres, así nadie puede adivinarla midiendo tiempos.
4. Si es correcta, Flask te da una **cookie de sesión firmada**. Dentro no va la contraseña,
   solo "esta persona inició sesión" y una huella. La firma (con `DASHBOARD_SESSION_KEY`)
   impide que alguien fabrique o modifique esa cookie.
5. El navegador manda la cookie solo en cada petición a tu dashboard. Sus banderas:
   - `HttpOnly`: el JavaScript de la página no la puede leer (si hubiera un XSS, no la roba).
   - `Secure`: solo viaja por HTTPS.
   - `SameSite=Strict`: otro sitio no puede hacer que tu navegador la use (protege de CSRF).
   - Dura 12 horas; después vuelves a iniciar sesión.
6. Si alguien prueba contraseñas: 5 fallos desde la misma IP la bloquean 15 minutos, y 30
   fallos en total bloquean el login para todos 15 minutos.
7. **Log out** borra la sesión. Y si cambias `DASHBOARD_SECRET` en Render, todas las sesiones
   abiertas dejan de valer (por la huella).

## Qué hacer en Render
- `DASHBOARD_SECRET`: tu contraseña de siempre. Como estuvo en URLs, **conviene cambiarla**.
- `DASHBOARD_SESSION_KEY` (nueva, opcional pero recomendada): genera una con
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`.
