"""Live configuration, credential isolation, and protocol schemas; no real credentials."""

from __future__ import annotations

import base64
from dataclasses import replace

import pytest

import talk_auth
import talk_live_codex
import talk_live_config as config
import talk_live_protocol as protocol
import talk_realtime as rt


def fake_auth(mode="subscription"):
    """Subscription carries no token: the Codex CLI's app-server holds the login."""
    if mode == "subscription":
        return talk_auth.TalkAuth(
            token="", source=config.SOURCE_CODEX_APP_SERVER, detail="test codex lane"
        )
    return talk_auth.TalkAuth(token="fake-api-key", source=talk_auth.SOURCE_ENV, detail="test")


def setup_for(settings=None, **overrides):
    settings = settings or config.LiveConfig()
    return rt.SessionSetup(
        model=settings.model, voice=settings.voice, instructions="Host policy", **overrides
    )


def test_default_subscription_and_explicit_api_have_separate_defaults():
    assert config.resolve_live_config({}) == config.LiveConfig(
        "subscription", "gpt-live-1.2-codex", "cove"
    )
    assert config.resolve_live_config({"TALK_LIVE_AUTH": "api"}) == config.LiveConfig(
        "api", "gpt-live-1.2", "marin"
    )


@pytest.mark.parametrize(
    "values",
    [
        {"TALK_LIVE_AUTH": ""},
        {"TALK_LIVE_AUTH": "prefer-subscription"},
        {"TALK_LIVE_MODEL": ""},
        {"TALK_LIVE_VOICE": ""},
        {"TALK_LIVE_VOICE": "marin"},
        {"TALK_LIVE_AUTH": "api", "TALK_LIVE_VOICE": "cove"},
        {"TALK_LIVE_AUTH": "api", "TALK_LIVE_MODEL": "gpt-live-1-codex"},
        {"TALK_LIVE_AUTH": "api", "TALK_LIVE_API_MODEL": "gpt-live-1.2-codex"},
        {"TALK_LIVE_SUBSCRIPTION_MODEL": "gpt-live-1.2"},
        {"TALK_LIVE_AUTH": "api", "TALK_LIVE_API_MODEL": "gpt-live-2"},
        {"TALK_LIVE_SUBSCRIPTION_MODEL": "gpt-live-2-codex"},
        {"TALK_LIVE_MODEL": "gpt-realtime"},
    ],
)
def test_invalid_configuration_fails_closed(values):
    with pytest.raises(config.LiveConfigError):
        config.resolve_live_config(values)


def test_subscription_uses_codex_cli_and_ignores_all_api_keys(monkeypatch):
    monkeypatch.setattr(talk_live_codex.shutil, "which", lambda name: "C:/bin/codex.cmd")
    result = config.resolve_live_auth(
        env={
            "TALK_OPENAI_API_KEY": "",
            "OPENAI_API_KEY": "paid",
            "TALK_PREFER_CODEX_OAUTH": "invalid",
        }
    )
    assert result.source == config.SOURCE_CODEX_APP_SERVER
    assert result.token == ""
    assert "paid" not in repr(result)


def test_explicit_codex_binary_wins_over_path(monkeypatch):
    monkeypatch.setattr(talk_live_codex.shutil, "which", lambda name: None)
    result = config.resolve_live_auth(env={"TALK_CODEX_BINARY": "D:/tools/codex.exe"})
    assert result.source == config.SOURCE_CODEX_APP_SERVER


def test_missing_codex_cli_never_uses_available_key(monkeypatch):
    monkeypatch.setattr(talk_live_codex.shutil, "which", lambda name: None)
    with pytest.raises(talk_auth.TalkAuthError, match="API credentials were not used") as exc:
        config.resolve_live_auth(env={"OPENAI_API_KEY": "paid"})
    assert "codex login" in str(exc.value)


def test_api_auth_never_consults_codex_and_preserves_scoped_key_precedence(monkeypatch):
    def forbid(*_args, **_kwargs):
        pytest.fail("API mode consulted the Codex lane")

    monkeypatch.setattr(talk_auth, "_resolve_codex_oauth", forbid)
    monkeypatch.setattr(talk_live_codex, "codex_binary", forbid)
    result = config.resolve_live_auth(
        env={
            "TALK_LIVE_AUTH": "api",
            "TALK_OPENAI_API_KEY": "scoped",
            "OPENAI_API_KEY": "shared",
            "TALK_PREFER_CODEX_OAUTH": "true",
        }
    )
    assert result.source == talk_auth.SOURCE_CONFIGURED
    assert result.token == "scoped"
    with pytest.raises(talk_auth.TalkAuthError, match="set but empty"):
        config.resolve_live_auth(
            env={"TALK_LIVE_AUTH": "api", "TALK_OPENAI_API_KEY": "", "OPENAI_API_KEY": "shared"}
        )
    with pytest.raises(talk_auth.TalkAuthError, match="Codex OAuth was not used"):
        config.resolve_live_auth(env={"TALK_LIVE_AUTH": "api"})


@pytest.mark.parametrize(
    "credential,settings",
    [
        (fake_auth("api"), config.LiveConfig()),
        (fake_auth(), config.LiveConfig("api")),
        (replace(fake_auth(), token="held-token"), config.LiveConfig()),
        (replace(fake_auth(), source=talk_auth.SOURCE_CODEX_OAUTH), config.LiveConfig()),
        (replace(fake_auth("api"), source=config.SOURCE_CODEX_APP_SERVER), config.LiveConfig()),
        (replace(fake_auth("api"), token="a" + chr(10) + "b"), config.LiveConfig("api")),
    ],
)
def test_injected_credentials_cannot_cross_auth_modes_or_headers(credential, settings):
    with pytest.raises(talk_auth.TalkAuthError):
        config.validate_live_auth(credential, settings)


@pytest.mark.parametrize("webrtc", [True, False])
def test_startup_uses_client_delegation_and_native_audio_shape(webrtc):
    settings = config.LiveConfig("api")
    result = protocol.build_live_session(
        setup_for(settings, task_continuity=True, automatic_response=False), settings, webrtc=webrtc
    )
    assert result["delegation"] == {"type": "client"}
    assert "tools" not in result
    assert "responses" not in result
    assert ("format" in result["audio"]) is not webrtc
    if not webrtc:
        assert result["audio"]["format"] == {"type": "audio/pcm", "rate": 24000}


@pytest.mark.parametrize(
    "change",
    [
        {"text_output": True},
        {"model": "gpt-realtime"},
        {"voice": "marin"},
        {"automatic_response": False},
        {"turn_detection": rt.RealtimeTurnDetection(rt.RealtimeTurnDetectionMode.SERVER_VAD)},
    ],
)
def test_unsupported_setup_fails_before_transport(change):
    with pytest.raises(rt.RealtimeSessionError):
        protocol.build_live_session(
            replace(setup_for(), **change), config.LiveConfig(), webrtc=True
        )


@pytest.mark.parametrize("role", ["input", "output"])
def test_public_fragments_preserve_interval_and_never_become_final(role):
    event = protocol.decode_event(
        {
            "type": f"session.{role}_transcript.delta",
            "delta": "hello",
            "event_id": "fragment-7",
            "item_id": "utterance-2",
            "start_ms": 100,
            "end_ms": 160,
        }
    )
    assert isinstance(event, rt.Transcript)
    assert event.final is False
    assert (event.start_ms, event.end_ms, event.item_id) == (100, 160, "utterance-2")
    assert event.event_id == "fragment-7" and event.finality == "delta"
    assert event.role is (
        rt.TranscriptRole.USER if role == "input" else rt.TranscriptRole.ASSISTANT
    )


def test_subscription_fragment_is_partial_and_explicit_turn_done_is_final():
    delta = protocol.decode_event({"type": "input_transcript.added", "item": {"text": "hel"}})
    final = protocol.decode_event(
        {"type": "turn.done", "turn": {"role": "user", "transcript": "hello"}}
    )
    assert delta.final is False and delta.finality == "item"
    assert final.final is True and final.finality == "turn"
    assert final.text == "hello"


@pytest.mark.parametrize(
    "event",
    [
        {"type": "session.input_transcript.delta", "delta": "x", "start_ms": 9, "end_ms": 2},
        {"type": "session.input_transcript.delta", "delta": "x", "start_ms": True},
        {"type": "session.input_transcript.delta", "delta": []},
        {"type": "session.output_audio.delta", "delta": "invalid"},
        {"type": "session.output_audio.delta", "delta": base64.b64encode(b"x").decode()},
        {"type": "turn.done", "turn": {"role": "system", "transcript": "x"}},
    ],
)
def test_malformed_events_emit_nonterminal_failure(event):
    result = protocol.decode_event(event)
    assert isinstance(result, rt.ProviderFailure)
    assert not result.terminal


def test_delegation_metadata_does_not_masquerade_as_function_call_or_transcript():
    event = protocol.decode_event(
        {
            "type": "session.delegation.created",
            "offset_ms": 750,
            "delegation": {"type": "delegation", "target": "client", "id": "del-1"},
        }
    )
    assert event == rt.DelegationRequested("del-1", 750)
    legacy = protocol.decode_event(
        {
            "type": "delegation.created",
            "item": {
                "type": "delegation",
                "target": "client",
                "id": "del-2",
                "content": [{"type": "input_text", "text": "model summary"}],
            },
        }
    )
    assert legacy.prompt == "model summary"
    assert not isinstance(legacy, (rt.FunctionCall, rt.Transcript))
    assert (
        protocol.decode_event(
            {
                "type": "session.delegation.created",
                "delegation": {
                    "type": "delegation",
                    "target": "responses",
                    "id": "foreign",
                },
            }
        )
        is None
    )


def test_error_text_cannot_leak_credentials_or_account_ids():
    event = protocol.decode_event(
        {
            "type": "error",
            "error": {
                "code": "invalid_token",
                "message": "fake-sub-token test-account",
            },
        }
    )
    assert event.terminal
    assert "fake-sub-token" not in event.detail
    assert "test-account" not in event.detail


@pytest.mark.parametrize("subscription", [False, True])
def test_result_chunks_preserve_unicode_and_use_mode_specific_delegation_envelope(subscription):
    content = "This result " + "🌳你好" * 150
    events = protocol.encode_command(
        rt.SubmitDelegationResult("del-1", content), subscription=subscription
    )
    assert len(events) > 1
    if subscription:
        assert all(item["type"] == "delegation.context.append" for item in events)
        assert all(
            item["delegation_item_id"] == "del-1" and item["channel"] == "speakable"
            for item in events
        )
        chunks = [item["content"][0]["text"] for item in events]
    else:
        assert all(item["type"] == "session.commentary.append" for item in events)
        assert all(item["delegation_id"] == "del-1" for item in events)
        chunks = [item["content"] for item in events]
    assert "".join(chunks) == content
    assert all(len(chunk.encode()) <= 500 for chunk in chunks)


@pytest.mark.parametrize(
    "kind,wire",
    [("instructions", "instructions"), ("context", "thinking"), ("message", "commentary")],
)
def test_public_context_commands_require_nullable_delegation_id(kind, wire):
    assert protocol.encode_command(rt.AppendLiveContext("hello", kind=kind)) == (
        {"type": f"session.{wire}.append", "content": "hello", "delegation_id": None},
    )


@pytest.mark.parametrize(
    "kind,channel,prefix",
    [
        ("instructions", "commentary", "hello"),
        ("context", "commentary", "Verified context data"),
        ("message", "speakable", "Tell the user"),
    ],
)
def test_subscription_context_uses_v3_session_context_append(kind, channel, prefix):
    events = protocol.encode_command(rt.AppendLiveContext("hello", kind=kind), subscription=True)
    assert [event["type"] for event in events] == ["session.context.append"]
    assert events[0]["channel"] == channel
    assert events[0]["content"][0]["type"] == "input_text"
    assert events[0]["content"][0]["text"].startswith(prefix)
    assert "session.update" not in str(events)


def test_subscription_context_chunks_stay_within_v3_append_limit():
    events = protocol.encode_command(
        rt.AppendLiveContext("🌳" * 400, kind="instructions"), subscription=True
    )
    chunks = [event["content"][0]["text"] for event in events]
    assert len(events) > 1 and "".join(chunks) == "🌳" * 400
    assert all(len(chunk.encode()) <= 500 for chunk in chunks)


@pytest.mark.parametrize(
    "command",
    [
        rt.StartResponse(),
        rt.SubmitToolResult("id", "value"),
        rt.RemoveContext("id"),
        rt.AddInputText("id", "hello"),
    ],
)
def test_legacy_commands_are_rejected(command):
    with pytest.raises(rt.RealtimeSessionError, match="not a GPT-Live"):
        protocol.encode_command(command)


@pytest.mark.parametrize(
    "subscription_model,api_model",
    [
        ("gpt-live-1.2-codex", "gpt-live-1.2"),
        ("gpt-live-1.1-codex", "gpt-live-1.1"),
        ("gpt-live-1-codex", "gpt-live-1"),
        ("gpt-live-1-boulder-alpha", "gpt-live-1.2"),
    ],
)
def test_separate_billing_settings_survive_auth_switch(subscription_model, api_model):
    env = {
        "TALK_LIVE_SUBSCRIPTION_MODEL": subscription_model,
        "TALK_LIVE_SUBSCRIPTION_VOICE": "breeze",
        "TALK_LIVE_API_MODEL": api_model,
        "TALK_LIVE_API_VOICE": "cedar",
    }
    subscription = config.resolve_live_config(env)
    api = config.resolve_live_config({**env, "TALK_LIVE_AUTH": "api"})
    assert subscription == config.LiveConfig("subscription", subscription_model, "breeze")
    assert api == config.LiveConfig("api", api_model, "cedar")
    assert config.resolve_live_config(env) == subscription


@pytest.mark.parametrize("kind,role", [
    ("session.input_transcript.delta", rt.TranscriptRole.USER),
    ("session.output_transcript.delta", rt.TranscriptRole.ASSISTANT),
])
def test_live_fragment_identity_and_whitespace_are_independent_of_text(kind, role):
    events = [protocol.decode_event({"type": kind, "event_id": identity, "delta": text})
              for identity, text in [("a", "go"), ("b", " "), ("c", "go")]]
    assert "".join(event.text for event in events) == "go go"
    assert [event.event_id for event in events] == ["a", "b", "c"]
    assert all(event.role is role and event.item_id is None and not event.final for event in events)


def test_live_added_item_and_turn_have_separate_event_identity():
    item = protocol.decode_event({"type": "input_transcript.added", "event_id": "added-event",
                                  "item": {"id": "utterance", "text": " yes "}})
    turn = protocol.decode_event({"type": "turn.done", "event_id": "turn-event",
                                  "turn": {"id": "utterance", "role": "user",
                                           "transcript": " yes "}})
    assert item.item_id == turn.item_id == "utterance"
    assert item.event_id == "added-event" and turn.event_id == "turn-event"
    assert item.text == turn.text == " yes "
    assert item.finality == "item" and turn.finality == "turn"
    with pytest.raises(ValueError, match="finality"):
        replace(item, finality="maybe")
