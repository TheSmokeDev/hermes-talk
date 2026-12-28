"""One agent session per conversation (hermes-talk#297)."""

from __future__ import annotations

import sys
import time
import types
from contextvars import ContextVar

import pytest

import talk_apiserver
import talk_host
import talk_runs

_CHAT: ContextVar[str] = ContextVar("chat", default="")


@pytest.fixture
def chat(monkeypatch):
    context = types.ModuleType("gateway.session_context")
    values = {"HERMES_SESSION_PLATFORM": lambda: "discord", "HERMES_SESSION_CHAT_ID": _CHAT.get}
    context.get_session_env = lambda name, default="": values.get(name, lambda: default)()
    monkeypatch.setitem(sys.modules, "gateway", types.ModuleType("gateway"))
    monkeypatch.setitem(sys.modules, "gateway.session_context", context)
    token = _CHAT.set("111")
    yield _CHAT
    _CHAT.reset(token)


@pytest.fixture
def keys(monkeypatch, tmp_path, run_workers):
    seen = []
    talk_host.bind_ctx(None)
    talk_runs.reset_for_tests()
    talk_runs.attach_owner(
        talk_session_id="ts-test",
        generation_id="gen-test",
        hermes_session_id="sess-test",
        operator="test",
        profile=None,
    )
    monkeypatch.setattr(talk_runs, "_history_path", lambda: tmp_path / "runs.jsonl")
    monkeypatch.setattr(talk_runs, "_history_enabled", lambda: True)
    monkeypatch.setattr(talk_apiserver, "is_available", lambda: True)
    monkeypatch.setattr(
        talk_apiserver,
        "run_to_completion",
        lambda _task, **kwargs: seen.append(kwargs["session_key"]) or "done",
    )
    yield seen
    run_workers.join_all()
    talk_runs.reset_for_tests()


def _delegate(keys, count):
    talk_host.host().run_agent("build it")
    _wait(keys, count)


def _wait(keys, count):
    deadline = time.monotonic() + 5
    while len(keys) < count and time.monotonic() < deadline:
        time.sleep(0.01)


def test_default_keeps_a_new_agent_per_job(chat, keys):
    _delegate(keys, 1)
    assert keys == [None]


def test_jobs_from_one_thread_share_a_session_and_threads_do_not(chat, keys, monkeypatch):
    monkeypatch.setenv("TALK_AGENT_SESSION", "conversation")
    _delegate(keys, 1)
    _delegate(keys, 2)
    chat.set("222")
    _delegate(keys, 3)
    assert keys == ["talk:discord:111", "talk:discord:111", "talk:discord:222"]


def test_without_a_chat_it_falls_back_to_the_static_key(chat, keys, monkeypatch):
    monkeypatch.setenv("TALK_AGENT_SESSION", "conversation")
    monkeypatch.setenv("TALK_SESSION_KEY", "operator")
    chat.set("")
    _delegate(keys, 1)
    assert keys == ["operator"]


def test_memory_lookups_stay_out_of_the_shared_session(chat, keys, monkeypatch):
    monkeypatch.setenv("TALK_AGENT_SESSION", "conversation")
    available = types.SimpleNamespace(available=True, detail="")
    monkeypatch.setattr(talk_apiserver, "status", lambda: available)
    talk_host.host()._search_memory_via_api_server("the sword", 3)
    _wait(keys, 1)
    assert keys == [None]
