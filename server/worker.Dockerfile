# syntax=docker/dockerfile:1
# The transcription worker (SPEC section 2.3). It runs with no network, so both models
# are downloaded here, at build time, and loaded from /models when it runs.

FROM python:3.12-slim-trixie AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.9 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock .python-version ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra worker --no-install-project
# Before the code is copied, so a code change does not download the models again.
COPY diary/worker/fetch_model.py /tmp/fetch_model.py
RUN /app/.venv/bin/python /tmp/fetch_model.py /models small.en base.en \
    && rm -rf /models/*/.cache
COPY diary ./diary
# uv would reuse its cached build of the project until pyproject.toml changes, and ship
# old code. --reinstall-package rebuilds it from the source just copied.
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --extra worker --no-editable --reinstall-package diary

FROM python:3.12-slim-trixie
# Same uid as the API: both write to the data folder.
RUN useradd --uid 1000 --user-group --no-create-home --shell /usr/sbin/nologin diary
COPY --from=build /app/.venv /app/.venv
COPY --from=build /models /models
ENV PATH=/app/.venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    DIARY_DATA_DIR=/data WHISPER_MODEL_DIR=/models HF_HUB_OFFLINE=1
USER diary
CMD ["python", "-m", "diary.worker.main"]
