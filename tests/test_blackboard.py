"""Experimental lanes context board: slots, cards, heard tracking, epochs, the off switch."""

from __future__ import annotations

import json
import threading
import time

import fake_realtime as fr
import pytest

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
