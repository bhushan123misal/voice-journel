# syntax=docker/dockerfile:1
# The MCP server (SPEC section 2.3). It sees only /data/db, read-only, and keeps its
# sign-in state in its own volume at /state.

FROM python:3.12-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra mcp --no-install-project
COPY diary ./diary
# uv would reuse its cached build of the project until pyproject.toml changes, and ship
# old code. --reinstall-package rebuilds it from the source just copied.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra mcp --no-editable --reinstall-package diary

FROM python:3.12-slim-trixie
RUN useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin diary \
    && install -d -o diary -g diary /state
COPY --from=build /app/.venv /app/.venv
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DIARY_DATA_DIR=/data MCP_STATE_DIR=/state FASTMCP_HOME=/state/fastmcp
USER diary
EXPOSE 8001
CMD ["uvicorn", "diary.mcp.main:app", "--host", "0.0.0.0", "--port", "8001", \
     "--no-server-header"]
