"""Entry point for uvicorn: `uvicorn diary.mcp.main:app --host 0.0.0.0 --port 8001`."""

from diary.mcp.auth import build_auth, load_mcp_settings
from diary.mcp.server import build_server

settings = load_mcp_settings()
server = build_server(settings.db_path, auth=build_auth(settings))
# Only requests for mcp.<domain> are served, which blocks DNS rebinding.
app = server.http_app(path="/mcp", host_origin_protection=True,
                      allowed_hosts=[settings.host],
                      allowed_origins=[settings.base_url])
