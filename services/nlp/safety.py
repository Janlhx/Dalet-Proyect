"""Guardia anti-SSRF para URLs que el modelo pide abrir (Spec-020)."""

from services.nlp._imports import *  # noqa: F401,F403

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata.goog",
    "instance-data",
    "0.0.0.0",
}


def is_safe_public_url(target_url: str) -> tuple[bool, str]:
    """
    Valida que una URL sea HTTP/HTTPS pública y bloquea vectores de SSRF:
    - Esquemas distintos de http/https (file://, javascript:, data:, ftp://)
    - Credenciales embebidas (user:pass@host)
    - Hostnames locales o internos (localhost, .internal, .local, metadata.google.internal)
    - Direcciones IP privadas, loopback (127.0.0.1, ::1), link-local (169.254.169.254), multicast o reservadas
    """
    raw = (target_url or "").strip()
    if not raw or len(raw) > 8192:
        return False, "URL vacía o demasiado larga."

    try:
        parsed = urlparse(raw)
    except Exception:
        return False, "Formato de URL inválido."

    if parsed.scheme.lower() not in ("http", "https"):
        return False, "URL inválida. Solo se permiten esquemas http:// o https://."

    if parsed.username or parsed.password:
        return False, "No se permiten credenciales embebidas en la URL."

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        return False, "La URL no contiene un dominio válido."

    if hostname in _BLOCKED_HOSTNAMES or hostname.endswith((".local", ".internal", ".localhost", ".lan", ".home.arpa")):
        return False, "Acceso bloqueado a hostnames internos o locales (protección SSRF)."

    # Si el hostname es una dirección IP literal (IPv4 o IPv6), verificar que sea global/pública
    try:
        ip_obj = ipaddress.ip_address(hostname)
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            return False, "Acceso bloqueado a direcciones IP privadas o de loopback (protección SSRF)."
    except ValueError:
        # No es IP literal; verificar que sea un dominio con al menos un punto (ej. example.com)
        if "." not in hostname:
            return False, "Dominio sin TLD público válido (protección SSRF)."

    return True, raw


__all__ = ["is_safe_public_url", "_BLOCKED_HOSTNAMES"]
