"""The MCP server's sign-in (SPEC sections 4.4 and 6, implementation plan step 2.2).

GitHub itself is never called: the step that turns a token into a GitHub account is
replaced, and everything after it is the real code.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.utilities.tests import run_asgi_lifespan

from diary.mcp.auth import OneAccountGitHubProvider, build_auth, load_mcp_settings
from diary.mcp.server import build_server

ME = "1234567"
SOMEONE_ELSE = "7654321"
HOST = "mcp.example.test"
ENV = {
    "MCP_BASE_URL": f"https://{HOST}",
    "ALLOWED_GITHUB_USER_ID": ME,
    "GITHUB_CLIENT_ID": "test-client-id",
    "GITHUB_CLIENT_SECRET": "test-client-secret",
    "JWT_SIGNING_KEY": "j" * 40,
    "STORAGE_ENCRYPTION_KEY": "s" * 40,
}
INITIALIZE = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
    "protocolVersion": "2025-06-18", "capabilities": {},
    "clientInfo": {"name": "test", "version": "1"}}}
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "Host": HOST}


@pytest.fixture
def mcp_settings(tmp_path, settings, conn):
    return load_mcp_settings({**ENV, "DIARY_DATA_DIR": str(settings.data_dir),
                              "MCP_STATE_DIR": str(tmp_path / "state")})


@pytest.fixture
def github_accounts(monkeypatch):
    """Tokens "mine" and "theirs" stand for signed-in GitHub accounts."""
    accounts = {"mine": ME, "theirs": SOMEONE_ELSE}

    async def fake_load(self, token):
        user_id = accounts.get(token)
        if user_id is None:
            return None
        return AccessToken(token=token, client_id="claude", scopes=["read:user"],
                           subject=user_id, claims={"sub": user_id})

    monkeypatch.setattr(GitHubProvider, "load_access_token", fake_load)


def requests(mcp_settings, *calls):
    """Send requests to the real HTTP app, the way Caddy forwards them."""
    server = build_server(mcp_settings.db_path, auth=build_auth(mcp_settings))
    app = server.http_app(path="/mcp", host_origin_protection=True,
                          allowed_hosts=[mcp_settings.host],
                          allowed_origins=[mcp_settings.base_url])

    async def go():
        async with run_asgi_lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,
                                         base_url=f"https://{HOST}") as client:
                return [await call(client) for call in calls]
    return asyncio.run(go())


def initialize(token: str | None, host: str = HOST):
    async def call(client):
        headers = {**MCP_HEADERS, "Host": host}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        return await client.post("/mcp", json=INITIALIZE, headers=headers)
    return call


def get(path: str):
    async def call(client):
        return await client.get(path, headers={"Host": HOST})
    return call


def test_no_token_gets_401_pointing_at_the_sign_in_metadata(mcp_settings):
    (answer,) = requests(mcp_settings, initialize(None))
    assert answer.status_code == 401
    challenge = answer.headers["www-authenticate"]
    assert challenge.startswith("Bearer")
    assert f"https://{HOST}/.well-known/oauth-protected-resource/mcp" in challenge


def test_the_sign_in_metadata_names_this_server(mcp_settings):
    resource, server = requests(mcp_settings,
                                get("/.well-known/oauth-protected-resource/mcp"),
                                get("/.well-known/oauth-authorization-server"))
    assert resource.status_code == 200
    assert resource.json()["resource"] == f"https://{HOST}/mcp"
    assert server.status_code == 200
    metadata = server.json()
    assert metadata["authorization_endpoint"] == f"https://{HOST}/authorize"
    assert metadata["token_endpoint"] == f"https://{HOST}/token"
    assert "S256" in metadata["code_challenge_methods_supported"]


def test_my_account_gets_in_and_any_other_account_is_refused(mcp_settings, github_accounts):
    mine, theirs, unknown = requests(mcp_settings, initialize("mine"),
                                     initialize("theirs"), initialize("forged"))
    assert mine.status_code == 200
    assert "Voice diary" in mine.text
    assert theirs.status_code == 401
    assert unknown.status_code == 401


def test_another_host_name_is_refused(mcp_settings, github_accounts):
    (answer,) = requests(mcp_settings, initialize("mine", host="evil.example"))
    assert answer.status_code in (400, 403, 421)


def test_the_allow_list_compares_the_numeric_user_id(github_accounts, mcp_settings):
    provider = build_auth(mcp_settings)
    assert isinstance(provider, OneAccountGitHubProvider)
    assert asyncio.run(provider.load_access_token("mine")).subject == ME
    assert asyncio.run(provider.load_access_token("theirs")) is None


def test_the_sign_in_store_is_kept_in_the_state_folder(mcp_settings):
    build_auth(mcp_settings)
    assert (mcp_settings.state_dir / "oauth").is_dir()


@pytest.mark.parametrize("change, message", [
    ({"ALLOWED_GITHUB_USER_ID": "octocat"}, "numeric"),
    ({"JWT_SIGNING_KEY": "short"}, "at least 32"),
    ({"STORAGE_ENCRYPTION_KEY": "j" * 40}, "must differ"),
    ({"MCP_BASE_URL": f"http://{HOST}"}, "https://"),
    ({"GITHUB_CLIENT_SECRET": ""}, "GITHUB_CLIENT_SECRET"),
])
def test_bad_settings_stop_the_server_from_starting(change, message):
    with pytest.raises(RuntimeError, match=message):
        load_mcp_settings({**ENV, **change})


def test_the_mcp_server_limits_each_client(mcp_settings):
    from starlette.middleware import Middleware

    from diary.core.ratelimit import RateLimit

    server = build_server(mcp_settings.db_path, auth=build_auth(mcp_settings))
    app = server.http_app(path="/mcp", host_origin_protection=True,
                          allowed_hosts=[mcp_settings.host],
                          allowed_origins=[mcp_settings.base_url],
                          middleware=[Middleware(RateLimit, per_minute=2)])

    async def go():
        async with run_asgi_lifespan(app):
            transport = httpx.ASGITransport(app=app)
            async with httpx.AsyncClient(transport=transport,
                                         base_url=f"https://{HOST}") as client:
                answers = [await client.post("/mcp", json=INITIALIZE, headers=MCP_HEADERS)
                           for _ in range(3)]
                return [answer.status_code for answer in answers]
    assert asyncio.run(go()) == [401, 401, 429]
