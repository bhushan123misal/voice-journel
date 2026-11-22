"""Speech to text. The worker depends only on the small Transcriber interface."""

from __future__ import annotations

from collections.abc import Callable, Iterable
from pathlib import Path
from typing import Protocol

from diary.core.settings import Settings


class StopRequested(Exception):
    """Raised by a transcriber, between segments, when the worker has been told to stop."""


class Transcriber(Protocol):
    name: str

    def transcribe(self, audio: Path, should_stop: Callable[[], bool]) -> str: ...


def collect_text(segments: Iterable, should_stop: Callable[[], bool]) -> str:
    """Join the segments' text, checking for a stop request after each one.

    A stop ends the work early, but a transcript whose last segment is already decoded
    is always returned. To find out whether anything is left, it reads one more segment,
    so a stop can take up to one extra segment of work.
    """
    texts = []
    iterator = iter(segments)
    for segment in iterator:  # the decoding happens as the segments are read
        texts.append(segment.text.strip())
        if should_stop():
            following = next(iterator, None)
            if following is None:
                break
            raise StopRequested
    return " ".join(texts).strip()


def model_source(settings: Settings) -> str:
    """The local folder of the configured model. The worker never downloads one."""
    if settings.model_dir is None:
        raise RuntimeError(
            "WHISPER_MODEL_DIR is not set. Download the model with "
            "`python -m diary.worker.fetch_model <folder> small.en` and point "
            "WHISPER_MODEL_DIR at that folder."
        )
    folder = settings.model_dir / settings.whisper_model
    if not folder.is_dir():
        raise RuntimeError(
            f"No model folder at {folder}. Download it with "
            f"`python -m diary.worker.fetch_model {settings.model_dir} {settings.whisper_model}`."
        )
    return str(folder)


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
            local_files_only=True,
        )

    def transcribe(self, audio: Path, should_stop: Callable[[], bool]) -> str:
        segments, _info = self._model.transcribe(
            str(audio),
            language="en",
            vad_filter=True,
            condition_on_previous_text=False,
        )
        return collect_text(segments, should_stop)
