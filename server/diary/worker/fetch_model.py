"""Download Whisper models into a folder, so the worker never downloads at run time.

Usage: python -m diary.worker.fetch_model <folder> small.en [base.en]

Each model is pinned to one commit of its Hugging Face repository, so two builds
always ship the same weights. To move to newer weights, change the commit here.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Systran/faster-whisper-<name>, the repositories faster-whisper 1.2 downloads from.
REVISIONS = {
    "small.en": "d1d751a5f8271d482d14ca55d9e2deeebbae577f",
    "base.en": "3d3d5dee26484f91867d81cb899cfcf72b96be6c",
}


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    unknown = [name for name in argv[1:] if name not in REVISIONS]
    if unknown:
        print(f"No pinned commit for {', '.join(unknown)}. Known: {', '.join(REVISIONS)}.")
        return 2
    from faster_whisper import download_model

    folder = Path(argv[0])
    for name in argv[1:]:
        target = folder / name
        target.mkdir(parents=True, exist_ok=True)
        download_model(name, output_dir=str(target), revision=REVISIONS[name])
        print(f"{name} ({REVISIONS[name][:7]}) -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
