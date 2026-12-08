# Application icons

All files here are **generated** from `../marine_operability.png` (the 512 x 512
master artwork) by:

```bash
python tools/build_icons.py
```

Edit the master (or replace it with a larger square PNG) and re-run the script;
never edit the files below by hand.

| Path | Used for |
| --- | --- |
| `png/app-<size>.png` | Loaded at runtime by `gui/app/resources.py::app_icon()` for the window icon, the task bar / Dock icon and high-DPI screens (sizes 16, 20, 24, 32, 40, 48, 64, 128, 256, 512). |
| `app.ico` | Windows: `pyinstaller --icon`, executable icon, shortcut / pinned task bar entry. Entries 16 ... 256 px. |
| `app.icns` | macOS: `.app` bundle icon (`Info.plist` -> `CFBundleIconFile`). Entries 16 ... 1024 px including the `@2x` Retina variants, framed on Apple's 824/1024 grid. |
| `macos/app.iconset/` | The same images for `iconutil -c icns app.iconset`, to rebuild `app.icns` natively on macOS. |
| `linux/marine-operability.desktop` | Linux desktop entry: application menu, task bar and window association. |

## Linux installation

```bash
# Icons (hicolor theme) and the desktop entry, for the current user
for size in 16 24 32 48 64 128 256 512; do
    install -Dm644 res/icons/png/app-$size.png \
        ~/.local/share/icons/hicolor/${size}x${size}/apps/marine-operability.png
done
install -Dm644 res/icons/linux/marine-operability.desktop \
    ~/.local/share/applications/marine-operability.desktop
gtk-update-icon-cache -f -t ~/.local/share/icons/hicolor 2>/dev/null || true
```

`Exec=marine-operability` requires a launcher with that name on `PATH`, e.g.
`~/.local/bin/marine-operability`:

```bash
#!/bin/sh
exec python3 /path/to/mOperabilityAnalyzer/gui/main.py "$@"
```

`install_app_icon()` calls `QGuiApplication.setDesktopFileName("marine-operability")`,
which is what lets the task bar match the window to the desktop entry
(`StartupWMClass`).

## Windows notes

A packaged executable carries `app.ico` itself, so the task bar shows it. An
*explicit* AppUserModelID is what makes the task bar show our icon instead of the
host's: a source run sets it (otherwise `python.exe`'s icon would win), an installed
build pairs it with the installer's shortcut (the installer writes an `HKCU` marker
that `resources.py` reads), and only a portable `.zip` skips it and relies on the
executable's embedded icon. Package with
`pyinstaller --icon res/icons/app.ico --add-data "res;res" gui/main.py`.

## macOS notes

Bundle the app and point `CFBundleIconFile` at `app.icns`; a `python gui/main.py`
run shows Python's icon unless PyObjC is installed (then `resources.py` sets the
Dock image itself). Package with
`pyinstaller --icon res/icons/app.icns --add-data "res:res" --windowed gui/main.py`.
