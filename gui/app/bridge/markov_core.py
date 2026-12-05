"""ctypes bridge to the cross-platform linked-Markov core library.

The C++ core (``core/``) implements the linked Markov-chain model - one chain
per operation plus the influence a finished operation has on the ones that
follow it - behind a plain C ABI (``markov.h``). This module locates that
library on Windows / Linux / macOS and marshals NumPy arrays to and from it.

A sequence is *prepared* once - the estimator counts every chain, every
cross-transition, every coupled pair's joint chain and every influence-period
distribution - and then *run* as often as needed, once per start date. One run
costs milliseconds, so the tab can offer the whole year of start dates without a
progress bar.

Every core call returns a status code; :func:`_checked` turns a negative one
into a :class:`MarkovCoreError` naming the problem.
"""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path

import numpy as np

#: One entry per calendar month; index 0 = January, as in the core.
N_MONTHS = 12

#: Size of the ``report`` array every call fills (0 = elapsed ms, see markov.h).
N_REPORT = 8

#: What the negative status codes of ``markov.h`` mean, in the caller's words.
_ERRORS = {
    -1: "the core rejected an argument (a count, a probability or a month)",
    -2: "the core ran out of memory",
    -3: "the operations do not form a sequence (their links make a cycle)",
    -4: "the model handle is null or was already freed",
    -5: (
        "a coupled pair cannot be modelled from this record: the two operations "
        "were never workable at the same timestep"
    ),
    -6: (
        "the core cannot express this coupling: a pair chained to a second "
        "coupling, or a pair member that does not run in one go"
    ),
}


class MarkovCoreError(RuntimeError):
    """Raised when the core library cannot be located, loaded, or used."""


def _library_names() -> list[str]:
    if sys.platform.startswith("win"):
        return ["markov.dll", "libmarkov.dll"]
    if sys.platform == "darwin":
        return ["libmarkov.dylib", "markov.dylib"]
    return ["libmarkov.so", "markov.so"]


def _search_dirs() -> list[Path]:
    repo_root = Path(__file__).resolve().parents[3]
    dirs: list[Path] = []

    override = os.environ.get("MARKOV_CORE_DIR")
    if override:
        dirs.append(Path(override))

    # A packaged build (PyInstaller) keeps the library beside the frozen
    # modules in ``sys._MEIPASS`` - the bundle's contents folder for an onedir
    # build, the unpack folder for a onefile one - and, on a onefile build, the
    # executable's own directory is where a user drops a replacement library.
    bundle = getattr(sys, "_MEIPASS", None)
    if bundle:
        dirs.extend([Path(bundle), Path(bundle) / "core"])
    if getattr(sys, "frozen", False):
        dirs.append(Path(sys.executable).resolve().parent)

    dirs.extend(
        [
            repo_root / "core" / "build" / "Release",
            repo_root / "core" / "build" / "Debug",
            repo_root / "core" / "build",
            repo_root / "core",
            repo_root,
        ]
    )
    return dirs


def library_candidates() -> list[Path]:
    """All paths that ``locate_library`` will probe, in priority order."""
    return [d / name for d in _search_dirs() for name in _library_names()]


def locate_library(explicit: str | Path | None = None) -> Path:
    """Return the path to the core library, or raise :class:`MarkovCoreError`."""
    if explicit is not None:
        path = Path(explicit)
        if not path.is_file():
            raise MarkovCoreError(f"Markov core library not found at: {path}")
        return path

    candidates = library_candidates()
    for candidate in candidates:
        if candidate.is_file():
            return candidate

    tried = "\n".join(f"  - {c}" for c in candidates)
    raise MarkovCoreError(
        "Could not locate the Markov core library.\n"
        "Build it first with CMake (see core/CMakeLists.txt) or set MARKOV_CORE_DIR.\n"
        f"Tried:\n{tried}"
    )


def _register_dll_directories(library_path: Path) -> list:
    """Register directories used to resolve the library's own dependencies.

    On Windows, Python 3.8+ loads DLLs with a restricted search path: ``PATH``
    is no longer consulted for dependency resolution. Registering the library's
    directory (plus any ``MARKOV_CORE_DIR`` override) lets ctypes find sibling
    runtime DLLs if the core was built with a dynamically linked runtime.
    """
    if not sys.platform.startswith("win") or not hasattr(os, "add_dll_directory"):
        return []

    directories = [library_path.parent]
    override = os.environ.get("MARKOV_CORE_DIR")
    if override:
        directories.append(Path(override))

    handles = []
    for directory in directories:
        if not directory.is_dir():
            continue
        try:
            handles.append(os.add_dll_directory(str(directory)))
        except OSError:  # pragma: no cover - platform dependent
            continue
    return handles


#: ctypes pointer types the ABI signatures talk in.
_BYTE_P = ctypes.POINTER(ctypes.c_ubyte)
_INT_P = ctypes.POINTER(ctypes.c_int)
_DOUBLE_P = ctypes.POINTER(ctypes.c_double)
_VOID_P = ctypes.c_void_p


def _checked(status: int, what: str) -> int:
    """Raise unless ``status`` is non-negative, saying what was being done."""
    if status < 0:
        reason = _ERRORS.get(status, f"error {status}")
        raise MarkovCoreError(f"{what}: {reason}")
    return status


def _float_vector(values, count: int, name: str, default=None) -> np.ndarray:
    """A length-``count`` float64 vector, validated; ``default`` when omitted."""
    if values is None:
        if default is None:
            raise ValueError(f"{name} is required")
        values = default
    array = np.ascontiguousarray(values, dtype=np.float64)
    if array.shape != (count,):
        raise ValueError(f"{name} must have shape ({count},), got {array.shape}")
    if not np.all(np.isfinite(array)):
        raise ValueError(f"{name} must contain only finite values")
    return array


def _int_vector(values, count: int, name: str, default=None) -> np.ndarray:
    """A length-``count`` int32 vector, validated; ``default`` when omitted."""
    if values is None:
        if default is None:
            raise ValueError(f"{name} is required")
        values = default
    array = np.ascontiguousarray(values, dtype=np.int32)
    if array.shape != (count,):
        raise ValueError(f"{name} must have shape ({count},), got {array.shape}")
    return array


class MarkovModel:
    """One prepared sequence: its chains, cross-transitions and D curves.

    Keeps the arrays the estimator read alive, so the model owns everything it
    was built from, and releases the core handle when it is closed. Use it as a
    context manager, or call :meth:`close` when done with it.
    """

    def __init__(self, core, handle, arrays, report: np.ndarray) -> None:
        self._core = core
        self._handle = handle
        self._arrays = arrays
        self.elapsed_ms = int(report[0])
        self.n_ops = int(report[1])
        self.n_samples = int(report[2])
        self.steps_per_year = int(report[3])
        self.n_coupled = int(report[5])

    @property
    def closed(self) -> bool:
        """Whether the core handle has been released."""
        return self._handle is None

    def monthly(self, op: int) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """``(Pi1, P01, P11)`` of one operation: length 12, index 0 = January."""
        pi1 = np.zeros(N_MONTHS, dtype=np.float64)
        p01 = np.zeros(N_MONTHS, dtype=np.float64)
        p11 = np.zeros(N_MONTHS, dtype=np.float64)
        status = self._core._monthly(
            self._handle, int(op),
            self._core._pointer(pi1), self._core._pointer(p01), self._core._pointer(p11),
        )
        _checked(status, f"reading the monthly chain of operation {op}")
        return pi1, p01, p11

    def cross(self, from_op: int, to_op: int) -> np.ndarray:
        """P(i_p -> j_q): shape (12, 2, 2), ``[month, i, j]``."""
        values = np.zeros(N_MONTHS * 4, dtype=np.float64)
        status = self._core._cross(
            self._handle, int(from_op), int(to_op), self._core._pointer(values)
        )
        _checked(status, f"reading the cross-transitions {from_op} -> {to_op}")
        return values.reshape(N_MONTHS, 2, 2)

    def coupled(self, from_op: int, to_op: int) -> tuple[np.ndarray, np.ndarray]:
        """The joint four-state chain of a coupled pair (section 6.4.3).

        Returns ``(probabilities, initial)``: the transition probabilities as
        shape (12, 4, 4), ``[month, from_state, to_state]``, and the initial joint
        state as shape (12, 4). The state of the pair is
        ``2 * (first workable) + (second workable)`` - 0 = [0 0], 1 = [0 1],
        2 = [1 0], 3 = [1 1].
        """
        probabilities = np.zeros(N_MONTHS * 16, dtype=np.float64)
        initial = np.zeros(N_MONTHS * 4, dtype=np.float64)
        status = self._core._coupled(
            self._handle, int(from_op), int(to_op),
            self._core._pointer(probabilities), self._core._pointer(initial),
        )
        _checked(status, f"reading the joint chain of the coupled pair {from_op} -> {to_op}")
        return probabilities.reshape(N_MONTHS, 4, 4), initial.reshape(N_MONTHS, 4)

    def influence(self, from_op: int, to_op: int) -> np.ndarray:
        """The influence periods D of a pair, in timesteps, sorted ascending."""
        count = self._core._influence(self._handle, int(from_op), int(to_op), None, 0)
        if count <= 0:
            return np.zeros(0, dtype=np.int64)
        values = np.zeros(count, dtype=np.int32)
        status = self._core._influence(
            self._handle, int(from_op), int(to_op),
            values.ctypes.data_as(_INT_P), count,
        )
        _checked(status, f"reading the influence periods {from_op} -> {to_op}")
        return values.astype(np.int64)

    def close(self) -> None:
        """Release the core's model. Calling it twice is harmless."""
        handle, self._handle = self._handle, None
        if handle is not None:
            self._core._free(handle)
        self._arrays = ()

    def __enter__(self) -> "MarkovModel":
        return self

    def __exit__(self, *exc_info) -> bool:
        self.close()
        return False

    def __del__(self) -> None:  # pragma: no cover - interpreter shutdown
        try:
            self.close()
        except Exception:
            pass

    def __repr__(self) -> str:
        state = "closed" if self.closed else "open"
        return (
            f"MarkovModel({self.n_ops} operation(s), {self.n_samples} sample(s), "
            f"{state})"
        )


class MarkovCore:
    """The core library, with one entry point per function of ``markov.h``."""

    def __init__(self, library_path: str | Path | None = None) -> None:
        self.library_path = locate_library(library_path)
        # Keep the handles alive for as long as the library is loaded.
        self._dll_directories = _register_dll_directories(self.library_path)
        try:
            self._lib = ctypes.CDLL(str(self.library_path))
        except OSError as exc:  # pragma: no cover - platform dependent
            raise MarkovCoreError(
                f"Failed to load {self.library_path}: {exc}"
            ) from exc

        self._prepare = self._function("markov_prepare")
        self._prepare.argtypes = [
            _BYTE_P, ctypes.c_int, ctypes.c_int, _INT_P, ctypes.c_int, _DOUBLE_P,
            _INT_P, _DOUBLE_P, _DOUBLE_P, _INT_P, _INT_P,
            ctypes.POINTER(_VOID_P), _INT_P,
        ]
        self._prepare.restype = ctypes.c_int

        self._run = self._function("markov_run")
        self._run.argtypes = [
            _VOID_P, ctypes.c_int, ctypes.c_int, ctypes.c_uint, ctypes.c_int,
            _DOUBLE_P, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P, _INT_P,
        ]
        self._run.restype = ctypes.c_int

        self._ecdf = self._function("markov_ecdf_table")
        self._ecdf.argtypes = [
            _DOUBLE_P, ctypes.c_int, ctypes.c_double, ctypes.c_double, ctypes.c_int,
            ctypes.c_int, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P,
        ]
        self._ecdf.restype = ctypes.c_int

        self._monthly = self._function("markov_monthly")
        self._monthly.argtypes = [_VOID_P, ctypes.c_int, _DOUBLE_P, _DOUBLE_P, _DOUBLE_P]
        self._monthly.restype = ctypes.c_int

        self._cross = self._function("markov_cross")
        self._cross.argtypes = [_VOID_P, ctypes.c_int, ctypes.c_int, _DOUBLE_P]
        self._cross.restype = ctypes.c_int

        self._coupled = self._function("markov_coupled")
        self._coupled.argtypes = [_VOID_P, ctypes.c_int, ctypes.c_int, _DOUBLE_P, _DOUBLE_P]
        self._coupled.restype = ctypes.c_int

        self._influence = self._function("markov_influence")
        self._influence.argtypes = [_VOID_P, ctypes.c_int, ctypes.c_int, _INT_P,
                                    ctypes.c_int]
        self._influence.restype = ctypes.c_int

        self._start_step = self._function("markov_start_step")
        self._start_step.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                     ctypes.c_int, _INT_P]
        self._start_step.restype = ctypes.c_int

        self._free = self._function("markov_free")
        self._free.argtypes = [_VOID_P]
        self._free.restype = None

        self._version = self._function("markov_version")
        self._version.argtypes = []
        self._version.restype = ctypes.c_char_p

    def _function(self, name: str):
        """The named symbol of the loaded library, or a clear error."""
        try:
            return getattr(self._lib, name)
        except AttributeError as exc:  # pragma: no cover - stale build
            raise MarkovCoreError(
                f"'{name}' is not exported by {self.library_path}: "
                "rebuild the core, it is an older library."
            ) from exc

    @property
    def version(self) -> str:
        """The version string the core reports for the model it implements."""
        return self._version().decode("ascii")

    @staticmethod
    def _pointer(array: np.ndarray):
        return array.ctypes.data_as(_DOUBLE_P)

    def prepare(
        self,
        workable,
        month,
        step_minutes: int,
        duration_hours,
        mode=None,
        suspend_hours=None,
        resume_hours=None,
        predecessor=None,
        coupled=None,
    ) -> MarkovModel:
        """Estimate a whole sequence and return the prepared model.

        ``workable`` is an (n_ops, n_samples) array of 0/1, ``month`` the
        1-based calendar month of every sample, ``duration_hours`` the work each
        operation needs, ``mode`` 0 (uninterruptible) or 1 (continuous),
        ``suspend_hours`` / ``resume_hours`` what a stop and a restart cost,
        ``predecessor`` the index of the operation that must finish first (-1
        for one that starts the project) and ``coupled`` 1 for an operation that
        has to start the timestep its predecessor ends (a coupled pair,
        section 6.4.3). Everything except ``workable``, ``month`` and
        ``duration_hours`` defaults to "no cost, no link".
        """
        workable = np.ascontiguousarray(workable, dtype=np.uint8)
        if workable.ndim != 2:
            raise ValueError(
                f"workable must be 2-D (n_ops, n_samples), got {workable.shape}"
            )
        n_ops, n_samples = workable.shape
        if n_ops < 1 or n_samples < 2:
            raise ValueError("workable needs at least one operation and two samples")
        if np.any(workable > 1):
            raise ValueError("workable must hold only 0 (not workable) and 1 (workable)")

        month = np.ascontiguousarray(month, dtype=np.int32)
        if month.shape != (n_samples,):
            raise ValueError(f"month must have shape ({n_samples},), got {month.shape}")
        if month.min() < 1 or month.max() > N_MONTHS:
            raise ValueError("month must be 1 (January) ... 12 (December)")

        step_minutes = int(step_minutes)
        if step_minutes < 1 or step_minutes > 1440 or 1440 % step_minutes != 0:
            raise ValueError("step_minutes must divide 1440 (1 ... 1440)")

        duration = _float_vector(duration_hours, n_ops, "duration_hours")
        if np.any(duration <= 0):
            raise ValueError("duration_hours must be positive")
        mode_values = _int_vector(mode, n_ops, "mode", default=[0] * n_ops)
        if np.any((mode_values != 0) & (mode_values != 1)):
            raise ValueError("mode must be 0 (uninterruptible) or 1 (continuous)")
        suspend = _float_vector(
            suspend_hours, n_ops, "suspend_hours", default=[0.0] * n_ops
        )
        resume = _float_vector(resume_hours, n_ops, "resume_hours", default=[0.0] * n_ops)
        if np.any(suspend < 0) or np.any(resume < 0):
            raise ValueError("suspend_hours and resume_hours must not be negative")
        links = _int_vector(predecessor, n_ops, "predecessor", default=[-1] * n_ops)
        if np.any(links < -1) or np.any(links >= n_ops):
            raise ValueError("predecessor must be an operation index, or -1")
        if np.any(links == np.arange(n_ops)):
            raise ValueError("an operation cannot be its own predecessor")
        joined = _int_vector(coupled, n_ops, "coupled", default=[0] * n_ops)
        if np.any((joined != 0) & (joined != 1)):
            raise ValueError("coupled must be 0 (not coupled) or 1 (coupled to its predecessor)")
        if np.any((joined != 0) & (links < 0)):
            raise ValueError(
                "coupled needs a predecessor: an operation that starts the "
                "project has nothing to be coupled to"
            )

        report = np.zeros(N_REPORT, dtype=np.int32)
        handle = ctypes.c_void_p()
        status = self._prepare(
            workable.ctypes.data_as(_BYTE_P),
            n_ops,
            n_samples,
            month.ctypes.data_as(_INT_P),
            step_minutes,
            self._pointer(duration),
            mode_values.ctypes.data_as(_INT_P),
            self._pointer(suspend),
            self._pointer(resume),
            links.ctypes.data_as(_INT_P),
            joined.ctypes.data_as(_INT_P),
            ctypes.byref(handle),
            report.ctypes.data_as(_INT_P),
        )
        _checked(status, "preparing the sequence")
        arrays = (workable, month, duration, mode_values, suspend, resume, links, joined)
        return MarkovModel(self, handle, arrays, report)

    def run(
        self,
        model: MarkovModel,
        years: int = 1000,
        start_step: int = 0,
        seed: int = 0,
        linked: bool = True,
    ) -> dict[str, object]:
        """Simulate ``years`` years from ``start_step``: one sample per year.

        Returns ``downtime`` (years x operations, NaN where a year did not
        finish), ``total`` and ``project`` (one entry per year, in hours), the
        monthly diagnostics of every operation, and what the run cost:
        ``elapsed_ms``, the ``censored`` years and the ``steps`` simulated.
        ``seed`` 0 picks a random stream; any other value makes a run repeatable.
        """
        if model.closed:
            raise MarkovCoreError("the model was already closed")
        years = int(years)
        if years < 1:
            raise ValueError("years must be >= 1")
        start_step = int(start_step)
        if not 0 <= start_step < model.steps_per_year:
            raise ValueError(
                f"start_step must be 0 ... {model.steps_per_year - 1}, got {start_step}"
            )

        downtime = np.full((years, model.n_ops), np.nan, dtype=np.float64)
        total = np.zeros(years, dtype=np.float64)
        project = np.zeros(years, dtype=np.float64)
        waiting_mean = np.zeros((model.n_ops, N_MONTHS), dtype=np.float64)
        waiting_sd = np.zeros((model.n_ops, N_MONTHS), dtype=np.float64)
        workability = np.zeros((model.n_ops, N_MONTHS), dtype=np.float64)
        report = np.zeros(N_REPORT, dtype=np.int32)

        status = self._run(
            model._handle,
            years,
            start_step,
            int(seed) & 0xFFFFFFFF,
            1 if linked else 0,
            self._pointer(downtime),
            self._pointer(total),
            self._pointer(project),
            self._pointer(waiting_mean),
            self._pointer(waiting_sd),
            self._pointer(workability),
            report.ctypes.data_as(_INT_P),
        )
        _checked(status, "running the sequence")
        return {
            "downtime": downtime,
            "total": total,
            "project": project,
            "monthly_waiting_mean": waiting_mean,
            "monthly_waiting_sd": waiting_sd,
            "monthly_workability": workability,
            "elapsed_ms": int(report[0]),
            "censored": int(report[1]),
            "steps": int(report[2]),
        }

    def ecdf_table(
        self, samples, step_hours: float, alpha: float = 0.05, tight: bool = False
    ) -> dict[str, object]:
        """The downtime table, with its confidence band.

        ``samples`` is one downtime per year (NaN entries - censored years - are
        left out and reported as ``n``), ``step_hours`` the height of a row,
        ``alpha`` the tail of the band (0.05 = 95 %) and ``tight`` selects
        Massart's sharper bound instead of the plain DKW one.
        """
        values = np.ascontiguousarray(samples, dtype=np.float64).ravel()
        if values.size < 1:
            raise ValueError("at least one sample is needed")
        step_hours = float(step_hours)
        if step_hours <= 0:
            raise ValueError("step_hours must be positive")
        alpha = float(alpha)
        if not 0.0 < alpha < 1.0:
            raise ValueError("alpha must be between 0 and 1 (0.05 for a 95 % band)")

        scratch = np.zeros(1, dtype=np.float64)
        rows = self._ecdf(
            self._pointer(values), int(values.size), step_hours, alpha,
            1 if tight else 0, 0, self._pointer(scratch), self._pointer(scratch),
            self._pointer(scratch), self._pointer(scratch),
        )
        _checked(rows, "building the downtime table")
        if rows < 1:
            raise MarkovCoreError("the downtime table has no rows")

        downtime = np.zeros(rows, dtype=np.float64)
        probability = np.zeros(rows, dtype=np.float64)
        lower = np.zeros(rows, dtype=np.float64)
        upper = np.zeros(rows, dtype=np.float64)
        status = self._ecdf(
            self._pointer(values), int(values.size), step_hours, alpha,
            1 if tight else 0, rows, self._pointer(downtime),
            self._pointer(probability), self._pointer(lower), self._pointer(upper),
        )
        _checked(status, "building the downtime table")
        return {
            "downtime": downtime,
            "probability": probability,
            "lower": lower,
            "upper": upper,
            "n": int(np.isfinite(values).sum()),
        }

    def start_step(self, month: int, day: int, hour: int, step_minutes: int) -> int:
        """The timestep of a date, 0 = 1 January 00:00 of a non-leap year."""
        step = ctypes.c_int(-1)
        status = self._start_step(
            int(month), int(day), int(hour), int(step_minutes), ctypes.byref(step)
        )
        _checked(status, "reading the start date")
        return int(step.value)

