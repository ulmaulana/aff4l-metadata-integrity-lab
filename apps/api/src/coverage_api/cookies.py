"""The API's cookies. The web and the api share one origin (docs/adr/0005-hosting.md).

- `coverage_session`: the session token. Host-only, HttpOnly, Secure,
  SameSite=Lax, path /api.
- `coverage_csrf`: the CSRF token, readable by the web app, which sends it
  back in the `X-CSRF-Token` header. Host-only, Secure, SameSite=Lax, path /.
  With a session it is the session's token. Signed out, `GET /api/me` sets a
  random one, which sign-in and registration check by double submit: the
  header must equal the cookie (coverage_api.security).

Browsers accept Secure cookies on http://localhost, which the Windows
presentation uses; production is HTTPS only.
"""

from dataclasses import dataclass
from typing import Final

from starlette.responses import Response

from coverage_db.accounts import SESSION_IDLE_EXPIRY

SESSION_COOKIE: Final = "coverage_session"
CSRF_COOKIE: Final = "coverage_csrf"
CSRF_HEADER: Final = "X-CSRF-Token"

SESSION_MAX_AGE = int(SESSION_IDLE_EXPIRY.total_seconds())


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

    def session_headers(self, token: str, csrf_token: str) -> list[tuple[bytes, bytes]]:
        """Raw Set-Cookie headers that renew both session cookies (used by middleware)."""
        carrier = Response()
        self.set_session(carrier, token, csrf_token)
        return [(name, value) for name, value in carrier.raw_headers if name == b"set-cookie"]
