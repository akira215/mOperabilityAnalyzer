"""Tests of the ctypes bridge: the ABI surface and its argument checking.

The tests that need the shared library are skipped until it is built (see the
README); the validation and locating ones always run.
"""
import numpy as np
import pytest

from app.bridge import markov_core
from app.bridge.markov_core import (
    MarkovCore,
    MarkovCoreError,
    _float_vector,
    _int_vector,
    library_candidates,
    locate_library,
)


def _library_available() -> bool:
    try:
        locate_library()
        return True
    except MarkovCoreError:
        return False


needs_core = pytest.mark.skipif(
    not _library_available(), reason="Markov core library not built"
)


def _monthly_record(samples: int = 24) -> np.ndarray:
    """Two samples per calendar month: the shortest record the core accepts."""
    return np.repeat(np.arange(1, 13), samples // 12).astype(np.int32)


def test_locate_library_bad_explicit_path():
    with pytest.raises(MarkovCoreError):
        locate_library("C:/definitely/not/here/markov.dll")


def test_a_packaged_build_looks_beside_its_frozen_modules(monkeypatch, tmp_path):
    """PyInstaller keeps the core in ``sys._MEIPASS``, not in ``core/build``.

    A bundle that only searched the checkout's own folders would find nothing,
    so the frozen locations come first and the checkout comes last.
    """
    name = markov_core._library_names()[0]
    bundled = tmp_path / name
    bundled.write_bytes(b"not really a library")
    monkeypatch.delenv("MARKOV_CORE_DIR", raising=False)
    monkeypatch.setattr(markov_core.sys, "_MEIPASS", str(tmp_path), raising=False)
    monkeypatch.setattr(markov_core.sys, "frozen", True, raising=False)

    assert locate_library() == bundled
    assert library_candidates()[0] == bundled


def test_a_packaged_executables_folder_is_searched_too(monkeypatch, tmp_path):
    """A onefile build unpacks to a temp folder: the exe's folder is the one
    a user can drop a replacement library into."""
    name = markov_core._library_names()[0]
    folder = tmp_path / "MarineOperability"
    folder.mkdir()
    (folder / name).write_bytes(b"not really a library")
    monkeypatch.delenv("MARKOV_CORE_DIR", raising=False)
    monkeypatch.setattr(markov_core.sys, "_MEIPASS", None, raising=False)
    monkeypatch.setattr(markov_core.sys, "frozen", True, raising=False)
    monkeypatch.setattr(
        markov_core.sys, "executable", str(folder / "MarineOperability")
    )

    found = locate_library()
    assert found.name == name
    assert found.parent == folder.resolve()


def test_float_vector_rejects_wrong_length():
    with pytest.raises(ValueError, match=r"duration_hours must have shape \(3,\)"):
        _float_vector([1.0, 2.0], 3, "duration_hours")


def test_float_vector_rejects_a_missing_argument():
    with pytest.raises(ValueError, match="duration_hours is required"):
        _float_vector(None, 2, "duration_hours")


def test_float_vector_rejects_non_finite_values():
    with pytest.raises(ValueError, match="finite"):
        _float_vector([1.0, np.nan], 2, "duration_hours")


def test_int_vector_takes_its_default():
    values = _int_vector(None, 3, "mode", default=[0, 1, 0])
    assert values.dtype == np.int32
    assert values.tolist() == [0, 1, 0]


@needs_core
def test_version_names_the_model():
    assert MarkovCore().version.startswith("thesis-6.4")


@needs_core
def test_prepare_rejects_a_month_outside_the_calendar():
    core = MarkovCore()
    month = _monthly_record()
    month[0] = 13
    with pytest.raises(ValueError, match="month must be 1"):
        core.prepare(np.ones((1, month.size), dtype=np.uint8), month, 60, [1.0])


@needs_core
def test_prepare_rejects_a_step_that_does_not_divide_a_day():
    core = MarkovCore()
    month = _monthly_record()
    with pytest.raises(ValueError, match="step_minutes must divide 1440"):
        core.prepare(np.ones((1, month.size), dtype=np.uint8), month, 7, [1.0])


@needs_core
def test_prepare_and_run_smoke():
    core = MarkovCore()
    month = _monthly_record()
    model = core.prepare(np.ones((1, month.size), dtype=np.uint8), month, 60, [6.0])
    try:
        assert model.n_ops == 1
        assert model.n_samples == month.size
        assert model.steps_per_year == 8760
        result = core.run(model, years=10, start_step=0, seed=3)
    finally:
        model.close()
    assert result["downtime"].shape == (10, 1)
    assert result["monthly_waiting_mean"].shape == (1, 12)
    assert result["monthly_waiting_sd"].shape == (1, 12)
    assert result["monthly_workability"].shape == (1, 12)
    assert np.all(result["total"] >= 0.0)
    assert result["elapsed_ms"] >= 0
    assert result["censored"] == 0


@needs_core
def test_an_all_workable_record_waits_for_nothing():
    core = MarkovCore()
    month = _monthly_record()
    model = core.prepare(np.ones((1, month.size), dtype=np.uint8), month, 60, [6.0])
    try:
        result = core.run(model, years=5, start_step=0, seed=1)
    finally:
        model.close()
    np.testing.assert_allclose(result["total"], 0.0)
    np.testing.assert_allclose(result["project"], 6.0)


@needs_core
def test_a_cycle_is_refused_by_the_core():
    core = MarkovCore()
    month = _monthly_record()
    workable = np.ones((2, month.size), dtype=np.uint8)
    with pytest.raises(MarkovCoreError, match="cycle"):
        core.prepare(workable, month, 60, [1.0, 1.0], predecessor=[1, 0])


@needs_core
def test_the_estimates_come_back_out_of_the_model():
    core = MarkovCore()
    month = _monthly_record()
    workable = np.ones((2, month.size), dtype=np.uint8)
    workable[1, 4:6] = 0  # the second operation cannot work in March
    model = core.prepare(workable, month, 60, [1.0, 1.0], predecessor=[-1, 0])
    try:
        pi1, p01, p11 = model.monthly(1)
        assert pi1.shape == p01.shape == p11.shape == (12,)
        assert pi1[2] == pytest.approx(0.0)  # March
        cross = model.cross(0, 1)
        assert cross.shape == (12, 2, 2)
        np.testing.assert_allclose(cross.sum(axis=2), 1.0)
        assert model.influence(0, 1).size == 0  # the first operation never stops
    finally:
        model.close()


@needs_core
def test_a_closed_model_cannot_be_run():
    core = MarkovCore()
    month = _monthly_record()
    model = core.prepare(np.ones((1, month.size), dtype=np.uint8), month, 60, [1.0])
    model.close()
    assert model.closed is True
    with pytest.raises(MarkovCoreError, match="already closed"):
        core.run(model, years=1, start_step=0)


@needs_core
def test_ecdf_table_matches_the_hand_count():
    core = MarkovCore()
    table = core.ecdf_table([1.0, 2.0, 3.0], step_hours=1.0)
    np.testing.assert_allclose(table["downtime"], [0.0, 1.0, 2.0, 3.0, 4.0])
    np.testing.assert_allclose(table["probability"], [0.0, 1 / 3, 2 / 3, 1.0, 1.0])
    epsilon = np.sqrt(np.log(2.0 / 0.05) / 3.0)
    assert table["n"] == 3
    assert table["upper"][0] == pytest.approx(min(1.0, epsilon))
    assert table["lower"][-1] == pytest.approx(max(0.0, 1.0 - epsilon))


@needs_core
def test_ecdf_table_leaves_censored_years_out():
    core = MarkovCore()
    table = core.ecdf_table([np.nan, 2.0, np.nan, 4.0], step_hours=2.0)
    assert table["n"] == 2
    np.testing.assert_allclose(table["downtime"], [0.0, 2.0, 4.0, 6.0])
    np.testing.assert_allclose(table["probability"], [0.0, 0.5, 1.0, 1.0])


@needs_core
def test_ecdf_table_refuses_a_table_without_samples():
    core = MarkovCore()
    with pytest.raises(MarkovCoreError):
        core.ecdf_table([np.nan, np.nan], step_hours=1.0)


@needs_core
def test_start_step_maps_the_calendar():
    core = MarkovCore()
    assert core.start_step(1, 1, 0, 60) == 0
    assert core.start_step(2, 1, 0, 60) == 744
    assert core.start_step(12, 31, 23, 60) == 8759
    with pytest.raises(MarkovCoreError):
        core.start_step(2, 30, 0, 60)
