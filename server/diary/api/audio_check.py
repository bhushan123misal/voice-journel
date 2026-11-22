"""Check that an uploaded file really decodes as audio."""

from __future__ import annotations

from pathlib import Path

import av


class InvalidAudio(Exception):
    pass


def check_decodes_as_audio(path: Path) -> None:
    """Raise InvalidAudio unless the file has an audio stream with at least one frame."""
    try:
        with av.open(str(path)) as container:
            stream = next((s for s in container.streams if s.type == "audio"), None)
            if stream is None:
                raise InvalidAudio("the file has no audio stream")
            for _frame in container.decode(stream):
                return
            raise InvalidAudio("the audio stream has no frames")
    except InvalidAudio:
        raise
    except Exception as error:  # PyAV raises many error types for broken input
        # PyAV's message names the temporary file, so it is not passed on.
        raise InvalidAudio("the file does not decode as audio") from error
