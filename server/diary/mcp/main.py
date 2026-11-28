"""Entry point for uvicorn: `uvicorn diary.mcp.main:app --host 0.0.0.0 --port 8001`."""

from diary.mcp.auth import load_mcp_settings
from diary.mcp.server import build_app

app = build_app(load_mcp_settings())
