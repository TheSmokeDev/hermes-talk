"""Hermes's optional talk_openai TTS hook, without a paid provider call."""

from __future__ import annotations

import asyncio
import base64
import shutil
import wave

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

import talk_providers as providers

MODEL = "gpt-realtime-2.1-mini"
PCM = b"\x01\x00\x02\x00" * 1200
TEXT = "What time is it?\nPlease read this, too."
CREATED = {"type": "response.created", "response": {"id": "r"}}
END = {"type": "response.output_audio.done", "response_id": "r"}
DONE = {"type": "response.done", "response": {"id": "r", "status": "completed"}}


def chunk(data):
    return {"type": "response.output_audio.delta", "response_id": "r",
            "delta": base64.b64encode(data).decode("ascii")}


@pytest.fixture
def tts(monkeypatch):
    monkeypatch.setenv("TALK_OPENAI_API_KEY", "fixture-scoped")
    monkeypatch.setenv("OPENAI_API_KEY", "fixture-shared")
    return providers.OpenAITTSProvider()


def test_realtime_catalog(tts):
    assert tts.name == "talk_openai"
    assert tts.default_model() == MODEL
    assert [row["id"] for row in tts.list_models()] == [MODEL]
    assert tts.default_voice() in {row["id"] for row in tts.list_voices()}
    assert providers.SPEECH_URL == "wss://api.openai.com/v1/realtime"


def test_real_websocket_round_trip_without_external_network(tts, tmp_path, monkeypatch):
    events = []

    async def serve(request):
        events.append((dict(request.query), request.headers["Authorization"]))
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "session.created"})
        events.append(await ws.receive_json())
        await ws.send_json({"type": "session.updated"})
        events.append(await ws.receive_json())
        events.append(await ws.receive_json())
        for event in (CREATED, chunk(PCM[:88]), {"type": "rate_limits.updated"},
                      chunk(PCM[88:]), END, DONE):
            await ws.send_json(event)
        await ws.close()
        return ws

    async def run():
        app = web.Application()
        app.router.add_get("/v1/realtime", serve)
        async with TestServer(app, host="127.0.0.1") as server:
            url = server.make_url("/v1/realtime").with_scheme("ws")
            monkeypatch.setattr(providers, "SPEECH_URL", str(url))
            monkeypatch.setattr(providers, "REQUEST_TIMEOUT_S", 10)
            path = str(tmp_path / "message.wav")
            result = await asyncio.to_thread(
                tts.synthesize, TEXT, path, format="wav", voice="marin", speed=1.25,
            )
            assert result == path
            with wave.open(path, "rb") as audio:
                assert audio.getparams()[:3] == (1, 2, 24000)
                assert audio.readframes(audio.getnframes()) == PCM

    asyncio.run(run())
    auth, update, item, start = events
    assert auth == ({"model": MODEL}, "Bearer fixture-scoped")
    assert update["type"] == "session.update"
    config = update["session"]
    assert config["type"] == "realtime"
    assert config["tools"] == []
    assert TEXT not in config["instructions"]
    assert config["audio"]["output"] == {
        "voice": "marin", "speed": 1.25, "format": {"type": "audio/pcm", "rate": 24000},
    }
    assert item == {"type": "conversation.item.create", "item": {
        "role": "user", "type": "message", "content": [{"type": "input_text", "text": TEXT}],
    }}
    assert start == {"type": "response.create", "response": {"output_modalities": ["audio"]}}


class Socket:
    def __init__(self, events):
        self.events = iter(events)
        self.requests = []
        self.closed = False

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        self.closed = True

    async def receive_json(self):
        event = next(self.events, None)
        if event is None:
            raise aiohttp.ClientConnectionError("fixture-secret")
        if event == "stall":
            await asyncio.sleep(10)
        return event

    async def send_json(self, event):
        self.requests.append(event)


def mock_socket(monkeypatch, events):
    ws = Socket(events)
    connects = []

    def connect(client, url, **kwargs):
        connects.append((url, kwargs["params"]["model"], kwargs["headers"]["Authorization"]))
        return ws

    monkeypatch.setattr(aiohttp.ClientSession, "ws_connect", connect)
    return ws, connects


@pytest.mark.parametrize("pin", [
    None, MODEL, "gpt-4o-mini-tts", "gpt-4o-mini-tts-2025-03-20",
    "gpt-4o-mini-tts-2025-12-15", "tts-1", "tts-1-hd",
])
def test_saved_models_use_one_realtime_call_even_inside_a_loop(tts, tmp_path, monkeypatch, pin):
    ws, calls = mock_socket(monkeypatch, [
        {"type": "session.updated"}, CREATED, chunk(PCM), END, DONE,
    ])
    path = tmp_path / "out.pcm"

    async def run():
        assert tts.synthesize(TEXT, str(path), model=pin, format="pcm") == str(path)

    asyncio.run(run())
    assert calls == [(providers.SPEECH_URL, MODEL, "Bearer fixture-scoped")]
    assert ws.requests[0]["session"]["audio"]["output"]["voice"] == "cedar"
    assert path.read_bytes() == PCM
    assert ws.closed


@pytest.mark.parametrize("events", [
    [{"type": "error", "error": {"message": "fixture-secret"}}],
    [CREATED, chunk(PCM), {"type": "error", "error": {"message": "fixture-secret"}}],
    [CREATED, chunk(PCM), END],
    [CREATED, END, DONE],
    [CREATED, chunk(b"x"), END, DONE],
    [CREATED, chunk(PCM), DONE],
    [CREATED, {**chunk(PCM), "delta": "***"}, END, DONE],
    [CREATED, {**chunk(PCM), "response_id": "other"}, END, DONE],
    [CREATED, chunk(PCM), END, chunk(PCM), DONE],
    [CREATED, chunk(PCM), END, {"type": "response.done",
                                "response": {"id": "other", "status": "completed"}}],
    *[[CREATED, chunk(PCM), END, {"type": "response.done",
                                  "response": {"id": "r", "status": status}}]
      for status in ("cancelled", "incomplete", "failed")],
])
def test_truncated_or_wrong_response_keeps_prior_file(tts, tmp_path, monkeypatch, events):
    ws, calls = mock_socket(monkeypatch, [{"type": "session.updated"}, *events])
    path = tmp_path / "out.pcm"
    path.write_bytes(b"previous")
    with pytest.raises(RuntimeError) as failure:
        tts.synthesize(TEXT, str(path), format="pcm")
    assert "fixture" not in str(failure.value)
    assert path.read_bytes() == b"previous"
    assert ws.closed and len(calls) == 1


def test_refused_setup_never_sends_text(tts, tmp_path, monkeypatch):
    ws, _ = mock_socket(monkeypatch, [{"type": "error", "message": "fixture-secret"}])
    with pytest.raises(RuntimeError, match="refused"):
        tts.synthesize(TEXT, str(tmp_path / "a.wav"), format="wav")
    assert ws.closed and len(ws.requests) == 1 and TEXT not in str(ws.requests)


def test_deadline_includes_setup(tts, tmp_path, monkeypatch):
    ws, _ = mock_socket(monkeypatch, ["stall"])
    monkeypatch.setattr(providers, "REQUEST_TIMEOUT_S", 0.05)
    with pytest.raises(RuntimeError, match="timed out"):
        tts.synthesize(TEXT, str(tmp_path / "a.wav"), format="wav")
    assert ws.closed


def test_oversized_audio_stops_before_writing(tts, tmp_path, monkeypatch):
    monkeypatch.setattr(providers, "_MAX_PCM_BYTES", 10)
    ws, _ = mock_socket(monkeypatch, [{"type": "session.updated"}, CREATED, chunk(PCM)])
    with pytest.raises(RuntimeError, match="limit"):
        tts.synthesize(TEXT, str(tmp_path / "a.wav"), format="wav")
    assert ws.closed and not list(tmp_path.iterdir())


@pytest.mark.parametrize("options", [
    {"model": "unlisted"}, {"voice": "nova"}, {"speed": 0.2}, {"speed": float("nan")},
    {"speed": 1.6}, {"speed": True}, {"format": "shell"},
])
def test_invalid_settings_do_not_connect(tts, tmp_path, monkeypatch, options):
    _, calls = mock_socket(monkeypatch, [])
    with pytest.raises(ValueError):
        tts.synthesize(TEXT, str(tmp_path / "out"), **options)
    assert not calls


def test_credential_boundaries(tts, tmp_path, monkeypatch):
    _, calls = mock_socket(monkeypatch, [])
    monkeypatch.setenv("TALK_OPENAI_API_KEY", " ")
    assert not tts.is_available()
    with pytest.raises(providers.talk_config.TalkConfigError):
        tts.synthesize(TEXT, str(tmp_path / "out"))
    monkeypatch.delenv("TALK_OPENAI_API_KEY")
    assert tts.is_available()
    monkeypatch.delenv("OPENAI_API_KEY")
    assert not tts.is_available()
    with pytest.raises(providers.talk_config.TalkConfigError):
        tts.synthesize(TEXT, str(tmp_path / "out"))
    assert not calls


def test_fallback_does_not_replace_an_unrelated_wav(tts, tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    _, calls = mock_socket(monkeypatch, [])
    path = tmp_path / "out.wav"
    path.write_bytes(b"keep")
    with pytest.raises(FileExistsError):
        tts.synthesize(TEXT, str(tmp_path / "out.mp3"))
    assert not calls and path.read_bytes() == b"keep"


def test_encoding_error_does_not_overwrite_output(tts, tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: "ffmpeg")
    monkeypatch.setattr(providers, "_speech_audio", lambda *args: PCM)

    def failed(*args, **kwargs):
        raise OSError("fixture-private")

    monkeypatch.setattr(providers.subprocess, "run", failed)
    path = tmp_path / "saved.mp3"
    path.write_bytes(b"prior")
    with pytest.raises(RuntimeError, match="encode mp3") as error:
        tts.synthesize(TEXT, str(path))
    assert "fixture-private" not in str(error.value)
    assert path.read_bytes() == b"prior"


def test_without_encoder_returns_real_wav_path(tts, tmp_path, monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda name: None)
    monkeypatch.setattr(providers, "_speech_audio", lambda *args: PCM)
    path = tmp_path / "out.mp3"
    result = tts.synthesize(TEXT, str(path))
    assert result == str(path.with_suffix(".wav"))
    assert not path.exists()
    with wave.open(result, "rb") as audio:
        assert audio.readframes(audio.getnframes()) == PCM


@pytest.mark.parametrize(("fmt", "prefix"), [
    ("mp3", b"ID3"), ("ogg", b"OggS"), ("opus", b"OggS"), ("flac", b"fLaC"), ("aac", b"\xff"),
])
def test_compressed_formats(tts, tmp_path, monkeypatch, fmt, prefix):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg is optional")
    monkeypatch.setattr(providers, "_speech_audio", lambda *args: PCM)
    path = str(tmp_path / ("voice." + fmt))
    assert tts.synthesize(TEXT, path, format=fmt) == path
    assert (tmp_path / ("voice." + fmt)).read_bytes().startswith(prefix)
