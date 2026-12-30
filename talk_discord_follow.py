"""Opt-in, event-driven Talk calls for private operator rooms. No startup scan."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

try:
    from . import talk_config, talk_discord
except ImportError:  # flat-module install
    import talk_config
    import talk_discord

_log = logging.getLogger(__name__)


def install(native, adapter) -> None:
    """Hermes platform factory, called inside the owning adapter's scope."""
    if getattr(adapter, "_owner_profile", None) not in (None, "default"):
        return
    channels = talk_config.discord_follow_channels()
    if not channels or not talk_config.discord_operator_user_ids():
        return
    # An event has no command invocation from which to obtain a native task proof.
    if talk_config.voice_mode() == "live" or talk_config._talk_env_get("TALK_TASK_TARGET"):
        return
    if not callable(getattr(native, "add_listener", None)):
        return
    follow = _Follow(adapter, channels, talk_config.discord_follow_idle_seconds())
    native.add_listener(follow.update, "on_voice_state_update")


class _Room:
    """One admission. Never transfer it to a replacement connection or audience."""

    def __init__(self, adapter, channel, operator, idle):
        self.adapter = adapter
        self.channel = channel
        self.guild_id = channel.guild.id
        self.operator = operator
        self.idle = idle
        self.client: Any = None
        self.task: Any = None
        self.timer: asyncio.TimerHandle | None = None
        self.closed = False

    def private(self) -> bool:
        try:
            me = self.channel.guild.me.id
            members = [m for m in self.channel.members if m.id != me]
            return (not self.closed and len(members) == 1 and members[0].bot is False
                    and type(members[0].id) is int and members[0].id == self.operator)
        except Exception:  # noqa: BLE001 - the host cache can change on the player thread
            return False

    def authorized(self) -> bool:
        try:
            permissions = self.channel.permissions_for(self.channel.guild.me)
            return (self.private() and permissions.connect and permissions.speak
                    and self.operator in talk_config.discord_operator_user_ids()
                    and self.channel.id in talk_config.discord_follow_channels()
                    and talk_discord._invoking_profile_adapter() is self.adapter
                    and self.adapter._is_allowed_user(
                        str(self.operator), guild=self.channel.guild, is_dm=False,
                    ) is True)
        except Exception:  # noqa: BLE001 - never guess profile, grants or permissions
            return False

    def owns(self) -> bool:
        try:
            return (self.client is not None
                    and self.adapter._voice_clients.get(self.guild_id) is self.client
                    and self.adapter._voice_text_channels.get(self.guild_id) is None
                    and self.client.channel.id == self.channel.id)
        except Exception:  # noqa: BLE001 - a missing or changed binding revokes ownership
            return False

    def live(self) -> bool:
        return self.private() and self.owns()

    def activity(self) -> None:
        if self.timer:
            self.timer.cancel()
        if not self.closed:
            self.timer = asyncio.get_running_loop().call_later(self.idle, self.cancel)

    def cancel(self) -> None:
        self.closed = True
        if self.timer:
            self.timer.cancel()
        if self.task is not None and not self.task.done():
            self.task.cancel()


class _Follow:
    def __init__(self, adapter, channels, idle):
        self.adapter = adapter
        self.channels = channels
        self.idle = idle
        self.room: _Room | None = None

    async def update(self, member, before, after) -> None:
        old, new = before.channel, after.channel
        if old == new:  # mute, deaf, video, ... are not join events
            return
        try:
            async with talk_discord.auto_join_lock():
                room = self.room
                if room and room.channel not in (old, new):
                    return
                if room and (not room.live() or not room.authorized()):
                    await self._close(room)
                if (self.room or new is None or new.id not in self.channels
                        or member.bot is not False or member.guild.id != new.guild.id
                        or member.voice is None or member.voice.channel != new):
                    return
                candidate = _Room(self.adapter, new, member.id, self.idle)
                if candidate.authorized():
                    await self._start(candidate)
        except Exception as exc:  # noqa: BLE001 - Discord logs uncaught listener exceptions
            _log.warning("Discord auto-follow refused (%s)", type(exc).__name__)

    async def _start(self, room) -> None:
        adapter = self.adapter
        # Never move or borrow another connection, including a pending host join.
        clients = adapter._voice_clients
        lock = getattr(adapter, "_voice_locks", {}).get(room.guild_id)
        if (clients or talk_discord.session_task() is not None or (lock and lock.locked())
                or not isinstance(adapter._voice_text_channels, dict)
                or not callable(getattr(adapter, "leave_voice_channel", None))):
            return
        try:
            ok = await adapter.join_voice_channel(room.channel)
            room.client = clients.get(room.guild_id)
            if not ok or not room.live() or not room.authorized():
                return
            if talk_discord.session_task() is not None:
                return
            talk_discord.start_session(room.guild_id, follow_room=room)
            room.task = talk_discord.session_task()
            if room.task is not None:
                self.room = room
                room.task.add_done_callback(self._finished)
                room.activity()
        finally:
            if room.task is None:
                room.client = clients.get(room.guild_id)
                await self._close(room)

    def _finished(self, task) -> None:
        if self.room and self.room.task is task:
            cleanup = asyncio.create_task(self._cleanup(self.room))
            talk_discord._NOTIFICATION_TASKS.add(cleanup)
            cleanup.add_done_callback(talk_discord._NOTIFICATION_TASKS.discard)
            cleanup.add_done_callback(talk_discord._log_leave_failure)

    async def _cleanup(self, room) -> None:
        async with talk_discord.auto_join_lock():
            if self.room is room:
                await self._close(room)

    async def _close(self, room) -> None:
        room.cancel()
        if room.task is not None:
            done, _ = await asyncio.wait([room.task], timeout=5)
            if not done:  # The completion callback will finish teardown, never start a second call.
                return
        self.room = None
        if room.owns() and talk_discord.session_task() in (None, room.task):
            await self.adapter.leave_voice_channel(room.guild_id)
