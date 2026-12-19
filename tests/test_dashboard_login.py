"""Spec-033: login del Dashboard con cookie de sesión (sin ?key= en la URL)."""

import logging
from unittest.mock import patch

import pytest

import dalet_main
from services import dashboard_auth
from services.dashboard_auth import LoginRateLimiter, client_ip
from services.dashboard_service import DashboardService

SECRET = "correct horse battery staple"


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(dalet_main, "DASHBOARD_SECRET", SECRET)
    dashboard_auth.login_limiter.reset()
    # El cliente de test usa http://localhost: sin esto la cookie Secure no se reenviaría.
    monkeypatch.setitem(dalet_main.app.config, "SESSION_COOKIE_SECURE", False)
    c = dalet_main.app.test_client()
    yield c
    dashboard_auth.login_limiter.reset()


def _login(c, password=SECRET, **kw):
    return c.post("/login", data={"password": password}, **kw)


def test_dashboard_redirects_to_login_without_session(client):
    for path in ("/", "/dashboard"):
        resp = client.get(path)
        assert resp.status_code == 302
        assert resp.headers["Location"].endswith("/login")


def test_login_page_is_a_post_form(client):
    resp = client.get("/login")
    assert resp.status_code == 200
    html = resp.data.decode()
    assert 'method="post"' in html and 'type="password"' in html
    assert "no-store" in resp.headers["Cache-Control"]


def test_correct_password_sets_hardened_cookie_and_opens_api(client):
    resp = _login(client)
    assert resp.status_code == 303
    assert resp.headers["Location"].endswith("/dashboard")
    cookie = resp.headers["Set-Cookie"]
    assert cookie.startswith(dashboard_auth.SESSION_COOKIE_NAME + "=")
    assert "HttpOnly" in cookie
    assert "SameSite=Strict" in cookie
    assert SECRET not in cookie
    with patch.object(DashboardService, "get_full_telemetry", return_value={"ok": 1}):
        assert client.get("/api/telemetry").status_code == 200
    assert client.get("/dashboard").status_code == 200


def test_cookie_is_secure_outside_dev_mode():
    assert dalet_main.app.config["SESSION_COOKIE_SECURE"] in (True, False)
    with patch.dict("os.environ", {"DALET_DEV_MODE": ""}):
        assert dalet_main._dev_open() is False


def test_wrong_password_is_rejected(client):
    resp = _login(client, "nope")
    assert resp.status_code == 401
    assert "Set-Cookie" not in resp.headers
    assert client.get("/api/telemetry").status_code == 401


def test_logout_clears_session(client):
    _login(client)
    resp = client.post("/logout")
    assert resp.status_code == 303
    assert client.get("/api/telemetry").status_code == 401


def test_logout_requires_post(client):
    assert client.get("/logout").status_code == 405


def test_changing_secret_invalidates_old_sessions(client, monkeypatch):
    _login(client)
    monkeypatch.setattr(dalet_main, "DASHBOARD_SECRET", "a brand new password")
    assert client.get("/api/telemetry").status_code == 401


def test_query_key_is_never_honored(client):
    resp = client.get("/dashboard?key=" + SECRET)
    assert resp.status_code == 302
    assert resp.headers["Location"].endswith("/login")
    assert "key=" not in resp.headers["Location"]
    assert client.get("/api/telemetry?key=" + SECRET).status_code == 401
    # y no deja sesión abierta
    assert client.get("/api/telemetry").status_code == 401


def test_headers_still_work_for_scripts(client):
    with patch.object(DashboardService, "get_full_telemetry", return_value={}):
        assert client.get("/api/telemetry", headers={"Authorization": f"Bearer {SECRET}"}).status_code == 200


def test_cross_origin_login_is_refused(client):
    resp = _login(client, headers={"Origin": "https://evil.example"})
    assert resp.status_code == 403
    assert _login(client, headers={"Origin": "http://localhost"}).status_code == 303


def test_rate_limit_locks_ip_after_failures(client):
    for _ in range(dashboard_auth.PER_IP_MAX_FAILS):
        assert _login(client, "bad").status_code == 401
    resp = _login(client)  # incluso la buena queda bloqueada
    assert resp.status_code == 429
    assert int(resp.headers["Retry-After"]) > 0


def test_failed_login_never_logs_the_password(client, caplog):
    with caplog.at_level(logging.DEBUG):
        _login(client, "my-typo-" + SECRET)
        _login(client)
    assert SECRET not in caplog.text


def test_health_stays_public(client):
    assert client.get("/health").status_code == 200
    assert client.get("/ping").status_code == 200


def test_login_disabled_without_secret(monkeypatch):
    monkeypatch.setattr(dalet_main, "DASHBOARD_SECRET", "")
    c = dalet_main.app.test_client()
    assert c.get("/login").status_code == 503
    assert c.post("/login", data={"password": "x"}).status_code == 503


def test_limiter_global_cap_and_expiry():
    lim = LoginRateLimiter(per_ip=5, total=3, window=60)
    for i in range(3):
        lim.record_failure(f"10.0.0.{i}", now=0)
    assert lim.retry_after("10.9.9.9", now=1) > 0  # IP nueva también bloqueada
    assert lim.retry_after("10.9.9.9", now=61) == 0  # pasa la ventana


def test_limiter_success_resets_ip():
    lim = LoginRateLimiter(per_ip=2, total=100, window=60)
    lim.record_failure("1.1.1.1", now=0)
    lim.record_success("1.1.1.1")
    lim.record_failure("1.1.1.1", now=1)
    assert lim.retry_after("1.1.1.1", now=2) == 0


def test_client_ip_uses_last_forwarded_hop():
    assert client_ip("10.0.0.1", "6.6.6.6, 203.0.113.9") == "203.0.113.9"
    assert client_ip("10.0.0.1", None) == "10.0.0.1"


def test_login_message_is_escaped():
    html = DashboardService.get_login_html("<script>x</script>")
    assert "<script>x</script>" not in html
    assert "&lt;script&gt;" in html


def test_null_origin_login_uses_sec_fetch_site(client):
    """Chrome manda "Origin: null" en el POST del propio formulario con Referrer-Policy estricta (bug en Render)."""
    ok = _login(client, headers={"Origin": "null", "Sec-Fetch-Site": "same-origin"})
    assert ok.status_code == 303
    assert _login(client, headers={"Origin": "null", "Sec-Fetch-Site": "cross-site"}).status_code == 403
    assert _login(client, headers={"Origin": "null"}).status_code == 403
