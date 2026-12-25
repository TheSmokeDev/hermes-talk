"""Experimental per-call context board with epochs (opt-in, off by default).

The board holds the few conclusions that matter right now, not a log of every
lane write. Background work attaches *evidence* to a **slot**; each slot shows
at most one **card**: a claim, a confidence, and the runs that back it.

Slot rule (deterministic, no model): a delegated run's slot is its task label,
lower-cased with punctuation and repeated spaces collapsed, so two runs given
the same question share a slot. A run with no label gets a slot of its own
(``run N``). A needs-you prompt gets a slot per prompt.

Card rule: a slot shows a card only when its evidence is *verified*, or when
two or more independent runs (different authors) say the same thing, meaning
their content words overlap by at least ``AGREE_OVERLAP``. Drafts that do
neither stay off the board and surface only in the one-line ``open`` summary.
Agreement raises the card's confidence (+0.1 per extra backer); it never adds
a card. A correction replaces the claim and starts the backers over: nothing
the old claim earned carries over.

Kinds: ``needs_you`` (pinned until answered, survives a topic change),
``conclusion``, ``changed`` (the voice already spoke the card and it was
corrected). ``open`` is the one-line summary of what is still being worked on.
At most ``MAX_CARDS`` cards are shown, ranked by relevance to the current
question, then ``needs_you``, then confidence. Pinned ``needs_you`` cards are
chosen first so the cap cannot hide one.

Heard tracking: :meth:`Blackboard.read` is what the voice calls, and it marks
every card it returns as heard. ``new_since_last_read`` lists the cards whose
claim differs from the one already spoken; ``interrupt`` is set only when one
of them is a correction of a card the voice had already said.

Topics: a user turn that shares no content word with the current topic starts a
new one. Cards of the earlier topic move to an earlier shelf: kept, but not
shown. The board is in memory, per process, bounded, and discarded when the
call ends.

Each call has an **epoch**. A barge-in that cancels a response bumps it, and a
write stamped with an older epoch is refused (:class:`StaleEpoch`), so a late
result is dropped mechanically instead of by instruction. ``stop_work`` names
one run, so it refuses only that run's writes; a stop that fails lifts that.

Nothing here runs unless ``TALK_LANES_BLACKBOARD`` (or the *Experimental ·
Lanes blackboard* plugin setting) is on. The integration helpers at the bottom
are no-ops while it is off, so the default call is unchanged. Design ported
from the blackboard in kvnloo/z0live.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from collections import OrderedDict

try:
    from . import talk_config
except ImportError:  # pragma: no cover - flat-module fallback (Hermes file-path load)
    import talk_config

_log = logging.getLogger(__name__)

KIND_NEEDS_YOU = "needs_you"
KIND_CONCLUSION = "conclusion"
KIND_CHANGED = "changed"

MAX_CARDS = 5
MAX_ENTRY_CHARS = 1_000
MAX_CLAIM_CHARS = 300
MAX_OPEN_CHARS = 240
#: Slots kept per call, shelved topics included. Oldest evicted first;
#: needs_you slots are never the first to go.
MAX_SLOTS_PER_CALL = 32
#: Calls kept per process. A process normally serves one call at a time; the
#: bound only stops a long-lived gateway from growing without limit.
MAX_CALLS = 8
#: Two drafts agree when this share of their content words is common.
AGREE_OVERLAP = 0.6
DRAFT_CONFIDENCE = 0.5
VERIFIED_CONFIDENCE = 0.8
AGREEMENT_BONUS = 0.1

_WORD = re.compile(r"[a-z0-9]+")
_STOPWORDS = frozenset(
    {
        "the", "and", "for", "are", "but", "not", "you", "your", "with", "from", "that", "this",
        "what", "which", "when", "where", "how", "why", "did", "does", "was", "were", "has", "have",
        "had", "can", "could", "would", "should", "will", "its", "into", "out", "about", "any",
        "all", "just", "now", "got", "get", "run",
    }
)


class StaleEpoch(ValueError):
    """A write for an epoch the call has moved past, or from a stopped run."""


def _words(text: str) -> frozenset[str]:
    return frozenset(w for w in _WORD.findall(text.lower()) if len(w) >= 3 and w not in _STOPWORDS)


def slot_key(label: str, fallback: str = "") -> str:
    """The slot rule: the label, lower-cased, punctuation and spacing collapsed."""

    key = " ".join(_WORD.findall(str(label or "").lower()))
    return key or str(fallback)


def _agree(a: dict, b: dict) -> bool:
    if a is b:
        return True
    union = a["words"] | b["words"]
    if not union:
        return a["text"].lower() == b["text"].lower()
    return len(a["words"] & b["words"]) / len(union) >= AGREE_OVERLAP


class _Slot:
    __slots__ = (
        "asker", "corrected", "evidence", "heard", "id", "key", "label", "pending",
        "question", "topic",
    )

    def __init__(self, slot_id: int, key: str, label: str, topic: int) -> None:
        self.id = slot_id
        self.key = key
        self.label = label
        self.topic = topic
        #: author -> {text, words, confidence, verified, failed}
        self.evidence: OrderedDict[str, dict] = OrderedDict()
        #: run ids dispatched in the current epoch with no result yet.
        self.pending: set[int] = set()
        self.question: str | None = None  # needs_you text, until answered
        self.asker = ""
        #: The claim the voice last spoke, or None when it never has.
        self.heard: str | None = None
        self.corrected = False


class _Call:
    __slots__ = (
        "dispatched",
        "epoch",
        "next_slot",
        "question",
        "reason",
        "slots",
        "stopped",
        "topic",
        "topic_label",
        "topic_words",
    )

    def __init__(self) -> None:
        self.epoch = 0
        self.reason: str | None = None
        self.slots: OrderedDict[str, _Slot] = OrderedDict()
        self.next_slot = 0
        #: run id -> (epoch it was dispatched under, slot key).
        self.dispatched: OrderedDict[int, tuple[int, str]] = OrderedDict()
        #: authors of dispatched runs the operator stopped; their writes are refused.
        self.stopped: set[str] = set()
        self.topic = 0
        self.topic_label = ""
        self.topic_words: frozenset[str] = frozenset()
        self.question: frozenset[str] = frozenset()


class Blackboard:
    """Thread-safe, bounded, in-memory context board keyed by call id."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._calls: OrderedDict[str, _Call] = OrderedDict()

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
    def _check_epoch_locked(call: _Call, epoch: int) -> None:
        # The whole point of the epoch: checked under the same lock as the
        # write, so a bump cannot slip between the check and the insert.
        if int(epoch) < call.epoch:
            raise StaleEpoch(f"epoch {epoch} was cancelled (now {call.epoch})")

    @staticmethod
    def _check_not_stopped_locked(call: _Call, author: str) -> None:
        if str(author) in call.stopped:
            raise StaleEpoch(f"{author} was stopped")

    @staticmethod
    def _mark_heard_locked(slot: _Slot, claim: str) -> None:
        slot.heard = claim
        slot.corrected = False

    @staticmethod
    def _slot_locked(call: _Call, label: str, fallback: str) -> _Slot:
        key = slot_key(label, fallback)
        slot = call.slots.get(key)
        if slot is None:
            call.next_slot += 1
            slot = call.slots[key] = _Slot(call.next_slot, key, str(label).strip()[:80] or key,
                                           call.topic)
            while len(call.slots) > MAX_SLOTS_PER_CALL:
                victim = next((k for k, s in call.slots.items() if s.question is None), None)
                call.slots.pop(victim if victim is not None else next(iter(call.slots)))
        return slot

    @staticmethod
    def _clean_text(text: object) -> str:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("entry text must be non-empty")
        return text.strip()[:MAX_ENTRY_CHARS]

    @staticmethod
    def _evidence(text: str, confidence: float | None, *, verified: bool, failed: bool) -> dict:
        score = None if confidence is None else max(0.0, min(1.0, float(confidence)))
        return {
            "text": text, "words": _words(text), "confidence": score,
            "verified": verified, "failed": failed,
        }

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
            for key, slot in list(call.slots.items()):
                slot.pending.clear()  # pending belongs to the epoch just cancelled
                if not slot.evidence and slot.question is None:
                    del call.slots[key]
            return call.epoch

    def set_stopped(self, call_id: str, run_id: int, stopped: bool) -> None:
        """Refuse one dispatched run's writes, or accept them again (the stop failed)."""

        author = run_author(run_id)
        with self._lock:
            call = self._calls.get(str(call_id))
            found = call.dispatched.get(int(run_id)) if call is not None else None
            if found is None:
                return
            epoch, key = found
            if stopped:
                call.stopped.add(author)
                slot = call.slots.get(key)
                if slot is not None:
                    slot.pending.discard(int(run_id))
                    if not slot.pending and not slot.evidence and slot.question is None:
                        del call.slots[key]
            elif author in call.stopped:
                call.stopped.discard(author)
                if epoch == call.epoch:
                    self._slot_locked(call, key, author).pending.add(int(run_id))

    # -- writes ---------------------------------------------------------------

    def dispatch(self, call_id: str, run_id: int, label: str = "") -> int:
        """Remember the epoch and slot a run was dispatched under."""

        with self._lock:
            call = self._call_locked(call_id)
            slot = self._slot_locked(call, label, run_author(run_id))
            slot.pending.add(int(run_id))
            call.dispatched[int(run_id)] = (call.epoch, slot.key)
            while len(call.dispatched) > MAX_SLOTS_PER_CALL * 2:
                old, _ = call.dispatched.popitem(last=False)
                call.stopped.discard(run_author(old))
            return call.epoch

    def dispatch_epoch(self, call_id: str, run_id: int) -> int | None:
        with self._lock:
            call = self._calls.get(str(call_id))
            found = call.dispatched.get(int(run_id)) if call is not None else None
            return found[0] if found else None

    def dispatch_slot(self, call_id: str, run_id: int) -> str:
        with self._lock:
            call = self._calls.get(str(call_id))
            found = call.dispatched.get(int(run_id)) if call is not None else None
            return found[1] if found else ""

    def attach(
        self,
        call_id: str,
        *,
        label: str,
        author: str,
        text: str,
        epoch: int,
        confidence: float | None = None,
        verified: bool = False,
        failed: bool = False,
        run_id: int | None = None,
    ) -> str:
        """Attach evidence under the slot for ``label``; raise on a cancelled epoch.

        Returns the slot key. A failed result is recorded but never backs a card.
        """

        body = self._clean_text(text)
        item = self._evidence(body, confidence, verified=verified, failed=failed)
        with self._lock:
            call = self._call_locked(call_id)
            self._check_epoch_locked(call, epoch)
            self._check_not_stopped_locked(call, author)
            slot = self._slot_locked(call, label, str(author))
            slot.evidence[str(author)] = item
            if run_id is not None:
                slot.pending.discard(int(run_id))
            return slot.key

    def verify(
        self, call_id: str, label: str, *, author: str, epoch: int | None = None
    ) -> bool:
        """Mark one author's evidence verified. False when there is nothing to verify."""

        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return False
            if epoch is not None:
                self._check_epoch_locked(call, epoch)
            slot = call.slots.get(slot_key(label, str(author)))
            item = slot.evidence.get(str(author)) if slot is not None else None
            if item is None or item["failed"] or item["verified"]:
                return False
            item["verified"] = True
            return True

    def correct(
        self,
        call_id: str,
        label: str,
        *,
        author: str,
        text: str,
        confidence: float | None = None,
        epoch: int | None = None,
    ) -> bool:
        """Replace a slot's claim with a verified correction.

        The old backers are dropped, not carried over. When the voice already
        spoke the old card it becomes a ``changed`` card (the read sets
        ``interrupt``); when it never did, the replacement is silent. Returns
        whether it was a correction of a heard card.
        """

        body = self._clean_text(text)
        with self._lock:
            call = self._calls.get(str(call_id))
            if call is not None and epoch is not None:
                self._check_epoch_locked(call, epoch)
            slot = call.slots.get(slot_key(label, str(author))) if call is not None else None
            if slot is None or not slot.evidence:
                raise LookupError("no card to correct")
            was_heard = slot.heard is not None
            slot.evidence = OrderedDict(
                {str(author): self._evidence(body, confidence, verified=True, failed=False)}
            )
            slot.topic = call.topic
            slot.pending.clear()
            slot.corrected = was_heard and slot.heard != _claim_of(slot)
            return slot.corrected

    def ask(
        self,
        call_id: str,
        label: str,
        question: str,
        *,
        author: str,
        epoch: int | None = None,
    ) -> str:
        """Pin a ``needs_you`` card: something only the operator can answer."""

        body = self._clean_text(question)
        with self._lock:
            call = self._call_locked(call_id)
            if epoch is not None:
                self._check_epoch_locked(call, epoch)
            self._check_not_stopped_locked(call, author)
            slot = self._slot_locked(call, label, str(author))
            slot.question, slot.asker = body[:MAX_CLAIM_CHARS], str(author)
            slot.heard = None
            return slot.key

    def answer(
        self,
        call_id: str,
        label: str,
        *,
        author: str = "",
        epoch: int | None = None,
    ) -> bool:
        """The operator answered: unpin the card. False when none was pinned."""

        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return False
            if epoch is not None:
                self._check_epoch_locked(call, epoch)
            slot = call.slots.get(slot_key(label, str(author)))
            if slot is None or slot.question is None:
                return False
            del call.slots[slot.key]
            return True

    def user_turn(self, call_id: str, text: str) -> bool:
        """Record the operator's latest turn; True when it started a new topic.

        A turn with at least three content words and none in common with the
        current topic starts a new one. Shorter turns ("and the second one?")
        stay on the topic.
        """

        words = _words(text)
        with self._lock:
            call = self._call_locked(call_id)
            new_topic = len(words) >= 3 and bool(call.topic_words) and not words & call.topic_words
            if new_topic or not call.topic_words:
                if new_topic:
                    call.topic += 1
                call.topic_label = str(text).strip()[:80]
                call.topic_words = words
            else:
                call.topic_words = frozenset(sorted(call.topic_words | words)[:40])
            call.question = words
            return new_topic

    # -- reads ----------------------------------------------------------------

    def read(self, call_id: str, *, max_chars: int | None = None) -> dict:
        """What the voice sees, and the act of hearing it: returned cards are marked heard."""

        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return {
                    "cards": [], "open": "", "new_since_last_read": [], "topic": "",
                    "interrupt": False,
                }
            shown: list[tuple[_Slot, dict]] = []
            unresolved: list[str] = []
            for slot in call.slots.values():
                card = _card(slot)
                if card is not None and (slot.topic == call.topic or slot.question is not None):
                    shown.append((slot, card))
                elif card is None and slot.topic == call.topic and slot.question is None:
                    state = _open_state(slot)
                    if state:
                        unresolved.append(f"{state}: {slot.label}")

            def rank(item: tuple[_Slot, dict]) -> tuple:
                slot, card = item
                relevance = len(_words(slot.label + " " + card["claim"]) & call.question)
                return (-relevance, card["kind"] != KIND_NEEDS_YOU, -card["confidence"], slot.id)

            # Pinned needs_you cards are chosen first, so the cap cannot hide one.
            chosen = sorted(shown, key=lambda i: (i[1]["kind"] != KIND_NEEDS_YOU, *rank(i)))
            chosen = sorted(chosen[:MAX_CARDS], key=rank)
            payload = self._payload(call, chosen, unresolved)
            while max_chars is not None and chosen and (
                len(json.dumps(payload, ensure_ascii=False, separators=(",", ":"))) > max_chars
            ):
                # Drop the lowest-ranked non-pinned card first so max_chars
                # cannot evict a needs_you card while conclusions remain.
                drop = next(
                    (
                        i
                        for i in range(len(chosen) - 1, -1, -1)
                        if chosen[i][1]["kind"] != KIND_NEEDS_YOU
                    ),
                    len(chosen) - 1,
                )
                chosen = chosen[:drop] + chosen[drop + 1 :]
                payload = self._payload(call, chosen, unresolved)
            for slot, card in chosen:
                self._mark_heard_locked(slot, card["claim"])
            return payload

    @staticmethod
    def _payload(call: _Call, chosen: list[tuple[_Slot, dict]], unresolved: list[str]) -> dict:
        new = [card for slot, card in chosen if slot.heard != card["claim"]]
        return {
            "cards": [card for _slot, card in chosen],
            "open": "; ".join(unresolved)[:MAX_OPEN_CHARS],
            "new_since_last_read": [card["id"] for card in new],
            "topic": call.topic_label,
            "interrupt": any(card["kind"] == KIND_CHANGED for card in new),
        }

    def shelf(self, call_id: str) -> list[dict]:
        """Cards of earlier topics: kept, not shown. Never marks anything heard."""

        with self._lock:
            call = self._calls.get(str(call_id))
            if call is None:
                return []
            cards = [(s, _card(s)) for s in call.slots.values() if s.topic != call.topic]
            return [
                card for _s, card in cards
                if card is not None and card["kind"] != KIND_NEEDS_YOU
            ]

    def forget(self, call_id: str) -> None:
        with self._lock:
            self._calls.pop(str(call_id), None)

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()


def _claim_of(slot: _Slot) -> str | None:
    card = _card(slot)
    return card["claim"] if card is not None else None


def _open_state(slot: _Slot) -> str:
    if slot.pending:
        return "working"
    items = list(slot.evidence.values())
    if any(not i["failed"] for i in items):
        return "unconfirmed"
    return "failed" if items else ""


def _score(item: dict, default: float) -> float:
    return default if item["confidence"] is None else item["confidence"]


def _card(slot: _Slot) -> dict | None:
    """The one card a slot shows, or None while it has only unconfirmed drafts."""

    if slot.question is not None:
        return {
            "id": f"c{slot.id}", "kind": KIND_NEEDS_YOU, "claim": slot.question,
            "confidence": 1.0, "support": [slot.asker],
        }
    items = [(author, e) for author, e in slot.evidence.items() if not e["failed"]]
    verified = [(a, e) for a, e in items if e["verified"]]
    if verified:
        lead = max(verified, key=lambda i: _score(i[1], VERIFIED_CONFIDENCE))[1]
    else:
        groups = [[i for i in items if _agree(seed[1], i[1])] for seed in items]
        best = max(groups, key=len, default=[])
        if len(best) < 2:  # a lone draft is not a conclusion
            return None
        lead = max(best, key=lambda i: _score(i[1], DRAFT_CONFIDENCE))[1]
    backers = [a for a, e in items if _agree(lead, e)]
    base = _score(lead, VERIFIED_CONFIDENCE if lead["verified"] else DRAFT_CONFIDENCE)
    return {
        "id": f"c{slot.id}",
        "kind": KIND_CHANGED if slot.corrected else KIND_CONCLUSION,
        "claim": lead["text"][:MAX_CLAIM_CHARS],
        "confidence": round(min(1.0, base + AGREEMENT_BONUS * (len(backers) - 1)), 2),
        "support": backers,
    }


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


def note_dispatch(call_id: str | None, run_id: int, label: str = "") -> None:
    """A delegated run was accepted for ``call_id``. No-op while the toggle is off."""

    if not call_id or not enabled():
        return
    BOARD.dispatch(call_id, run_id, label)


def note_result(call_id: str | None, run_id: int, status: str, output: str) -> bool:
    """Attach a delegated run's terminal result as evidence, at its dispatch epoch.

    Returns True when evidence was attached. A run dispatched before the toggle
    was on has no recorded epoch and is skipped; a run dispatched before a
    barge-in is refused by the epoch check.
    """

    if not call_id or not enabled():
        return False
    epoch = BOARD.dispatch_epoch(call_id, run_id)
    if epoch is None:
        return False
    failed = status != "done"
    text = str(output or "").strip() or ("failed with no output" if failed else "(no output)")
    try:
        BOARD.attach(
            call_id,
            label=BOARD.dispatch_slot(call_id, run_id),
            author=run_author(run_id),
            text=text,
            epoch=epoch,
            failed=failed,
            run_id=run_id,
        )
    except StaleEpoch:
        _log.debug("blackboard dropped a late result from %s", run_author(run_id))
        return False
    return True


def note_needs_you(call_id: str | None, run_id: int, text: str) -> bool:
    """A run is waiting on the operator: pin a needs_you card at its dispatch epoch."""

    if not call_id or not enabled():
        return False
    epoch = BOARD.dispatch_epoch(call_id, run_id)
    if epoch is None:
        return False
    try:
        BOARD.ask(
            call_id, f"needs you run {int(run_id)}", text, author=run_author(run_id), epoch=epoch
        )
    except StaleEpoch:
        _log.debug("blackboard dropped a stale approval prompt from %s", run_author(run_id))
        return False
    return True


def note_answered(call_id: str | None, run_id: int) -> None:
    if call_id and enabled():
        BOARD.answer(call_id, f"needs you run {int(run_id)}")


def on_user_turn(call_id: str | None, text: str) -> None:
    """The operator spoke: track the current question and topic."""

    if call_id and enabled() and text:
        BOARD.user_turn(call_id, text)


def on_barge_in(call_id: str | None) -> int | None:
    """The operator interrupted a response: bump the call's epoch when enabled."""

    if not call_id or not enabled():
        return None
    return BOARD.bump(call_id, "barge-in")


def on_stop_work(call_id: str | None, run_id: int, stopped: bool = True) -> None:
    """The operator stopped one run: refuse its writes, or lift that if the stop failed."""

    if call_id and enabled():
        BOARD.set_stopped(call_id, run_id, stopped)


def note_call_end(call_id: str | None) -> None:
    """The call ended: discard its board. Safe with the toggle off (nothing is there)."""

    if call_id:
        BOARD.forget(call_id)


def reset_for_tests() -> None:
    BOARD.reset()


__all__ = [
    "AGREE_OVERLAP",
    "BOARD",
    "KIND_CHANGED",
    "KIND_CONCLUSION",
    "KIND_NEEDS_YOU",
    "MAX_CALLS",
    "MAX_CARDS",
    "MAX_CLAIM_CHARS",
    "MAX_ENTRY_CHARS",
    "MAX_SLOTS_PER_CALL",
    "Blackboard",
    "StaleEpoch",
    "enabled",
    "note_answered",
    "note_call_end",
    "note_dispatch",
    "note_needs_you",
    "note_result",
    "on_barge_in",
    "on_stop_work",
    "on_user_turn",
    "reset_for_tests",
    "run_author",
    "slot_key",
]
