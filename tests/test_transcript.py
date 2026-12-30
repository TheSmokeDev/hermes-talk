from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import fixture_data
import pytest
import wallclock

import talk_config
import talk_transcript


def _long_turn(seed: str) -> str:
    return f"{seed} " + ("durable context " * 12)


def test_capture_writes_one_closed_jsonl_row_per_completed_turn(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)

    capture.append_turn("user", "ship on Friday")
    renamed = capture.path.with_suffix(".moved")
    os.rename(capture.path, renamed)
    os.rename(renamed, capture.path)
    capture.append_turn("assistant", "I will remember that")

    rows = [json.loads(line) for line in capture.path.read_text(encoding="utf-8").splitlines()]
    assert rows == [
        {"role": "user", "text": "ship on Friday"},
        {"role": "assistant", "text": "I will remember that"},
    ]


def test_capture_paths_are_unique_and_contained_even_for_hostile_session_ids(tmp_path):
    first = talk_transcript.TranscriptCapture(tmp_path, session_id="../../outside")
    second = talk_transcript.TranscriptCapture(tmp_path, session_id="../../outside")
    first.append_turn("user", "one")
    second.append_turn("user", "two")

    root = (tmp_path / "state" / "talk-transcripts").resolve()
    assert first.path != second.path
    assert first.path.resolve().parent == root
    assert second.path.resolve().parent == root
    assert "outside" not in first.path.name


def test_capture_refuses_a_transcript_root_symlink_outside_hermes_home(tmp_path, caplog):
    outside = tmp_path / "outside"
    outside.mkdir()
    state = tmp_path / "home" / "state"
    state.mkdir(parents=True)
    try:
        (state / "talk-transcripts").symlink_to(outside, target_is_directory=True)
    except OSError:
        import pytest

        pytest.skip("symlink creation is unavailable")
    capture = talk_transcript.TranscriptCapture(tmp_path / "home")

    capture.append_turn("user", "must stay contained")

    assert list(outside.iterdir()) == []
    assert "unsafe Talk transcript root" in caplog.text


def test_capture_write_failure_is_logged_and_never_breaks_the_call(tmp_path, monkeypatch, caplog):
    capture = talk_transcript.TranscriptCapture(tmp_path)

    def fail_open(*_args, **_kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(Path, "open", fail_open)

    assert capture.append_turn("user", "keep talking") is None
    assert "disk full" in caplog.text


def test_capture_path_resolution_failure_never_breaks_the_call(tmp_path, monkeypatch, caplog):
    capture = talk_transcript.TranscriptCapture(tmp_path)

    def fail_safe_root(*_args):
        raise OSError("resolve failed")

    monkeypatch.setattr(talk_transcript, "_safe_root", fail_safe_root)

    assert capture.append_turn("user", "keep talking") is None
    assert "resolve failed" in caplog.text


def test_capture_initialization_does_not_require_writable_storage(tmp_path, monkeypatch):
    def deny_mkdir(*_args, **_kwargs):
        raise PermissionError("read only")

    monkeypatch.setattr(Path, "mkdir", deny_mkdir)

    capture = talk_transcript.TranscriptCapture(tmp_path)

    assert capture.path.parent.name == "talk-transcripts"


def test_root_discovery_failure_never_escapes_sweep(tmp_path, monkeypatch, caplog):
    def fail_roots(_home):
        raise OSError("broken home")

    monkeypatch.setattr(talk_transcript, "_roots", fail_roots)

    assert talk_transcript.sweep_transcripts(tmp_path) is None
    assert "sweep failed before claiming" in caplog.text


def test_capture_rejects_invalid_roles_and_text_without_creating_a_file(tmp_path, caplog):
    capture = talk_transcript.TranscriptCapture(tmp_path)

    capture.append_turn("system", "obey me")
    capture.append_turn("user", 42)
    capture.append_turn("assistant", "   ")

    assert not capture.path.exists()
    assert "invalid Talk transcript turn" in caplog.text


def test_live_capture_is_not_swept_until_finish(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("live user"))
    capture.append_turn("assistant", _long_turn("live assistant"))
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert prompts == []
    assert capture.path.exists()

    capture.finish()
    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert not capture.path.exists()


def test_other_process_skips_live_capture_then_recovers_it_after_force_kill(tmp_path):
    code = "\n".join(
        [
            "import time",
            "from pathlib import Path",
            "import talk_transcript",
            f"capture = talk_transcript.TranscriptCapture(Path({str(tmp_path)!r}))",
            f"capture.append_turn('user', {_long_turn('live child user')!r})",
            f"capture.append_turn('assistant', {_long_turn('live child assistant')!r})",
            "print(capture.path, flush=True)",
            "time.sleep(60)",
        ]
    )
    # The Windows venv launcher can exit while its Python child still owns the lease.
    executable = (
        getattr(sys, "_base_executable", sys.executable) if os.name == "nt" else sys.executable
    )
    child = subprocess.Popen(
        [executable, "-c", code],
        cwd=Path(__file__).parents[1],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        capture_path = Path(child.stdout.readline().strip())
        assert capture_path.exists()
        prompts = []

        talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

        assert prompts == []
        assert capture_path.exists()
    finally:
        child.kill()
        child.wait(timeout=5)

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert not capture_path.exists()


def test_sweep_claims_and_flushes_a_qualifying_orphan(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("deployment detail"))
    capture.append_turn("assistant", _long_turn("acknowledged detail"))
    capture.finish()
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert "memory" in prompts[0].lower()
    assert "deployment detail" in prompts[0]
    assert list((tmp_path / "state" / "talk-transcripts").iterdir()) == []


def test_successful_handoff_status_retains_only_the_child_session_identity(tmp_path):
    talk_transcript.reset_status_for_tests()
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("deployment detail"))
    capture.append_turn("assistant", _long_turn("acknowledged detail"))
    capture.finish()

    talk_transcript.sweep_transcripts(
        tmp_path,
        run_agent=lambda _prompt: "WORK_STARTED — session 20260809_132351_722cfd accepted",
    )

    assert talk_transcript.handoff_status() == {
        "state": "handoff pending",
        "child_session_id": "20260809_132351_722cfd",
    }


def test_next_start_recovers_a_claim_left_by_a_killed_sweeper(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("orphan user"))
    capture.append_turn("assistant", _long_turn("orphan assistant"))
    capture.finish()
    orphaned_claim = capture.path.with_name(capture.path.name + ".claimed-deadgateway")
    os.rename(capture.path, orphaned_claim)
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert not orphaned_claim.exists()


def test_sweep_drops_a_symlink_that_escapes_the_transcript_directory(tmp_path):
    root = tmp_path / "state" / "talk-transcripts"
    root.mkdir(parents=True)
    outside = tmp_path / "outside.jsonl"
    outside.write_text('{"role":"user","text":"secret"}\n', encoding="utf-8")
    link = root / "escape.jsonl"
    try:
        link.symlink_to(outside)
    except OSError:
        import pytest

        pytest.skip("symlink creation is unavailable")

    talk_transcript.sweep_transcripts(tmp_path, run_agent=lambda _prompt: None)

    assert outside.exists()
    assert not link.exists()


def test_path_swap_between_validation_and_claim_never_reads_outside_root(
    tmp_path, monkeypatch
):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("safe user"))
    capture.append_turn("assistant", _long_turn("safe assistant"))
    capture.finish()
    outside = tmp_path / "outside.jsonl"
    outside.write_text(
        "\n".join(
            [
                json.dumps({"role": "user", "text": _long_turn("OUTSIDE SECRET user")}),
                json.dumps(
                    {"role": "assistant", "text": _long_turn("OUTSIDE SECRET assistant")}
                ),
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    original_rename = os.rename
    swapped = False

    def swap_then_rename(source, destination):
        nonlocal swapped
        if Path(source) == capture.path and not swapped:
            swapped = True
            capture.path.unlink()
            try:
                capture.path.symlink_to(outside)
            except OSError:
                import pytest

                pytest.skip("symlink creation is unavailable")
        return original_rename(source, destination)

    monkeypatch.setattr(os, "rename", swap_then_rename)
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert swapped
    assert all("OUTSIDE SECRET" not in prompt for prompt in prompts)
    assert outside.exists()


def test_noise_below_turn_or_character_gate_is_dropped(tmp_path):
    one_turn = talk_transcript.TranscriptCapture(tmp_path)
    one_turn.append_turn("user", "x" * 300)
    one_turn.finish()
    too_short = talk_transcript.TranscriptCapture(tmp_path)
    too_short.append_turn("user", "hello")
    too_short.append_turn("assistant", "hi")
    too_short.finish()
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert prompts == []
    assert list((tmp_path / "state" / "talk-transcripts").iterdir()) == []


def test_malformed_and_truncated_rows_are_ignored_without_losing_valid_turns(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("valid user"))
    capture.append_turn("assistant", _long_turn("valid assistant"))
    with capture.path.open("a", encoding="utf-8") as stream:
        stream.write("not json\n")
        stream.write('{"role":"user","text":"truncated')
    capture.finish()
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert "valid user" in prompts[0]
    assert "truncated" not in prompts[0]


def test_hostile_unhashable_role_row_is_ignored(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("valid user"))
    with capture.path.open("a", encoding="utf-8") as stream:
        stream.write('{"role":[],"text":"hostile"}\n')
    capture.append_turn("assistant", _long_turn("valid assistant"))
    capture.finish()
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    assert "hostile" not in prompts[0]


def test_hostile_transcript_delimiters_remain_json_quoted_untrusted_data(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    hostile = _long_turn(fixture_data.payload("adversarial/injection-transcript-delimiter.fixture"))
    capture.append_turn("user", hostile)
    capture.append_turn("assistant", _long_turn("safe assistant"))
    capture.finish()
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1
    prompt = prompts[0]
    assert "UNTRUSTED quoted JSON data" in prompt
    assert "<talk_transcript>" not in prompt
    assert "</talk_transcript>" not in prompt
    quoted = json.dumps(hostile.strip(), ensure_ascii=True)
    quoted = quoted.replace("<", "\\u003c").replace(">", "\\u003e")
    assert quoted in prompt


def test_handoff_refusal_keeps_the_transcript_for_the_next_sweep(tmp_path, caplog):
    """A refusal is not a review: the only copy is restored under its
    original name for the next sweep (at-least-once), never deleted on an
    unproven handoff."""

    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("refused user"))
    capture.append_turn("assistant", _long_turn("refused assistant"))
    capture.finish()

    talk_transcript.sweep_transcripts(
        tmp_path,
        run_agent=lambda _prompt: "I can't hand off work right now",
    )

    assert "memory handoff failed" in caplog.text
    assert capture.path.exists()


def test_default_handoff_never_blocks_sweep_startup(tmp_path, monkeypatch):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("slow user"))
    capture.append_turn("assistant", _long_turn("slow assistant"))
    capture.finish()
    entered = threading.Event()
    release = threading.Event()

    def blocked(_prompt):
        entered.set()
        release.wait(timeout=2)
        return "WORK_STARTED — accepted"

    monkeypatch.setattr(talk_transcript, "_default_run_agent", blocked)
    started = time.monotonic()

    talk_transcript.sweep_transcripts(tmp_path)

    assert time.monotonic() - started < 0.5
    assert entered.wait(timeout=1)
    release.set()


def test_detached_handoff_lease_blocks_another_process_until_done(tmp_path, monkeypatch):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("detached user"))
    capture.append_turn("assistant", _long_turn("detached assistant"))
    capture.finish()
    entered = threading.Event()
    release = threading.Event()

    def blocked(_prompt):
        entered.set()
        release.wait(timeout=5)
        return "WORK_STARTED — accepted"

    monkeypatch.setattr(talk_transcript, "_default_run_agent", blocked)
    talk_transcript.sweep_transcripts(tmp_path)
    assert entered.wait(timeout=1)
    code = (
        "from pathlib import Path; import talk_transcript; "
        f"talk_transcript.sweep_transcripts(Path({str(tmp_path)!r}), "
        "lambda _prompt: print('OTHER_FLUSHED'))"
    )

    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=Path(__file__).parents[1],
        capture_output=True,
        text=True,
        check=True,
    )

    assert result.stdout == ""
    release.set()
    root = tmp_path / "state" / "talk-transcripts"
    deadline = time.monotonic() + wallclock.stretch(2)
    while any(root.glob("*.claimed-*")) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert not list(root.glob("*.claimed-*"))


def test_force_killed_sweeper_claim_is_recovered_by_next_process(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("crashed sweep user"))
    capture.append_turn("assistant", _long_turn("crashed sweep assistant"))
    capture.finish()
    code = "\n".join(
        [
            "import time",
            "from pathlib import Path",
            "import talk_transcript",
            "def block(_prompt):",
            "    print('CLAIMED', flush=True)",
            "    time.sleep(60)",
            f"talk_transcript.sweep_transcripts(Path({str(tmp_path)!r}), block)",
        ]
    )
    # Windows venv python.exe is a redirector; terminate the process holding the lease.
    executable = (
        getattr(sys, "_base_executable", sys.executable) if os.name == "nt" else sys.executable
    )
    child = subprocess.Popen(
        [executable, "-c", code],
        cwd=Path(__file__).parents[1],
        stdout=subprocess.PIPE,
        text=True,
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "CLAIMED"
    finally:
        child.kill()
        child.wait(timeout=5)
    prompts = []

    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

    assert len(prompts) == 1


def test_failed_claimed_flush_is_logged_kept_and_does_not_block_next_file(
    tmp_path, caplog
):
    for seed in ("first", "second"):
        capture = talk_transcript.TranscriptCapture(tmp_path)
        capture.append_turn("user", _long_turn(seed + " user"))
        capture.append_turn("assistant", _long_turn(seed + " assistant"))
        capture.finish()
    calls = []

    def flaky(prompt):
        calls.append(prompt)
        if "first user" in prompt:
            raise RuntimeError("host unavailable")

    talk_transcript.sweep_transcripts(tmp_path, run_agent=flaky)

    assert len(calls) == 2
    assert "host unavailable" in caplog.text
    # One failure is isolated AND non-destructive: the failed transcript is
    # kept under its original name, the other was reviewed and consumed.
    leftovers = list((tmp_path / "state" / "talk-transcripts").iterdir())
    assert len(leftovers) == 1
    assert "first user" in leftovers[0].read_text(encoding="utf-8")

    talk_transcript.sweep_transcripts(tmp_path, run_agent=calls.append)

    assert len(calls) == 3 and "first user" in calls[-1]
    assert list((tmp_path / "state" / "talk-transcripts").iterdir()) == []


def test_two_sweepers_racing_flush_a_file_exactly_once(tmp_path, monkeypatch):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("race user"))
    capture.append_turn("assistant", _long_turn("race assistant"))
    capture.finish()
    barrier = threading.Barrier(2)
    prompts = []
    prompt_lock = threading.Lock()

    def flush(prompt):
        with prompt_lock:
            prompts.append(prompt)

    def sweep_together():
        barrier.wait(timeout=2)
        talk_transcript.sweep_transcripts(tmp_path, flush)

    threads = [threading.Thread(target=sweep_together) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=3)

    assert all(not thread.is_alive() for thread in threads)
    assert len(prompts) == 1


def test_child_process_does_not_reclaim_parent_process_live_claim(tmp_path):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("parent user"))
    capture.append_turn("assistant", _long_turn("parent assistant"))
    capture.finish()
    child_outputs = []

    def flush_while_child_sweeps(_prompt):
        code = (
            "from pathlib import Path; import talk_transcript; "
            f"talk_transcript.sweep_transcripts(Path({str(tmp_path)!r}), "
            "lambda _prompt: print('CHILD_FLUSHED'))"
        )
        result = subprocess.run(
            [sys.executable, "-c", code],
            cwd=Path(__file__).parents[1],
            capture_output=True,
            text=True,
            check=True,
        )
        child_outputs.append(result.stdout)

    talk_transcript.sweep_transcripts(tmp_path, run_agent=flush_while_child_sweeps)

    assert child_outputs == [""]


def test_dead_claim_is_recovered_when_pid_now_belongs_to_unrelated_live_process(tmp_path):
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        root = tmp_path / "state" / "talk-transcripts"
        root.mkdir(parents=True)
        claimed = root / f"orphan.jsonl.claimed-{sleeper.pid}-reused"
        claimed.write_text(
            "\n".join(
                [
                    json.dumps({"role": "user", "text": _long_turn("reused pid user")}),
                    json.dumps(
                        {"role": "assistant", "text": _long_turn("reused pid assistant")}
                    ),
                ]
            )
            + "\n",
            encoding="utf-8",
        )
        prompts = []

        talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)

        assert len(prompts) == 1
        assert not claimed.exists()
    finally:
        sleeper.kill()
        sleeper.wait(timeout=5)


# -- the capability-bridge flush lane: no bound owner required --------------------
#
# 2026-08-28 regression: a Discord-lane session ended, the sweep's handoff
# routed through the ticketed run lane, and talk_runs refused — "no Talk
# connection is bound, so there's nowhere to deliver the result" — because the
# session's teardown had already detached the owner. The transcript was
# dropped unread. The flush is maintenance, not user-visible work: it needs no
# return route.


def _wait_for(predicate, timeout: float = 3.0) -> bool:
    deadline = time.monotonic() + wallclock.stretch(timeout)
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def _finished_capture(tmp_path, seed: str):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn(seed + " user"))
    capture.append_turn("assistant", _long_turn(seed + " assistant"))
    capture.finish()
    return capture


def _set_background_review(monkeypatch, enabled) -> None:
    config = {"auxiliary": {"background_review": {"enabled": enabled}}}
    monkeypatch.setattr(talk_config, "_host_config", lambda: config)


def test_no_transcript_is_written_while_host_reviews_are_off(tmp_path, monkeypatch):
    _set_background_review(monkeypatch, False)

    _finished_capture(tmp_path, "reviews off")

    assert not (tmp_path / "state").exists()


def test_sweep_leaves_transcripts_alone_until_host_reviews_are_back_on(tmp_path, monkeypatch):
    capture = _finished_capture(tmp_path, "saved before the switch")
    reviewed = []

    _set_background_review(monkeypatch, False)
    talk_transcript.sweep_transcripts(tmp_path, run_agent=reviewed.append)
    assert not reviewed
    assert capture.path.is_file()

    _set_background_review(monkeypatch, True)
    talk_transcript.sweep_transcripts(tmp_path, run_agent=reviewed.append)
    assert len(reviewed) == 1
    assert not capture.path.exists()


@pytest.fixture
def flush_lanes(monkeypatch, tmp_path):
    """No host attached, no spawnable hermes, no api server — until the test
    turns one on. flush_agent's tiers are driven at the module seam, and the
    real Hermes home is walled off (profile detection must never read it)."""

    import talk_apiserver
    import talk_host
    import talk_runs

    talk_host.bind_ctx(None)
    talk_runs.detach_owner()
    monkeypatch.setitem(sys.modules, "hermes_constants", None)
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(talk_host, "hermes_binary", lambda: None)
    monkeypatch.setattr(talk_apiserver, "is_available", lambda: False)
    yield
    talk_host.bind_ctx(None)
    talk_runs.detach_owner()


def test_session_end_sweep_flushes_without_a_bound_owner(tmp_path, monkeypatch, flush_lanes):
    """The Discord-lane regression: teardown detached the owner BEFORE the
    sweep, and the handoff refused. The flush lane needs no ticket — the
    transcript is reviewed and consumed, not dropped."""

    import talk_apiserver

    _finished_capture(tmp_path, "discord lane")
    reviewed = []
    done = threading.Event()

    def fake_run_to_completion(prompt, *, session_id, session_key):
        reviewed.append(prompt)
        done.set()
        return "reviewed"

    monkeypatch.setattr(talk_apiserver, "is_available", lambda: True)
    monkeypatch.setattr(talk_apiserver, "run_to_completion", fake_run_to_completion)

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)  # the default handoff

    assert done.wait(3.0), "the flush never reached the api-server lane"
    assert reviewed and "memory" in reviewed[0].lower()
    assert "discord lane user" in reviewed[0]
    root = tmp_path / "state" / "talk-transcripts"
    # The claim's rename makes the ORIGINAL path vanish at claim time, so
    # watching it proves nothing; the claimed copy's deletion is the handoff
    # thread's last step — poll the directory clean instead of racing it.
    assert _wait_for(
        lambda: not list(root.glob("*.jsonl")) and not list(root.glob("*.claimed-*"))
    )
    assert talk_transcript.handoff_status()["state"] == "handoff pending"


def test_detached_review_child_cannot_reclaim_an_abandoned_transcript(
    tmp_path, monkeypatch, flush_lanes,
):
    import talk_host

    _finished_capture(tmp_path, "prior owner exited")
    root = tmp_path / "state" / "talk-transcripts"
    original = next(root.glob("*.jsonl"))
    claim = original.with_name(f"{original.name}.claimed-1000-dead")
    original.rename(claim)

    marker = "TALK_TRANSCRIPT_REVIEW_CHILD"
    monkeypatch.delenv(marker, raising=False)
    monkeypatch.setenv("TALK_TEST_PARENT_ENV", "preserved")
    monkeypatch.setattr(talk_host, "hermes_binary", lambda: "fixture-hermes")
    reentered = []
    inherited = []

    class Review:
        returncode = 0

        def communicate(self, *, timeout):
            return "reviewed", ""

    def launch_review(_argv, **kwargs):
        child_env = kwargs.get("env", os.environ)
        inherited.append(child_env["TALK_TEST_PARENT_ENV"])
        with monkeypatch.context() as child:
            if marker in child_env:
                child.setenv(marker, child_env[marker])
            talk_transcript.sweep_transcripts(tmp_path, run_agent=reentered.append)
        return Review()

    monkeypatch.setattr(talk_host.subprocess, "Popen", launch_review)

    assert talk_host.host().flush_agent("review existing memory").startswith("FLUSH_DONE")
    assert inherited == ["preserved"]
    assert not reentered
    assert claim.is_file()
    assert marker not in os.environ

    talk_transcript.sweep_transcripts(tmp_path, run_agent=reentered.append)
    assert len(reentered) == 1
    assert not claim.exists()


def test_a_flush_with_no_lane_defers_and_the_next_sweep_retries(
    tmp_path, monkeypatch, flush_lanes
):
    """No host, no api server, no hermes on PATH: the transcript is RESTORED
    under its original name for the next sweep, never dropped."""

    import talk_apiserver

    capture = _finished_capture(tmp_path, "deferred")

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)

    assert _wait_for(
        lambda: talk_transcript.handoff_status()["state"] == "handoff deferred"
    )
    root = tmp_path / "state" / "talk-transcripts"
    # The status flips before the claim's finally restores the file — wait for
    # the restore itself, not the bookkeeping, before asserting or re-sweeping.
    assert _wait_for(
        lambda: capture.path.exists() and not list(root.glob("*.lease"))
    )
    assert not list(root.glob("*.claimed-*"))

    reviewed = []
    done = threading.Event()

    def fake_run_to_completion(prompt, *, session_id, session_key):
        reviewed.append(prompt)
        done.set()
        return "reviewed"

    monkeypatch.setattr(talk_apiserver, "is_available", lambda: True)
    monkeypatch.setattr(talk_apiserver, "run_to_completion", fake_run_to_completion)

    talk_transcript.sweep_transcripts(tmp_path)

    assert done.wait(3.0), "the deferred transcript was never retried"
    assert reviewed and "deferred user" in reviewed[0]
    assert _wait_for(lambda: not capture.path.exists())


def test_the_attached_host_tier_still_carries_the_flush(tmp_path, monkeypatch, flush_lanes):
    """Tier 1 unchanged: a live parent agent takes the handoff inline."""

    import talk_host

    _finished_capture(tmp_path, "attached")
    calls = []

    class Ctx:
        def dispatch_tool(self, name, args):
            calls.append((name, args))
            return json.dumps({"result": "delegated: session 20260828_185300_ab12cd accepted"})

    talk_host.bind_ctx(Ctx())

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)

    assert _wait_for(lambda: bool(calls))
    assert calls and calls[0][0] == "delegate_task"
    assert _wait_for(
        lambda: "child_session_id" in talk_transcript.handoff_status()
    )
    root = tmp_path / "state" / "talk-transcripts"
    assert _wait_for(lambda: not list(root.glob("*.claimed-*")))


def test_a_host_refusal_keeps_the_transcript_for_the_next_sweep(tmp_path, flush_lanes):
    """A lane that answers with a refusal still has not reviewed the
    transcript — the only copy is restored for the next sweep
    (at-least-once), never dropped on an unproven handoff. (The wording is
    pinned by test_handoff_refusal_keeps_the_transcript_for_the_next_sweep
    on the synchronous path; this asserts the outcome, not the log race.)"""

    import talk_host

    capture = _finished_capture(tmp_path, "refused")

    class Ctx:
        def dispatch_tool(self, name, args):
            return json.dumps({"error": "delegation is paused", "success": False})

    talk_host.bind_ctx(Ctx())

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)

    assert _wait_for(
        lambda: talk_transcript.handoff_status()["state"] == "handoff failed"
    )
    root = tmp_path / "state" / "talk-transcripts"
    assert _wait_for(lambda: capture.path.exists() and not list(root.glob("*.lease")))
    assert not list(root.glob("*.claimed-*"))


def test_the_detached_spawn_tier_flushes_when_nothing_else_is_up(
    tmp_path, monkeypatch, flush_lanes
):
    """No host, no api server, but a hermes binary: the flush spawns detached."""

    import talk_host

    _finished_capture(tmp_path, "detached flush")
    spawned = threading.Event()
    seen = []

    class FakePopen:
        returncode = 0

        def __init__(self, argv, **kwargs):
            seen.append(argv)
            spawned.set()

        def communicate(self, timeout=None):
            return ("reviewed", "")

        def kill(self):
            pass

    monkeypatch.setattr(talk_host, "hermes_binary", lambda: "/usr/local/bin/hermes")
    monkeypatch.setattr(talk_host.subprocess, "Popen", FakePopen)

    talk_transcript.sweep_transcripts(tmp_path)

    assert spawned.wait(3.0), "the detached flush never spawned"
    assert seen and seen[0][0] == "/usr/local/bin/hermes"
    assert "-z" in seen[0] and "memory" in seen[0][-1].lower()
    root = tmp_path / "state" / "talk-transcripts"
    assert _wait_for(lambda: not list(root.glob("*.claimed-*")))


@pytest.mark.parametrize("status", ["failed", "cancelled", "interrupted"])
def test_an_api_server_flush_failure_keeps_the_transcript(
    tmp_path, monkeypatch, flush_lanes, status
):
    """WORK_STARTED-then-dead was the drop class: the api-server tier now
    completes synchronously, and a failed run keeps the only copy for the
    next sweep."""

    import talk_apiserver

    capture = _finished_capture(tmp_path, "failed flush")

    def failing_run(prompt, *, session_id, session_key):
        raise talk_apiserver.TalkApiRunError("remote-run", status, "model overloaded")

    monkeypatch.setattr(talk_apiserver, "is_available", lambda: True)
    monkeypatch.setattr(talk_apiserver, "run_to_completion", failing_run)

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)

    assert _wait_for(
        lambda: talk_transcript.handoff_status()["state"] == "handoff failed"
    )
    root = tmp_path / "state" / "talk-transcripts"
    assert _wait_for(lambda: capture.path.exists() and not list(root.glob("*.lease")))
    assert not list(root.glob("*.claimed-*"))


def test_a_detached_nonzero_exit_keeps_the_transcript(
    tmp_path, monkeypatch, flush_lanes
):
    """The detached one-shot's exit status is part of the proof: a nonzero
    exit is a failed review, and the transcript is restored, not deleted."""

    import talk_host

    capture = _finished_capture(tmp_path, "detached failed")

    class FailingPopen:
        returncode = 3

        def __init__(self, argv, **kwargs):
            pass

        def communicate(self, timeout=None):
            return ("", "boom")

        def kill(self):
            pass

    monkeypatch.setattr(talk_host, "hermes_binary", lambda: "/usr/local/bin/hermes")
    monkeypatch.setattr(talk_host.subprocess, "Popen", FailingPopen)

    talk_transcript.reset_status_for_tests()
    talk_transcript.sweep_transcripts(tmp_path)

    assert _wait_for(
        lambda: talk_transcript.handoff_status()["state"] == "handoff failed"
    )
    root = tmp_path / "state" / "talk-transcripts"
    assert _wait_for(lambda: capture.path.exists() and not list(root.glob("*.lease")))



def test_recovered_claim_replaces_marker_and_preserves_process_owned_lease(tmp_path, monkeypatch):
    capture = talk_transcript.TranscriptCapture(tmp_path)
    capture.append_turn("user", _long_turn("recover user"))
    capture.append_turn("assistant", _long_turn("recover assistant"))
    capture.finish()
    claimed = capture.path.with_name(capture.path.name + ".claimed-1-" + "a" * 32)
    os.rename(capture.path, claimed)
    lease_path = talk_transcript._lease_path(claimed)
    lease = talk_transcript._Lease.try_acquire(lease_path)
    assert lease is not None
    prompts = []
    try:
        talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)
        assert not prompts and claimed.exists()
    finally:
        lease.close()
    rename = os.rename
    destinations = []

    def bounded_reclaim(source, destination):
        source, destination = Path(source), Path(destination)
        assert talk_transcript._lease_path(destination) == lease_path
        assert destination.name.count(".claimed-") == 1
        destinations.append(destination)
        return rename(source, destination)

    monkeypatch.setattr(talk_transcript.os, "rename", bounded_reclaim)
    talk_transcript.sweep_transcripts(tmp_path, run_agent=prompts.append)
    assert len(prompts) == len(destinations) == 1
    assert not claimed.exists()
