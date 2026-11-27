"""Sign-in with GitHub (OAuth 2.0) and Google (OpenID Connect), both with PKCE S256.

Authlib's httpx client builds the authorization URL and exchanges the code.
The state, PKCE verifier and nonce live server-side in `oauth_state`; nothing
about the flow is kept in a signed cookie. Google's ID token is checked with
joserfc (Authlib's own JOSE backend) against Google's published keys, then its
issuer, audience, expiry and nonce are checked.

Only the subject, a display name and a verified email are taken from the
provider; tokens are discarded after the profile is read.
"""

import datetime as dt
import secrets
from dataclasses import dataclass
from typing import Any, Final, Protocol, cast

import httpx
from authlib.integrations.httpx_client import OAuth2Client  # type: ignore[import-untyped]
from joserfc import jwt
from joserfc.errors import JoseError
from joserfc.jwk import KeySet

from coverage_db.enums import OAuthProvider
from coverage_db.settings import ApiSettings

HTTP_TIMEOUT: Final = httpx.Timeout(10.0)
GOOGLE_ISSUERS: Final = ["https://accounts.google.com", "accounts.google.com"]
ID_TOKEN_LEEWAY_SECONDS: Final = 120


class OAuthFlowError(Exception):
    """The provider did not complete the sign-in; `code` is safe to show."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class ProviderConfig:
    provider: OAuthProvider
    display_name: str
    client_id: str
    client_secret: str
    authorize_url: str
    token_url: str
    scope: str


GITHUB_AUTHORIZE_URL: Final = "https://github.com/login/oauth/authorize"
GITHUB_TOKEN_URL: Final = "https://github.com/login/oauth/access_token"  # noqa: S105  # an endpoint URL
GITHUB_USER_URL: Final = "https://api.github.com/user"
GITHUB_EMAILS_URL: Final = "https://api.github.com/user/emails"
GOOGLE_AUTHORIZE_URL: Final = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL: Final = "https://oauth2.googleapis.com/token"  # noqa: S105  # an endpoint URL
GOOGLE_JWKS_URL: Final = "https://www.googleapis.com/oauth2/v3/certs"


@dataclass(frozen=True, slots=True)
class Identity:
    provider: OAuthProvider
    subject: str
    display_name: str
    email: str | None


@dataclass(frozen=True, slots=True)
class FlowSecrets:
    """The PKCE verifier and OpenID nonce of one sign-in, stored with its state."""

    code_verifier: str
    nonce: str


def new_flow_secrets() -> FlowSecrets:
    # 64 URL-safe characters, within the 43 to 128 that RFC 7636 section 4.1 allows.
    return FlowSecrets(code_verifier=secrets.token_urlsafe(48), nonce=secrets.token_urlsafe(24))


def configured_providers(settings: ApiSettings) -> dict[OAuthProvider, ProviderConfig]:
    """The providers whose client id and secret are both set."""
    providers: dict[OAuthProvider, ProviderConfig] = {}
    if settings.github_client_id and settings.github_client_secret:
        providers[OAuthProvider.GITHUB] = ProviderConfig(
            provider=OAuthProvider.GITHUB,
            display_name="GitHub",
            client_id=settings.github_client_id,
            client_secret=settings.github_client_secret.get_secret_value(),
            authorize_url=GITHUB_AUTHORIZE_URL,
            token_url=GITHUB_TOKEN_URL,
            scope="read:user user:email",
        )
    if settings.google_client_id and settings.google_client_secret:
        providers[OAuthProvider.GOOGLE] = ProviderConfig(
            provider=OAuthProvider.GOOGLE,
            display_name="Google",
            client_id=settings.google_client_id,
            client_secret=settings.google_client_secret.get_secret_value(),
            authorize_url=GOOGLE_AUTHORIZE_URL,
            token_url=GOOGLE_TOKEN_URL,
            scope="openid email profile",
        )
    return providers


class OAuthClient(Protocol):
    """The part of Authlib's (untyped) httpx OAuth2Client this module uses."""

    def __enter__(self) -> "OAuthClient": ...

    def __exit__(self, *exc_info: object) -> None: ...

    def create_authorization_url(
        self, url: str, state: str, code_verifier: str, **kwargs: str
    ) -> tuple[str, str]: ...

    def fetch_token(self, url: str, **kwargs: str) -> object: ...

    def get(self, url: str, headers: dict[str, str] | None = None) -> httpx.Response: ...


def _client(
    config: ProviderConfig, redirect_uri: str, transport: httpx.BaseTransport | None
) -> OAuthClient:
    client = OAuth2Client(
        client_id=config.client_id,
        client_secret=config.client_secret,
        scope=config.scope,
        redirect_uri=redirect_uri,
        code_challenge_method="S256",
        token_endpoint_auth_method="client_secret_post",  # noqa: S106  # a method name
        timeout=HTTP_TIMEOUT,
        transport=transport,
    )
    return cast(OAuthClient, client)


def authorization_url(
    config: ProviderConfig, redirect_uri: str, state: str, flow: FlowSecrets
) -> str:
    """The provider URL to send the browser to (code flow with PKCE S256)."""
    extra: dict[str, str]
    if config.provider is OAuthProvider.GOOGLE:
        extra = {"nonce": flow.nonce, "prompt": "select_account"}
    else:
        extra = {"allow_signup": "true"}
    with _client(config, redirect_uri, None) as client:
        url, _ = client.create_authorization_url(
            config.authorize_url, state=state, code_verifier=flow.code_verifier, **extra
        )
    return str(url)


def _json(response: httpx.Response) -> object:
    if response.status_code != 200:
        raise OAuthFlowError("provider_error")
    try:
        return response.json()
    except ValueError:
        raise OAuthFlowError("provider_error") from None


def _github_identity(client: OAuthClient) -> Identity:
    user = _json(client.get(GITHUB_USER_URL, headers={"Accept": "application/vnd.github+json"}))
    if not isinstance(user, dict) or not isinstance(user.get("id"), int):
        raise OAuthFlowError("provider_error")
    email: str | None = None
    emails = _json(client.get(GITHUB_EMAILS_URL, headers={"Accept": "application/vnd.github+json"}))
    if isinstance(emails, list):
        for entry in emails:
            if (
                isinstance(entry, dict)
                and entry.get("primary")
                and entry.get("verified")
                and isinstance(entry.get("email"), str)
            ):
                email = str(entry["email"])
    name = user.get("name") or user.get("login") or str(user["id"])
    return Identity(OAuthProvider.GITHUB, str(user["id"]), str(name), email)


def _google_identity(
    config: ProviderConfig, client: OAuthClient, token: dict[str, Any], nonce: str, now: dt.datetime
) -> Identity:
    id_token = token.get("id_token")
    if not isinstance(id_token, str):
        raise OAuthFlowError("provider_error")
    keys = _json(client.get(GOOGLE_JWKS_URL))
    try:
        key_set = KeySet.import_key_set(cast(Any, keys))
        decoded = jwt.decode(id_token, key_set, algorithms=["RS256"])
        jwt.JWTClaimsRegistry(
            now=int(now.timestamp()),
            leeway=ID_TOKEN_LEEWAY_SECONDS,
            iss={"essential": True, "values": GOOGLE_ISSUERS},
            aud={"essential": True, "value": config.client_id},
            sub={"essential": True},
            exp={"essential": True},
            nonce={"essential": True, "value": nonce},
        ).validate(decoded.claims)
    except (JoseError, ValueError, TypeError, KeyError):
        raise OAuthFlowError("invalid_id_token") from None
    claims = decoded.claims
    email = claims.get("email") if claims.get("email_verified") is True else None
    name = claims.get("name") or email or claims["sub"]
    return Identity(
        OAuthProvider.GOOGLE,
        str(claims["sub"]),
        str(name),
        str(email) if isinstance(email, str) else None,
    )


def complete_sign_in(
    config: ProviderConfig,
    *,
    redirect_uri: str,
    code: str,
    code_verifier: str,
    nonce: str,
    now: dt.datetime,
    transport: httpx.BaseTransport | None,
) -> Identity:
    """Exchange the code (with the PKCE verifier) and read the account's identity."""
    with _client(config, redirect_uri, transport) as client:
        try:
            token = client.fetch_token(
                config.token_url,
                code=code,
                code_verifier=code_verifier,
                grant_type="authorization_code",
            )
        except Exception as error:  # httpx errors and Authlib's own OAuthError types
            raise OAuthFlowError("provider_error") from error
        if not isinstance(token, dict) or "access_token" not in token:
            raise OAuthFlowError("provider_error")
        try:
            if config.provider is OAuthProvider.GITHUB:
                return _github_identity(client)
            return _google_identity(config, client, token, nonce, now)
        except httpx.HTTPError as error:
            raise OAuthFlowError("provider_error") from error
