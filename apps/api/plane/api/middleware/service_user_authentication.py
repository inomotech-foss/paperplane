# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""Service users that sign in with their own identity provider token.

A service user declared with a clientId has no API token. The system behind it
gets an access token for this API from the identity provider (for example the
client credentials flow in Microsoft Entra, with a workload identity instead of
a secret) and sends it as a bearer token. The token's client id picks the
service user, so nothing secret is stored here or in the deployment.

Only app tokens are accepted: a token issued on behalf of a person carries scp
and is refused, so a person signed in to the same client cannot act as the bot.
"""

# Python imports
import os
from dataclasses import dataclass
from functools import lru_cache

# Third party imports
import jwt
import requests
from rest_framework import authentication
from rest_framework.exceptions import AuthenticationFailed

# Module imports
from plane.db.models import User
from plane.license.utils.service_users import ENV_KEY, ServiceUserError, parse_service_user_clients

ISSUER_KEY = "SERVICE_USER_TOKEN_ISSUER"
AUDIENCE_KEY = "SERVICE_USER_TOKEN_AUDIENCE"
JWKS_URL_KEY = "SERVICE_USER_TOKEN_JWKS_URL"
ROLE_KEY = "SERVICE_USER_TOKEN_ROLE"
ALGORITHMS = ["RS256"]
LEEWAY_SECONDS = 60
DISCOVERY_TIMEOUT_SECONDS = 10


@dataclass(frozen=True)
class ServiceUserToken:
    """request.auth for a service user. id keys the API rate limit."""

    id: str
    client_id: str


@dataclass(frozen=True)
class TokenSettings:
    issuer: str
    audiences: tuple
    jwks_url: str
    role: str
    clients: dict


@lru_cache(maxsize=4)
def _settings(issuer, audience, jwks_url, role, raw_users):
    try:
        clients = parse_service_user_clients(raw_users)
    except ServiceUserError:
        # Provisioning refuses the same list at startup, so this is not reached
        # in a running deployment. Accept nobody rather than guess.
        clients = {}
    audiences = tuple(a.strip() for a in audience.split(",") if a.strip())
    return TokenSettings(issuer.strip(), audiences, jwks_url.strip(), role.strip(), clients)


def get_settings(environ=None):
    environ = os.environ if environ is None else environ
    return _settings(
        environ.get(ISSUER_KEY, ""),
        environ.get(AUDIENCE_KEY, ""),
        environ.get(JWKS_URL_KEY, ""),
        environ.get(ROLE_KEY, ""),
        environ.get(ENV_KEY, ""),
    )


@lru_cache(maxsize=4)
def _jwks_client(jwks_url):
    # PyJWKClient caches the keys and refetches when a token names an unknown key.
    return jwt.PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=DISCOVERY_TIMEOUT_SECONDS)


@lru_cache(maxsize=4)
def _discover_jwks_url(issuer):
    url = issuer.rstrip("/") + "/.well-known/openid-configuration"
    response = requests.get(url, timeout=DISCOVERY_TIMEOUT_SECONDS)
    response.raise_for_status()
    return response.json()["jwks_uri"]


def _signing_key(config, token):
    try:
        jwks_url = config.jwks_url or _discover_jwks_url(config.issuer)
        return _jwks_client(jwks_url).get_signing_key_from_jwt(token).key
    except (requests.RequestException, KeyError, ValueError, jwt.PyJWKClientError) as exc:
        raise AuthenticationFailed("The token's signing key could not be verified") from exc


def _looks_like_jwt(token):
    return token.count(".") == 2


class ServiceUserTokenAuthentication(authentication.BaseAuthentication):
    """Authenticate a declared service user by its identity provider token."""

    www_authenticate_realm = "api"

    def authenticate_header(self, request):
        return f'Bearer realm="{self.www_authenticate_realm}"'

    def authenticate(self, request):
        config = get_settings()
        if not (config.issuer and config.audiences and config.clients):
            return None

        header = request.headers.get("Authorization", "")
        scheme, _, token = header.partition(" ")
        token = token.strip()
        if scheme.lower() != "bearer" or not token or not _looks_like_jwt(token):
            return None

        try:
            issuer = jwt.decode(token, options={"verify_signature": False}).get("iss")
        except jwt.InvalidTokenError:
            return None
        if issuer != config.issuer:
            # Another issuer's token is not ours to refuse.
            return None

        try:
            claims = jwt.decode(
                token,
                _signing_key(config, token),
                algorithms=ALGORITHMS,
                audience=list(config.audiences),
                issuer=config.issuer,
                leeway=LEEWAY_SECONDS,
                options={"require": ["exp", "iat", "iss", "aud"]},
            )
        except jwt.InvalidTokenError as exc:
            raise AuthenticationFailed(f"The token is not valid: {exc}") from exc

        if "scp" in claims:
            raise AuthenticationFailed("Only app tokens can sign in as a service user")
        roles = claims.get("roles") or []
        if config.role and (not isinstance(roles, list) or config.role not in roles):
            raise AuthenticationFailed(f"The token does not carry the {config.role} role")

        # Entra puts the client in azp (v2 tokens) or appid (v1 tokens).
        client_id = str(claims.get("azp") or claims.get("appid") or "").strip().lower()
        email = config.clients.get(client_id)
        if not email:
            raise AuthenticationFailed("This client is not a service user")

        user = User.objects.filter(email=email, is_bot=True, is_active=True).first()
        if user is None:
            raise AuthenticationFailed("The service user does not exist yet")
        return user, ServiceUserToken(id=f"service-user:{client_id}", client_id=client_id)
