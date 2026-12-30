"""A real Talk session task on a stub gateway, never a Discord connection."""

import asyncio
from types import SimpleNamespace as Obj

import pytest
from test_discord import _tone, _wired_host
from test_register import StubCtx, load_plugin

USER, CHANNEL = 303, 404


@pytest.fixture
def host(monkeypatch):
    plugin = load_plugin()
    monkeypatch.setenv("TALK_DISCORD_AUTO_FOLLOW", "1")
    monkeypatch.setenv("TALK_DISCORD_OPERATOR_USER_IDS", str(USER))
    monkeypatch.setenv("TALK_DISCORD_AUTO_FOLLOW_CHANNEL_IDS", "404,405")
    monkeypatch.setenv("TALK_VOICE_MODE", "cascade")
    monkeypatch.delenv("TALK_TASK_TARGET", raising=False)
    monkeypatch.delenv("TALK_DISCORD_AUTO_FOLLOW_IDLE_S", raising=False)
    conn, receiver, vc, adapter = _wired_host(monkeypatch)
    adapter._voice_clients.clear()
    adapter._voice_text_channels = {}
    adapter._is_allowed_user = lambda *a, **kw: True
    guild = Obj(id=7, me=Obj(id=111, bot=True))
    member = Obj(id=USER, bot=False, guild=guild, voice=Obj(channel=None))
    listeners = {}
    native = Obj(add_listener=lambda fn, name: listeners.update({name: fn}))
    ctx = StubCtx()
    ctx.register_platform_handler = lambda name, factory: listeners.update({name: factory})
    plugin.register(ctx)
    starts, joins, leaves = [], [], []

    def room(cid):
        return Obj(id=cid, guild=guild, members=[],
                   permissions_for=lambda me: Obj(connect=True, speak=True))

    async def join(channel):
        joins.append(channel.id)
        vc.channel = channel
        adapter._voice_clients[7] = vc
        return True

    async def leave(gid):
        leaves.append(gid)
        adapter._voice_clients.pop(gid)

    async def session(*, audio, lane, **kw):
        assert lane == "discord"
        starts.append(audio)
        audio.start()
        pause = plugin.talk_discord.talk_pause
        pause.attach_session(audio, resume_control=pause.RESUME_COMMAND)
        try:
            await asyncio.Event().wait()
        finally:
            pause.detach_session(audio)

    async def move(channel):
        old = member.voice.channel
        if old is not None:
            old.members = []
        if channel is not None:
            channel.members = [member]
        member.voice.channel = channel
        await listeners["on_voice_state_update"](member, Obj(channel=old), member.voice)
        await settle()

    monkeypatch.setattr(plugin.talk_cli, "run_talk_session", session)
    adapter.join_voice_channel = join
    adapter.leave_voice_channel = leave
    yield Obj(plugin=plugin, adapter=adapter, vc=vc, member=member, room=room, move=move,
              start=lambda: listeners["discord"](native, adapter), listeners=listeners,
              starts=starts, joins=joins, leaves=leaves, receiver=receiver, conn=conn)
    plugin.talk_discord.reset_for_tests()


async def settle():
    for _ in range(10):
        await asyncio.sleep(0)


@pytest.mark.parametrize("name,value", [
    ("AUTO_FOLLOW", ""), ("AUTO_FOLLOW", "maybe"), ("OPERATOR_USER_IDS", "303,invalid"),
    ("AUTO_FOLLOW_CHANNEL_IDS", ""), ("AUTO_FOLLOW_CHANNEL_IDS", "404,invalid"),
])
def test_no_partial_opt_in(host, monkeypatch, name, value):
    monkeypatch.setenv("TALK_DISCORD_" + name, value)
    host.start()
    assert "on_voice_state_update" not in host.listeners


def test_other_profile_is_not_followed(host):
    host.adapter._owner_profile = "secondary"
    host.start()
    assert "on_voice_state_update" not in host.listeners


@pytest.mark.parametrize("reason", ["wrong-room", "denied", "bot", "permission", "busy", "other"])
def test_no_join_without_exclusive_grants(host, reason):
    host.start()
    channel = host.room(999 if reason == "wrong-room" else CHANNEL)
    if reason == "denied":
        host.adapter._is_allowed_user = lambda *a, **kw: False
    if reason == "bot":
        host.member.bot = True
    if reason == "permission":
        channel.permissions_for = lambda me: Obj(connect=True, speak=False)
    if reason == "busy":
        host.adapter._voice_clients[7] = object()
    if reason == "other":
        host.member.id = 909
    asyncio.run(host.move(channel))
    assert not host.joins and not host.leaves


def test_move_and_leave_without_a_command(host):
    async def run():
        host.start()
        channel = host.room(CHANNEL)
        await host.move(channel)
        await host.move(channel)  # mute, not a join
        await host.move(host.room(405))
        await host.move(None)
        assert host.joins == [404, 405]
        assert host.leaves == [7, 7]
        assert len(host.starts) == 2
        assert host.plugin.talk_discord.session_task() is None

    asyncio.run(run())


def test_operator_only_frames_and_audience_revocation(host):
    async def run():
        host.start()
        room = host.room(CHANNEL)
        await host.move(room)
        audio = host.starts[0]
        for user in (None, 999, str(USER), float(USER), USER):
            host.receiver._ssrc_to_user[1] = user
            host.conn.deliver(_tone(960, rate=48000, stereo=True))
        assert audio._inbound.qsize() == 1
        assert audio.read_input_packet().speaker["user_id"] == USER
        visitor = Obj(id=909, bot=False, guild=room.guild, voice=Obj(channel=room))
        room.members.append(visitor)
        assert not audio._source.authorize_playback()
        assert audio.read_input_packet() is None
        await host.listeners["on_voice_state_update"](visitor, Obj(channel=None), visitor.voice)
        assert host.leaves == [7]

    asyncio.run(run())


@pytest.mark.parametrize("visitor_id", [909, 808], ids=["visitor", "second-operator"])
def test_private_room_ends_on_second_join_then_operator_leaves(host, monkeypatch, visitor_id):
    monkeypatch.setenv("TALK_DISCORD_OPERATOR_USER_IDS", f"{USER},808")

    async def run():
        host.start()
        room = host.room(CHANNEL)
        await host.move(room)
        (audio,) = host.starts
        active = audio.follow_room
        assert active.live() and not active.task.done()

        update = host.listeners["on_voice_state_update"]
        second = Obj(id=visitor_id, bot=False, guild=room.guild, voice=Obj(channel=room))
        room.members.append(second)
        assert not audio._source.authorize_playback()  # revoked even before the event handler
        await update(second, Obj(channel=None), second.voice)
        await settle()
        assert active.task.done() and active.timer.cancelled()
        assert host.plugin.talk_discord.session_task() is None
        assert host.leaves == [7] and 7 not in host.adapter._voice_clients

        # Leaving the second person alone isn't a new join, even for another operator.
        room.members.remove(host.member)
        host.member.voice.channel = None
        await update(host.member, Obj(channel=room), host.member.voice)
        await settle()
        assert host.joins == [CHANNEL] and host.leaves == [7]
        assert len(host.starts) == 1 and host.plugin.talk_discord.session_task() is None

    asyncio.run(run())


def test_lone_operator_leaves_active_private_room(host):
    async def run():
        host.start()
        await host.move(host.room(CHANNEL))
        active = host.starts[0].follow_room
        assert active.live()
        await host.move(None)
        assert active.task.done() and active.timer.cancelled()
        assert host.leaves == [7] and 7 not in host.adapter._voice_clients
        assert host.plugin.talk_discord.session_task() is None

    asyncio.run(run())


@pytest.mark.parametrize("cause", ["manual", "timeout", "adopted", "replaced"])
def test_session_end_only_releases_its_own_connection(host, cause):
    async def run():
        host.start()
        room = host.room(CHANNEL)
        await host.move(room)
        active = host.starts[0].follow_room
        previous = active.timer
        active.activity()
        assert previous.cancelled()
        if cause == "adopted":
            host.adapter._voice_text_channels[7] = 111
        if cause == "replaced":
            host.adapter._voice_clients[7] = object()
        if cause == "timeout":
            active.cancel()  # callback registered on the loop timer
        else:
            host.plugin.talk_discord.stop_session()
        await settle()
        assert host.leaves == ([] if cause in {"adopted", "replaced"} else [7])
        await host.move(room)
        assert len(host.starts) == 1
        assert active.timer.cancelled()

    asyncio.run(run())


def test_operator_leaves_during_join(host):
    async def run():
        host.start()
        join = host.adapter.join_voice_channel

        async def stale(channel):
            await join(channel)
            channel.members.clear()
            return True

        host.adapter.join_voice_channel = stale
        await host.move(host.room(CHANNEL))
        assert host.leaves == [7] and not host.starts

    asyncio.run(run())


@pytest.mark.parametrize("name,value", [("TALK_VOICE_MODE", "live"), ("TALK_TASK_TARGET", "x")])
def test_no_fallback_from_a_canonical_task(host, monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    host.start()
    assert "on_voice_state_update" not in host.listeners


def test_racing_joins_and_leave_during_pause(host):
    async def run():
        host.start()
        channel = host.room(CHANNEL)
        channel.members = [host.member]
        host.member.voice.channel = channel
        update = host.listeners["on_voice_state_update"]
        await asyncio.gather(*[
            update(host.member, Obj(channel=None), host.member.voice) for _ in range(2)
        ])
        await settle()
        assert len(host.starts) == 1
        host.plugin.talk_discord.pause_session()
        assert host.starts[0].input_paused
        await host.move(None)
        assert host.leaves == [7]

    asyncio.run(run())


def test_refusal_after_connect_releases_room(host, monkeypatch):
    host.start()
    monkeypatch.setattr(host.plugin.talk_discord, "start_session", lambda *a, **kw: "refused")
    asyncio.run(host.move(host.room(CHANNEL)))
    assert host.leaves == [7] and not host.starts
