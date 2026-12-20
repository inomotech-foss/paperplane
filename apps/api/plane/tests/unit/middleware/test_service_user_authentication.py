# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""ServiceUserTokenAuthentication: identity provider app tokens for service users."""

import json
import time
import uuid
from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from django.test import RequestFactory
from rest_framework.exceptions import AuthenticationFailed
from rest_framework.request import Request

from plane.api.middleware import service_user_authentication as module
from plane.api.middleware.service_user_authentication import ServiceUserTokenAuthentication
from plane.api.rate_limit import ApiKeyRateThrottle
from plane.db.models import User

ISSUER = "https://login.microsoftonline.com/tenant/v2.0"
AUDIENCE = "api://paperplane"
CLIENT = "0b5c1f4e-1f2a-4c7e-9d3b-6a8e2f1c0d9a"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
OTHER_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def make_token(key=KEY, **overrides):
    now = int(time.time())
    claims = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "azp": CLIENT,
        "iat": now,
        "nbf": now,
        "exp": now + 600,
        "roles": ["ServiceUser"],
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test"})


@pytest.fixture
def configured(monkeypatch):
    users = [{"name": "marmot", "clientId": CLIENT}]
    monkeypatch.setenv("PROVISION_SERVICE_USERS", json.dumps(users))
    monkeypatch.setenv("SERVICE_USER_TOKEN_ISSUER", ISSUER)
    monkeypatch.setenv("SERVICE_USER_TOKEN_AUDIENCE", f"{AUDIENCE}, {CLIENT}-unused")
    monkeypatch.setenv("SERVICE_USER_TOKEN_ROLE", "ServiceUser")
    monkeypatch.setattr(module, "_signing_key", lambda config, token: KEY.public_key())


@pytest.fixture
def bot(db):
    return User.objects.create(email="marmot@service.internal", username="marmot", is_bot=True, is_active=True)


def authenticate(token, scheme="Bearer"):
    request = Request(RequestFactory().get("/api/v1/users/me/", HTTP_AUTHORIZATION=f"{scheme} {token}"))
    return ServiceUserTokenAuthentication().authenticate(request)


@pytest.mark.unit
@pytest.mark.django_db
class TestServiceUserTokenAuthentication:
    def test_an_app_token_signs_in_as_the_service_user(self, configured, bot):
        user, auth = authenticate(make_token())

        assert user == bot
        assert auth.client_id == CLIENT

    def test_a_v1_token_names_the_client_in_appid(self, configured, bot):
        user, _ = authenticate(make_token(azp=None, appid=CLIENT))

        assert user == bot

    def test_the_rate_limit_is_kept_per_client(self, configured, bot):
        _, auth = authenticate(make_token())
        request = SimpleNamespace(headers={}, auth=auth)

        assert ApiKeyRateThrottle().get_cache_key(request, None) == f"api_key:oauth:service-user:{CLIENT}"

    def test_a_token_for_a_person_is_refused(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="Only app tokens"):
            authenticate(make_token(scp="user_impersonation"))

    def test_the_role_is_required(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="ServiceUser role"):
            authenticate(make_token(roles=["Other"]))

    def test_an_unknown_client_is_refused(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="not a service user"):
            authenticate(make_token(azp=str(uuid.uuid4())))

    def test_another_audience_is_refused(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="not valid"):
            authenticate(make_token(aud="api://something-else"))

    def test_an_expired_token_is_refused(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="not valid"):
            authenticate(make_token(iat=int(time.time()) - 7200, exp=int(time.time()) - 3600))

    def test_a_forged_signature_is_refused(self, configured, bot):
        with pytest.raises(AuthenticationFailed, match="not valid"):
            authenticate(make_token(key=OTHER_KEY))

    def test_a_deactivated_bot_is_refused(self, configured, bot):
        bot.is_active = False
        bot.save()

        with pytest.raises(AuthenticationFailed, match="does not exist"):
            authenticate(make_token())

    def test_a_person_with_the_same_email_is_never_matched(self, configured, db):
        User.objects.create(email="marmot@service.internal", username="marmot", is_bot=False)

        with pytest.raises(AuthenticationFailed, match="does not exist"):
            authenticate(make_token())

    def test_another_issuer_is_left_to_the_other_authenticators(self, configured, bot):
        assert authenticate(make_token(iss="https://elsewhere.example")) is None

    def test_opaque_bearer_tokens_are_left_alone(self, configured, bot):
        assert authenticate("opaque-oauth-access-token") is None

    def test_nothing_is_accepted_when_unconfigured(self, monkeypatch, bot):
        monkeypatch.delenv("SERVICE_USER_TOKEN_ISSUER", raising=False)
        monkeypatch.setenv("PROVISION_SERVICE_USERS", json.dumps([{"name": "marmot", "clientId": CLIENT}]))

        assert authenticate(make_token()) is None
