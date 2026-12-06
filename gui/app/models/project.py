"""One project file: the metocean record, the task plan and the last downtime run.

A session is three artefacts today - the imported CSV, the plan
(:class:`~app.models.sequence.TaskSequence`, with its own versioned JSON) and the
downtime table, which nothing writes at all - so an afternoon's work lives in
three places and the table lives nowhere. This module makes one document of the
three (roadmap §5):

```
case.mopr
  version, app, saved   what wrote the file, and when
  metocean              the canonical frame as CSV text, with its provenance
  sequence              TaskSequence.to_dict(), versioned on its own
  downtime              the run's controls, ECDF rows, percentiles, the
                        numbers of the monthly analysis and the six curves of
                        the daily graph, or null
```

Plain JSON with the record embedded as CSV: no new dependency, and a file one can
read, diff and mail (decision (a)). The frame stored is the *canonical* one -
``timestamp``, ``Hs``, ``Tp``, ``Windspeed``, ``Current`` - rather than the source
CSV's own columns, so reopening gives the quantities that were bound instead of
the source's spelling; the column map it was built with is kept beside it for
provenance (decision (b)).

The downtime block is opaque here: it is whatever
:meth:`~app.views.downtime_view.DowntimeView.run_state` produced - the controls,
the rows of every curve and the reported percentiles, so a reopened file shows
the same table even without the core library, while the controls are what one
press of *Run* needs to reproduce it (decision (c)). Beside those rows it carries
the **monthly analysis** as the numbers of its own table: the three columns of
every scope at the percentile on screen, because the numbers are drawn from the
simulated years themselves, which no file could carry. That table comes back
whole - rows, export and colour scales - and so does the **daily graph**, as the
six percentiles of every one of its points for the project and for every
operation; only another percentile of the table needs the years. A project saved
before anything was run carries ``null`` there, and one saved without metocean
data (or without a plan) carries ``null`` for those blocks too: the file is a
snapshot of the session, not a validated model.

Only those blocks are written - no cached frames, no Qt state.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from io import StringIO
from pathlib import Path

import pandas as pd

from ..resources import APP_NAME, APP_VERSION
from .metocean import (
    EXPORT_LABELS,
    NOT_AVAILABLE,
    OPTIONAL_FIELDS,
    MetoceanFormatError,
    MetoceanSeries,
    ValidationIssue,
)
from .sequence import TaskSequence

#: Version of the project document. Bumped when a block changes shape; a loader
#: refuses any other number by name instead of guessing (decision (d)).
PROJECT_VERSION = 1

#: Suffix of a project file, so the plan JSON and the metocean CSV stay what they are.
FILE_SUFFIX = ".mopr"

#: What the window's file dialogs offer.
FILE_FILTER = f"Marine Operability projects (*{FILE_SUFFIX});;All files (*)"


class ProjectFormatError(ValueError):
    """Raised when a project file cannot be read or written."""


@dataclass
class Project:
    """The whole session as one document: the record, the plan and the last run."""

    #: The record on screen, or ``None`` for a project with no metocean data.
    series: MetoceanSeries | None = None
    #: The task plan on screen, or ``None`` for a project with no plan yet.
    sequence: TaskSequence | None = None
    #: The downtime controls, rows, percentiles and monthly numbers, as written.
    downtime: dict | None = None
    #: What the record went through besides being read ("gaps filled", ...).
    data_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        """The whole project as one plain JSON document."""
        return {
            "version": PROJECT_VERSION,
            "app": {"name": APP_NAME, "version": APP_VERSION},
            "saved": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "metocean": self._metocean_dict(),
            "sequence": None if self.sequence is None else self.sequence.to_dict(),
            "downtime": self.downtime or None,
        }

    def _metocean_dict(self) -> dict | None:
        """The record as CSV text with what it was made of (``None`` without data)."""
        series = self.series
        if series is None:
            return None
        return {
            "frame": series.to_frame().to_csv(index=False, lineterminator="\n"),
            "column_map": dict(series.column_names),
            "source_path": str(series.source_path) if series.source_path else None,
            "issues": [
                {"severity": issue.severity, "message": issue.message}
                for issue in series.issues
            ],
            "data_notes": list(self.data_notes),
        }

    def save(self, path: str | Path) -> Path:
        """Write the project to ``path`` as JSON, returning the path written."""
        target = Path(path)
        try:
            target.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        except OSError as exc:
            raise ProjectFormatError(f"Unable to write '{target}': {exc}") from exc
        return target

    @classmethod
    def load(cls, path: str | Path) -> "Project":
        """Read a project written by :meth:`save`; every failure names the file."""
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as exc:
            raise ProjectFormatError(f"Unable to read '{path}': {exc}") from exc
        except UnicodeDecodeError as exc:
            raise ProjectFormatError(
                f"'{path}' is not a text file, so it is not a project."
            ) from exc
        try:
            data = json.loads(text)
        except json.JSONDecodeError as exc:
            raise ProjectFormatError(
                f"'{path}' is not a project file: it is not valid JSON ({exc})."
            ) from exc
        return cls.from_dict(data)

    @classmethod
    def from_dict(cls, data) -> "Project":
        """Rebuild a project from the document :meth:`to_dict` writes."""
        if not isinstance(data, dict):
            raise ProjectFormatError("A project file must hold a JSON object.")
        version = data.get("version")
        if version is None:
            raise ProjectFormatError(
                f"This file is not a {APP_NAME} project: it names no version."
            )
        if version != PROJECT_VERSION:
            newer = isinstance(version, int) and version > PROJECT_VERSION
            raise ProjectFormatError(
                f"This project was written by a {'newer' if newer else 'older'} "
                f"version of {APP_NAME} (file version {version}); this one reads "
                f"version {PROJECT_VERSION}."
            )
        metocean = data.get("metocean")
        if metocean is not None and not isinstance(metocean, dict):
            raise ProjectFormatError(
                "The 'metocean' block of a project must be an object."
            )
        downtime = data.get("downtime")
        if downtime is not None and not isinstance(downtime, dict):
            raise ProjectFormatError(
                "The 'downtime' block of a project must be an object."
            )
        return cls(
            series=cls._series_from(metocean) if metocean else None,
            sequence=cls._sequence_from(data.get("sequence")),
            downtime=downtime,
            data_notes=cls._notes_from(metocean),
        )

    @staticmethod
    def _series_from(metocean: dict) -> MetoceanSeries:
        """Rebuild the series from the canonical frame the file carries."""
        text = metocean.get("frame")
        if not isinstance(text, str) or not text.strip():
            raise ProjectFormatError(
                "The metocean block of the project holds no frame."
            )
        try:
            frame = pd.read_csv(StringIO(text))
        except (pd.errors.ParserError, ValueError) as exc:
            raise ProjectFormatError(
                f"The metocean frame of the project cannot be read: {exc}"
            ) from exc
        # Bind exactly the columns the frame has: a quantity the project does not
        # carry must not be picked up from whatever the canonical names suggest.
        mapping: dict[str, str] = {"timestamp": EXPORT_LABELS["timestamp"]}
        for field_name in OPTIONAL_FIELDS:
            label = EXPORT_LABELS[field_name]
            mapping[field_name] = label if label in frame.columns else NOT_AVAILABLE
        try:
            series = MetoceanSeries.from_frame(frame, mapping)
        except MetoceanFormatError as exc:
            raise ProjectFormatError(
                f"The metocean frame of the project is not usable: {exc}"
            ) from exc
        # Provenance and the findings of the import are the ones the file recorded,
        # not the ones re-deriving the frame from its own columns would report.
        source = metocean.get("source_path")
        if isinstance(source, str) and source:
            series.source_path = Path(source)
        column_map = metocean.get("column_map")
        if isinstance(column_map, dict) and column_map:
            series.column_names = {
                str(name): str(value) for name, value in column_map.items()
            }
        issues = metocean.get("issues")
        if isinstance(issues, list):
            series.issues = [
                ValidationIssue(
                    severity=str(item.get("severity", "warning")),
                    message=str(item.get("message", "")),
                )
                for item in issues
                if isinstance(item, dict)
            ]
        return series

    @staticmethod
    def _notes_from(metocean) -> list[str]:
        """The record's notes, as the block wrote them (``[]`` when it lists none)."""
        notes = (metocean or {}).get("data_notes")
        if not isinstance(notes, list):
            return []
        return [note for note in notes if isinstance(note, str) and note]

    @staticmethod
    def _sequence_from(block) -> TaskSequence | None:
        """The plan the file carries, or ``None`` for a project without one."""
        if block is None:
            return None
        try:
            return TaskSequence.from_dict(block)
        except (KeyError, TypeError, ValueError) as exc:
            raise ProjectFormatError(
                f"The task plan of the project cannot be read: {exc}"
            ) from exc
