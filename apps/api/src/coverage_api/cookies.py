"""The API's cookies. The web and the api share one origin (docs/adr/0005-hosting.md).

- `coverage_session`: the session token. Host-only, HttpOnly, Secure,
  SameSite=Lax, path /api.
- `coverage_csrf`: the CSRF token, readable by the web app, which sends it
  back in the `X-CSRF-Token` header. Host-only, Secure, SameSite=Lax, path /.
- `coverage_oauth_state`: binds a sign-in to the browser that started it.
  Host-only, HttpOnly, Secure, SameSite=Lax, path /api/auth, ten minutes.

Browsers accept Secure cookies on http://localhost, which the Windows
presentation uses; production is HTTPS only.
"""

from dataclasses import dataclass
from typing import Final

from starlette.responses import Response

from coverage_db.accounts import OAUTH_STATE_LIFETIME, SESSION_IDLE_EXPIRY

SESSION_COOKIE: Final = "coverage_session"
CSRF_COOKIE: Final = "coverage_csrf"
OAUTH_STATE_COOKIE: Final = "coverage_oauth_state"
CSRF_HEADER: Final = "X-CSRF-Token"

SESSION_MAX_AGE = int(SESSION_IDLE_EXPIRY.total_seconds())
OAUTH_STATE_MAX_AGE = int(OAUTH_STATE_LIFETIME.total_seconds())


@dataclass(frozen=True, slots=True)
class Cookies:
    """Writes and clears the API's cookies."""

    def set_session(self, response: Response, token: str, csrf_token: str) -> None:
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=SESSION_MAX_AGE,
            path="/api",
            secure=True,
            httponly=True,
            samesite="lax",
        )
        self.set_csrf(response, csrf_token)

    def set_csrf(self, response: Response, csrf_token: str) -> None:
        response.set_cookie(
            CSRF_COOKIE,
            csrf_token,
            max_age=SESSION_MAX_AGE,
            path="/",
            secure=True,
            httponly=False,
            samesite="lax",
        )

    def clear_session(self, response: Response) -> None:
        response.delete_cookie(
            SESSION_COOKIE, path="/api", secure=True, httponly=True, samesite="lax"
        )
        response.delete_cookie(CSRF_COOKIE, path="/", secure=True, httponly=False, samesite="lax")

    def set_oauth_state(self, response: Response, state: str) -> None:
        response.set_cookie(
            OAUTH_STATE_COOKIE,
            state,
            max_age=OAUTH_STATE_MAX_AGE,
            path="/api/auth",
            secure=True,
            httponly=True,
            samesite="lax",
        )

    def clear_oauth_state(self, response: Response) -> None:
        response.delete_cookie(
            OAUTH_STATE_COOKIE, path="/api/auth", secure=True, httponly=True, samesite="lax"
        )

    def session_headers(self, token: str, csrf_token: str) -> list[tuple[bytes, bytes]]:
        """Raw Set-Cookie headers that renew both session cookies (used by middleware)."""
        carrier = Response()
        self.set_session(carrier, token, csrf_token)
        return [(name, value) for name, value in carrier.raw_headers if name == b"set-cookie"]
