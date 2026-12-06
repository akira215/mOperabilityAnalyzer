# Active Context

## Current Work Focus

**A Help menu after Settings: the application about itself.** `&Help` closes the bar
(`&File`, `&Meteocean data`, `&Activities`, `&Simulation`, `&Settings`, `&Help`):
*About* (`views/about_dialog.py` - name, `__version__`, `Author: Akira Corp.`, icon, the purpose in
six paragraphs),
*Licence* (`views/licence_dialog.py` - the shipped `LICENSE`, read-only, with a message when
the file is missing), *GitHub repository* and *Check for updates* (the latest release page)
through `_open_url` -> `QDesktopServices`.
**421 tests green** (`python -m pytest tests -q`, ~6 s; the process sometimes exits
0xC0000005 *after* "421 passed" - pre-existing Qt/core teardown).

## Last Session - the Help menu

- *(follow-up, user request)* **About** carries a third identity line, `Author: Akira Corp.`
  (`about_dialog.AUTHOR`, under the name and `Version 0.1.0`); **Licence** no longer shows
  "Shown from <path>" - the path line is kept but hidden unless the file is missing, where its
  "Searched for LICENSE ..." hint is the useful part (`path_label.setVisible(not licence_text)`).
- `resources.py`: `REPOSITORY_URL`, `LATEST_RELEASE_URL`, `LICENCE_FILE` and `licence_path()`
  -> `_licence_candidates()` (`MARINE_LICENSE_FILE`, `_MEIPASS`, four ancestors of
  `sys.executable`, three of `resources.py`, cwd); `None` when nothing is found.
- `views/about_dialog.py` (new): `PURPOSE_PARAGRAPHS` (6) / `purpose_summary()`, `AboutDialog`
  - icon + bold name + `Version 0.1.0` over a read-only frameless `QTextBrowser`, `Close`.
- `views/licence_dialog.py` (new): `LicenceDialog` reads the file (UTF-8, `errors="replace"`),
  monospace `QPlainTextEdit` with `NoWrap`, a path label shown only when the file is missing.
- `views/main_window.py`: module-level `_open_url()` (the Qt static cannot be patched),
  `&Help` after `&Settings`, `show_about` / `show_licence` (build -> `exec` -> `deleteLater`),
  `open_repository` / `check_for_updates` -> `_open_link(url, what)` + status bar sentence.
- Tests (411 -> 421): `test_gui_smoke.py` +6 (menu list and status tips, About text under
  150 lines, Licence text equals the file, missing file, both dialogs over the window, the two
  links and the refusal) and the three menu-list assertions now end with `&Help`;
  `test_resources.py` +4 (checkout licence, `MARINE_LICENSE_FILE`, missing -> `None`, the URLs).
- README: the workflow line and the *Tests* menu paragraph. `LICENSE` already travels beside
  the bundle (`make_release.py`), so no packaging change was needed.

## Active Decisions

- **The Help items are about the application, never the work**: nothing there reads a record,
  a plan or a run, so all four stay enabled; *Check for updates* opens `/releases/latest`
  instead of asking a server (the user compares it with *About*), and a link that cannot open
  is a status-bar sentence, not a message box.
- **The licence is the file, not a copy in the source**: `licence_path()` finds it at the
  checkout root or beside the packaged bundle, and a build without it says so instead of
  showing an empty box.
- **The version shown is `app.__version__`** (`0.1.0`, what `--version` prints);
  `resources.APP_VERSION = "1.0"` is the separate `.mopr` format stamp - left alone, still
  drifted from it.
- *(kept)* The heat map palette is session state applied on *OK* only, pushed to both views by
  `MainWindow`, never written to a `.mopr`; the table on screen is never thrown away by an
  input change; a menu item that did something brings its tab forward, a cancelled one does
  not; the settings are the tab's state, not a saved document.

## Blockers / Known Limits

- **No arm64 macOS build** - the arm64 images refuse this repository (see `progress.md`);
  the `.app` is also unsigned and un-notarised, so first start needs right-click ->
  Open or `xattr -dr com.apple.quarantine`.
- **Linux needs a Python with a shared libpython** - Debian's `/usr/bin/python3` fails
  with *"Python shared library ('libpython3.13.so.1.0') was not found"*; `uv python install 3.12`
  (or `pyenv --enable-shared`) is the workaround, documented in `packaging/README.md`.
- **The macOS `.app` has never been launched** - CI only proves it built and that its
  `--selftest` passed.

## Next Steps

1. Launch the macOS `.app` on real hardware once one is available (the only unverified
   platform behaviour).
2. Module E type 2 (`roadmap.md` §2, figure 6.11) - unchanged, see `progress.md`.
