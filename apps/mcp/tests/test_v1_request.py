from types import SimpleNamespace

from plane.config import Configuration

from plane_mcp.client import v1_request


def test_api_key_is_sent_as_header():
    client = SimpleNamespace(config=Configuration(base_path="http://api.internal/", api_key="k"))

    assert v1_request(client, "/workspaces/acme/x/") == (
        "http://api.internal/api/v1/workspaces/acme/x/",
        {"X-Api-Key": "k"},
    )


def test_oauth_token_is_sent_as_bearer():
    client = SimpleNamespace(config=Configuration(base_path="http://api.internal", access_token="t"))

    assert v1_request(client, "workspaces/acme/x") == (
        "http://api.internal/api/v1/workspaces/acme/x/",
        {"Authorization": "Bearer t"},
    )
