import sys
from pathlib import Path

# Make the 'gui' directory importable so tests can do `import app...`.
_GUI_DIR = Path(__file__).resolve().parents[1] / "gui"
if str(_GUI_DIR) not in sys.path:
    sys.path.insert(0, str(_GUI_DIR))
