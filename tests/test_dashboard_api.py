"""Dashboard plugin backend — the mint's secrecy, the tool contract, the gate.

The module is loaded THE WAY THE DASHBOARD LOADS IT (by path, no parent
package), so these tests also prove the sys.path shim in ``plugin_api`` — the
first thing that breaks if that import is ever rewritten as a relative one.

Nothing here reaches the network: the mint's single HTTP call
(``talk_wire.post_client_secret``) is replaced in every test that reaches it.
"""

from __future__ import annotations

import asyncio
import hmac
import importlib.util
import json
import os
import re
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

import talk_apiserver
import talk_capabilities
import talk_config
import talk_host
import talk_identity
import talk_runs
import talk_tools
import talk_vault
import talk_wire

DASHBOARD_DIR = Path(__file__).resolve().parents[1] / "dashboard"

#: A credential shaped like the real thing, so a leak is greppable rather than
#: a subtle substring match.
RAW_KEY = "sk-proj-DASHBOARDLEAKCANARY0123456789"
EPHEMERAL = "ek_dashboard_test_secret"

#: Anything that looks like an OpenAI key MUST NOT appear in a response.
CREDENTIAL_RE = re.compile(r"sk-[A-Za-z0-9_-]{8,}")


def _load_plugin_api():
    """Import dashboard/plugin_api.py exactly as web_server does."""

    spec = importlib.util.spec_from_file_location(
        "hermes_dashboard_plugin_hermes_talk", DASHBOARD_DIR / "plugin_api.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # web_server registers before exec so string annotations stay resolvable.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


api = _load_plugin_api()


class FakeClient:
    def __init__(self, host: str) -> None:
        self.host = host


class FakeRequest:
    """The three things the handlers touch: headers, peer, body."""

    def __init__(self, *, headers=None, host="127.0.0.1", body=None, raise_json=False):
        self.headers = {k.lower(): v for k, v in (headers or {}).items()}
        self.client = FakeClient(host) if host is not None else None
        self._body = body if body is not None else {}
        self._raise_json = raise_json

    async def json(self):
        if self._raise_json:
            raise ValueError("not json")
        return self._body


def call(handler, request):
    return asyncio.run(handler(request))


def serialized(payload) -> str:
    return json.dumps(payload, default=str)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    """Every test starts detached, credential-scoped, and token-free."""

    # Every mint runs call-journal retention, so no test reaches the real home.
    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV, raising=False)
    monkeypatch.delenv("TALK_VOICE", raising=False)
    monkeypatch.delenv("TALK_MODEL", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("TALK_OPENAI_API_KEY", RAW_KEY)
    talk_host.bind_ctx(None)
    talk_runs.reset_for_tests()
    # Runs are refused without a bound return route (hermes-talk#35), so the
    # suite attaches one. Tests that assert the REFUSAL detach it explicitly.
    talk_runs.attach_owner(
        talk_session_id="ts-test",
        generation_id="gen-test",
        hermes_session_id="sess-test",
        operator="test",
        profile=None,
    )
    yield
    talk_host.bind_ctx(None)
    talk_runs.reset_for_tests()


@pytest.fixture
def minted(monkeypatch):
    """Replace the ONE network call, and record the token it was handed."""

    seen: dict = {}

    def fake_post(auth_token: str, session: dict) -> dict:
        seen["auth_token"] = auth_token
        seen["session"] = session
        return {"value": EPHEMERAL, "expires_at": 1_700_000_000}

    monkeypatch.setattr(talk_wire, "post_client_secret", fake_post)
    return seen


# -- the mint -----------------------------------------------------------------


def test_mint_returns_the_ephemeral_secret_and_the_session_shape(minted):
    body = call(api.create_session, FakeRequest(body={}))

    assert body["ok"] is True
    assert body["clientSecret"] == EPHEMERAL
    assert body["clientSecret"].startswith("ek_")
    assert body["offerUrl"] == talk_wire.OPENAI_REALTIME_OFFER_URL
    assert body["model"] == talk_config.DEFAULT_TALK_MODEL
    assert body["voice"] == talk_config.DEFAULT_TALK_VOICE
    assert body["authSource"] == "configured"
    # The raw key WAS used — one endpoint, one time.
    assert minted["auth_token"] == RAW_KEY


def test_mint_response_contains_no_raw_credential(minted):
    body = call(api.create_session, FakeRequest(body={}))
    blob = serialized(body)

    # Both directions: the exact canary, and anything key-shaped at all.
    assert RAW_KEY not in blob
    assert CREDENTIAL_RE.search(blob) is None
    # The handler returns a plain mapping — no header carries the credential
    # either, because no handler sets one.
    assert all(not str(value).startswith("sk-") for value in body.values())


def test_mint_advertises_the_full_tool_surface(minted, monkeypatch):
    # Pinned OFF: vault availability is a property of the box, and the
    # browser lane must advertise the same surface everywhere.
    monkeypatch.setattr(talk_vault, "available", lambda: False)
    call(api.create_session, FakeRequest(body={}))
    names = [tool["name"] for tool in minted["session"]["tools"]]

    assert names == [
        "search_memory",
        "delegate_task",
        "check_work",
        "list_agents",
        "steer_agent",
        "redirect_agent",
        "stop_work",
        "resolve_approval",
        "talk_status",
        "talk_capabilities",
    ]
    assert minted["session"]["tool_choice"] == "auto"


def test_mint_prompt_names_the_dashboard_lane(minted):
    """The browser tab is this lane's room; the prompt must say so (#64)."""

    call(api.create_session, FakeRequest(body={}))

    instructions = minted["session"]["instructions"]
    assert talk_identity.LANE_LINES["dashboard"] in instructions
    assert talk_identity.LANE_LINES["cli"] not in instructions


def test_mint_honours_a_requested_voice(minted):
    body = call(api.create_session, FakeRequest(body={"voice": "Marin"}))

    assert body["voice"] == "marin"
    assert minted["session"]["audio"]["output"]["voice"] == "marin"


def test_mint_rejects_an_unknown_voice(minted):
    with pytest.raises(api.HTTPException) as excinfo:
        call(api.create_session, FakeRequest(body={"voice": "gilbert"}))

    assert excinfo.value.status_code == 400
    assert "gilbert" in str(excinfo.value.detail)


def test_mint_reports_a_missing_credential_as_unavailable(monkeypatch):
    monkeypatch.delenv("TALK_OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    # No key AND no Codex OAuth lane: point CODEX_HOME at an empty directory.
    monkeypatch.setenv("CODEX_HOME", str(DASHBOARD_DIR))

    with pytest.raises(api.HTTPException) as excinfo:
        call(api.create_session, FakeRequest(body={}))

    assert excinfo.value.status_code == 503


def test_mint_surfaces_an_upstream_failure_without_the_credential(monkeypatch):
    def boom(_auth_token, _session):
        raise talk_wire.TalkUpstreamError("OpenAI Realtime client secret failed (401)")

    monkeypatch.setattr(talk_wire, "post_client_secret", boom)

    with pytest.raises(api.HTTPException) as excinfo:
        call(api.create_session, FakeRequest(body={}))

    assert excinfo.value.status_code == 502
    assert RAW_KEY not in str(excinfo.value.detail)


def test_mint_rejects_a_non_json_body(minted):
    with pytest.raises(api.HTTPException) as excinfo:
        call(api.create_session, FakeRequest(raise_json=True))

    assert excinfo.value.status_code == 400


# -- the tool relay -----------------------------------------------------------


def test_unknown_tool_is_a_client_error():
    with pytest.raises(api.HTTPException) as excinfo:
        call(api.run_tool, FakeRequest(body={"name": "launch_missiles"}))

    assert excinfo.value.status_code == 400
    assert "launch_missiles" in str(excinfo.value.detail)


def test_failing_handler_answers_200_with_speakable_text(monkeypatch):
    def boom(_arguments):
        raise RuntimeError("disk on fire")

    monkeypatch.setitem(talk_tools._HANDLERS, "talk_status", boom)

    body = call(api.run_tool, FakeRequest(body={"name": "talk_status"}))

    # The contract that keeps a live call alive: the model HEARS the failure.
    assert body["ok"] is True
    assert "talk_status failed" in body["output"]
    assert "disk on fire" in body["output"]


def test_dashboard_tool_wait_is_bounded_and_honest(monkeypatch):
    def slow_tool(_name, _arguments):
        # A finite wait keeps a broken implementation's RED run bounded too.
        import time

        time.sleep(0.2)
        return "late result"

    monkeypatch.setattr(api.talk_tools, "execute_talk_tool", slow_tool)
    monkeypatch.setattr(api, "TOOL_EXECUTION_WAIT_S", 0.01)

    async def scenario():
        loop = asyncio.get_running_loop()
        started = loop.time()
        body = await api.run_tool(FakeRequest(body={"name": "slow_tool"}))
        return body, loop.time() - started

    body, elapsed = asyncio.run(scenario())

    assert elapsed < 0.1
    assert body["ok"] is True
    assert "still running" in body["output"]
    assert "result won't return" in body["output"]


def test_dashboard_worker_saturation_reports_that_tool_was_not_started(monkeypatch):
    import threading

    release = threading.Event()

    def stuck_tool(_name, _arguments):
        release.wait()
        return "late"

    pool = api.talk_relay._DaemonWorkerPool(max_workers=1, max_pending=1)
    monkeypatch.setattr(api.talk_relay, "_TOOL_POOL", pool)
    monkeypatch.setattr(api.talk_tools, "execute_talk_tool", stuck_tool)
    monkeypatch.setattr(api, "TOOL_EXECUTION_WAIT_S", 0.01)

    async def scenario():
        requests = [FakeRequest(body={"name": f"tool_{i}"}) for i in range(10)]
        return await asyncio.gather(*(api.run_tool(request) for request in requests))

    bodies = asyncio.run(scenario())
    release.set()

    refused = [body["output"] for body in bodies if "not started" in body["output"]]
    assert refused
    assert all("detached it" not in output for output in refused)


def test_tool_arguments_reach_the_handler():
    seen: dict = {}

    def handler(arguments):
        seen.update(arguments)
        return "ok"

    talk_tools._HANDLERS["_probe"] = handler
    try:
        body = call(
            api.run_tool,
            FakeRequest(body={"name": "_probe", "arguments": {"query": "retry policy"}}),
        )
    finally:
        talk_tools._HANDLERS.pop("_probe", None)

    assert body["output"] == "ok"
    assert seen == {"query": "retry policy"}


def test_non_object_arguments_degrade_to_empty(monkeypatch):
    monkeypatch.setitem(talk_tools._HANDLERS, "talk_status", lambda args: json.dumps(args))

    body = call(api.run_tool, FakeRequest(body={"name": "talk_status", "arguments": "nope"}))

    assert body["output"] == "{}"


# -- runs + status ------------------------------------------------------------


def test_runs_route_reports_the_registry():
    finished = []
    run_id = talk_runs.start_run("skill", "canary", lambda _rid: "done here")
    for _ in range(300):
        run = talk_runs.get_run(run_id)
        if run and run["status"] in talk_runs.TERMINAL_STATUSES:
            finished.append(run)
            break
    assert finished, "the worker never terminated"

    body = call(api.list_runs, FakeRequest())
    rows = {row["runId"]: row for row in body["runs"]}

    assert body["ok"] is True
    assert rows[run_id]["status"] == "done"
    assert rows[run_id]["output"] == "done here"


def test_status_never_exposes_a_credential():
    body = call(api.talk_status, FakeRequest())
    blob = serialized(body)

    assert body["configured"] is True
    assert body["source"] == "configured"
    assert body["model"] == talk_config.DEFAULT_TALK_MODEL
    assert body["voices"] == list(talk_config.OPENAI_REALTIME_VOICES)
    # Tri-state lane, not a bool. No plugin context is bound here and the
    # api_server lane is inert under pytest, so the tile reads the exact string
    # it read before the lane existed.
    assert body["agentLoop"] == talk_host.LANE_NONE
    assert body["agentLoop"] == "out of process"
    assert RAW_KEY not in blob
    assert CREDENTIAL_RE.search(blob) is None


def test_status_reports_terminal_provider_without_changing_browser_auth(monkeypatch):
    monkeypatch.setenv("TALK_PROVIDER", "local")
    body = call(api.talk_status, FakeRequest())
    assert body["terminalProvider"] == "local"
    assert body["configured"] is True
    assert body["source"] == "configured"


def test_status_serializes_the_api_server_lane(monkeypatch):
    """The tile's third state — proven through the ROUTE, not just the helper."""

    monkeypatch.setattr(talk_apiserver, "_lane_enabled", lambda: True)
    monkeypatch.setattr(
        talk_apiserver, "probe", lambda: talk_apiserver.ApiServerStatus(True, "ok", "up")
    )
    talk_apiserver.reset_for_tests()

    body = call(api.talk_status, FakeRequest())

    assert body["agentLoop"] == talk_host.LANE_API_SERVER
    assert body["agentLoop"] == "api-server"
    # A string, so the page must render it verbatim — the old boolean tile
    # would have read "out of process" as truthy and shown "attached".
    assert isinstance(body["agentLoop"], str)


def test_status_serializes_the_attached_lane():
    class StubCtx:
        def dispatch_tool(self, *_args, **_kwargs):
            return "{}"

    talk_host.bind_ctx(StubCtx())

    body = call(api.talk_status, FakeRequest())

    assert body["agentLoop"] == talk_host.LANE_ATTACHED


def test_status_warms_the_capability_catalog(monkeypatch):
    """`/status` is the one place a lane is paid for eagerly — proven through
    the ROUTE, matching how the sibling api_server lane is proven above."""

    calls = []
    monkeypatch.setattr(talk_capabilities, "warm", lambda: calls.append(1))

    call(api.talk_status, FakeRequest())

    assert calls == [1]


def test_status_stays_answerable_when_the_voice_is_unusable(monkeypatch):
    monkeypatch.setenv("TALK_VOICE", "gilbert")

    body = call(api.talk_status, FakeRequest())

    assert body["ok"] is True
    assert body["voice"] == ""
    assert "TALK_VOICE unusable" in body["detail"]


def test_status_logs_the_config_refusal_and_answers_with_a_reference(monkeypatch, caplog):
    """The exception text is remediation for the operator's log, never response body.

    The status route answers any peer the gate admits, so a config error's
    text (which quotes the offending value) must not ride it. The tile gets
    WHICH setting refused plus a reference; the log gets the text under the
    same reference. Both settings, both sinks.
    """

    monkeypatch.setenv("TALK_VOICE", "gilbert-the-unlisted")
    monkeypatch.setenv("TALK_VOICE_MODE", "telepathy")

    with caplog.at_level("WARNING", logger=api._log.name):
        body = call(api.talk_status, FakeRequest())

    detail = body["detail"]
    assert "gilbert-the-unlisted" not in detail
    assert "telepathy" not in detail
    references = re.findall(
        r"\((TALK_VOICE(?:_MODE)?) unusable; see the dashboard log, ref ([0-9a-f]{8})\)",
        detail,
    )
    assert [setting for setting, _ in references] == ["TALK_VOICE", "TALK_VOICE_MODE"]
    logged = {
        record.getMessage()
        for record in caplog.records
        if "dashboard status" in record.getMessage()
    }
    assert len(logged) == 2
    for setting, reference in references:
        matching = [line for line in logged if f"{setting} unusable [ref {reference}]" in line]
        assert len(matching) == 1, (setting, reference, logged)
    assert any("gilbert-the-unlisted" in line for line in logged)
    assert any("telepathy" in line for line in logged)


# -- the gate -----------------------------------------------------------------


def test_loopback_passes_when_no_token_is_configured():
    for host in sorted(api.LOOPBACK_HOSTS):
        api.require_dashboard_auth(FakeRequest(host=host))


def test_non_loopback_without_a_token_is_refused():
    with pytest.raises(api.HTTPException) as excinfo:
        api.require_dashboard_auth(FakeRequest(host="10.0.0.7"))

    assert excinfo.value.status_code == 403
    assert api.DASHBOARD_TOKEN_ENV in str(excinfo.value.detail)


def test_an_unidentifiable_peer_is_treated_as_remote():
    # Never fail open: a stripped peer address is refused, not trusted.
    with pytest.raises(api.HTTPException) as excinfo:
        api.require_dashboard_auth(FakeRequest(host=None))

    assert excinfo.value.status_code == 403

    with pytest.raises(api.HTTPException):
        api.require_dashboard_auth(FakeRequest(host="   "))


def test_configured_token_is_required_even_on_loopback(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "s3cret")

    with pytest.raises(api.HTTPException) as excinfo:
        api.require_dashboard_auth(FakeRequest(host="127.0.0.1"))

    assert excinfo.value.status_code == 401
    assert api.DASHBOARD_TOKEN_HEADER in str(excinfo.value.detail)


def test_configured_token_accepts_both_header_forms(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "s3cret")

    api.require_dashboard_auth(
        FakeRequest(headers={"x-talk-token": "s3cret"}, host="10.0.0.7")
    )
    api.require_dashboard_auth(
        FakeRequest(headers={"Authorization": "Bearer s3cret"}, host="10.0.0.7")
    )


def test_a_near_miss_token_is_rejected(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "s3cret")

    for wrong in ("s3crat", "s3cre", "s3secret", ""):
        with pytest.raises(api.HTTPException) as excinfo:
            api.require_dashboard_auth(FakeRequest(headers={"x-talk-token": wrong}))
        assert excinfo.value.status_code == 401


def test_desktop_bridge_token_uses_the_existing_dashboard_gate(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "plugin-secret")
    api.require_dashboard_auth(FakeRequest(
        headers={"x-hermes-plugin-token": "plugin-secret", "authorization": "Bearer host-token"},
        host="10.0.0.7",
    ))
    for token in ("wrong", "", "plugin-secre"):
        with pytest.raises(api.HTTPException) as excinfo:
            api.require_dashboard_auth(FakeRequest(
                headers={"x-hermes-plugin-token": token, "authorization": "Bearer host-token"},
                host="10.0.0.7",
            ))
        assert excinfo.value.status_code == 401
    with pytest.raises(api.HTTPException):
        api.require_dashboard_auth(FakeRequest(headers={
            "x-talk-token": "wrong", "x-hermes-plugin-token": "plugin-secret",
        }))


def test_token_comparison_is_constant_time(monkeypatch):
    """Structural proof, not a timing measurement.

    A timing assertion would be flaky on CI; what actually matters is that the
    comparison goes through ``hmac.compare_digest`` rather than ``==``, so that
    is what is asserted.
    """

    calls: list = []
    real = hmac.compare_digest

    def spy(left, right):
        calls.append((left, right))
        return real(left, right)

    monkeypatch.setattr(api.hmac, "compare_digest", spy)
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "s3cret")

    api.require_dashboard_auth(FakeRequest(headers={"x-talk-token": "s3cret"}))

    assert calls == [(b"s3cret", b"s3cret")]


def test_a_blank_token_env_reads_as_unset(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "   ")

    assert api.dashboard_token() is None
    # Falls back to the loopback rule rather than demanding an unsettable token.
    api.require_dashboard_auth(FakeRequest(host="127.0.0.1"))


def test_every_route_is_gated():
    """A new route that forgets the guard fails HERE, not in production."""

    remote = FakeRequest(host="203.0.113.9")
    for handler in api.ROUTE_HANDLERS:
        with pytest.raises(api.HTTPException) as excinfo:
            call(handler, remote)
        assert excinfo.value.status_code == 403, handler.__name__


def test_route_handlers_covers_every_declared_route():
    """ROUTE_HANDLERS is the gate test's input — it must not drift from the file."""

    source = "\n".join(path.read_text(encoding="utf-8") for path in (
        DASHBOARD_DIR / "plugin_api.py", DASHBOARD_DIR.parent / "talk_live_routes.py",
        DASHBOARD_DIR.parent / "talk_recipients.py",
        DASHBOARD_DIR.parent / "talk_text_input.py",
        DASHBOARD_DIR.parent / "talk_input_attachments.py",
    ))
    decorated = re.findall(r"@router\.(?:get|post|put|patch|delete)\(", source)

    assert len(decorated) == len(api.ROUTE_HANDLERS)


# -- the browser lane's return route (hermes-talk#35) -------------------------


def test_the_mint_binds_a_return_route_for_the_browser_lane(minted):
    """/tool can start real work, so the mint has to bind a destination.

    Without this the browser lane would refuse every delegation: the CLI
    attaches at connect, and the web server process never runs that code.
    """

    talk_runs.detach_owner()

    call(api.create_session, FakeRequest(body={}))
    owner = talk_runs.current_owner()

    assert owner is not None
    assert owner["operator"].startswith("dashboard:")
    assert owner["talkSessionId"]
    # No plugin context is ever bound in the web server process, so there is
    # no durable identity to adopt a run BY — and claiming one would be a lie.
    assert owner["hermesSessionId"] is None


def test_the_browser_ticket_never_carries_the_credential(minted):
    """The ticket is written to disk; the descriptor holds a live secret."""

    talk_runs.detach_owner()

    call(api.create_session, FakeRequest(body={}))
    blob = serialized(talk_runs.current_owner())

    assert EPHEMERAL not in blob
    assert RAW_KEY not in blob
    assert CREDENTIAL_RE.search(blob) is None


def test_a_second_mint_does_not_retroactively_reattribute_an_in_flight_run(minted):
    """The ticket freezes at acceptance even when the OWNER slot is dashboard-wide.

    Two tabs (or one reload) minting in the same process must not change who a
    run already dispatched under the first mint is attributed to.
    """

    talk_runs.detach_owner()
    call(api.create_session, FakeRequest(body={}))
    first_owner = talk_runs.current_owner()

    run_id = talk_runs.start_run("agent", "already dispatched", lambda _rid: "done")

    call(api.create_session, FakeRequest(body={}))
    second_owner = talk_runs.current_owner()

    assert second_owner["talkSessionId"] != first_owner["talkSessionId"]
    ticket = talk_runs.get_run(run_id)["ticket"]
    assert ticket["talkSessionId"] == first_owner["talkSessionId"]


def test_bad_endpointing_refuses_before_dashboard_provider_auth(monkeypatch):
    monkeypatch.setenv("TALK_TURN_DETECTION", "invalid")
    monkeypatch.setattr(api.talk_auth, "resolve_auth", lambda: pytest.fail("credentials read"))
    with pytest.raises(api.HTTPException) as exc:
        call(api.create_session, FakeRequest(body={}))
    assert exc.value.status_code == 400
    assert "TALK_TURN_DETECTION" in str(exc.value.detail)


# -- opt-in call journal ------------------------------------------------------


def test_journal_off_leaves_the_mint_response_unchanged(minted, monkeypatch):
    monkeypatch.delenv("TALK_CALL_JOURNAL", raising=False)
    body = call(api.create_session, FakeRequest(body={"surface": "desktop"}))
    assert "journal" not in body


def test_journal_on_returns_a_call_id_and_accepts_events(minted, monkeypatch, tmp_path):
    import talk_call_journal

    monkeypatch.setenv("HERMES_HOME", str(tmp_path / "hermes"))
    monkeypatch.setattr(api.talk_config, "plugin_setting", {"journal_enabled": True}.get)
    monkeypatch.setenv("TALK_PROVIDER", "local")
    body = call(api.create_session, FakeRequest(body={"surface": "desktop"}))
    call_id = body["journal"]["callId"]
    assert body["journal"]["enabled"] is True and call_id.startswith("call_")
    start = talk_call_journal.read(call_id)[0]
    assert start["lane"] == "desktop" and start["engine"]["auth"] == "configured"
    assert start["engine"]["provider"] == "openai"
    assert RAW_KEY not in serialized(start)

    events = [{"kind": "user", "seq": 1, "text": "Bonjour"}]
    answer = call(
        api.journal_events, FakeRequest(body={"call_id": call_id, "events": events})
    )
    assert answer == {"ok": True, "written": 1}
    assert talk_call_journal.read(call_id)[-1]["text"] == "Bonjour"


def test_call_journal_switch_can_turn_off_an_existing_environment_setting(minted, monkeypatch):
    monkeypatch.setenv("TALK_CALL_JOURNAL", "1")
    monkeypatch.setattr(api.talk_config, "plugin_setting", {"journal_enabled": False}.get)
    assert "journal" not in call(api.create_session, FakeRequest(body={}))


def test_journal_route_refuses_when_off_and_requires_dashboard_auth(monkeypatch):
    monkeypatch.delenv("TALK_CALL_JOURNAL", raising=False)
    with pytest.raises(api.HTTPException) as off:
        call(api.journal_events, FakeRequest(body={"call_id": "x", "events": []}))
    assert off.value.status_code == 409
    monkeypatch.setenv("TALK_CALL_JOURNAL", "1")
    with pytest.raises(api.HTTPException) as remote:
        call(api.journal_events, FakeRequest(host="100.64.0.9", body={}))
    assert remote.value.status_code == 403


def test_a_malformed_journal_switch_refuses_before_the_mint(minted, monkeypatch):
    monkeypatch.setenv("TALK_CALL_JOURNAL", "maybe")
    with pytest.raises(api.HTTPException) as raised:
        call(api.create_session, FakeRequest(body={}))
    assert raised.value.status_code == 400
    assert "auth_token" not in minted


def test_invalid_journal_retention_refuses_before_the_mint(minted, monkeypatch):
    monkeypatch.setenv("TALK_CALL_JOURNAL", "1")
    monkeypatch.setenv("TALK_CALL_JOURNAL_DAYS", "never")
    with pytest.raises(api.HTTPException) as raised:
        call(api.create_session, FakeRequest(body={}))
    assert raised.value.status_code == 400
    assert "TALK_CALL_JOURNAL_DAYS" in str(raised.value.detail)
    assert "auth_token" not in minted


def _journal_folder(tmp_path) -> Path:
    return tmp_path / "hermes" / "state" / "talk-calls"


def _aged_journal(folder: Path, name: str, age_days: float) -> Path:
    path = folder / f"call_{name * 32}.jsonl"
    path.write_text('{"kind":"call_start"}\n', encoding="utf-8")
    stamp = time.time() - age_days * 86400
    os.utime(path, (stamp, stamp))
    return path


def test_retention_runs_at_every_call_start_even_with_the_journal_off(
    minted, monkeypatch, tmp_path
):
    import talk_call_journal

    monkeypatch.delenv("TALK_CALL_JOURNAL", raising=False)
    folder = _journal_folder(tmp_path)
    folder.mkdir(parents=True)
    expired = _aged_journal(folder, "a", talk_call_journal.DEFAULT_RETENTION_DAYS + 1)
    recent = _aged_journal(folder, "b", 1)
    foreign = folder / "call_notes.jsonl"
    foreign.write_text("kept\n", encoding="utf-8")
    stamp = expired.stat().st_mtime
    os.utime(foreign, (stamp, stamp))

    body = call(api.create_session, FakeRequest(body={"surface": "desktop"}))

    assert "journal" not in body
    assert not expired.exists()
    assert recent.exists()
    assert foreign.exists(), "only journals the mint created are ever pruned"


def test_a_call_with_no_journal_folder_does_not_create_one(minted, monkeypatch, tmp_path):
    monkeypatch.delenv("TALK_CALL_JOURNAL", raising=False)
    call(api.create_session, FakeRequest(body={}))
    assert not _journal_folder(tmp_path).exists()


def test_a_malformed_retention_never_fails_an_unjournaled_call(
    minted, monkeypatch, tmp_path, caplog
):
    monkeypatch.delenv("TALK_CALL_JOURNAL", raising=False)
    monkeypatch.setenv("TALK_CALL_JOURNAL_DAYS", "never")
    folder = _journal_folder(tmp_path)
    folder.mkdir(parents=True)
    kept = _aged_journal(folder, "c", 400)

    with caplog.at_level("WARNING"):
        body = call(api.create_session, FakeRequest(body={}))

    assert body["ok"] is True and "auth_token" in minted
    assert kept.exists()
    assert "TALK_CALL_JOURNAL_DAYS" in caplog.text


# -- spoken-language knobs refuse as a 400, before anything is spent ----------

_BAD_LANGUAGE_KNOBS = [
    ("TALK_REPLY_LANGUAGE", "French2"),
    ("TALK_TRANSCRIPTION_LANGUAGES", "english"),
    ("TALK_TRANSCRIPTION_PROMPT", "x" * 1001),
]


def _forbidden(*_args, **_kwargs):
    pytest.fail("a malformed language knob must refuse before this runs")


@pytest.mark.parametrize(("name", "value"), _BAD_LANGUAGE_KNOBS)
def test_a_malformed_language_knob_refuses_the_mint_with_a_400(
    minted, monkeypatch, name, value
):
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(api.talk_auth, "resolve_auth", _forbidden)
    monkeypatch.setattr(api, "TASKS", SimpleNamespace(join=_forbidden))
    for body in ({}, {"task": {"connection_id": "c-1"}}):
        with pytest.raises(api.HTTPException) as raised:
            call(api.create_session, FakeRequest(body=body))
        assert raised.value.status_code == 400
        assert name in str(raised.value.detail)
    assert "auth_token" not in minted


@pytest.mark.parametrize(("name", "value"), _BAD_LANGUAGE_KNOBS)
def test_a_malformed_language_knob_refuses_a_switch_before_the_target_is_prepared(
    monkeypatch, name, value
):
    monkeypatch.setenv(name, value)
    monkeypatch.setattr(api.talk_auth, "resolve_auth", _forbidden)
    monkeypatch.setattr(api, "TARGETS", SimpleNamespace(prepare=_forbidden))
    with pytest.raises(api.HTTPException) as raised:
        call(api.task_switch, FakeRequest(body={"target_id": "t-1"}))
    assert raised.value.status_code == 400
    assert name in str(raised.value.detail)


def test_a_malformed_reply_language_refuses_a_voice_attach_before_activation(monkeypatch):
    monkeypatch.setenv("TALK_REPLY_LANGUAGE", "French2")
    reserved = {"ok": False, "reason": "fixture stops after preparation"}
    monkeypatch.setattr(api, "TASKS", SimpleNamespace(binding=_forbidden))
    monkeypatch.setattr(
        api,
        "TARGETS",
        SimpleNamespace(prepare=_forbidden, activate=_forbidden, cancel=_forbidden),
    )
    with pytest.raises(api.HTTPException) as raised:
        call(api.native_task_attach, FakeRequest(body={"input_mode": "voice"}))
    assert raised.value.status_code == 400
    assert "TALK_REPLY_LANGUAGE" in str(raised.value.detail)

    # Typed input never speaks, so the knob does not stand in its way.
    monkeypatch.setattr(
        api, "TARGETS", SimpleNamespace(prepare=lambda *_args, **_kwargs: reserved)
    )
    assert call(api.native_task_attach, FakeRequest(body={"input_mode": "typed"})) == reserved


# -- dashboard sign-in as the Talk credential ----------------------------------


class _State:
    def __init__(self, **kw):
        self.__dict__.update(kw)


_VERIFIED = object()


def _gated(request, *, auth_required=True, session=_VERIFIED):
    request.app = _State(state=_State(auth_required=auth_required))
    request.state = _State(session=session)
    return request


def test_a_session_verified_by_the_dashboard_gate_needs_no_talk_token(monkeypatch):
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV, raising=False)
    api.require_dashboard_auth(_gated(FakeRequest(host="100.64.0.9")))


@pytest.mark.parametrize(
    ("auth_required", "session", "headers"),
    [
        (False, object(), {}),
        (True, None, {}),
        (True, object(), {"Sec-Fetch-Site": "cross-site"}),
    ],
)
def test_the_gate_session_is_accepted_only_when_real_and_same_site(
    monkeypatch, auth_required, session, headers
):
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV, raising=False)
    request = _gated(
        FakeRequest(host="100.64.0.9", headers=headers),
        auth_required=auth_required,
        session=session,
    )
    with pytest.raises(api.HTTPException) as refused:
        api.require_dashboard_auth(request)
    assert refused.value.status_code == 403


def test_a_cross_site_request_with_a_gate_session_is_refused_even_from_loopback(monkeypatch):
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV, raising=False)
    request = _gated(FakeRequest(host="127.0.0.1", headers={"Sec-Fetch-Site": "cross-site"}))
    with pytest.raises(api.HTTPException) as refused:
        api.require_dashboard_auth(request)
    assert refused.value.status_code == 403
    # The same browser, same-site, is still the signed-in operator.
    api.require_dashboard_auth(
        _gated(FakeRequest(host="127.0.0.1", headers={"Sec-Fetch-Site": "same-origin"}))
    )


def test_a_cross_site_gate_session_leaves_the_token_paths_unchanged(monkeypatch):
    cross = {"Sec-Fetch-Site": "cross-site"}
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "talk-only-token")
    api.require_dashboard_auth(
        _gated(FakeRequest(host="127.0.0.1", headers={**cross, "X-Talk-Token": "talk-only-token"}))
    )
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV)
    with pytest.raises(api.HTTPException) as refused:
        api.require_dashboard_auth(
            _gated(FakeRequest(host="127.0.0.1", headers={**cross, api.DESKTOP_TOKEN_HEADER: "x"}))
        )
    assert refused.value.status_code == 401


def test_an_explicit_talk_password_still_applies_after_dashboard_sign_in(monkeypatch):
    monkeypatch.setenv(api.DASHBOARD_TOKEN_ENV, "talk-only-token")
    with pytest.raises(api.HTTPException) as refused:
        api.require_dashboard_auth(_gated(FakeRequest(host="100.64.0.9")))
    assert refused.value.status_code == 401
    api.require_dashboard_auth(
        _gated(FakeRequest(host="100.64.0.9", headers={"X-Talk-Token": "talk-only-token"}))
    )


def test_without_a_gate_a_remote_browser_still_needs_the_token(monkeypatch):
    monkeypatch.delenv(api.DASHBOARD_TOKEN_ENV, raising=False)
    with pytest.raises(api.HTTPException) as refused:
        api.require_dashboard_auth(FakeRequest(host="100.64.0.9"))
    assert refused.value.status_code == 403
