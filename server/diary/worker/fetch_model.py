"""Download Whisper models into a folder, so the worker never downloads at run time.

Usage: python -m diary.worker.fetch_model <folder> small.en [base.en ...]
"""

from __future__ import annotations

import sys
from pathlib import Path


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    from faster_whisper import download_model

    folder = Path(argv[0])
    for name in argv[1:]:
        target = folder / name
        target.mkdir(parents=True, exist_ok=True)
        download_model(name, output_dir=str(target))
        print(f"{name} -> {target}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
