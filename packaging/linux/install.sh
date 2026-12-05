#!/bin/sh
# Add the bundled build to the application menu of the current user.
#
#     ./install.sh                 # into ~/.local
#     PREFIX=/usr/local ./install.sh
#
# It links ~/.local/bin/marine-operability at this folder's executable, so the
# desktop entry (res/icons/linux/marine-operability.desktop, Exec=marine-operability)
# finds it, and installs the icons into the hicolor theme. Nothing is copied but
# small data files: the application stays where it was unpacked.
#
# Remove it again with:  rm ~/.local/bin/marine-operability
#                        rm ~/.local/share/applications/marine-operability.desktop
#                        rm ~/.local/share/icons/hicolor/*/apps/marine-operability.png
set -eu

HERE=$(cd -- "$(dirname -- "$0")" && pwd)
BUNDLE="$HERE/MarineOperability"
EXE="$BUNDLE/MarineOperability"
LAUNCHER=marine-operability
PREFIX=${PREFIX:-$HOME/.local}

if [ ! -x "$EXE" ]; then
    echo "install.sh: no executable at $EXE" >&2
    echo "            unpack the archive first and run install.sh from its folder" >&2
    exit 1
fi

# The artwork travels inside the bundle; PyInstaller 6 keeps it in _internal/.
ICONS=
for candidate in "$BUNDLE/_internal/res/icons" "$BUNDLE/res/icons"; do
    if [ -d "$candidate/png" ]; then
        ICONS=$candidate
        break
    fi
done
if [ -z "$ICONS" ]; then
    echo "install.sh: the icons are missing from the bundle (looked in $BUNDLE)" >&2
    exit 1
fi

echo "installing the launcher   $PREFIX/bin/$LAUNCHER"
install -d "$PREFIX/bin"
ln -sf "$EXE" "$PREFIX/bin/$LAUNCHER"

echo "installing the icons      $PREFIX/share/icons/hicolor"
for size in 16 24 32 48 64 128 256 512; do
    if [ -f "$ICONS/png/app-$size.png" ]; then
        install -Dm644 "$ICONS/png/app-$size.png" \
            "$PREFIX/share/icons/hicolor/${size}x${size}/apps/$LAUNCHER.png"
    fi
done

echo "installing the menu entry $PREFIX/share/applications/$LAUNCHER.desktop"
install -Dm644 "$ICONS/linux/$LAUNCHER.desktop" \
    "$PREFIX/share/applications/$LAUNCHER.desktop"

# Both are optional: they only refresh a cache.
command -v update-desktop-database >/dev/null 2>&1 &&
    update-desktop-database "$PREFIX/share/applications" >/dev/null 2>&1 || true
command -v gtk-update-icon-cache >/dev/null 2>&1 &&
    gtk-update-icon-cache -f -t "$PREFIX/share/icons/hicolor" >/dev/null 2>&1 || true

case ":$PATH:" in
    *":$PREFIX/bin:"*) ;;
    *)
        echo
        echo "note: $PREFIX/bin is not on PATH, so 'marine-operability' needs"
        echo "      the full path or a new login session."
        ;;
esac

echo
echo "done - start it from the application menu or with: $LAUNCHER"
