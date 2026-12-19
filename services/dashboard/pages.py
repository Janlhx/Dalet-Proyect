"""HTML del dashboard y del login (Spec-034 fase 4: DashboardService partido en mixins)."""

import os

from services.dashboard.common import BASE_DIR, logger


class DashboardPages:
    @staticmethod
    def _concat_assets(folder: str, ext: str) -> str:
        parts = []
        for name in sorted(os.listdir(folder)):
            if name.endswith(ext):
                with open(os.path.join(folder, name), "r", encoding="utf-8") as f:
                    parts.append(f"/* ---- {name} ---- */\n" + f.read())
        return "\n".join(parts)

    @classmethod
    def get_dashboard_html(cls) -> str:
        """Retorna el contenido HTML del Dashboard desde su plantilla estática ui/templates/dashboard.html."""
        # En modo local/desarrollo siempre recarga el HTML si fue modificado
        template_path = os.path.join(BASE_DIR, "ui", "templates", "dashboard.html")
        static_dir = os.path.join(BASE_DIR, "ui", "static", "dashboard")
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                html = f.read()
            # Spec-034 fase 4: el CSS y el JS viven en varios archivos chicos (ui/static/dashboard/css|js),
            # uno por tema. Se concatenan en orden de nombre (00-, 10-, ...) y se incrustan en una sola
            # respuesta, igual que en Spec-025: sin rutas estáticas nuevas ni cambios de CSP.
            html = html.replace("/*__DASHBOARD_CSS__*/", cls._concat_assets(os.path.join(static_dir, "css"), ".css"))
            html = html.replace("/*__DASHBOARD_JS__*/", cls._concat_assets(os.path.join(static_dir, "js"), ".js"))
            cls._html_cache = html
            return html
        except Exception as e:
            logger.error(f"Error cargando plantilla de Dashboard en {template_path}: {e}")
            if cls._html_cache:
                return cls._html_cache
            return "<h1>Error 500: No se pudo cargar el Dashboard</h1>"

    @classmethod
    def get_login_html(cls, message: str = "") -> str:
        """Página de acceso (Spec-033). El mensaje se escapa: puede incluir texto del servidor."""
        import html as html_lib

        template_path = os.path.join(BASE_DIR, "ui", "templates", "dashboard_login.html")
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                page = f.read()
        except Exception as e:
            logger.error(f"Error cargando plantilla de login en {template_path}: {e}", exc_info=e)
            page = (
                '<!DOCTYPE html><html><body><form method="post" action="/login">'
                '<p>__MESSAGE__</p><input type="password" name="password" required>'
                '<button type="submit">Log in</button></form></body></html>'
            )
        msg = f'<p class="msg" role="alert">{html_lib.escape(message)}</p>' if message else ""
        return page.replace("__MESSAGE__", msg)
