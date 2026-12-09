# Copyright (c) 2023-present Plane Software, Inc. and contributors
# SPDX-License-Identifier: AGPL-3.0-only
# See the LICENSE file for details.

"""
Unit tests for APITokenLogMiddleware.

Covers the credential-hygiene guarantees of the external API request logger:
- the raw API key is never persisted (a non-reversible hash is stored instead)
- sensitive request headers are redacted before being logged
- OAuth requests are attributed to an application and user
"""

import hashlib
import hmac
from unittest.mock import Mock, patch

import pytest
from django.conf import settings
from django.contrib.auth.models import AnonymousUser
from django.http import HttpResponse, StreamingHttpResponse
from django.test import RequestFactory

from plane.middleware.logger import APITokenLogMiddleware


@pytest.fixture
def request_factory():
    return RequestFactory()


@pytest.fixture
def middleware():
    return APITokenLogMiddleware(Mock(return_value=HttpResponse(b"{}")))


@pytest.mark.unit
class TestAPITokenLogMiddleware:
    API_KEY = "plane_api_supersecretvalue"
    AUTHORIZATION = "Bearer secret-bearer-token"
    COOKIE = "sessionid=secret-session-value"

    def _captured_log_data(self, middleware, request_factory):
        request = request_factory.get(
            "/api/v1/workspaces/",
            HTTP_X_API_KEY=self.API_KEY,
            HTTP_AUTHORIZATION=self.AUTHORIZATION,
            HTTP_COOKIE=self.COOKIE,
        )
        request.user = AnonymousUser()
        response = HttpResponse(b"{}")
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, response, request_body=b"")
            assert process_logs.delay.called
            return process_logs.delay.call_args.kwargs["log_data"]

    def test_token_identifier_is_hashed_not_plaintext(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        expected_hash = hmac.new(settings.SECRET_KEY.encode(), self.API_KEY.encode(), hashlib.sha256).hexdigest()
        assert log_data["token_identifier"] == expected_hash
        assert self.API_KEY not in log_data["token_identifier"]

    def test_sensitive_headers_are_redacted(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        # None of the sensitive header values may appear in the logged headers.
        assert self.API_KEY not in log_data["headers"]
        assert self.AUTHORIZATION not in log_data["headers"]
        assert self.COOKIE not in log_data["headers"]
        assert "[REDACTED]" in log_data["headers"]

    def test_streamed_response_is_logged_without_a_body(self, middleware, request_factory):
        request = request_factory.get("/api/v1/workspaces/", HTTP_X_API_KEY=self.API_KEY)
        request.user = AnonymousUser()
        response = StreamingHttpResponse(iter([b"file bytes"]))
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, response, request_body=b"")

        log_data = process_logs.delay.call_args.kwargs["log_data"]
        assert log_data["response_body"] is None
        assert log_data["response_code"] == 200

    def test_no_log_without_a_credential(self, middleware, request_factory):
        request = request_factory.get("/api/v1/workspaces/")
        request.user = AnonymousUser()
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, HttpResponse(b"{}"), request_body=b"")
            assert not process_logs.delay.called


@pytest.mark.unit
class TestOAuthRequestsAreLogged:
    """OAuth bearer tokens carry no API key, so they need their own identifier."""

    ACTOR = (7, "5e2f1a3c-0d4b-4c6e-8a91-2b3c4d5e6f70")

    def _captured_log_data(self, middleware, request_factory):
        request = request_factory.get("/api/v1/workspaces/acme/projects/", HTTP_AUTHORIZATION="Bearer a-token")
        request.user = AnonymousUser()
        request.oauth_actor = self.ACTOR  # set by OAuthBearerAuthentication
        with patch("plane.middleware.logger.process_logs") as process_logs:
            middleware.process_request(request, HttpResponse(b"{}"), request_body=b"")
            assert process_logs.delay.called
            return process_logs.delay.call_args.kwargs["log_data"]

    def test_the_application_and_user_identify_the_request(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        assert log_data["token_identifier"] == f"oauth:{self.ACTOR[0]}:{self.ACTOR[1]}"

    def test_the_bearer_token_is_never_persisted(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        assert "a-token" not in log_data["headers"]
        assert "a-token" not in log_data["token_identifier"]

    def test_the_path_and_outcome_are_recorded(self, middleware, request_factory):
        log_data = self._captured_log_data(middleware, request_factory)

        assert log_data["path"] == "/api/v1/workspaces/acme/projects/"
        assert log_data["response_code"] == 200
