#!/bin/sh
# Build the release artifact of this machine (Linux or macOS).
#
#     ./packaging/build_unix.sh
#     ./packaging/build_unix.sh --version 0.1.0
#     ./packaging/build_unix.sh --onefile --no-build-core
#
# It creates a virtual environment in .venv, installs the GUI requirements plus
# PyInstaller, and hands over to packaging/make_release.py, which builds the C++
# core with CMake, freezes the GUI, runs the bundle's --selftest and writes
# releases/v<version>/<platform>/MarineOperability-<version>-<platform>-<arch>.
#
# A C++ compiler, CMake and Ninja (or Make) have to be installed first:
#   Debian/Ubuntu  sudo apt install build-essential cmake ninja-build python3-venv
#   Fedora         sudo dnf install gcc-c++ cmake ninja-build python3
#   macOS          xcode-select --install; brew install cmake ninja
set -eu

HERE=$(cd -- "$(dirname -- "$0")" && pwd)
ROOT=$(dirname -- "$HERE")
cd "$ROOT"

PYTHON=${PYTHON:-python3}
if ! command -v "$PYTHON" >/dev/null 2>&1; then
    echo "build_unix.sh: no python3 on PATH (set PYTHON=/path/to/python3)" >&2
    exit 1
fi
for tool in cmake; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "build_unix.sh: $tool is missing - see the header of this script" >&2
        exit 1
    fi
done

VENV=$ROOT/.venv
if [ ! -x "$VENV/bin/python" ]; then
    echo "creating $VENV"
    "$PYTHON" -m venv "$VENV"
fi

echo "installing the build requirements into .venv"
"$VENV/bin/python" -m pip install --upgrade pip --quiet
"$VENV/bin/python" -m pip install --quiet -r gui/requirements.txt pyinstaller

exec "$VENV/bin/python" packaging/make_release.py "$@"
