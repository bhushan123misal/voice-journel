"""Sign-in for the MCP server: GitHub OAuth through FastMCP, limited to one account.

SPEC sections 4.4 and 6. FastMCP has no allow-list, so any GitHub account can finish
the sign-in. Step 9 of section 4.4 is the check below: on every request, the GitHub
account behind the token must have the user ID ALLOWED_GITHUB_USER_ID.
"""

from __future__ import annotations

import hmac
import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlparse

from cryptography.fernet import Fernet
from fastmcp.server.auth.auth import AccessToken
from fastmcp.server.auth.jwt_issuer import derive_jwt_key
from fastmcp.server.auth.providers.github import GitHubProvider
from key_value.aio.stores.filetree import (
    FileTreeStore,
    FileTreeV1CollectionSanitizationStrategy,
    FileTreeV1KeySanitizationStrategy,
)
from key_value.aio.wrappers.encryption import FernetEncryptionWrapper

log = logging.getLogger("diary.mcp")

# Where the sign-in may send the browser back to: Claude's apps, and Claude Code on
# the laptop (SPEC 4.4, step 7).
CLIENT_REDIRECTS = [
    "https://claude.ai/api/mcp/auth_callback",
    "https://claude.com/api/mcp/auth_callback",
    "http://localhost:*",
    "http://127.0.0.1:*",
]
# Claude names itself with a client ID that is a URL on claude.ai (SPEC 4.4, step 3),
# which the MCP server fetches. Any other URL is refused before anything is fetched, so
# nobody can make the server request addresses of their choice (SPEC 6: its only
# outbound connections are GitHub and Claude).
CLIENT_ID_HOSTS = ("claude.ai", "claude.com")
_HOST_NAME = re.compile(r"[a-z0-9.-]+")
# Open client registration writes a record that never expires. Claude uses its URL
# client ID instead, so a few registrations an hour per address are plenty, and a cap
# for everyone together keeps many addresses from adding up: at most about 1,200 small
# files a day.
REGISTRATIONS_PER_HOUR = 10
REGISTRATIONS_PER_HOUR_IN_ALL = 50
# Enough to read the account's user ID. FastMCP's default, "user", could also change
# the profile.
GITHUB_SCOPES = ["read:user"]
# How long a confirmed GitHub account is trusted before GitHub is asked again.
ACCOUNT_CHECK_SECONDS = 300
MIN_KEY_CHARS = 32


@dataclass(frozen=True)
class McpSettings:
    data_dir: Path
    state_dir: Path
    base_url: str
    allowed_github_user_id: str
    github_client_id: str
    github_client_secret: str
    jwt_signing_key: str
    storage_encryption_key: str
    rate_limit_per_minute: int = 120

    @property
    def db_path(self) -> Path:
        return self.data_dir / "db" / "notes.db"

    @property
    def host(self) -> str:
        return urlparse(self.base_url).hostname or ""


def load_mcp_settings(env: Mapping[str, str] | None = None) -> McpSettings:
    """Reads the MCP container's own env file. Refuses to start with anything missing."""
    env = os.environ if env is None else env
    names = ["MCP_BASE_URL", "ALLOWED_GITHUB_USER_ID", "GITHUB_CLIENT_ID",
             "GITHUB_CLIENT_SECRET", "JWT_SIGNING_KEY", "STORAGE_ENCRYPTION_KEY"]
    missing = [name for name in names if not env.get(name)]
    if missing:
        raise RuntimeError(f"Set {', '.join(missing)} in mcp.env.")
    if not env["ALLOWED_GITHUB_USER_ID"].isdigit():
        raise RuntimeError("ALLOWED_GITHUB_USER_ID must be the numeric GitHub user ID.")
    for name in ("JWT_SIGNING_KEY", "STORAGE_ENCRYPTION_KEY"):
        if len(env[name]) < MIN_KEY_CHARS:
            raise RuntimeError(f"{name} must be a random value of at least 32 characters.")
    if env["JWT_SIGNING_KEY"] == env["STORAGE_ENCRYPTION_KEY"]:
        raise RuntimeError("JWT_SIGNING_KEY and STORAGE_ENCRYPTION_KEY must differ.")
    per_minute = int(env.get("RATE_LIMIT_PER_MINUTE", "120"))
    if per_minute < 1:
        raise RuntimeError("RATE_LIMIT_PER_MINUTE must be at least 1")
    base_url = env["MCP_BASE_URL"].rstrip("/")
    if urlparse(base_url).scheme != "https":
        raise RuntimeError("MCP_BASE_URL must start with https://")
    return McpSettings(
        data_dir=Path(env.get("DIARY_DATA_DIR", "/data")),
        state_dir=Path(env.get("MCP_STATE_DIR", "/state")),
        base_url=base_url,
        allowed_github_user_id=env["ALLOWED_GITHUB_USER_ID"],
        github_client_id=env["GITHUB_CLIENT_ID"],
        github_client_secret=env["GITHUB_CLIENT_SECRET"],
        jwt_signing_key=env["JWT_SIGNING_KEY"],
        storage_encryption_key=env["STORAGE_ENCRYPTION_KEY"],
        rate_limit_per_minute=per_minute,
    )


def is_claude_client_id(client_id: str) -> bool:
    """A URL client ID on claude.ai or claude.com, written plainly: https, no user part,
    no backslash, the normal port."""
    if "\\" in client_id or any(ch.isspace() for ch in client_id):
        return False
    parsed = urlparse(client_id)
    host = parsed.hostname or ""
    try:
        port = parsed.port
    except ValueError:
        return False
    if parsed.scheme != "https" or "@" in parsed.netloc or port not in (None, 443):
        return False
    if not _HOST_NAME.fullmatch(host):
        return False
    return any(host == name or host.endswith("." + name) for name in CLIENT_ID_HOSTS)


class OneAccountGitHubProvider(GitHubProvider):
    """GitHubProvider that refuses every token not belonging to one GitHub account."""

    def __init__(self, *, allowed_user_id: str, state_files: FileTreeStore | None = None,
                 **kwargs) -> None:
        super().__init__(**kwargs)
        self._allowed_user_id = allowed_user_id
        if state_files is not None:
            # FastMCP removes expired sign-in state (unfinished sign-ins, old tokens) at
            # most hourly, but only from a store it made itself. Ours is handed to that
            # same cleanup, so the state folder cannot fill the disk. That cleanup is
            # FastMCP's own code, so a FastMCP that no longer has it stops the server
            # here instead of letting the folder grow unnoticed.
            if not (hasattr(self, "_default_file_store")
                    and callable(getattr(self, "_maybe_cull_expired_state", None))):
                raise RuntimeError("This FastMCP has no state cleanup to hand the store "
                                   "to. Check diary/mcp/auth.py before upgrading.")
            self._default_file_store = state_files

    async def get_client(self, client_id: str):  # type: ignore[override]
        if "://" in client_id and not is_claude_client_id(client_id):
            log.warning("refused the client ID %r", client_id[:200])
            return None
        return await super().get_client(client_id)

    async def load_access_token(self, token: str) -> AccessToken | None:  # type: ignore[override]
        access = await super().load_access_token(token)
        if access is None:
            return None
        user_id = str(access.claims.get("sub") or access.subject or "")
        if not hmac.compare_digest(user_id.encode(), self._allowed_user_id.encode()):
            log.warning("refused a request from GitHub user id %s", user_id or "(none)")
            return None
        return access


def sign_in_files(settings: McpSettings) -> FileTreeStore:
    """FastMCP's sign-in state, on the MCP container's private volume.

    It keeps the tokens FastMCP has issued and GitHub's token, so a restart does not
    make Claude sign in again (implementation plan, step 2.3).
    """
    folder = settings.state_dir / "oauth"
    folder.mkdir(parents=True, exist_ok=True)
    return FileTreeStore(
        data_directory=folder,
        key_sanitization_strategy=FileTreeV1KeySanitizationStrategy(folder),
        collection_sanitization_strategy=FileTreeV1CollectionSanitizationStrategy(folder),
    )


def sign_in_store(settings: McpSettings, files: FileTreeStore) -> FernetEncryptionWrapper:
    """The same files, encrypted with STORAGE_ENCRYPTION_KEY."""
    key = derive_jwt_key(high_entropy_material=settings.storage_encryption_key,
                         salt="diary-mcp-sign-in-store")
    return FernetEncryptionWrapper(key_value=files, fernet=Fernet(key=key),
                                   raise_on_decryption_error=False)


def build_auth(settings: McpSettings) -> OneAccountGitHubProvider:
    files = sign_in_files(settings)
    return OneAccountGitHubProvider(
        allowed_user_id=settings.allowed_github_user_id,
        state_files=files,
        client_id=settings.github_client_id,
        client_secret=settings.github_client_secret,
        base_url=settings.base_url,
        required_scopes=GITHUB_SCOPES,
        cache_ttl_seconds=ACCOUNT_CHECK_SECONDS,
        allowed_client_redirect_uris=CLIENT_REDIRECTS,
        client_storage=sign_in_store(settings, files),
        jwt_signing_key=settings.jwt_signing_key,
        require_authorization_consent=True,
    )
