"""Speech to text. The worker depends only on the small Transcriber interface."""

from __future__ import annotations

from pathlib import Path
from typing import Protocol

from diary.core.settings import Settings


class Transcriber(Protocol):
    name: str

    def transcribe(self, audio: Path) -> str: ...


def model_source(settings: Settings) -> str:
    """Where to load the model from: a local folder if one is configured."""
    if settings.model_dir is not None:
        return str(settings.model_dir / settings.whisper_model)
    return settings.whisper_model


class WhisperTranscriber:
    """faster-whisper on CPU, 8-bit, English, with the voice filter on."""

    def __init__(self, settings: Settings) -> None:
        from faster_whisper import WhisperModel  # heavy import, only the worker needs it

        self.name = settings.whisper_model
        self._model = WhisperModel(
            model_source(settings),
            device="cpu",
            compute_type="int8",
            cpu_threads=settings.cpu_threads,
        )

    def transcribe(self, audio: Path) -> str:
        segments, _info = self._model.transcribe(
            str(audio),
            language="en",
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return " ".join(segment.text.strip() for segment in segments).strip()
