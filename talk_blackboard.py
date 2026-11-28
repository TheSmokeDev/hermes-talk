"""Experimental per-call results blackboard with epochs (opt-in, off by default).

Background work writes versioned entries for the call it belongs to: who wrote
it, an optional confidence, and a status — ``draft``, ``verified`` or
``corrected``. A correction is a NEW entry that supersedes the old one, so the
history is kept while :meth:`Blackboard.read` shows only the current version
of each fact. The voice reads the board through the ``read_blackboard`` tool.

Each call has an **epoch**. A barge-in that cancels a response bumps it, and a
write stamped with an older epoch is refused (:class:`StaleEpoch`). That is how
a late result is dropped mechanically instead of by instruction: delegated work
carries the epoch it was dispatched under, and a result that lands after the
operator interrupted never reaches the board the voice reads.

The board is in-memory and bounded — per process, like the run registry — and
nothing here runs unless ``TALK_LANES_BLACKBOARD`` (or the *Experimental ·
Lanes blackboard* plugin setting) is on. The integration helpers at the bottom
(:func:`note_dispatch`, :func:`note_result`, :func:`on_barge_in`) are no-ops
while it is off, so the default call is unchanged. Design ported from the
blackboard in kvnloo/z0live.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import OrderedDict

try:
    from . import talk_config
except ImportError:  # pragma: no cover - flat-module fallback (Hermes file-path load)
    import talk_config

_log = logging.getLogger(__name__)

STATUS_DRAFT = "draft"
STATUS_VERIFIED = "verified"
STATUS_CORRECTED = "corrected"
STATUSES = (STATUS_DRAFT, STATUS_VERIFIED, STATUS_CORRECTED)

#: Per-lane pending state, for "is anything still coming?" without polling runs.
LANE_THINKING = "thinking"
LANE_ANSWERED = "answered"
LANE_FAILED = "failed"

MAX_ENTRY_CHARS = 1_000
#: Entries kept per call, superseded versions included. Oldest evicted first.
MAX_ENTRIES_PER_CALL = 64
#: Calls kept per process. A process normally serves one call at a time; the
#: bound only stops a long-lived gateway from growing without limit.
MAX_CALLS = 8
DEFAULT_READ_LIMIT = 8
MAX_READ_LIMIT = 12


class StaleEpoch(ValueError):
    """A write for an epoch the call has already moved past."""


class _Call:
    __slots__ = ("dispatched", "entries", "epoch", "lanes", "reason")

    def __init__(self) -> None:
        self.epoch = 0
        self.reason: str | None = None
        self.entries: OrderedDict[int, dict] = OrderedDict()
        #: author -> pending state, current epoch only.
        self.lanes: dict[str, str] = {}
        #: run id -> epoch it was dispatched under.
        self.dispatched: OrderedDict[int, int] = OrderedDict()


class Blackboard:
    """Thread-safe, bounded, in-memory blackboard keyed by call id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: OrderedDict[str, _Call] = OrderedDict()
        self._seq = 0

    # -- internals ------------------------------------------------------------

    def _call_locked(self, call_id: str) -> _Call:
        key = str(call_id)
        call = self._calls.get(key)
        if call is None:
            call = self._calls[key] = _Call()
            while len(self._calls) > MAX_CALLS:
                self._calls.popitem(last=False)
        else:
            self._calls.move_to_end(key)
        return call

    @staticmethod
    def _clean_text(text: object) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("entry text must be non-empty")
        return text.strip()[:MAX_ENTRY_CHARS]

    @staticmethod
    def _clean_confidence(confidence: float | None) -> float | None:
        if confidence is None:
            return None
        return max(0.0, min(1.0, float(confidence)))

    # -- epochs ---------------------------------------------------------------

    def epoch(self, call_id: str) -> int:
        with self._lock:
            call = self._calls.get(str(call_id))
            return call.epoch if call is not None else 0

    def bump(self, call_id: str, reason: str) -> int:
        """Cancel everything in flight for this call; return the new epoch."""

        with self._lock:
            call = self._call_locked(call_id)
            call.epoch += 1
            call.reason = str(reason)
            # Pending state belongs to the epoch that was just cancelled.
            call.lanes.clear()
            return call.epoch

    # -- writes ---------------------------------------------------------------

    def write(
        self,
        call_id: str,
        *,
        author: str,
        text: str,
        epoch: int,
        confidence: float | None = None,
        status: str = STATUS_DRAFT,
        kind: str = "answer",
        supersedes: int | None = None,
    ) -> int:
        """Add one entry; raise :class:`StaleEpoch` for a cancelled epoch."""

        if status not in STATUSES:
            raise ValueError(f"unknown status: {status!r}")
        body = self._clean_text(text)
        score = self._clean_confidence(confidence)
        with self._lock:
            call = self._call_locked(call_id)
            # The whole point of the epoch: checked under the same lock as the
            # insert, so a bump cannot slip between the check and the write.
            if int(epoch) < call.epoch:
                raise StaleEpoch(f"epoch {epoch} was cancelled (now {call.epoch})")
            if supersedes is not None:
                old = call.entries.get(int(supersedes))
                if old is None or old["superseded_by"] is not None:
                    raise LookupError("no current entry to supersede")
            self._seq += 1
            entry_id = self._seq
            now = time.time()
            call.entries[entry_id] = {
                "id": entry_id,
                "epoch": int(epoch),
                "author": str(author),
                "kind": str(kind),
                "text": body,
                "confidence": score,
                "status": status,
                "supersedes": int(supersedes) if supersedes is not None else None,
                "superseded_by": None,
                "created": now,
                "updated": now,
            }
            if supersedes is not None:
                old = call.entries[int(supersedes)]
                old["superseded_by"] = entry_id
                old["updated"] = now
            while len(call.entries) > MAX_ENTRIES_PER_CALL:
                call.entries.popitem(last=False)
            return entry_id

    def verify(self, call_id: str, entry_id: int, *, author: str) -> bool:
        """Mark a current draft verified. False when it is gone or not a draft."""

        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return False
            entry = call.entries.get(int(entry_id))
            if entry is None or entry["status"] != STATUS_DRAFT:
                return False
            if entry["superseded_by"] is not None or entry["epoch"] < call.epoch:
                return False
            entry["status"] = STATUS_VERIFIED
            entry["verified_by"] = str(author)
            entry["updated"] = time.time()
            return True

    def correct(
        self,
        call_id: str,
        entry_id: int,
        *,
        author: str,
        text: str,
        confidence: float | None = None,
    ) -> int:
        """Replace an entry with a ``corrected`` version in the same epoch."""

        with self._lock:
            call = self._calls.get(str(call_id))
            old = call.entries.get(int(entry_id)) if call is not None else None
            if old is None or old["superseded_by"] is not None:
                raise LookupError("no current entry to correct")
            epoch, kind = old["epoch"], old["kind"]
        return self.write(
            call_id,
            author=author,
            text=text,
            epoch=epoch,
            confidence=confidence,
            status=STATUS_CORRECTED,
            kind=kind,
            supersedes=entry_id,
        )

    def set_lane(self, call_id: str, author: str, state: str, *, epoch: int) -> bool:
        """Record a lane's pending state; ignored for a cancelled epoch."""

        with self._lock:
            call = self._call_locked(call_id)
            if int(epoch) < call.epoch:
                return False
            call.lanes[str(author)] = str(state)
            return True

    # -- reads ----------------------------------------------------------------

    def read(self, call_id: str, limit: int = DEFAULT_READ_LIMIT) -> dict:
        """What the voice sees: current-epoch entries, oldest first, no superseded."""

        limit = max(1, min(int(limit), MAX_READ_LIMIT))
        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return {"epoch": 0, "entries": [], "lanes": {}}
            current = [
                dict(entry)
                for entry in call.entries.values()
                if entry["epoch"] == call.epoch and entry["superseded_by"] is None
            ]
            return {
                "epoch": call.epoch,
                "entries": current[-limit:],
                "lanes": dict(call.lanes),
            }

    def history(self, call_id: str, entry_id: int) -> list[dict]:
        """The supersede chain ending at ``entry_id``, oldest first."""

        chain: list[dict] = []
        with self._lock:
            call = self._calls.get(str(call_id))
            cursor = int(entry_id) if call is not None else None
            while call is not None and cursor is not None and cursor in call.entries:
                entry = call.entries[cursor]
                chain.append(dict(entry))
                cursor = entry["supersedes"]
        return list(reversed(chain))

    # -- delegated runs -------------------------------------------------------

    def dispatch(self, call_id: str, run_id: int) -> int:
        """Remember the epoch a run was dispatched under; mark its lane thinking."""

        with self._lock:
            call = self._call_locked(call_id)
            call.dispatched[int(run_id)] = call.epoch
            while len(call.dispatched) > MAX_ENTRIES_PER_CALL:
                call.dispatched.popitem(last=False)
            call.lanes[run_author(run_id)] = LANE_THINKING
            return call.epoch

    def dispatch_epoch(self, call_id: str, run_id: int) -> int | None:
        with self._lock:
            call = self._calls.get(str(call_id))
            return call.dispatched.get(int(run_id)) if call is not None else None

    def forget(self, call_id: str) -> None:
        with self._lock:
            self._calls.pop(str(call_id), None)

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()
            self._seq = 0


#: The process board. Module state is per process, like the run registry.
BOARD = Blackboard()


def enabled() -> bool:
    """The Experimental toggle, resolved now. Unreadable or junk means off here."""

    try:
        return talk_config.lanes_blackboard()
    except talk_config.TalkConfigError as exc:
        _log.debug("lanes blackboard off: %s", exc)
        return False


def run_author(run_id: int) -> str:
    return f"run {int(run_id)}"


def note_dispatch(call_id: str | None, run_id: int) -> None:
    """A delegated run was accepted for ``call_id``. No-op while the toggle is off."""

    if not call_id or not enabled():
        return
    BOARD.dispatch(call_id, run_id)


def note_result(call_id: str | None, run_id: int, status: str, output: str) -> bool:
    """Write a delegated run's terminal result as an entry, at its dispatch epoch.

    Returns True when an entry was written. A run dispatched before the toggle
    was on has no recorded epoch and is skipped; a run dispatched before a
    barge-in is refused by the epoch check; the bump already cleared its lane.
    """

    if not call_id or not enabled():
        return False
    epoch = BOARD.dispatch_epoch(call_id, run_id)
    if epoch is None:
        return False
    author = run_author(run_id)
    failed = status != "done"
    text = str(output or "").strip() or ("failed with no output" if failed else "(no output)")
    try:
        BOARD.write(
            call_id,
            author=author,
            text=text,
            epoch=epoch,
            kind="error" if failed else "answer",
        )
    except StaleEpoch:
        _log.debug("blackboard dropped a late result from %s", author)
        return False
    BOARD.set_lane(call_id, author, LANE_FAILED if failed else LANE_ANSWERED, epoch=epoch)
    return True


def on_barge_in(call_id: str | None) -> int | None:
    """The operator interrupted a response: bump the call's epoch when enabled."""

    if not call_id or not enabled():
        return None
    return BOARD.bump(call_id, "barge-in")


def reset_for_tests() -> None:
    BOARD.reset()


__all__ = [
    "BOARD",
    "DEFAULT_READ_LIMIT",
    "LANE_ANSWERED",
    "LANE_FAILED",
    "LANE_THINKING",
    "MAX_CALLS",
    "MAX_ENTRIES_PER_CALL",
    "MAX_ENTRY_CHARS",
    "MAX_READ_LIMIT",
    "STATUSES",
    "STATUS_CORRECTED",
    "STATUS_DRAFT",
    "STATUS_VERIFIED",
    "Blackboard",
    "StaleEpoch",
    "enabled",
    "note_dispatch",
    "note_result",
    "on_barge_in",
    "reset_for_tests",
    "run_author",
]
