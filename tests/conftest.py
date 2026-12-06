import sys
from pathlib import Path

import pytest

# Make the 'gui' directory importable so tests can do `import app...`.
_GUI_DIR = Path(__file__).resolve().parents[1] / "gui"
if str(_GUI_DIR) not in sys.path:
    sys.path.insert(0, str(_GUI_DIR))


@pytest.fixture(autouse=True)
def remembered_state(tmp_path, monkeypatch):
    """Point the profile at the test's own folder.

    The window remembers its geometry, the last folder of each file dialog and
    the heat map palette in ``preferences.json`` under the user's configuration
    folder (``app.preferences``). Every test gets an empty one of its own, so a
    developer's preferences never change what a test sees and no test writes to
    the real profile.
    """
    folder = tmp_path / "profile"
    monkeypatch.setenv("MARINE_CONFIG_DIR", str(folder))
    return folder
