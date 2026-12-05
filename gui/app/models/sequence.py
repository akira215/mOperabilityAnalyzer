"""Ordered task sequence: the tasks of the Activities tab and their relations.

The sequence is an ordered list of :class:`~app.models.activity.Activity` objects plus
the links they carry. The order is what the user reads - the row order of the Gantt and
of the table - and it is *not* the schedule: a task's start comes from its links (see
:mod:`app.analysis.schedule`). Keeping both means a task can be moved up or down the
list for readability without its relations following it, and a relation can point at a
task that sits further down without the list having to be re-sorted.

Links point at the predecessor's ``uid``. That is the whole reason the model carries
uids: rows move, tasks are duplicated and deleted, files are reloaded, and a relation
written as "row 2" would quietly start describing something else after any of those.

The sequence refuses to become a cycle. :meth:`TaskSequence.link` checks before it
appends, so the tab can only ever build a directed acyclic graph, and
:meth:`TaskSequence.topological_order` - which the planned schedule walks - is
therefore always defined. A file can still contain a cycle (hand-edited JSON);
:meth:`TaskSequence.problems` reports it and :meth:`TaskSequence.load` refuses the
file.

A task can also declare that it starts *with* its predecessor
(``LinkKind.START_TO_START``). That is not an order but a **group**: the tasks
those links join start in the same timestep, which is the parallel case of thesis
section 6.4.4, type 1. :meth:`TaskSequence.parallel_groups` reads the clusters off
the links, so the analysis can run them as one operation instead of refusing
them.
"""
from __future__ import annotations

import json
from pathlib import Path

from .activity import Activity, Link, LinkKind

#: Version of the JSON plan file written by :meth:`TaskSequence.save`.
SEQUENCE_VERSION = 1

#: Suffix a duplicate gets in its name, so the two rows can be told apart.
COPY_SUFFIX = " (copy)"


class TaskSequence:
    """A list of tasks in reading order, with the relations between them."""

    def __init__(self, tasks=None) -> None:
        self._tasks: list[Activity] = list(tasks or [])
        self._require_unique_uids()

    # -- basics ------------------------------------------------------------

    def __len__(self) -> int:
        return len(self._tasks)

    def __iter__(self):
        return iter(list(self._tasks))

    def __getitem__(self, index: int) -> Activity:
        return self._tasks[index]

    def __bool__(self) -> bool:
        return bool(self._tasks)

    @property
    def tasks(self) -> list[Activity]:
        """The tasks in reading order (a copy: edit through the methods)."""
        return list(self._tasks)

    @property
    def uids(self) -> list[str]:
        """The uids of the tasks in reading order."""
        return [task.uid for task in self._tasks]

    def _require_unique_uids(self) -> None:
        seen: set[str] = set()
        for task in self._tasks:
            if task.uid in seen:
                raise ValueError(f"Two tasks share the uid {task.uid!r}.")
            seen.add(task.uid)

    def index_of(self, uid: str) -> int:
        """Reading position of the task with ``uid``."""
        for index, task in enumerate(self._tasks):
            if task.uid == uid:
                return index
        raise KeyError(f"No task with uid {uid!r}.")

    def get(self, uid: str) -> Activity:
        """The task with ``uid`` (``KeyError`` when the sequence has no such task)."""
        return self._tasks[self.index_of(uid)]

    def name_of(self, uid: str) -> str:
        """Name of a task, or ``"?"`` for a uid the sequence does not hold."""
        try:
            return self.get(uid).name
        except KeyError:
            return "?"

    # -- editing -----------------------------------------------------------

    def add(self, task: Activity, index: int | None = None) -> int:
        """Insert ``task`` at ``index`` (end by default) and return its position."""
        if not isinstance(task, Activity):
            raise ValueError("Only Activity instances can be added to a sequence.")
        if task.uid in self.uids:
            raise ValueError(f"A task with uid {task.uid!r} is already in the sequence.")
        position = (
            len(self._tasks) if index is None else max(0, min(int(index), len(self._tasks)))
        )
        self._tasks.insert(position, task)
        return position

    def remove(self, uid: str) -> Activity:
        """Drop the task with ``uid`` and every link that pointed at it."""
        index = self.index_of(uid)
        task = self._tasks.pop(index)
        for other in self._tasks:
            kept = [link for link in other.links if link.predecessor != uid]
            if len(kept) != len(other.links):
                other.links = kept
        return task

    def replace(self, uid: str, task: Activity) -> None:
        """Put ``task`` where the task with ``uid`` sits (its uid must match)."""
        if task.uid != uid:
            raise ValueError("A replacement has to keep the uid of the task it replaces.")
        self._tasks[self.index_of(uid)] = task

    def move(self, from_index: int, to_index: int) -> int:
        """Move a row, and return where it landed."""
        count = len(self._tasks)
        if not (0 <= from_index < count):
            raise IndexError(f"No row {from_index}.")
        target = max(0, min(int(to_index), count - 1))
        task = self._tasks.pop(from_index)
        self._tasks.insert(target, task)
        return target


    def duplicate(self, uid: str) -> Activity:
        """Copy a task (its limits included, its relations not) right below it."""
        source = self.get(uid)
        copy = Activity(
            name=source.name + COPY_SUFFIX,
            hs_tp_table=source.hs_tp_table.copy(),
            max_current=source.max_current,
            max_wind=source.max_wind,
            duration_hours=source.duration_hours,
            mode=source.mode,
            suspend_hours=source.suspend_hours,
            resume_hours=source.resume_hours,
        )
        # The copy follows its source in the reading order and, like any task that
        # follows another, is authored as finish to start so it does not silently
        # claim to run in parallel with the row above it.
        copy.links = [Link(source.uid, LinkKind.FINISH_TO_START)]
        self.add(copy, self.index_of(uid) + 1)
        return copy

    def clear(self) -> None:
        """Drop every task."""
        self._tasks = []

    # -- relations ---------------------------------------------------------

    def predecessors(self, uid: str) -> list[tuple[Activity, LinkKind]]:
        """The tasks ``uid`` depends on, in link order."""
        task = self.get(uid)
        return [
            (self.get(link.predecessor), link.kind)
            for link in task.links
            if link.predecessor in self.uids
        ]

    def successors(self, uid: str) -> list[tuple[Activity, LinkKind]]:
        """The tasks that depend on ``uid``, in reading order."""
        found = []
        for task in self._tasks:
            for link in task.links:
                if link.predecessor == uid:
                    found.append((task, link.kind))
        return found

    def link(
        self,
        predecessor_uid: str,
        successor_uid: str,
        kind: LinkKind = LinkKind.FINISH_TO_START,
    ) -> Link:
        """Make ``predecessor_uid`` a predecessor of ``successor_uid``.

        A pair holds one relation: linking the same two tasks again replaces the
        relation instead of stacking a second one. A link that would close a cycle is
        refused with a :class:`ValueError` (and the relation left untouched), which is
        the only way the tab can create one.
        """
        kind = LinkKind(kind)
        predecessor = self.get(predecessor_uid)
        successor = self.get(successor_uid)
        if predecessor.uid == successor.uid:
            raise ValueError("A task cannot be its own predecessor.")
        before = list(successor.links)
        successor.links = [
            link for link in successor.links if link.predecessor != predecessor_uid
        ]
        successor.links.append(Link(predecessor_uid, kind))
        try:
            self.topological_order()
        except ValueError:
            successor.links = before
            raise ValueError(
                f'"{predecessor.name}" already follows "{successor.name}", so it '
                "cannot also precede it."
            ) from None
        return successor.links[-1]

    def unlink(self, predecessor_uid: str, successor_uid: str) -> None:
        """Drop the relation between two tasks, if there is one."""
        successor = self.get(successor_uid)
        successor.links = [
            link for link in successor.links if link.predecessor != predecessor_uid
        ]

    # -- validation --------------------------------------------------------

    def adjacency(self) -> dict[str, list[str]]:
        """Successors of every task (unknown predecessors are left out)."""
        known = set(self.uids)
        graph = {task.uid: [] for task in self._tasks}
        for task in self._tasks:
            for link in task.links:
                if link.predecessor in known:
                    graph[link.predecessor].append(task.uid)
        return graph

    def topological_order(self) -> list[str]:
        """The tasks with every predecessor before its successors.

        Raises :class:`ValueError` naming the cycle when the sequence has one.
        """
        graph = self.adjacency()
        order: list[str] = []
        state: dict[str, int] = {}  # 1 = on the current path, 2 = finished

        def visit(uid: str, path: list[str]) -> None:
            if state.get(uid) == 2:
                return
            if state.get(uid) == 1:
                cycle = path[path.index(uid):] + [uid]
                names = " -> ".join(self.name_of(item) for item in cycle)
                raise ValueError(f"The sequence contains a cycle: {names}.")
            state[uid] = 1
            path.append(uid)
            for successor in graph[uid]:
                visit(successor, path)
            path.pop()
            state[uid] = 2
            order.append(uid)

        for task in self._tasks:
            visit(task.uid, [])
        # The walk appends a task after its successors, so the list is a *reverse*
        # topological order; flipping it puts every predecessor before its successors.
        order.reverse()
        return order

    def problems(self) -> list[str]:
        """Everything that stops the sequence from describing a plan (empty = fine)."""
        known = set(self.uids)
        found: list[str] = []
        for task in self._tasks:
            for link in task.links:
                if link.predecessor not in known:
                    found.append(
                        f'"{task.name}" depends on a task that is no longer in the '
                        "sequence."
                    )
        try:
            self.topological_order()
        except ValueError as exc:
            found.append(str(exc))
        return found

    def coupled_pairs(self) -> list[tuple[str, str]]:
        """Every ``(predecessor_uid, successor_uid)`` joined by a coupled link."""
        return [
            (link.predecessor, task.uid)
            for task in self._tasks
            for link in task.links
            if link.kind is LinkKind.COUPLED
        ]

    # -- parallel groups (Module E, type 1) --------------------------------

    def parallel_groups(self) -> list[list[str]]:
        """Every group of tasks that a ``START_TO_START`` link runs side by side.

        Section 6.4.4's type 1: these operations start in the same timestep, so
        the model can run them as one operation. A group is the **cluster** the
        start-to-start links join and not one link: ``A --SS--> B --SS--> C``
        names three tasks that all begin together, and a graph walk would read
        that as a chain of dependencies. The clusters are found by unioning the
        links, so the answer does not depend on which way round they were
        authored, and a link that points at a task the sequence no longer holds
        is ignored (``problems()`` reports it).

        Only groups of two or more come back: a task on its own is not parallel
        with anything. Members are in reading order, and so are the groups.
        """
        parent = {uid: uid for uid in self.uids}

        def root(uid: str) -> str:
            while parent[uid] != uid:
                parent[uid] = parent[parent[uid]]
                uid = parent[uid]
            return uid

        for task in self._tasks:
            for link in task.links:
                if link.kind is not LinkKind.START_TO_START:
                    continue
                if link.predecessor not in parent:
                    continue
                left, right = root(link.predecessor), root(task.uid)
                if left != right:
                    parent[right] = left

        clusters: dict[str, list[str]] = {}
        for uid in self.uids:
            clusters.setdefault(root(uid), []).append(uid)
        return [members for members in clusters.values() if len(members) > 1]

    def parallel_group(self, uid: str) -> list[str]:
        """The tasks that start with ``uid``, itself included (empty when alone)."""
        for members in self.parallel_groups():
            if uid in members:
                return list(members)
        return []

    def parallel_peers(self, uid: str) -> list[str]:
        """The other tasks that start with ``uid`` (empty when it runs alone)."""
        return [item for item in self.parallel_group(uid) if item != uid]

    # -- persistence -------------------------------------------------------

    def to_dict(self) -> dict:
        """Plain-JSON form of the whole sequence (the plan file)."""
        return {
            "version": SEQUENCE_VERSION,
            "tasks": [task.to_dict() for task in self._tasks],
        }

    @classmethod
    def from_dict(cls, data: dict) -> "TaskSequence":
        """Rebuild a sequence written by :meth:`to_dict`."""
        if not isinstance(data, dict) or "tasks" not in data:
            raise ValueError("A plan file must hold a 'tasks' list.")
        tasks = [Activity.from_dict(item) for item in data["tasks"]]
        return cls(tasks)

    def save(self, path: str | Path) -> Path:
        """Write the sequence to ``path`` as JSON and return the path."""
        target = Path(path)
        target.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return target

    @classmethod
    def load(cls, path: str | Path) -> "TaskSequence":
        """Read a sequence written by :meth:`save`, refusing an inconsistent one."""
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            raise ValueError(f"The plan file is not valid JSON: {exc}") from exc
        sequence = cls.from_dict(data)
        problems = sequence.problems()
        if problems:
            raise ValueError(problems[0])
        return sequence
