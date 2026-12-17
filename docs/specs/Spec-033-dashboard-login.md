# Spec-033 — Dashboard login with a session cookie

**Status:** implemented (branch `dashboard-login`)

## Problem
The dashboard accepted the admin password as `?key=` in the URL. URLs end up in browser
history, in Render / proxy access logs, in Werkzeug's request log and (without a strict
Referrer-Policy) in the `Referer` header. The page also stored the key in `localStorage`,
where any script on the page could read it.

## Design
1. `GET /login` shows a small form; `POST /login` reads the password from the form body.
2. Password check with `hmac.compare_digest` (constant time).
3. On success Flask's signed session cookie `dalet_dash` is set: `HttpOnly`, `Secure`
   (off only with `DALET_DEV_MODE=1`), `SameSite=Strict`, 12 h lifetime. The session is
   cleared first (no fixation) and stores an HMAC fingerprint of `DASHBOARD_SECRET`, so
   changing the password logs everyone out.
4. Signing key: `DASHBOARD_SESSION_KEY`, or derived from `DASHBOARD_SECRET` if unset.
5. Rate limit (in memory): 5 failures per IP per 15 min, 30 failures in total per 15 min.
   IP = last `X-Forwarded-For` hop (the one Render adds). `429` + `Retry-After`.
6. `POST /logout` clears the session. Login/logout refuse a foreign `Origin`.
7. `?key=` is never honored: page URLs carrying it redirect to `/login` without it;
   `/api/*?key=` answers 401. Werkzeug's request logger is raised to WARNING.
8. Scripts can still use `Authorization: Bearer <secret>` / `X-Dashboard-Secret`
   (headers are not logged like URLs are).
9. `/health`, `/ping`, `/terms`, `/privacy` stay public.
10. `dashboard.js` deletes the old `localStorage` copy of the key and sends users to
    `/login` on 401. The sidebar key button becomes a Log out button.

## Tests
`tests/test_dashboard_login.py`; `?key=` assertions in the two older security test files now expect 401.
