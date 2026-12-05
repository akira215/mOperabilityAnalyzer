"""Launcher: run `python gui/main.py` from the repository root."""
import sys
from pathlib import Path

# Make `app` importable regardless of the current working directory.
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.main import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
