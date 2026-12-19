"""HTML del dashboard y del login (Spec-034 fase 4: DashboardService partido en mixins)."""

import os

from services.dashboard.common import BASE_DIR, logger


class DashboardPages:
    @classmethod
    def get_dashboard_html(cls) -> str:
        """Retorna el contenido HTML del Dashboard desde su plantilla estática ui/templates/dashboard.html."""
        # En modo local/desarrollo siempre recarga el HTML si fue modificado
        template_path = os.path.join(BASE_DIR, "ui", "templates", "dashboard.html")
        static_dir = os.path.join(BASE_DIR, "ui", "static")
        try:
            with open(template_path, "r", encoding="utf-8") as f:
                html = f.read()
            # Spec-025: CSS y JS viven en ui/static/ para que los diffs sean legibles, pero se
            # incrustan aquí para servir una sola respuesta (sin rutas estáticas nuevas en Flask).
            with open(os.path.join(static_dir, "dashboard.css"), "r", encoding="utf-8") as f:
                html = html.replace("/*__DASHBOARD_CSS__*/", f.read())
            with open(os.path.join(static_dir, "dashboard.js"), "r", encoding="utf-8") as f:
                html = html.replace("/*__DASHBOARD_JS__*/", f.read())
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
