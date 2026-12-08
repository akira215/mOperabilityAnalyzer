"""Build this platform's release artifact into ``releases/v<version>/``.

    python packaging/make_release.py                  # build and package
    python packaging/make_release.py --no-build-core   # the core is already built
    python packaging/make_release.py --onefile         # a single executable
    python packaging/make_release.py --version 0.1.0   # override the version
    python packaging/make_release.py --installer       # require the Windows installer

PyInstaller cannot cross-compile, so each platform has to be built on its own
machine; everything else is shared. The steps are the same everywhere:

1. build the C++ core with CMake (Release) unless ``--no-build-core`` is given;
2. freeze ``gui/main.py`` with ``packaging/marine_operability.spec`` - the
   ``markov`` library and ``res/`` travel inside the bundle;
3. run the bundle's own ``--selftest`` so a broken artifact is never packaged;
4. stage it with ``LICENSE``, a ``README.txt`` and (on Linux) ``install.sh``,
   then archive it into ``releases/v<version>/<platform>/``;
5. write the SHA-256 of the archive into ``releases/v<version>/SHA256SUMS.txt``,
   *updating* the file rather than overwriting it - a build matrix on three
   operating systems therefore ends up with one checksum list.

On Windows the archive is a *portable* ``.zip`` (``...-win-portable.zip``) and,
when Inno Setup is available, a per-user *installer* (``...-win-installer.exe``)
is compiled from the same staged bundle as well. Elsewhere the archive is a
``.tar.gz`` (it keeps the symlinks inside a macOS ``.app``).
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SPEC = ROOT / "packaging" / "marine_operability.spec"
DIST = ROOT / "dist"
WORK = ROOT / "build" / "pyinstaller"
STAGE = WORK / "stage"
RELEASES = ROOT / "releases"

NAME = "MarineOperability"
APP_TITLE = "Marine Operability Analysis"


# -- what is being built ----------------------------------------------------
def app_version() -> str:
    """The version ``gui/app/__init__.py`` declares."""
    text = (ROOT / "gui" / "app" / "__init__.py").read_text(encoding="utf-8")
    match = re.search(r'__version__\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("gui/app/__init__.py declares no __version__")
    return match.group(1)


def app_user_model_id() -> str:
    """The Windows AppUserModelID ``gui/app/resources.py`` declares.

    Read with the same regex as :func:`app_version`, so the build tooling never
    imports PySide6. The value is handed to Inno Setup as a define, so the
    shortcuts and the HKCU marker agree with what the application sets at
    runtime (``APP_USER_MODEL_ID``).
    """
    text = (ROOT / "gui" / "app" / "resources.py").read_text(encoding="utf-8")
    match = re.search(r'APP_USER_MODEL_ID\s*=\s*"([^"]+)"', text)
    if not match:
        raise SystemExit("gui/app/resources.py declares no APP_USER_MODEL_ID")
    return match.group(1)


def platform_tag() -> str:
    """``windows`` / ``macos`` / ``linux``."""
    if sys.platform.startswith("win"):
        return "windows"
    if sys.platform == "darwin":
        return "macos"
    return "linux"


def arch_tag() -> str:
    """The CPU the artifact runs on, in the words of a download page."""
    machine = platform.machine().lower()
    return {
        "amd64": "x64",
        "x86_64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
        "i386": "x86",
        "i686": "x86",
    }.get(machine, machine or "unknown")


def artifact_name(version: str) -> str:
    """The portable archive's stem.

    Windows reads ``MarineOperability-0.1.0-win-portable`` (a folder to unzip
    and run); the other platforms keep ``...-<platform>-<arch>``.
    """
    if sys.platform.startswith("win"):
        return f"{NAME}-{version}-win-portable"
    return f"{NAME}-{version}-{platform_tag()}-{arch_tag()}"


def installer_name(version: str) -> str:
    """The Windows installer's stem: ``MarineOperability-0.1.0-win-installer``."""
    return f"{NAME}-{version}-win-installer"


def bundle_root() -> Path:
    """The folder (or ``.app``) that is packaged, inside ``dist/``."""
    if sys.platform == "darwin":
        return DIST / f"{NAME}.app"
    return DIST / NAME


def executable_path() -> Path:
    """The bundle's executable, inside ``dist/``."""
    suffix = ".exe" if sys.platform.startswith("win") else ""
    return DIST / NAME / f"{NAME}{suffix}"


# -- 1. the C++ core --------------------------------------------------------
def build_core() -> None:
    """Configure and build the C++ core with CMake (Release).

    The default generator is tried first; when it is unavailable - a Windows
    box without Visual Studio, which is how this repository is developed - the
    configure step is retried with Ninja.
    """
    configure = [
        "cmake", "-S", "core", "-B", "core/build", "-DCMAKE_BUILD_TYPE=Release",
    ]
    compile_ = ["cmake", "--build", "core/build", "--config", "Release"]

    print("[1/4] building the C++ core with CMake")
    done = subprocess.run(configure, cwd=ROOT)
    if done.returncode != 0:
        shutil.rmtree(ROOT / "core" / "build", ignore_errors=True)
        print("      the default generator is unavailable, retrying with Ninja")
        done = subprocess.run(configure + ["-G", "Ninja"], cwd=ROOT)
    if done.returncode != 0:
        raise SystemExit("CMake could not configure the core (see the output above)")
    if subprocess.run(compile_, cwd=ROOT).returncode != 0:
        raise SystemExit("CMake could not build the core (see the output above)")


# -- 2. the frozen bundle ---------------------------------------------------
def run_pyinstaller(version: str, *, onefile: bool) -> None:
    """Freeze the application into ``dist/`` with the spec beside this file."""
    print(f"[2/4] freezing {APP_TITLE} {version} with PyInstaller")
    shutil.rmtree(DIST, ignore_errors=True)
    shutil.rmtree(WORK, ignore_errors=True)
    environment = os.environ.copy()
    environment["MARINE_VERSION"] = version
    environment["MARINE_ONEFILE"] = "1" if onefile else "0"
    command = [
        sys.executable, "-m", "PyInstaller",
        "--noconfirm", "--clean",
        "--distpath", str(DIST),
        "--workpath", str(WORK),
        str(SPEC),
    ]
    if subprocess.run(command, cwd=ROOT, env=environment).returncode != 0:
        raise SystemExit("PyInstaller failed (see the output above)")


# -- 3. the bundle answers for itself ---------------------------------------
def selftest(executable: Path) -> None:
    """Run ``--selftest`` on the frozen build.

    The artwork and the core have to be inside the bundle, and this is the same
    command a user (or the release workflow) can run anywhere.
    """
    print("[3/4] asking the bundle: --selftest")
    if not executable.is_file():
        raise SystemExit(f"the build produced no executable at {executable}")
    environment = os.environ.copy()
    # The selftest builds no window, but a stale headless setting is a red herring.
    environment.pop("QT_QPA_PLATFORM", None)
    done = subprocess.run(
        [str(executable), "--selftest"],
        cwd=str(executable.parent),
        env=environment,
        capture_output=True,
        text=True,
        timeout=300,
    )
    for line in f"{done.stdout or ''}{done.stderr or ''}".splitlines():
        print(f"      {line}")
    if done.returncode != 0:
        raise SystemExit(
            f"--selftest failed with exit code {done.returncode}: a bundle that "
            "cannot start is not packaged"
        )


# -- 4. staging and archiving ----------------------------------------------
def _readme_text(version: str) -> str:
    """What a user sees first inside the archive."""
    windows = sys.platform.startswith("win")
    macos = sys.platform == "darwin"

    if windows:
        where = "Double-click MarineOperability.exe in this folder."
        run = "MarineOperability.exe"
        extra = (
            "Nothing is installed and no registry key is written: this folder is\n"
            "the application. Copy it anywhere (for example to\n"
            "%LOCALAPPDATA%\\Programs) and make a shortcut to the .exe.\n"
        )
    elif macos:
        where = "Double-click MarineOperability.app in this folder (or drag it to /Applications)."
        run = "./MarineOperability.app/Contents/MacOS/MarineOperability"
        extra = (
            "The build is not signed or notarised, so the first start is refused\n"
            "with \"cannot be opened because the developer cannot be verified\".\n"
            "Right-click the app and choose Open once, or run\n"
            "  xattr -dr com.apple.quarantine MarineOperability.app\n"
        )
    else:
        where = "Start it with ./MarineOperability/MarineOperability in this folder."
        run = "./MarineOperability/MarineOperability"
        extra = (
            "To put it in the application menu - launcher, icon and desktop entry -\n"
            "run ./install.sh (installs under ~/.local; PREFIX=/usr/local overrides).\n"
        )

    title = f"{APP_TITLE} {version}"
    return f"""{title}
{'=' * len(title)}

This is a self-contained build: Python, Qt, numpy, pandas and the C++ Markov
core are inside it, so nothing has to be installed before starting it.

{where}

Check it without a screen - this is how every release artifact is verified:

    {run} --selftest

It prints the version, where the artwork was found and the version of the C++
core; a non-zero exit code means the bundle cannot run.

{extra}
Project files are interchangeable between builds of the same PROJECT_VERSION
(File > Save project / Open project).

{APP_TITLE} is free software under the GNU General Public License v3 - see
LICENSE. Redistributing this folder means shipping that licence with it.
"""


def stage_bundle(version: str, *, onefile: bool) -> Path:
    """Collect what goes into the archive in ``build/pyinstaller/stage``."""
    print("[4/4] staging, archiving and checksumming")
    shutil.rmtree(STAGE, ignore_errors=True)
    STAGE.mkdir(parents=True)

    if onefile:
        suffix = ".exe" if sys.platform.startswith("win") else ""
        source = DIST / f"{NAME}{suffix}"
    else:
        source = bundle_root()
    if not source.exists():
        raise SystemExit(f"PyInstaller produced nothing at {source}")

    target = STAGE / source.name
    if source.is_dir():
        shutil.copytree(source, target, symlinks=True)
    else:
        shutil.copy2(source, target)

    license_file = ROOT / "LICENSE"
    if license_file.is_file():
        shutil.copy2(license_file, STAGE / "LICENSE")
    (STAGE / "README.txt").write_text(_readme_text(version), encoding="utf-8")
    if not sys.platform.startswith(("win", "darwin")) and not onefile:
        installer = ROOT / "packaging" / "linux" / "install.sh"
        if installer.is_file():
            shutil.copy2(installer, STAGE / "install.sh")
            (STAGE / "install.sh").chmod(0o755)
    return STAGE


def archive(stage: Path, version: str) -> Path:
    """Write the staged folder into ``releases/v<version>/<platform>/``.

    Everything unpacks into one ``MarineOperability-<version>-<platform>-<arch>``
    folder, so a user gets a single folder to move around instead of loose files.
    """
    folder = RELEASES / f"v{version}" / platform_tag()
    folder.mkdir(parents=True, exist_ok=True)
    stem = artifact_name(version)
    items = sorted(stage.rglob("*"))

    if sys.platform.startswith("win"):
        path = folder / f"{stem}.zip"
        with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as bundle:
            for item in items:
                bundle.write(item, f"{stem}/{item.relative_to(stage).as_posix()}")
        return path

    # tar keeps the symlinks inside a macOS .app (frameworks) and the mode of
    # install.sh; gzip keeps the download in the tens of megabytes.
    path = folder / f"{stem}.tar.gz"
    with tarfile.open(path, "w:gz") as bundle:
        for item in items:
            bundle.add(
                item,
                arcname=f"{stem}/{item.relative_to(stage).as_posix()}",
                recursive=False,
            )
    return path


# -- 4b. the Windows installer (Inno Setup) --------------------------------
def installer_script() -> Path:
    """The Inno Setup recipe that turns the staged bundle into an installer."""
    return ROOT / "packaging" / "windows" / "marine_operability.iss"


def find_iscc() -> Path | None:
    """Locate Inno Setup's compiler (``ISCC.exe``), or ``None``.

    ``INNO_SETUP_ISCC`` names it outright; otherwise ``PATH`` is searched and
    then the standard install folders (the GitHub runners put Inno Setup 6 under
    ``Program Files (x86)``). Returning ``None`` lets the caller decide whether
    a missing compiler is fatal or merely skips the installer.
    """
    override = os.environ.get("INNO_SETUP_ISCC")
    if override:
        candidate = Path(override)
        return candidate if candidate.is_file() else None
    for name in ("ISCC", "iscc", "ISCC.exe"):
        found = shutil.which(name)
        if found:
            return Path(found)
    roots = [
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")),
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")),
    ]
    for root in roots:
        candidate = root / "Inno Setup 6" / "ISCC.exe"
        if candidate.is_file():
            return candidate
    for root in roots:
        if root.is_dir():
            for candidate in sorted(root.glob("Inno Setup */ISCC.exe")):
                if candidate.is_file():
                    return candidate
    return None


def build_installer(version: str, stage: Path, release_dir: Path) -> Path | None:
    """Compile the per-user installer from the staged bundle with Inno Setup.

    Returns the ``.exe`` it wrote, or ``None`` when Inno Setup is not installed
    (the portable ``.zip`` still stands, so a local build may go without it).
    ``make_release.py --installer`` turns "not installed" into an error instead.
    """
    iscc = find_iscc()
    if iscc is None:
        return None
    print("[installer] building the per-user Windows installer with Inno Setup")
    stem = installer_name(version)
    command = [
        str(iscc),
        f"/DAppVersion={version}",
        f"/DAppUserModelId={app_user_model_id()}",
        f"/DStageDir={stage}",
        f"/DOutputDir={release_dir}",
        f"/DOutputBaseFilename={stem}",
    ]
    icon = ROOT / "res" / "icons" / "app.ico"
    if icon.is_file():
        command.append(f"/DIconFile={icon}")
    command.append(str(installer_script()))
    if subprocess.run(command, cwd=ROOT).returncode != 0:
        raise SystemExit("Inno Setup failed to build the installer (see the output above)")
    path = release_dir / f"{stem}.exe"
    if not path.is_file():
        raise SystemExit(f"Inno Setup reported success but wrote no installer at {path}")
    return path


# -- 5. the release's own bookkeeping --------------------------------------
def sha256(path: Path) -> str:
    """The SHA-256 of a file, read in blocks so a 300 MB bundle is fine."""
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def write_checksums(release_dir: Path, entry: str, digest: str) -> Path:
    """Add ``entry`` to ``SHA256SUMS.txt``, keeping the other platforms' lines.

    ``sha256sum -c SHA256SUMS.txt`` works from ``releases/v<version>/``; the
    entries keep the ``<platform>/<file>`` form so the file stays unambiguous.
    """
    path = release_dir / "SHA256SUMS.txt"
    lines: dict[str, str] = {}
    if path.is_file():
        for line in path.read_text(encoding="utf-8").splitlines():
            old_digest, _, old_name = line.partition("  ")
            if old_name:
                lines[old_name] = old_digest
    lines[entry] = digest
    path.write_text(
        "".join(f"{lines[name]}  {name}\n" for name in sorted(lines)), encoding="utf-8"
    )
    return path


def write_build_info(release_dir: Path, version: str) -> Path:
    """A short record of what the artifact was built from and with."""
    import numpy
    import pandas
    import PyInstaller
    import PySide6

    lines = [
        f"application   {APP_TITLE} {version}",
        f"built         {datetime.datetime.now().astimezone().isoformat(timespec='seconds')}",
        f"artifact      {artifact_name(version)}",
        f"platform      {platform.platform()}",
        f"python        {platform.python_version()} ({platform.python_implementation()})",
        f"PyInstaller   {PyInstaller.__version__}",
        f"PySide6       {PySide6.__version__}",
        f"numpy         {numpy.__version__}",
        f"pandas        {pandas.__version__}",
    ]
    path = release_dir / f"build-info-{platform_tag()}-{arch_tag()}.txt"
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


# -- the command ------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    """Build, verify and package this platform's artifact. Returns an exit code."""
    parser = argparse.ArgumentParser(
        description=f"Build the {APP_TITLE} release artifact for this platform."
    )
    parser.add_argument(
        "--version",
        help="release version (default: the one gui/app/__init__.py declares)",
    )
    parser.add_argument(
        "--no-build-core",
        action="store_true",
        help="do not run CMake: use the library already in core/build",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help="package one executable instead of a folder (slower to start)",
    )
    parser.add_argument(
        "--skip-selftest",
        action="store_true",
        help="package without asking the bundle whether it works",
    )
    installer_group = parser.add_mutually_exclusive_group()
    installer_group.add_argument(
        "--installer",
        action="store_true",
        help="require the Windows installer (fail if Inno Setup is missing)",
    )
    installer_group.add_argument(
        "--no-installer",
        action="store_true",
        help="do not build the Windows installer",
    )
    options = parser.parse_args(argv)

    version = options.version or app_version()
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        parser.error(f"'{version}' is not a MAJOR.MINOR.PATCH version")

    if not options.no_build_core:
        build_core()
    run_pyinstaller(version, onefile=options.onefile)

    if options.onefile:
        suffix = ".exe" if sys.platform.startswith("win") else ""
        built = DIST / f"{NAME}{suffix}"
    else:
        built = executable_path()
    if not options.skip_selftest:
        selftest(built)

    stage = stage_bundle(version, onefile=options.onefile)
    path = archive(stage, version)
    digest = sha256(path)
    release_dir = path.parent.parent
    checksums = write_checksums(release_dir, f"{path.parent.name}/{path.name}", digest)

    installer = None
    installer_digest = None
    if sys.platform.startswith("win") and not options.onefile:
        if options.no_installer:
            print("      not building the Windows installer (--no-installer)")
        else:
            installer = build_installer(version, stage, path.parent)
            if installer is None:
                message = "Inno Setup (ISCC) was not found - the Windows installer was skipped"
                if options.installer:
                    raise SystemExit(
                        f"{message}\n"
                        "Install Inno Setup 6, or point INNO_SETUP_ISCC at ISCC.exe"
                    )
                print(f"      warning: {message}")
            else:
                installer_digest = sha256(installer)
                checksums = write_checksums(
                    release_dir,
                    f"{installer.parent.name}/{installer.name}",
                    installer_digest,
                )
    elif options.installer:
        if sys.platform.startswith("win"):
            print("      note: --installer packages the folder build; --onefile skips it")
        else:
            print("      note: --installer is Windows only; no installer is built here")

    info = write_build_info(path.parent, version)

    print()
    print(f"{APP_TITLE} {version} - {platform_tag()}-{arch_tag()}")
    print(f"  artifact   {path.relative_to(ROOT)}  ({path.stat().st_size / 2**20:.1f} MB)")
    print(f"  sha256     {digest}")
    if installer is not None:
        print(
            f"  installer  {installer.relative_to(ROOT)}  "
            f"({installer.stat().st_size / 2**20:.1f} MB)"
        )
        print(f"  sha256     {installer_digest}")
    print(f"  checksums  {checksums.relative_to(ROOT)}")
    print(f"  build info {info.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
