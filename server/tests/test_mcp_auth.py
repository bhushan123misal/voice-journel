"""The MCP server's sign-in (SPEC sections 4.4 and 6, implementation plan step 2.2).

GitHub itself is never called: the step that turns a token into a GitHub account is
replaced, and everything after it is the real code.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import replace

import httpx
import pytest
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.providers.github import GitHubProvider
from fastmcp.utilities.tests import run_asgi_lifespan

from diary.mcp.auth import (
    REGISTRATIONS_PER_HOUR,
    REGISTRATIONS_PER_HOUR_IN_ALL,
    OneAccountGitHubProvider,
    build_auth,
    is_claude_client_id,
    load_mcp_settings,
)
from diary.mcp.server import build_app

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
    """Send requests to the app the container runs, the way Caddy forwards them."""
    app = build_app(mcp_settings)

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
    answers = requests(replace(mcp_settings, rate_limit_per_minute=2),
                       initialize(None), initialize(None), initialize(None))
    assert [answer.status_code for answer in answers] == [401, 401, 429]


REGISTRATION = {"redirect_uris": ["https://claude.ai/api/mcp/auth_callback"],
                "client_name": "someone", "token_endpoint_auth_method": "none",
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"]}


def register(address: str):
    async def call(client):
        return await client.post("/register", json=REGISTRATION,
                                 headers={"Host": HOST, "X-Forwarded-For": address})
    return call


def test_client_registrations_are_limited_per_address(mcp_settings):
    # Each registration is a file that is kept, so a stranger cannot fill the disk.
    answers = requests(mcp_settings, *[register("203.0.113.5")] * (REGISTRATIONS_PER_HOUR + 1),
                       register("203.0.113.6"))
    codes = [answer.status_code for answer in answers]
    assert codes[:REGISTRATIONS_PER_HOUR] == [201] * REGISTRATIONS_PER_HOUR
    assert codes[REGISTRATIONS_PER_HOUR] == 429
    assert codes[-1] == 201


def test_client_registrations_from_many_addresses_are_capped_in_all(mcp_settings):
    # Registrations never expire, so many addresses must not add up without end.
    calls = [register(f"198.51.100.{n}") for n in range(REGISTRATIONS_PER_HOUR_IN_ALL + 1)]
    codes = [answer.status_code for answer in requests(mcp_settings, *calls)]
    assert codes[:-1] == [201] * REGISTRATIONS_PER_HOUR_IN_ALL
    assert codes[-1] == 429


@pytest.mark.parametrize("client_id", [
    "https://claude.ai/oauth/mcp-oauth-client-metadata",
    "https://claude.com/oauth/mcp-oauth-client-metadata",
    "https://api.claude.ai/clients/claude-code.json",
])
def test_claude_client_ids_are_accepted(client_id):
    assert is_claude_client_id(client_id)


@pytest.mark.parametrize("client_id", [
    "https://attacker.example/anything",
    "http://claude.ai/oauth/metadata",
    "https://claude.ai.attacker.example/x",
    "https://attackerclaude.ai/x",
    "https://claude.ai@attacker.example/x",
    "https://attacker.example\\@claude.ai/x",
    "https://claude.ai:8443/x",
    "https://claude.ai:bad/x",
    "https://claude.ai/x y",
])
def test_other_client_id_urls_are_refused(client_id):
    assert not is_claude_client_id(client_id)


def test_a_client_id_url_elsewhere_is_never_fetched(mcp_settings, monkeypatch):
    provider = build_auth(mcp_settings)
    fetched = []

    async def fake_get_client(client_id):
        fetched.append(client_id)
        return None
    monkeypatch.setattr(provider._cimd_manager, "get_client", fake_get_client)
    assert asyncio.run(provider.get_client("https://attacker.example/anything")) is None
    assert fetched == []
    asyncio.run(provider.get_client("https://claude.ai/oauth/mcp-oauth-client-metadata"))
    assert fetched == ["https://claude.ai/oauth/mcp-oauth-client-metadata"]


def test_expired_sign_in_state_is_removed_from_disk(mcp_settings):
    provider = build_auth(mcp_settings)
    folder = mcp_settings.state_dir / "oauth"

    def files():
        return [path for path in folder.rglob("*") if path.is_file()]

    async def go():
        await provider._client_storage.put(key="old", value={"a": 1}, collection="test",
                                           ttl=0.05)
        await provider._client_storage.put(key="kept", value={"a": 2}, collection="test")
        before = len(files())
        time.sleep(0.1)
        provider._maybe_cull_expired_state()  # FastMCP calls this on its sign-in paths
        assert provider._cull_task is not None
        await provider._cull_task
        return before, len(files())
    before, after = asyncio.run(go())
    assert after == before - 1


def test_a_fastmcp_without_the_state_cleanup_stops_the_server(mcp_settings, monkeypatch):
    from fastmcp.server.auth.oauth_proxy.proxy import OAuthProxy
    monkeypatch.delattr(OAuthProxy, "_maybe_cull_expired_state")
    with pytest.raises(RuntimeError, match="no state cleanup"):
        build_auth(mcp_settings)
