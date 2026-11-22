"""Entry point for uvicorn: `uvicorn diary.api.main:app`."""

from diary.api.app import create_app

app = create_app()
