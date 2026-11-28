"""Experimental lanes blackboard — versioned entries, epochs, and the off switch."""

from __future__ import annotations

import json
import threading
import time

import fake_realtime as fr
import pytest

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


# -- the module itself ---------------------------------------------------------


def test_a_correction_supersedes_and_keeps_history():
    board = talk_blackboard.Blackboard()
    first = board.write(CALL, author="small", text="Paris is in Spain", epoch=0, confidence=0.4)
    fixed = board.correct(CALL, first, author="large", text="Paris is in France", confidence=0.9)

    current = board.read(CALL)["entries"]
    assert [entry["id"] for entry in current] == [fixed]
    assert current[0]["status"] == "corrected"
    assert current[0]["supersedes"] == first
    assert [entry["text"] for entry in board.history(CALL, fixed)] == [
        "Paris is in Spain",
        "Paris is in France",
    ]
    with pytest.raises(LookupError):
        board.correct(CALL, first, author="large", text="again")


def test_verify_marks_only_a_current_draft():
    board = talk_blackboard.Blackboard()
    entry = board.write(CALL, author="small", text="draft", epoch=0)
    assert board.verify(CALL, entry, author="large") is True
    assert board.read(CALL)["entries"][0]["status"] == "verified"
    assert board.verify(CALL, entry, author="large") is False  # no longer a draft
    assert board.verify("other-call", entry, author="large") is False


def test_a_write_from_a_cancelled_epoch_is_refused():
    """The kill switch: after a bump, late results cannot reach the board."""

    board = talk_blackboard.Blackboard()
    started_under = board.epoch(CALL)
    assert board.bump(CALL, "barge-in") == started_under + 1
    with pytest.raises(talk_blackboard.StaleEpoch):
        board.write(CALL, author="run 1", text="late result", epoch=started_under)
    assert board.read(CALL)["entries"] == []
    # The current epoch still accepts writes.
    board.write(CALL, author="run 2", text="fresh", epoch=board.epoch(CALL))
    assert [entry["text"] for entry in board.read(CALL)["entries"]] == ["fresh"]


def test_read_hides_older_epochs_and_bounds_its_output():
    board = talk_blackboard.Blackboard()
    board.write(CALL, author="a", text="before", epoch=0)
    board.bump(CALL, "barge-in")
    for index in range(20):
        board.write(CALL, author="a", text=f"after {index}", epoch=1)
    seen = board.read(CALL, limit=99)
    assert seen["epoch"] == 1
    assert len(seen["entries"]) == talk_blackboard.MAX_READ_LIMIT
    assert seen["entries"][-1]["text"] == "after 19"
    assert all(entry["epoch"] == 1 for entry in seen["entries"])


def test_entries_calls_and_text_are_bounded():
    board = talk_blackboard.Blackboard()
    for index in range(talk_blackboard.MAX_ENTRIES_PER_CALL + 5):
        board.write(CALL, author="a", text=f"x{index}", epoch=0)
    entry = board.write(CALL, author="a", text="y" * 5_000, epoch=0)
    assert len(board.history(CALL, entry)[0]["text"]) == talk_blackboard.MAX_ENTRY_CHARS
    for index in range(talk_blackboard.MAX_CALLS + 3):
        board.write(f"call-{index}", author="a", text="z", epoch=0)
    assert len(board._calls) == talk_blackboard.MAX_CALLS
    with pytest.raises(ValueError):
        board.write(CALL, author="a", text="  ", epoch=0)
    with pytest.raises(ValueError):
        board.write(CALL, author="a", text="ok", epoch=0, status="final")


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


def test_a_delegated_result_lands_as_an_entry(board_on):
    run_id, gate = _start_gated_run()
    thinking = json.loads(talk_tools.execute_talk_tool("read_blackboard", {}))
    assert thinking["lanes"] == {f"run {run_id}": "thinking"}
    assert thinking["entries"] == []

    gate.set()
    _wait_terminal(run_id)
    board = json.loads(talk_tools.execute_talk_tool("read_blackboard", {}))

    assert board["epoch"] == 0
    assert board["lanes"] == {f"run {run_id}": "answered"}
    [entry] = board["entries"]
    assert entry["author"] == f"run {run_id}"
    assert entry["status"] == "draft"
    assert entry["kind"] == "answer"
    assert entry["text"] == "the answer is 42"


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

    # The run itself is unaffected — only the board refuses the late write.
    assert run["status"] == "done" and run["output"] == "stale answer"
    # Refused at write time, not merely hidden by read()'s epoch filter.
    assert talk_blackboard.BOARD._calls[CALL].entries == {}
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


def test_a_failed_run_is_written_as_an_error(board_on):
    def worker(_run_id: int) -> str:
        raise RuntimeError("boom")

    run_id = talk_runs.start_run("agent", "explode", worker)
    _wait_terminal(run_id)
    board = json.loads(talk_tools.execute_talk_tool("read_blackboard", {}))
    assert board["lanes"] == {f"run {run_id}": "failed"}
    assert board["entries"][0]["kind"] == "error"
    assert "boom" in board["entries"][0]["text"]


def test_a_broken_board_never_fails_a_run(board_on, monkeypatch):
    def boom(*_args):
        raise RuntimeError("board exploded")

    monkeypatch.setattr(talk_blackboard, "note_result", boom)
    monkeypatch.setattr(talk_blackboard, "note_dispatch", boom)
    run_id, gate = _start_gated_run()
    gate.set()
    assert _wait_terminal(run_id)["status"] == "done"


def test_read_blackboard_fits_the_spoken_output_bound(board_on):
    for index in range(talk_blackboard.MAX_READ_LIMIT):
        talk_blackboard.BOARD.write(CALL, author="a", text=f"{index} " + "w" * 900, epoch=0)
    text = talk_tools.execute_talk_tool("read_blackboard", {"limit": 12})
    payload = json.loads(text)  # never torn mid-object
    assert len(text) <= talk_tools.MAX_OUTPUT_CHARS
    assert payload["entries"][-1]["text"].startswith("11 ")


def test_read_blackboard_without_a_bound_call(board_on):
    talk_runs.detach_owner()
    assert talk_tools.execute_talk_tool("read_blackboard", {}).startswith("No call is bound")


def test_read_blackboard_is_classified_read_only():
    assert "read_blackboard" in talk_operator_auth.READ_ONLY_TALK_TOOLS
    assert "read_blackboard" not in talk_operator_auth.MUTATING_TALK_TOOLS
