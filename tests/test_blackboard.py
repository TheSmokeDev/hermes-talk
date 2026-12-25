"""Experimental lanes context board: slots, cards, heard tracking, epochs, the off switch."""

from __future__ import annotations

import contextlib
import json
import threading
import time
import types

import fake_realtime as fr
import pytest

import talk_apiserver
import talk_approvals
import talk_blackboard
import talk_config
import talk_host
import talk_operator_auth
import talk_runs
import talk_tools
import talk_vault

CALL = "ts-board"


@pytest.fixture(autouse=True)
def bound_call(monkeypatch):
    monkeypatch.delenv("TALK_LANES_BLACKBOARD", raising=False)
    talk_host.bind_ctx(None)
    talk_runs.reset_for_tests()
    talk_blackboard.reset_for_tests()
    talk_runs.attach_owner(
        talk_session_id=CALL,
        generation_id="gen-board",
        hermes_session_id=None,
        operator="test",
        profile=None,
    )
    monkeypatch.setattr(talk_vault, "available", lambda: False)
    yield
    talk_runs.reset_for_tests()
    talk_blackboard.reset_for_tests()


@pytest.fixture
def board_on(monkeypatch):
    monkeypatch.setenv("TALK_LANES_BLACKBOARD", "1")


def _wait_terminal(run_id: int, timeout: float = 3.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        run = talk_runs.get_run(run_id)
        if run and run["status"] in talk_runs.TERMINAL_STATUSES:
            return run
        time.sleep(0.01)
    raise AssertionError(f"run {run_id} never finished")


def _start_gated_run(output: str = "the answer is 42"):
    gate = threading.Event()

    def worker(_run_id: int) -> str:
        assert gate.wait(3.0)
        return output

    run_id = talk_runs.start_run("agent", "look it up", worker)
    return run_id, gate


def _wait_for(check, timeout: float = 3.0) -> None:
    deadline = time.time() + timeout
    while not check():
        assert time.time() < deadline, "condition never became true"
        time.sleep(0.01)


# -- slots and cards ------------------------------------------------------------


def _verified(board, label, text, *, author="run 1", confidence=None, epoch=0):
    board.attach(
        CALL, label=label, author=author, text=text, epoch=epoch, confidence=confidence,
        verified=True,
    )


def test_the_slot_rule_is_the_normalised_task_label():
    assert talk_blackboard.slot_key("Did the run PASS?  ") == "did the run pass"
    assert talk_blackboard.slot_key("did the run pass") == "did the run pass"
    assert talk_blackboard.slot_key("", "run 7") == "run 7"
    board = talk_blackboard.Blackboard()
    one = board.attach(CALL, label="Did the run pass?", author="run 1", text="yes", epoch=0)
    two = board.attach(CALL, label="did the run pass", author="run 2", text="yes", epoch=0)
    other = board.attach(CALL, label="why is CI red", author="run 3", text="flaky", epoch=0)
    fallback = board.attach(CALL, label="", author="run 4", text="odd", epoch=0)
    assert one == two != other
    assert fallback == "run 4"


def test_a_lone_draft_stays_off_the_cards_and_shows_in_open():
    board = talk_blackboard.Blackboard()
    board.dispatch(CALL, 1, "did the run pass")
    assert board.read(CALL)["open"] == "working: did the run pass"
    board.attach(
        CALL, label="did the run pass", author="run 1", text="yes it passed", epoch=0, run_id=1
    )
    seen = board.read(CALL)
    assert seen["cards"] == []
    assert seen["open"] == "unconfirmed: did the run pass"


def test_a_verified_result_is_one_card_with_claim_confidence_and_support():
    board = talk_blackboard.Blackboard()
    _verified(board, "did the run pass", "the run passed", author="run 1", confidence=0.9)
    [card] = board.read(CALL)["cards"]
    assert card["kind"] == "conclusion"
    assert card["claim"] == "the run passed"
    assert card["confidence"] == 0.9
    assert card["support"] == ["run 1"]


def test_two_independent_runs_that_agree_raise_confidence_never_add_cards():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="did the run pass", author="run 1", text="Tests passed on main",
                 epoch=0)
    assert board.read(CALL)["cards"] == []  # one draft is not a conclusion
    board.attach(CALL, label="did the run pass", author="run 2", text="main tests passed", epoch=0)
    [card] = board.read(CALL)["cards"]
    assert card["support"] == ["run 1", "run 2"]
    assert card["confidence"] == 0.6  # draft 0.5 + 0.1 for the second backer


def test_the_same_run_twice_or_two_disagreeing_runs_do_not_agree():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="q", author="run 1", text="tests passed on main", epoch=0)
    board.attach(CALL, label="q", author="run 1", text="tests passed on main", epoch=0)
    board.attach(CALL, label="q", author="run 2", text="build failed on the arm runner", epoch=0)
    assert board.read(CALL)["cards"] == []


def test_a_failed_run_never_backs_a_card_but_is_reported_open():
    board = talk_blackboard.Blackboard()
    board.dispatch(CALL, 1, "q")
    board.attach(CALL, label="q", author="run 1", text="boom", epoch=0, failed=True, run_id=1)
    seen = board.read(CALL)
    assert seen["cards"] == [] and seen["open"] == "failed: q"


def test_the_board_shows_at_most_five_cards_ranked_relevance_then_needs_you_then_confidence():
    board = talk_blackboard.Blackboard()
    board.user_turn(CALL, "why is ci red on main")
    for index in range(6):
        _verified(board, f"topic{index}", f"claim{index} alpha", author=f"run {index}",
                  confidence=0.5 + index / 20)
    _verified(board, "ci red main", "flaky test", author="run 9", confidence=0.1)
    board.ask(CALL, "approval", "approve the deploy", author="run 8")
    cards = board.read(CALL)["cards"]
    assert len(cards) == talk_blackboard.MAX_CARDS == 5
    # relevant to the question first (despite the lowest confidence), then the
    # needs_you card, then by confidence; the lowest-ranked cards are cut.
    assert [c["claim"] for c in cards] == [
        "flaky test", "approve the deploy", "claim5 alpha", "claim4 alpha", "claim3 alpha",
    ]


def test_a_needs_you_card_is_pinned_until_answered_and_survives_a_topic_change():
    board = talk_blackboard.Blackboard()
    board.user_turn(CALL, "deploy the billing service")
    board.ask(CALL, "approval", "approve the production deploy", author="run 3")
    _verified(board, "billing status", "billing is healthy")
    assert board.user_turn(CALL, "tell me the weather forecast tomorrow") is True
    [card] = board.read(CALL)["cards"]
    assert card["kind"] == "needs_you" and card["claim"] == "approve the production deploy"
    assert board.answer(CALL, "approval") is True
    assert board.read(CALL)["cards"] == []
    assert board.answer(CALL, "approval") is False


def test_needs_you_cards_are_chosen_before_the_cap_cuts():
    board = talk_blackboard.Blackboard()
    for index in range(talk_blackboard.MAX_CARDS + 2):
        _verified(board, f"slot{index}", f"claim{index}", author=f"run {index}", confidence=0.99)
    board.ask(CALL, "approval", "approve it", author="run 99")
    kinds = [c["kind"] for c in board.read(CALL)["cards"]]
    assert kinds.count("needs_you") == 1 and len(kinds) == talk_blackboard.MAX_CARDS


def test_a_user_turn_without_a_shared_word_starts_a_new_topic_and_shelves_the_old_cards():
    board = talk_blackboard.Blackboard()
    assert board.user_turn(CALL, "how is the billing deploy going") is False
    _verified(board, "billing deploy", "billing deploy is green")
    assert board.user_turn(CALL, "and the second one") is False  # short: same topic
    assert board.read(CALL)["topic"] == "how is the billing deploy going"
    assert len(board.read(CALL)["cards"]) == 1
    assert board.user_turn(CALL, "remind me about the dentist appointment") is True
    seen = board.read(CALL)
    assert seen["cards"] == [] and seen["topic"] == "remind me about the dentist appointment"
    assert [c["claim"] for c in board.shelf(CALL)] == ["billing deploy is green"]


# -- heard tracking ---------------------------------------------------------------


def test_reading_marks_cards_heard_so_only_new_ones_are_new():
    board = talk_blackboard.Blackboard()
    _verified(board, "a", "first claim")
    first = board.read(CALL)
    assert first["new_since_last_read"] == [first["cards"][0]["id"]]
    assert board.read(CALL)["new_since_last_read"] == []
    _verified(board, "b", "second claim", author="run 2")
    again = board.read(CALL)
    [second] = [c["id"] for c in again["cards"] if c["claim"] == "second claim"]
    assert again["new_since_last_read"] == [second]
    assert again["interrupt"] is False


def test_correcting_a_heard_card_makes_it_changed_and_interrupts():
    board = talk_blackboard.Blackboard()
    _verified(board, "q", "paris is in spain")
    board.read(CALL)  # the voice has now spoken it
    assert board.correct(CALL, "q", author="run 2", text="paris is in france") is True
    seen = board.read(CALL)
    [card] = seen["cards"]
    assert card["kind"] == "changed" and card["claim"] == "paris is in france"
    assert seen["interrupt"] is True and seen["new_since_last_read"] == [card["id"]]
    after = board.read(CALL)  # heard now: back to a quiet conclusion
    assert after["interrupt"] is False and after["cards"][0]["kind"] == "conclusion"


def test_correcting_an_unheard_card_replaces_it_silently():
    board = talk_blackboard.Blackboard()
    _verified(board, "q", "paris is in spain")
    assert board.correct(CALL, "q", author="run 2", text="paris is in france") is False
    seen = board.read(CALL)
    [card] = seen["cards"]
    assert card["kind"] == "conclusion" and card["claim"] == "paris is in france"
    assert seen["interrupt"] is False


def test_backers_do_not_carry_over_on_a_correction():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="q", author="run 1", text="paris is in spain", epoch=0)
    board.attach(CALL, label="q", author="run 2", text="paris is in spain", epoch=0)
    assert board.read(CALL)["cards"][0]["support"] == ["run 1", "run 2"]
    board.correct(CALL, "q", author="run 3", text="paris is in france", confidence=0.7)
    [card] = board.read(CALL)["cards"]
    assert card["support"] == ["run 3"] and card["confidence"] == 0.7
    with pytest.raises(LookupError):
        board.correct(CALL, "never asked", author="run 3", text="x")


def test_verify_promotes_a_single_draft_to_a_card():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="q", author="run 1", text="a draft", epoch=0)
    assert board.read(CALL)["cards"] == []
    assert board.verify(CALL, "q", author="run 1") is True
    assert board.verify(CALL, "q", author="run 1") is False  # already verified
    assert board.verify(CALL, "q", author="nobody") is False
    assert board.read(CALL)["cards"][0]["claim"] == "a draft"


# -- epochs -----------------------------------------------------------------------


def test_a_write_from_a_cancelled_epoch_is_refused():
    """The kill switch: after a bump, late results cannot reach the board."""

    board = talk_blackboard.Blackboard()
    started_under = board.epoch(CALL)
    assert board.bump(CALL, "barge-in") == started_under + 1
    with pytest.raises(talk_blackboard.StaleEpoch):
        board.attach(CALL, label="q", author="run 1", text="late result", epoch=started_under)
    assert board.read(CALL)["cards"] == []
    board.attach(CALL, label="q", author="run 2", text="fresh", epoch=board.epoch(CALL),
                 verified=True)
    assert [c["claim"] for c in board.read(CALL)["cards"]] == ["fresh"]


def test_a_bump_clears_work_that_was_still_pending():
    board = talk_blackboard.Blackboard()
    board.dispatch(CALL, 1, "q")
    board.bump(CALL, "barge-in")
    assert board.read(CALL)["open"] == ""


def test_text_slots_and_calls_are_bounded():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="big", author="a", text="y" * 5_000, epoch=0, verified=True)
    assert len(board.read(CALL)["cards"][0]["claim"]) == talk_blackboard.MAX_CLAIM_CHARS
    for index in range(talk_blackboard.MAX_SLOTS_PER_CALL + 5):
        board.attach(CALL, label=f"slot {index}", author="a", text="z", epoch=0)
    assert len(board._calls[CALL].slots) == talk_blackboard.MAX_SLOTS_PER_CALL
    for index in range(talk_blackboard.MAX_CALLS + 3):
        board.attach(f"call-{index}", label="q", author="a", text="z", epoch=0)
    assert len(board._calls) == talk_blackboard.MAX_CALLS
    with pytest.raises(ValueError):
        board.attach(CALL, label="q", author="a", text="  ", epoch=0)


def test_forget_discards_the_board_at_call_end():
    board = talk_blackboard.Blackboard()
    _verified(board, "q", "a claim")
    board.forget(CALL)
    assert board.read(CALL)["cards"] == [] and CALL not in board._calls


def test_the_toggle_reads_env_first_then_the_plugin_setting(monkeypatch):
    assert talk_config.lanes_blackboard() is False
    monkeypatch.setattr(talk_config, "plugin_setting", {"lanes_blackboard": True}.get)
    assert talk_config.lanes_blackboard() is True
    monkeypatch.setenv("TALK_LANES_BLACKBOARD", "off")  # env wins
    assert talk_config.lanes_blackboard() is False
    monkeypatch.setenv("TALK_LANES_BLACKBOARD", "maybe")
    with pytest.raises(talk_config.TalkConfigError, match="TALK_LANES_BLACKBOARD"):
        talk_config.lanes_blackboard()
    # The integration helpers treat junk as off rather than breaking a call.
    assert talk_blackboard.enabled() is False


# -- off by default: today's behaviour, unchanged -------------------------------


def test_toggle_off_advertises_exactly_todays_tools(board_on, monkeypatch):
    on = talk_tools.default_talk_tools(pausable=True)
    monkeypatch.delenv("TALK_LANES_BLACKBOARD")
    off = talk_tools.default_talk_tools(pausable=True)

    assert "read_blackboard" not in {tool["name"] for tool in off}
    assert [tool["name"] for tool in on][-1] == "read_blackboard"
    # Byte-identical: the off list is the on list minus the one new schema.
    assert json.dumps(off, sort_keys=True) == json.dumps(on[:-1], sort_keys=True)


def test_toggle_off_leaves_runs_and_barge_in_untouched():
    run_id, gate = _start_gated_run()
    recorder = fr.run_neutral_transcript(
        [fr.rt_response_started("resp_A"), fr.rt_audio(b"\x01", response_id="resp_A"),
         fr.rt_speech_started()]
    )
    gate.set()
    run = _wait_terminal(run_id)

    assert recorder.command_types == ["CancelResponse"]
    assert run["status"] == "done" and run["output"] == "the answer is 42"
    assert talk_blackboard.BOARD._calls == {}
    assert talk_tools.execute_talk_tool("read_blackboard", {}).startswith(
        "The lanes blackboard is off"
    )


# -- on: the seams --------------------------------------------------------------


def _start_run(label: str, output: str):
    return talk_runs.start_run("agent", label, lambda _run_id: output)


def _read() -> dict:
    return json.loads(talk_tools.execute_talk_tool("read_blackboard", {}))


def test_read_blackboard_returns_the_documented_shape(board_on):
    fr.run_neutral_transcript([fr.rt_user_said("did the run pass on main")])
    one = _start_run("did the run pass", "Tests passed on main")
    two = _start_run("Did the run pass?", "main tests passed")
    _wait_terminal(one)
    _wait_terminal(two)
    board = _read()

    assert set(board) == {"cards", "open", "new_since_last_read", "topic", "interrupt"}
    [card] = board["cards"]
    assert card["support"] == [f"run {one}", f"run {two}"]
    assert card["kind"] == "conclusion" and card["confidence"] == 0.6
    assert board["topic"] == "did the run pass on main"
    assert board["new_since_last_read"] == [card["id"]] and board["interrupt"] is False
    assert _read()["new_since_last_read"] == []  # the voice heard it


def test_a_single_delegated_result_is_open_not_a_card(board_on):
    run_id, gate = _start_gated_run()
    assert _read()["open"] == "working: look it up"
    gate.set()
    _wait_terminal(run_id)
    board = _read()
    assert board["cards"] == [] and board["open"] == "unconfirmed: look it up"


def test_a_result_that_lands_after_a_barge_in_is_dropped(board_on):
    run_id, gate = _start_gated_run("stale answer")
    recorder = fr.run_neutral_transcript(
        [fr.rt_response_started("resp_A"), fr.rt_audio(b"\x01", response_id="resp_A"),
         fr.rt_speech_started()]
    )
    assert recorder.command_types == ["CancelResponse"]
    assert talk_blackboard.BOARD.epoch(CALL) == 1

    gate.set()
    run = _wait_terminal(run_id)

    # The run itself is unaffected; only the board refuses the late write.
    assert run["status"] == "done" and run["output"] == "stale answer"
    # Refused at write time: no evidence reached any slot.
    assert all(not s.evidence for s in talk_blackboard.BOARD._calls[CALL].slots.values())
    board = talk_tools.execute_talk_tool("read_blackboard", {})
    assert board == "The blackboard is empty for epoch 1: nothing has landed yet."


def test_speech_while_idle_does_not_bump_the_epoch(board_on):
    fr.run_neutral_transcript([fr.rt_speech_started()])
    fr.run_transcript([fr.speech_started()])
    assert talk_blackboard.BOARD.epoch(CALL) == 0


def test_the_wire_relay_path_bumps_too(board_on):
    recorder = fr.run_transcript(
        [fr.response_created(), fr.audio_delta(b"\x01"), fr.speech_started()]
    )
    assert recorder.sent == [{"type": "response.cancel"}]
    assert talk_blackboard.BOARD.epoch(CALL) == 1


def test_a_failed_run_is_open_as_failed(board_on):
    def worker(_run_id: int) -> str:
        raise RuntimeError("boom")

    run_id = talk_runs.start_run("agent", "explode", worker)
    _wait_terminal(run_id)
    board = _read()
    assert board["cards"] == [] and board["open"] == "failed: explode"


def test_a_broken_board_never_fails_a_run(board_on, monkeypatch):
    def boom(*_args):
        raise RuntimeError("board exploded")

    monkeypatch.setattr(talk_blackboard, "note_result", boom)
    monkeypatch.setattr(talk_blackboard, "note_dispatch", boom)
    run_id, gate = _start_gated_run()
    gate.set()
    assert _wait_terminal(run_id)["status"] == "done"


def test_a_pending_approval_pins_a_needs_you_card_until_answered(board_on):
    run_id, gate = _start_gated_run()
    talk_approvals._register(run_id, "api-run", {"description": "delete the build cache"})
    [card] = _read()["cards"]
    assert card["kind"] == "needs_you" and card["claim"] == "delete the build cache"
    talk_approvals._clear(run_id)
    assert _read()["cards"] == []
    gate.set()
    talk_approvals.reset_for_tests()


def test_a_user_turn_reaches_the_board_through_the_relay(board_on):
    fr.run_transcript(
        [{"type": "conversation.item.input_audio_transcription.completed",
          "transcript": "how is the billing deploy going"}]
    )
    assert talk_blackboard.BOARD._calls[CALL].topic_label == "how is the billing deploy going"


def test_the_call_ending_discards_the_board(board_on):
    run_id, gate = _start_gated_run()
    assert CALL in talk_blackboard.BOARD._calls
    talk_runs.detach_owner()
    assert CALL not in talk_blackboard.BOARD._calls
    gate.set()
    _wait_terminal(run_id)


def test_read_blackboard_fits_the_spoken_output_bound(board_on):
    for index in range(talk_blackboard.MAX_CARDS):
        _verified(talk_blackboard.BOARD, f"slot{index}", f"{index} " + "w" * 900,
                  author=f"run {index}")
    text = talk_tools.execute_talk_tool("read_blackboard", {})
    payload = json.loads(text)  # never torn mid-object
    assert len(text) <= talk_tools.MAX_OUTPUT_CHARS
    assert payload["cards"]


def test_read_blackboard_without_a_bound_call(board_on):
    talk_runs.detach_owner()
    assert talk_tools.execute_talk_tool("read_blackboard", {}).startswith("No call is bound")


def test_read_blackboard_is_classified_read_only():
    assert "read_blackboard" in talk_operator_auth.READ_ONLY_TALK_TOOLS
    assert "read_blackboard" not in talk_operator_auth.MUTATING_TALK_TOOLS


# -- review regressions: epochs, truncation, confidence, shelving, concurrency --


def test_stale_epoch_is_refused_by_ask_verify_correct_and_answer(board_on):
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="q", author="run 1", text="draft", epoch=0)
    board.ask(CALL, "approval", "ok?", author="run 2", epoch=0)
    board.bump(CALL, "barge-in")

    with pytest.raises(talk_blackboard.StaleEpoch):
        board.ask(CALL, "late", "still ok?", author="run 3", epoch=0)
    with pytest.raises(talk_blackboard.StaleEpoch):
        board.verify(CALL, "q", author="run 1", epoch=0)
    with pytest.raises(talk_blackboard.StaleEpoch):
        board.correct(CALL, "q", author="run 1", text="changed", epoch=0)
    with pytest.raises(talk_blackboard.StaleEpoch):
        board.answer(CALL, "approval", epoch=0)
    # Answering in the current epoch (or without an epoch guard) still unpins.
    assert board.answer(CALL, "approval", epoch=1) is True

    # End-to-end: a run dispatched before barge-in cannot pin a needs_you card.
    run_id, gate = _start_gated_run()
    talk_blackboard.on_barge_in(CALL)
    talk_approvals._register(run_id, "api-run", {"description": "stale approval"})
    assert talk_blackboard.BOARD.read(CALL)["cards"] == []
    talk_approvals._clear(run_id)
    gate.set()
    _wait_terminal(run_id)
    talk_approvals.reset_for_tests()


def test_max_chars_drops_conclusions_before_pinned_needs_you_and_keeps_dropped_unheard():
    board = talk_blackboard.Blackboard()
    board.user_turn(CALL, "why is ci red on main")
    _verified(board, "ci red main one", "ci red main " + "a" * 180, author="run 1", confidence=0.9)
    _verified(board, "ci red main two", "ci red main " + "b" * 180, author="run 2", confidence=0.8)
    board.ask(CALL, "approval", "approve deploy now", author="run 3")

    full = board.read(CALL)
    assert len(full["cards"]) == 3
    # Reset heard state so we measure fresh truncation behaviour.
    for slot in board._calls[CALL].slots.values():
        slot.heard = None

    # Budget fits the needs_you card plus one conclusion, not all three.
    budget = len(json.dumps(full, ensure_ascii=False, separators=(",", ":"))) - 120
    trimmed = board.read(CALL, max_chars=budget)
    assert any(c["kind"] == talk_blackboard.KIND_NEEDS_YOU for c in trimmed["cards"])
    assert len(trimmed["cards"]) < 3

    # Dropped cards were never returned, so they stay unheard on the next read.
    dropped_ids = {c["id"] for c in full["cards"]} - {c["id"] for c in trimmed["cards"]}
    follow_up = board.read(CALL)
    assert set(follow_up["new_since_last_read"]) == dropped_ids


def test_explicit_zero_confidence_is_preserved_and_loses_to_higher_confidence():
    board = talk_blackboard.Blackboard()
    _verified(board, "v-only", "zero claim", author="run 1", confidence=0.0)
    assert board.read(CALL)["cards"][0]["confidence"] == 0.0

    _verified(board, "v-pair", "zero claim", author="run 1", confidence=0.0)
    _verified(board, "v-pair", "better claim", author="run 2", confidence=0.6)
    pair = next(
        c for c in board.read(CALL)["cards"] if c["claim"] in {"zero claim", "better claim"}
    )
    assert pair["claim"] == "better claim" and pair["confidence"] == 0.6

    board.attach(
        CALL, label="d-pair", author="run 1", text="tests passed on main", epoch=0, confidence=0.0
    )
    board.attach(
        CALL, label="d-pair", author="run 2", text="main tests passed", epoch=0, confidence=0.3
    )
    draft_card = next(c for c in board.read(CALL)["cards"] if "tests" in c["claim"])
    assert draft_card["claim"] == "main tests passed" and draft_card["confidence"] == 0.4


def test_correcting_a_shelved_card_brings_it_back_and_clears_pending():
    board = talk_blackboard.Blackboard()
    board.user_turn(CALL, "how is the billing deploy going")
    board.dispatch(CALL, 1, "billing deploy")
    _verified(board, "billing deploy", "billing deploy is green")
    board.read(CALL)  # heard on topic 0
    board.dispatch(CALL, 2, "billing deploy")  # still pending on the slot

    assert board.user_turn(CALL, "remind me about the dentist appointment") is True
    assert board.read(CALL)["cards"] == []
    assert len(board.shelf(CALL)) == 1

    assert board.correct(CALL, "billing deploy", author="run 3", text="billing deploy failed")
    seen = board.read(CALL)
    [card] = seen["cards"]
    assert card["kind"] == talk_blackboard.KIND_CHANGED
    assert card["claim"] == "billing deploy failed"
    assert seen["interrupt"] is True
    assert board.shelf(CALL) == []
    assert not board._calls[CALL].slots["billing deploy"].pending


def test_empty_label_slots_can_be_verified_corrected_and_answered():
    board = talk_blackboard.Blackboard()
    board.attach(CALL, label="", author="run 1", text="draft claim", epoch=0)
    assert board.verify(CALL, "", author="run 1") is True
    assert [c["claim"] for c in board.read(CALL)["cards"]] == ["draft claim"]

    assert board.correct(CALL, "", author="run 1", text="fixed claim") is True
    seen = board.read(CALL)
    assert seen["interrupt"] is True and seen["cards"][0]["claim"] == "fixed claim"

    board.ask(CALL, "", "approve empty label?", author="run 2")
    assert any(c["kind"] == talk_blackboard.KIND_NEEDS_YOU for c in board.read(CALL)["cards"])
    assert board.answer(CALL, "", author="run 2") is True
    assert all(c["kind"] != talk_blackboard.KIND_NEEDS_YOU for c in board.read(CALL)["cards"])


def _read_open() -> str:
    return talk_blackboard.BOARD.read(CALL)["open"]


def _stop_seams(monkeypatch, lane: str, *, ok: bool) -> None:
    if lane == "detached":
        monkeypatch.setattr(talk_runs, "terminate_process", lambda _run_id: ok)
        monkeypatch.setattr(talk_runs, "wait_process", lambda *_a, **_k: 0)
        return

    def stop_run(_api_run_id: str) -> None:
        if not ok:
            raise RuntimeError("server said no")

    monkeypatch.setattr(talk_apiserver, "stop_run", stop_run)


def _start_lane_run(lane: str, label: str, output: str):
    gate = threading.Event()

    def worker(_run_id: int) -> str:
        assert gate.wait(3.0)
        return output

    meta = {"lane": talk_host.LANE_API_SERVER, "api_run_id": "api-1"} if lane == "api" else None
    return talk_runs.start_run("agent", label, worker, meta=meta), gate


@pytest.mark.parametrize("lane", ["detached", "api"])
@pytest.mark.parametrize("ok", [True, False])
def test_stop_work_refuses_only_the_stopped_run_and_only_if_the_stop_worked(
    board_on, monkeypatch, lane, ok
):
    _stop_seams(monkeypatch, lane, ok=ok)
    stopped, gate_a = _start_lane_run(lane, "first job", "late answer after stop")
    other, gate_b = _start_lane_run("detached", "second job", "the other answer")
    talk_tools.execute_talk_tool("stop_work", {"target": str(stopped)})
    working = {"working: second job"} | (set() if ok else {"working: first job"})
    assert set(_read()["open"].split("; ")) == working
    assert talk_blackboard.note_needs_you(CALL, stopped, "approve the first?") is (not ok)
    assert talk_blackboard.note_needs_you(CALL, other, "approve the second?") is True

    gate_a.set()
    gate_b.set()
    assert _wait_terminal(stopped)["output"] == "late answer after stop"
    _wait_terminal(other)
    slots = talk_blackboard.BOARD._calls[CALL].slots
    _wait_for(lambda: "second job" in slots and slots["second job"].evidence)
    assert slots["second job"].evidence[f"run {other}"]["text"] == "the other answer"
    if ok:
        assert "first job" not in slots
    else:
        _wait_for(lambda: "first job" in slots and slots["first job"].evidence)
    assert talk_blackboard.BOARD.epoch(CALL) == 0


@pytest.mark.parametrize("finishes_first", [False, True])
def test_a_stop_that_fails_late_lets_the_run_back_on_the_board(
    board_on, monkeypatch, finishes_first
):
    answered = threading.Event()

    def stop_run(_api_run_id: str) -> None:
        assert answered.wait(3.0)
        raise RuntimeError("server said no")

    monkeypatch.setattr(talk_apiserver, "stop_run", stop_run)
    monkeypatch.setattr(talk_host, "STOP_CONFIRM_WAIT_S", 0.01)
    run_id, gate = _start_lane_run("api", "first job", "finished anyway")
    assert "hasn't answered yet" in talk_host.host().stop_work(str(run_id))
    assert _read_open() == ""
    if finishes_first:
        gate.set()
        _wait_terminal(run_id)
        answered.set()
    else:
        answered.set()
        _wait_for(lambda: _read_open() == "working: first job")
        gate.set()
    _wait_for(lambda: _read_open() == "unconfirmed: first job")


def test_stopping_a_subagent_leaves_the_runs_on_the_board(board_on, monkeypatch):
    module = types.SimpleNamespace(interrupt_subagent=lambda _target: True)
    monkeypatch.setattr(talk_host, "_delegation_module", lambda: module)
    run_id, gate = _start_gated_run()
    assert "Asked sa-1 to stop" in talk_host.host().stop_work("sa-1")
    gate.set()
    _wait_terminal(run_id)
    slots = talk_blackboard.BOARD._calls[CALL].slots
    _wait_for(lambda: slots["look it up"].evidence)


def test_a_bump_cannot_land_between_the_epoch_check_and_the_write(monkeypatch):
    board = talk_blackboard.Blackboard()
    bumped = threading.Event()
    real_check = board._check_epoch_locked

    def bump() -> None:
        board.bump(CALL, "barge-in")
        bumped.set()

    thread = threading.Thread(target=bump)
    landed_early: list[bool] = []

    def check(call, epoch) -> None:
        real_check(call, epoch)
        thread.start()  # the bump races in right after the check passed
        landed_early.append(bumped.wait(0.2))

    monkeypatch.setattr(board, "_check_epoch_locked", check)
    board.attach(CALL, label="q", author="run 1", text="claim", epoch=0)
    thread.join(timeout=5.0)
    assert landed_early == [False]
    assert bumped.is_set() and board.epoch(CALL) == 1


def test_read_blackboard_tool_reports_interrupt_changed_and_unheard_on_truncation(
    board_on, monkeypatch
):
    _verified(talk_blackboard.BOARD, "deploy", "deploy is green", author="run 1")
    first = _read()
    assert first["interrupt"] is False and first["cards"][0]["kind"] == "conclusion"

    assert talk_blackboard.BOARD.correct(CALL, "deploy", author="run 2", text="deploy failed")
    second = _read()
    assert second["interrupt"] is True
    assert second["cards"][0]["kind"] == "changed"
    assert second["new_since_last_read"] == [second["cards"][0]["id"]]
    third = _read()
    assert third["interrupt"] is False and third["cards"][0]["kind"] == "conclusion"

    # Cards dropped by the tool's output cap remain unheard until a later read fits them.
    _verified(talk_blackboard.BOARD, "a", "alpha " + "x" * 180, author="run 3", confidence=0.9)
    _verified(talk_blackboard.BOARD, "b", "beta " + "y" * 180, author="run 4", confidence=0.4)
    monkeypatch.setattr(talk_tools, "MAX_OUTPUT_CHARS", 420)
    capped = _read()
    returned_ids = {c["id"] for c in capped["cards"]}
    assert len(returned_ids) < 3

    monkeypatch.setattr(talk_tools, "MAX_OUTPUT_CHARS", 4_000)
    uncapped = _read()
    already_heard = {first["cards"][0]["id"]}
    expected_unheard = ({c["id"] for c in uncapped["cards"]} - already_heard) - returned_ids
    assert expected_unheard and set(uncapped["new_since_last_read"]) == expected_unheard


def test_concurrent_board_operations_stay_consistent():
    board = talk_blackboard.Blackboard()
    errors: list[Exception] = []
    start = threading.Barrier(5)

    def writer(idx: int) -> None:
        start.wait()
        try:
            for step in range(40):
                epoch = board.epoch(CALL)
                with contextlib.suppress(talk_blackboard.StaleEpoch):
                    board.attach(
                        CALL, label=f"slot {idx % 3}", author=f"run {idx}",
                        text=f"claim {idx} {step}", epoch=epoch, verified=True,
                    )
                board.read(CALL, max_chars=500)
        except Exception as exc:  # noqa: BLE001 - capture any thread failure
            errors.append(exc)

    def mutator() -> None:
        start.wait()
        try:
            for step in range(30):
                board.user_turn(CALL, f"topic alpha{step} beta{step} gamma{step}")
                board.bump(CALL, "barge-in")
                if step % 10 == 9:
                    board.forget(CALL)
        except Exception as exc:  # noqa: BLE001 - capture any thread failure
            errors.append(exc)

    threads = [threading.Thread(target=writer, args=(i,)) for i in range(4)]
    threads.append(threading.Thread(target=mutator))
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=10.0)
        assert not thread.is_alive()

    assert errors == []
    assert len(board._calls) <= talk_blackboard.MAX_CALLS
