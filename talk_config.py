"""hermes-talk configuration — TALK_* env namespace and host paths.

Every knob is resolved at CALL time, never bound at import time, so a test
(or a live operator) can flip an env var and the very next call sees it.

One knob is more than a knob. ``TALK_AGENT_PROFILE`` decides which Hermes
profile the detached background agent runs under, and getting it wrong is not
a degradation — the spawn dies with ``Invalid length for parameter modelId,
value: 0`` because no model resolved. Hermes keeps its model config either in
the root ``config.yaml`` or in a profile under ``<home>/profiles/<name>/``,
and an install whose model lives only in a profile CANNOT run a bare
``hermes -z``. :func:`agent_profile` therefore auto-detects rather than
requiring a knob nobody knows to set — see :func:`detect_agent_profile` for
the rule and its deliberate limits.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

# -- profile-scoped env resolution ---------------------------------------------
#
# In a multiplexed gateway turn the profile's ``.env`` lives in a context-local
# secret scope, not in ``os.environ``.  ``get_secret`` from Hermes core resolves
# it correctly (read-scope → raise on routed-miss → fall-through to
# ``os.environ`` in standalone mode).  On a standalone ``hermes`` invocation or
# in tests that don't import the agent, fall back to ``os.environ`` directly.

# Attempt the import once at module load so every function below reuses the
# cached reference.  When ``agent.secret_scope`` is not importable (standalone
# install, isolated tests) we fall through to plain ``os.environ``.
_hermes_get_secret = None
try:
    from agent.secret_scope import get_secret as _hgs
    _hermes_get_secret = _hgs
except ImportError:
    pass


def _talk_env_get(key: str, default: str | None = None) -> str | None:
    """Resolve a TALK_* config value, respecting profile-scoped secrets.

    When the Hermes ``agent.secret_scope`` module is importable (multiplexed
    gateway turn), delegates to ``get_secret`` which:
      - returns the scoped value when a profile scope is installed,
      - returns *default* when the scoped key is absent,
      - raises ``UnscopedSecretError`` when multiplexed but scope is missing,
      - falls through to ``os.environ`` in standalone mode.

    On a standalone ``hermes`` invocation or in isolated tests without the agent,
    falls back to ``os.environ.get(key, default)`` directly.
    """
    if _hermes_get_secret is not None:
        return _hermes_get_secret(key, default=default)
    return os.environ.get(key, default)


DEFAULT_TALK_MODEL = "gpt-realtime-2.1"
DEFAULT_TALK_VOICE = "cedar"
DEFAULT_AGENT_TIMEOUT_S = 1_800

#: Realtime voice providers selectable through ``TALK_PROVIDER``. The list is
#: fail-closed on purpose: a provider knob that guesses silently would spend
#: the wrong metered key, which is a billing error, not a UX nicety.
TALK_PROVIDERS = ("openai", "grok", "gemini", "local")
DEFAULT_TALK_PROVIDER = "openai"
#: A self-hosted server speaking the OpenAI Realtime protocol, e.g.
#: huggingface/speech-to-speech (``speech-to-speech serve``). Plain ``ws://``
#: is accepted only for loopback hosts; anything else must be ``wss://``.
DEFAULT_LOCAL_URL = "ws://127.0.0.1:8765/v1/realtime"
#: Sent as the ``?model=`` query; local servers pick their own models.
DEFAULT_LOCAL_MODEL = "local"
#: Sentinel voice: the session omits ``audio.output.voice`` so the server keeps
#: its own default speaker.
DEFAULT_LOCAL_VOICE = "default"
_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
#: xAI Grok Voice model alias, handshake-verified against the live endpoint
#: 2026-08-28 (the alias resolved to a concrete voice model at session
#: create). The model rides the socket URL query, never the session update.
DEFAULT_GROK_MODEL = "grok-voice-latest"
DEFAULT_GROK_VOICE = "ara"
#: Friendly Grok voice names, WITHOUT the wire prefix — the adapter adds
#: ``xai_`` at encode time so operators never configure wire vocabulary.
#: Speech-to-speech shares the text-to-speech roster, checked 2026-10-04:
#: https://docs.x.ai/developers/model-capabilities/audio/text-to-speech#voices
GROK_REALTIME_VOICES = (
    "ara",
    "rex",
    "sal",
    "eve",
    "leo",
    "carina",
    "zagan",
    "helix",
    "orion",
    "luna",
    "iris",
    "altair",
    "zenith",
    "perseus",
    "helios",
    "lux",
    "kepler",
    "rigel",
    "cosmo",
    "celeste",
    "ursa",
    "sirius",
    "lumen",
    "castor",
    "naksh",
    "atlas",
    "aurora",
    "liora",
)
#: Gemini Live native-audio preview model, probed against the live endpoint
#: 2026-08-28 (setup accepted, tool loop round-tripped). The adapter adds the
#: ``models/`` wire prefix; operators configure the bare id. Fallback line:
#: ``gemini-2.5-flash-native-audio-latest``.
DEFAULT_GEMINI_MODEL = "gemini-3.1-flash-live-preview"
DEFAULT_GEMINI_VOICE = "Puck"
#: Gemini Live prebuilt voices are CASE-SENSITIVE on the wire per Google's
#: docs, so this list keeps the canonical casing and :func:`talk_gemini_voice`
#: refuses to case-fold: silently "fixing" ``puck`` would guess at a wire
#: value the API may reject.
GEMINI_LIVE_VOICES = ("Puck", "Charon", "Kore", "Fenrir", "Aoede")
#: Optional Gemini Live thinking levels (``TALK_GEMINI_THINKING_LEVEL``).
#: ``*-extended-thinking`` models require a thinking level at setup (#280).
GEMINI_THINKING_LEVELS = ("minimal", "low", "medium", "high")
DEFAULT_GEMINI_EXTENDED_THINKING_LEVEL = "low"
#: OpenAI Realtime input noise-reduction modes (``TALK_NOISE_REDUCTION``).
#: ``near_field`` suits headsets and close mics; ``far_field`` suits room
#: speakers such as Amazon Echo (#226); ``off`` disables provider filtering.
OPENAI_NOISE_REDUCTION_MODES = ("near_field", "far_field", "off")
DEFAULT_NOISE_REDUCTION = "near_field"

#: Voice modes selectable through ``TALK_VOICE_MODE``. ``native`` is today's
#: behaviour — the provider synthesizes its own voice. ``cascade`` keeps the
#: provider as the brain and hands speech synthesis to a streaming TTS the
#: operator chooses. Fail-closed like the provider list: a mode knob that
#: guesses silently would spend the wrong metered TTS key.
TALK_VOICE_MODES = ("native", "cascade", "live")
DEFAULT_VOICE_MODE = "native"
#: Cascade TTS providers selectable through ``TALK_CASCADE_TTS``. The list
#: exists so a typo refuses instead of silently selecting. ``openai`` is the
#: Experimental OpenAI-compatible ``POST {base}/audio/speech`` backend
#: (self-hosted servers, LiteLLM gateways — hermes-talk#151).
TALK_CASCADE_TTS_PROVIDERS = ("elevenlabs", "openai")
DEFAULT_CASCADE_TTS = "elevenlabs"
#: Audio formats the OpenAI-compatible backend may ask for. Both must carry
#: 24 kHz mono 16-bit PCM — the playback sink's format — and a WAV that
#: does not refuses instead of playing at the wrong pitch.
CASCADE_OPENAI_FORMATS = ("pcm", "wav")
DEFAULT_CASCADE_OPENAI_FORMAT = "pcm"
#: ElevenLabs TTS model for the cascade lane, probed against the live
#: stream-input endpoint 2026-08-28 (first audio ~490ms, PCM 24kHz out).
DEFAULT_ELEVENLABS_MODEL = "eleven_flash_v2_5"
#: Delivery pace for the cascade voice. The bounds are the stream-input
#: ``RealtimeVoiceSettings`` schema's own, not a house rule — that schema
#: documents "Values range from 0.7 to 1.2, with 1.0 being the default
#: speed", and the REST endpoint's wider 0.25-4.0 range belongs to a
#: DIFFERENT schema that this lane never speaks.
ELEVENLABS_SPEED_MIN = 0.7
ELEVENLABS_SPEED_MAX = 1.2
DEFAULT_ELEVENLABS_SPEED = 1.0
#: Delivery defaults for the cascade voice, probed against the live
#: stream-input endpoint (2026-08-28). ``style`` stays unsent: ElevenLabs
#: recommends keeping it at 0, and an unsent field is the documented 0.
DEFAULT_ELEVENLABS_VOICE_SETTINGS = {"stability": 0.5, "similarity_boost": 0.75}

#: Where Hermes's api_server gateway platform listens by default
#: (gateway/platforms/api_server.py DEFAULT_HOST/DEFAULT_PORT).
DEFAULT_API_SERVER_URL = "http://127.0.0.1:8642"
#: Availability probe budget. Tight on purpose: this runs inside a tool call,
#: and a tool call runs on the same event loop as the microphone.
DEFAULT_API_SERVER_PROBE_TIMEOUT_S = 1.5
#: How long a probe verdict is trusted. A stale-but-present verdict is served
#: immediately and refreshed off the hot path, so only a COLD probe can wait.
DEFAULT_API_SERVER_PROBE_TTL_S = 30.0
#: Poll interval while waiting on a /v1/runs run inside a worker thread.
DEFAULT_API_SERVER_POLL_S = 1.0
#: How long a resolved capability catalog is trusted. Same 30s class as the
#: probe verdict above, and for the same reason: what a Hermes install has
#: installed changes on the timescale of a restart, not of a sentence.
DEFAULT_CAPABILITY_CATALOG_TTL_S = 30.0
DEFAULT_CATALOG_STARTUP_WAIT_S = 2.5
#: Hard wait bound for one in-process remembered-context (Honcho) lookup.
#: Long enough for a slow index, short enough that a wedged plugin cannot
#: hold the serialized tool pipeline for the life of the call.
DEFAULT_MEMORY_SEARCH_TIMEOUT_S = 10.0
#: How long a spoken approval stays live. The window runs from the moment
#: the operator's approving speech ended — never from permit mint — sized
#: to one spoken exchange: long enough to act on a fresh yes, short enough
#: that a stale yes cannot fire into a conversation that has moved on.
DEFAULT_APPROVAL_PERMIT_TTL_S = 30.0
#: How long a spoken approval PROMPT stays open for an answer before the
#: bridge denies it (fail closed). Sized well under the host's own approval
#: wait (300s by default) so the voice lane's deny lands first and the run
#: unwinds on the operator's answer-or-silence, not on a host timer nobody
#: on the call can hear.
DEFAULT_APPROVAL_PROMPT_TIMEOUT_S = 60.0
OPENAI_REALTIME_VOICES = (
    "alloy",
    "ash",
    "ballad",
    "coral",
    "echo",
    "sage",
    "shimmer",
    "verse",
    "marin",
    "cedar",
)
MODEL_COMPATIBILITY_POLICY_VERSION = 1
# Exact aliases/snapshots whose published contracts include audio input,
# audio output, and function calling: all three are required by Talk.
DUPLEX_TOOL_COMPATIBLE_MODELS = frozenset(
    {
        "gpt-realtime-2.1",
        "gpt-realtime-2.1-mini",
        "gpt-realtime-2",
        "gpt-realtime-1.5",
        "gpt-realtime",
        "gpt-realtime-mini",
        "gpt-realtime-mini-2025-10-06",
        "gpt-realtime-mini-2025-12-15",
        "gpt-4o-realtime-preview",
        "gpt-4o-realtime-preview-2024-10-01",
        "gpt-4o-realtime-preview-2024-12-17",
        "gpt-4o-realtime-preview-2025-06-03",
        "gpt-4o-mini-realtime-preview",
        "gpt-4o-mini-realtime-preview-2024-12-17",
    }
)
KNOWN_INCOMPATIBLE_REALTIME_MODELS = frozenset(
    {
        # Streaming transcription: audio input only, no function calling.
        "gpt-realtime-whisper",
        # Dedicated translation: no function calling.
        "gpt-realtime-translate",
    }
)
_REALTIME_MODEL_SYNTAX_RE = re.compile(
    r"^(?:gpt-realtime(?:-[A-Za-z0-9.]+)*|gpt-4o-realtime-preview(?:-[A-Za-z0-9.-]+)?)$"
)

# Discord snowflakes are unsigned 64-bit decimal integers. Treating the whole
# list as one configuration unit is intentional: a typo must narrow authority
# to nobody, never silently leave the other entries active.
_MAX_DISCORD_USER_ID = (1 << 64) - 1


class TalkConfigError(Exception):
    """A Talk configuration value is unusable."""


def secret(name: str) -> str | None:
    """A credential or setting by env-var name, through Hermes's profile scope.

    ``agent.secret_scope.get_secret`` honours the active profile, so a gateway
    multiplexing several profiles never hands Talk another profile's key
    (catalog admission rule 11). Standalone, without Hermes, it is the process
    environment.
    """

    try:
        from agent.secret_scope import get_secret
    except ImportError:
        return os.environ.get(name)
    return get_secret(name)


class _SecretEnv(Mapping):
    """Read-only mapping view of :func:`secret`, for resolvers written over ``env``."""

    def __getitem__(self, name: str) -> str:
        value = secret(name)
        if value is None:
            raise KeyError(name)
        return value

    def __iter__(self):
        return iter(os.environ)

    def __len__(self) -> int:
        return len(os.environ)


SECRET_ENV: Mapping[str, str] = _SecretEnv()


def get_hermes_home() -> Path:
    """Hermes home, preferring the host's own resolver when importable."""

    try:
        from hermes_constants import get_hermes_home as _host_home

        return Path(_host_home())
    except Exception:  # noqa: BLE001 - any host failure falls back to the env
        env = os.environ.get("HERMES_HOME")
        if env:
            return Path(env).expanduser()
        return Path.home() / ".hermes"


def state_dir() -> Path:
    """Where hermes-talk keeps durable state (run history, flush dedup)."""

    path = get_hermes_home() / "state"
    path.mkdir(parents=True, exist_ok=True)
    return path


#: A Hermes config is only usable for a headless run if it names a default
#: model. Matched at column 0 (top-level ``model:``) then within its indented
#: block, so a commented-out example or a nested ``model:`` under some other
#: key cannot be mistaken for the real thing.
_MODEL_KEY_RE = re.compile(r"^model:\s*(.*)$")
_MODEL_DEFAULT_RE = re.compile(r"^\s+default:\s*(\S.*)$")
_CONFIG_SCAN_MAX_BYTES = 256_000


#: Hermes's own per-section identity budgets, read from the SAME keys the text
#: agent honors (``memory.memory_char_limit`` / ``memory.user_char_limit``).
#: Matched at column 0 then inside the indented block, exactly like
#: :data:`_MODEL_KEY_RE` — a ``memory_char_limit`` nested under some other key
#: is not this key.
_MEMORY_SECTION_RE = re.compile(r"^memory:\s*$")
_TOP_LEVEL_KEY_RE = re.compile(r"^\S")


def identity_char_limit(key: str) -> int:
    """The host's own budget for one identity section, or ``0`` for unset.

    ``0`` means "no host opinion" and the caller applies its own cap; it never
    means "emit nothing". A text scan rather than a YAML parse for the reason
    :func:`_has_model_default` gives — PyYAML is not a dependency of this
    plugin, and being wrong here costs a section trimmed at the plugin's own
    cap instead of the host's, which :mod:`talk_identity` enforces anyway.
    """

    pattern = re.compile(r"^\s+" + re.escape(key) + r":\s*(\d+)\s*$")
    try:
        text = (get_hermes_home() / "config.yaml").read_text(
            encoding="utf-8", errors="replace"
        )[:_CONFIG_SCAN_MAX_BYTES]
    except OSError:
        return 0

    in_block = False
    for line in text.splitlines():
        if in_block:
            match = pattern.match(line)
            if match:
                try:
                    return max(0, int(match.group(1)))
                except ValueError:  # pragma: no cover - the regex proves digits
                    return 0
            if _TOP_LEVEL_KEY_RE.match(line):
                break  # left the memory block without finding the key
        elif _MEMORY_SECTION_RE.match(line):
            in_block = True
    return 0


def _has_model_default(config_path: Path) -> bool:
    """True when ``config_path`` names ``model.default``.

    A deliberately small text scan, not a YAML parse: PyYAML is not a
    dependency of this plugin and will not become one to answer a yes/no
    question about a single key. Being wrong here costs a missing (or
    unnecessary) ``--profile`` flag, and the run's own error text says so.
    """

    try:
        text = config_path.read_text(encoding="utf-8", errors="replace")[
            :_CONFIG_SCAN_MAX_BYTES
        ]
    except OSError:
        return False

    in_block = False
    for line in text.splitlines():
        if not in_block:
            match = _MODEL_KEY_RE.match(line)
            if match:
                inline = match.group(1).strip()
                if inline and inline not in ("{}", "null", "~"):
                    # Inline mapping — ``model: {default: gpt-5.5}``.
                    return "default:" in inline
                in_block = True
            continue
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if not line[:1].isspace():
            break  # dedent — the model block ended without a default
        if _MODEL_DEFAULT_RE.match(line):
            return True
    return False


def detect_agent_profile() -> str | None:
    """The profile a detached ``hermes -z`` needs here, or ``None``.

    The rule, and it is deliberately timid:

    - Root ``config.yaml`` names a model → ``None``. A bare invocation works
      and adding a flag could only change behavior the operator did not ask
      to change.
    - Root does not, and EXACTLY ONE profile does → that profile.
    - Zero candidates, or two or more → ``None``. Picking one of several
      profiles would be guessing at which agent the operator meant, and the
      guess is invisible until the wrong agent has already run. The bare
      spawn's own failure ("Invalid length for parameter modelId") names the
      problem better than a silent wrong choice would.

    Note ``HERMES_HOME`` may itself point AT a profile directory, in which
    case there is no ``profiles/`` beneath it, no candidates are found, and
    no flag is added — correct, since that home is already the profile.
    """

    try:
        home = get_hermes_home()
        if _has_model_default(home / "config.yaml"):
            return None
        profiles_dir = home / "profiles"
        if not profiles_dir.is_dir():
            return None
        candidates = sorted(
            entry.name
            for entry in profiles_dir.iterdir()
            if entry.is_dir() and _has_model_default(entry / "config.yaml")
        )
    except OSError:
        return None
    return candidates[0] if len(candidates) == 1 else None


def agent_profile() -> str | None:
    """Hermes profile for the detached background agent, or ``None``.

    ``TALK_AGENT_PROFILE`` wins when set. Set-but-BLANK is an explicit opt
    out — it suppresses detection and forces the bare invocation — so an
    operator whose auto-detect guesses wrong has a way to say "no flag"
    without editing any config.
    """

    raw = _talk_env_get("TALK_AGENT_PROFILE")
    if raw is not None:
        return raw.strip() or None
    return detect_agent_profile()


def identity_include() -> tuple[str, ...] | None:
    """Which identity sections may ride the voice prompt, or ``None`` for all.

    ``TALK_IDENTITY_INCLUDE`` is a comma-separated list of section names
    (case-insensitive). Unset or blank means every section the host can
    resolve.

    **The trap:** this list REPLACES the default, it does not extend it.
    ``TALK_IDENTITY_INCLUDE=MEMORY`` means memory AND NOTHING ELSE — the
    persona section stops travelling, and the only visible symptom is a voice
    session that has quietly stopped knowing who it is talking to.

    **The upgrade trap is the same trap, aged:** a list pinned before a
    section existed (e.g. ``MEMORY,PERSONA`` from before ``WORKING``) keeps
    working verbatim and silently drops the new section forever.
    ``HostAdapter.identity_sections`` logs one warning per session mint when
    a pinned list lacks ``WORKING``.

    Unknown names are dropped rather than raising: a typo in a knob must
    narrow the prompt, never take the voice surface down with it.
    """

    raw = (_talk_env_get("TALK_IDENTITY_INCLUDE") or "").strip()
    if not raw:
        return None
    names = tuple(part.strip().upper() for part in raw.split(",") if part.strip())
    return names or None


def session_key() -> str | None:
    """Stable key scoping api-server runs across ``/clear``, or ``None``.

    ``TALK_SESSION_KEY`` is operator-set and static, the same shape as
    ``TALK_AGENT_PROFILE``; unset or blank sends no header at all, which is
    exactly today's behaviour.

    **Never derive a default.** A key computed from the hostname, the PID, or
    the clock would change between runs, so the one property the knob exists
    to provide — the same scope before and after a ``/clear`` — would be
    silently absent, and the operator would have no symptom to read it off.
    Deriving a distinct key per Discord channel or dashboard session is a
    real feature, and a separate one: it needs channel identity plumbed in
    from the surfaces, against a host header contract this repo cannot see.

    **This key is an operator scope, NOT a session boundary — and every
    voice-channel participant shares it.** In a Discord voice channel any
    participant can drive a memory lookup, and the run it starts reads and
    writes under THIS key: the operator-authority ledger gates mutating
    tools, never memory reads (``talk_operator_auth.READ_ONLY_TALK_TOOLS``),
    and speaker identity does not reach the dispatch point (the relay's tool
    executor receives only the tool name and the model's arguments). Do not
    set this in a multi-user channel unless you accept that everyone present
    can read from — and via delegated runs, write into — your memory scope;
    per-speaker scoping is a follow-up, not shipped.
    """

    return (_talk_env_get("TALK_SESSION_KEY") or "").strip() or None


def turn_detection(provider: str | None = None):
    """Resolve a supported detector before opening provider or microphone resources."""
    try:
        from . import talk_realtime as rt
    except ImportError:
        import talk_realtime as rt

    provider = provider or talk_provider()
    raw = _talk_env_get("TALK_TURN_DETECTION", "provider_native").strip().lower()
    eagerness = _talk_env_get("TALK_SEMANTIC_EAGERNESS")
    supported = {
        "openai": {"provider_native", "server_vad", "semantic_vad"},
        "grok": {"provider_native", "server_vad"},
        "gemini": {"provider_native"},
        "local": {"provider_native", "server_vad"},
    }
    if raw not in supported.get(provider, set()):
        raise TalkConfigError(f"TALK_TURN_DETECTION is invalid or unsupported for {provider}")
    try:
        return rt.RealtimeTurnDetection(
            mode=rt.RealtimeTurnDetectionMode(raw),
            semantic_eagerness=(rt.RealtimeSemanticEagerness(eagerness.strip().lower())
                               if eagerness is not None else None),
        )
    except (ValueError, TypeError):
        raise TalkConfigError(
            "TALK_SEMANTIC_EAGERNESS requires semantic_vad and auto, low, medium or high"
        ) from None


def talk_provider() -> str:
    """Realtime voice provider, resolved at call time. Fail-closed.

    ``TALK_PROVIDER`` names the provider explicitly; it is NEVER inferred
    from which API keys happen to be set. An operator holding both keys who
    mistypes the knob gets an error naming the valid values, not a silent
    switch to a different metered account.
    """

    raw = (
        (_talk_env_get("TALK_PROVIDER") or DEFAULT_TALK_PROVIDER).strip().lower()
        or DEFAULT_TALK_PROVIDER
    )
    if raw not in TALK_PROVIDERS:
        raise TalkConfigError(
            f"TALK_PROVIDER '{raw}' is not a realtime voice provider "
            f"({', '.join(TALK_PROVIDERS)})"
        )
    return raw


def talk_model() -> str:
    """Realtime model, resolved at call time."""

    return (_talk_env_get("TALK_MODEL") or DEFAULT_TALK_MODEL).strip() or DEFAULT_TALK_MODEL


def talk_grok_model() -> str:
    """Grok realtime model, resolved at call time (``TALK_GROK_MODEL``)."""

    return (_talk_env_get("TALK_GROK_MODEL") or DEFAULT_GROK_MODEL).strip() or DEFAULT_GROK_MODEL


def talk_grok_voice() -> str:
    """Grok realtime voice, fail-closed on unknown ids (``TALK_GROK_VOICE``)."""

    raw = (_talk_env_get("TALK_GROK_VOICE") or DEFAULT_GROK_VOICE).strip().lower()
    raw = raw or DEFAULT_GROK_VOICE
    if raw not in GROK_REALTIME_VOICES:
        raise TalkConfigError(
            f"TALK_GROK_VOICE '{raw}' is not a Grok voice "
            f"({', '.join(GROK_REALTIME_VOICES)})"
        )
    return raw


def talk_local_url() -> str:
    """Local Realtime server URL (``TALK_LOCAL_URL``). Fail-closed.

    Plain ``ws://`` is refused off loopback: the tool loop and transcripts
    would cross the network unencrypted.
    """

    from urllib.parse import urlsplit

    raw = (_talk_env_get("TALK_LOCAL_URL") or DEFAULT_LOCAL_URL).strip() or DEFAULT_LOCAL_URL
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        parts, host = None, ""
    if parts is None or parts.scheme not in ("ws", "wss") or not host:
        raise TalkConfigError(
            f"TALK_LOCAL_URL '{raw}' must be a ws:// or wss:// URL with a host"
        )
    if parts.query or parts.fragment:
        raise TalkConfigError("TALK_LOCAL_URL must not carry a query or fragment")
    if parts.scheme == "ws" and host not in _LOOPBACK_HOSTS:
        raise TalkConfigError(
            f"TALK_LOCAL_URL uses plain ws:// to '{host}'; use wss:// off loopback"
        )
    return raw.rstrip("/")


def talk_local_model() -> str:
    """Model id sent to the local server (``TALK_LOCAL_MODEL``)."""

    raw = (_talk_env_get("TALK_LOCAL_MODEL") or DEFAULT_LOCAL_MODEL).strip()
    return raw or DEFAULT_LOCAL_MODEL


def talk_local_voice() -> str:
    """Local server voice (``TALK_LOCAL_VOICE``); ``default`` keeps the server's.

    Voice names belong to whichever TTS the server runs, so there is no
    closed list to validate against here.
    """

    raw = (_talk_env_get("TALK_LOCAL_VOICE") or DEFAULT_LOCAL_VOICE).strip()
    return raw or DEFAULT_LOCAL_VOICE


def resolve_local_key() -> str:
    """Optional bearer for the local server (``TALK_LOCAL_API_KEY``).

    Unset means no Authorization header. Set-but-blank refuses, like every
    other Talk key: a blank value is a mistake, not a choice.
    """

    raw = _talk_env_get("TALK_LOCAL_API_KEY")
    if raw is None:
        return ""
    if not raw.strip():
        raise TalkConfigError(
            "TALK_LOCAL_API_KEY is set but empty — set a real key or unset it"
        )
    return raw.strip()


def talk_gemini_model() -> str:
    """Gemini Live model, resolved at call time (``TALK_GEMINI_MODEL``)."""

    return (
        (_talk_env_get("TALK_GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
        or DEFAULT_GEMINI_MODEL
    )


def talk_gemini_voice() -> str:
    """Gemini Live voice, fail-closed on unknown ids (``TALK_GEMINI_VOICE``).

    Unlike the other voice knobs this one does NOT case-fold: Live voice
    names are case-sensitive on the wire, so a lowercase typo must refuse
    with the canonical names rather than guess at a casing the API may not
    accept.
    """

    raw = (_talk_env_get("TALK_GEMINI_VOICE") or DEFAULT_GEMINI_VOICE).strip()
    raw = raw or DEFAULT_GEMINI_VOICE
    if raw not in GEMINI_LIVE_VOICES:
        raise TalkConfigError(
            f"TALK_GEMINI_VOICE '{raw}' is not a Gemini Live voice "
            f"({', '.join(GEMINI_LIVE_VOICES)}; case-sensitive)"
        )
    return raw


def talk_gemini_thinking_level() -> str | None:
    """Optional Gemini Live thinking level (``TALK_GEMINI_THINKING_LEVEL``).

    Unset or blank returns ``None`` so models that do not expect
    ``thinkingConfig`` stay unchanged on the wire. Fail-closed on unknown
    values.
    """

    raw = (_talk_env_get("TALK_GEMINI_THINKING_LEVEL") or "").strip().lower()
    if not raw:
        return None
    if raw not in GEMINI_THINKING_LEVELS:
        raise TalkConfigError(
            f"TALK_GEMINI_THINKING_LEVEL '{raw}' is not a Gemini thinking level "
            f"({', '.join(GEMINI_THINKING_LEVELS)})"
        )
    return raw


def gemini_model_is_extended_thinking(model: str) -> bool:
    """Whether ``model`` is a Gemini Live extended-thinking variant (#280)."""

    bare = model.strip().removeprefix("models/").lower()
    return "extended-thinking" in bare


def noise_reduction(*, lane: str = "cli") -> str:
    """OpenAI Realtime input noise reduction (``TALK_NOISE_REDUCTION``).

    ``near_field`` (headsets/close mics), ``far_field`` (room/desk speakers
    such as Amazon Echo), or ``off`` (disabled). When unset, the ``echo`` lane
    defaults to ``far_field`` (#226) and every other lane keeps ``near_field``.
    Fail-closed on unknown values.
    """

    raw = (_talk_env_get("TALK_NOISE_REDUCTION") or "").strip().lower()
    if not raw:
        return "far_field" if lane == "echo" else DEFAULT_NOISE_REDUCTION
    if raw not in OPENAI_NOISE_REDUCTION_MODES:
        raise TalkConfigError(
            f"TALK_NOISE_REDUCTION '{raw}' is not supported "
            f"({', '.join(OPENAI_NOISE_REDUCTION_MODES)})"
        )
    return raw


def realtime_model_compatibility(model: str) -> str:
    """Return ``compatible``, ``incompatible``, or honest syntax-only ``unknown``.

    This is a bounded local policy, not a provider availability probe. Only
    exact ids with a published duplex-audio and function-calling contract are
    certified compatible. Realtime-shaped ids outside that set remain usable
    at runtime but are reported as unknown by diagnostics.
    """

    candidate = model.strip()
    if candidate in DUPLEX_TOOL_COMPATIBLE_MODELS:
        return "compatible"
    if candidate in KNOWN_INCOMPATIBLE_REALTIME_MODELS:
        return "incompatible"
    if _REALTIME_MODEL_SYNTAX_RE.fullmatch(candidate):
        return "unknown"
    return "incompatible"


def realtime_model_valid(model: str) -> bool:
    """Backward-compatible boolean for the bounded compatibility policy."""

    return realtime_model_compatibility(model) == "compatible"


def talk_voice() -> str:
    """Realtime voice, fail-closed on unknown ids."""

    raw = (_talk_env_get("TALK_VOICE") or DEFAULT_TALK_VOICE).strip().lower() or DEFAULT_TALK_VOICE
    if raw not in OPENAI_REALTIME_VOICES:
        raise TalkConfigError(
            f"TALK_VOICE '{raw}' is not a built-in Realtime voice "
            f"({', '.join(OPENAI_REALTIME_VOICES)})"
        )
    return raw


def resolve_openai_key() -> str:
    """The OpenAI Platform key for Talk. Fail-closed, never silent.

    Order: TALK_OPENAI_API_KEY (Talk-scoped) -> OPENAI_API_KEY. A key that is
    SET but blank is a hard refusal, not a fall-through — an operator who
    scoped a key expects that key to be used or the surface to say why not.
    """

    scoped = _talk_env_get("TALK_OPENAI_API_KEY")
    if scoped is not None:
        if not scoped.strip():
            raise TalkConfigError(
                "TALK_OPENAI_API_KEY is set but empty — set a real key or unset it"
            )
        return scoped.strip()
    shared = _talk_env_get("OPENAI_API_KEY")
    if shared is not None:
        if not shared.strip():
            raise TalkConfigError("OPENAI_API_KEY is set but empty — set a real key or unset it")
        return shared.strip()
    raise TalkConfigError(
        "no OpenAI key for Talk: set TALK_OPENAI_API_KEY or OPENAI_API_KEY"
    )


def resolve_xai_key() -> str:
    """The xAI key for the Grok provider. Fail-closed, never silent.

    Order: TALK_XAI_API_KEY (Talk-scoped) -> XAI_API_KEY. Same rule as
    :func:`resolve_openai_key`: a key that is SET but blank is a hard
    refusal, not a fall-through. This is the metered-key half of Grok auth;
    the subscription lane lives in ``talk_grok_auth.resolve_grok_auth``.
    """

    scoped = _talk_env_get("TALK_XAI_API_KEY")
    if scoped is not None:
        if not scoped.strip():
            raise TalkConfigError(
                "TALK_XAI_API_KEY is set but empty — set a real key or unset it"
            )
        return scoped.strip()
    shared = _talk_env_get("XAI_API_KEY")
    if shared is not None:
        if not shared.strip():
            raise TalkConfigError("XAI_API_KEY is set but empty — set a real key or unset it")
        return shared.strip()
    raise TalkConfigError("no xAI key for Talk: set TALK_XAI_API_KEY or XAI_API_KEY")


def resolve_gemini_key() -> str:
    """The Gemini API key for the Gemini Live provider. Fail-closed, never silent.

    Order: TALK_GEMINI_API_KEY (Talk-scoped) -> GEMINI_API_KEY. Same rule as
    :func:`resolve_openai_key`: a key that is SET but blank is a hard
    refusal, not a fall-through. On this lane the key rides the socket URL
    query, so it is treated as a URL-embedded secret end to end — never
    logged, and scrubbed out of transport errors before they surface.
    """

    scoped = _talk_env_get("TALK_GEMINI_API_KEY")
    if scoped is not None:
        if not scoped.strip():
            raise TalkConfigError(
                "TALK_GEMINI_API_KEY is set but empty — set a real key or unset it"
            )
        return scoped.strip()
    shared = _talk_env_get("GEMINI_API_KEY")
    if shared is not None:
        if not shared.strip():
            raise TalkConfigError("GEMINI_API_KEY is set but empty — set a real key or unset it")
        return shared.strip()
    raise TalkConfigError(
        "no Gemini key for Talk: set TALK_GEMINI_API_KEY or GEMINI_API_KEY"
    )


def voice_mode() -> str:
    """Voice synthesis mode, resolved at call time. Fail-closed.

    ``TALK_VOICE_MODE`` = ``native`` (default; the provider synthesizes its
    own voice, exactly the pre-cascade behaviour) or ``cascade`` (the
    provider thinks in text, a streaming TTS speaks), or ``live`` (GPT-Live
    with explicitly selected subscription or API billing). Any other value
    refuses with the valid names rather than silently picking one — a
    misread mode would spend the wrong metered key or mute the call.
    """

    raw = (
        (_talk_env_get("TALK_VOICE_MODE") or DEFAULT_VOICE_MODE).strip().lower()
        or DEFAULT_VOICE_MODE
    )
    if raw not in TALK_VOICE_MODES:
        raise TalkConfigError(
            f"TALK_VOICE_MODE '{raw}' is not a voice mode "
            f"({', '.join(TALK_VOICE_MODES)})"
        )
    return raw


#: ISO 639-1 (two letters) or ISO 639-3 (three letters), lower case: the
#: formats the OpenAI Realtime transcription field accepts. Anything else
#: refuses here, at mint, instead of failing the session update upstream.
_LANGUAGE_CODE_RE = re.compile(r"^[a-z]{2,3}$")
MAX_TRANSCRIPTION_LANGUAGES = 8
MAX_TRANSCRIPTION_PROMPT_CHARS = 1000
MAX_REPLY_LANGUAGE_CHARS = 40
_REPLY_LANGUAGE_RE = re.compile(r"^[^\W\d_]+(?:[ '\-][^\W\d_]+)*$")


_EXPERIMENTAL_LANGUAGE_CODES = {
    "English": "en",
    "Spanish": "es",
    "French": "fr",
    "German": "de",
    "Portuguese": "pt",
    "Chinese": "zh",
    "Japanese": "ja",
    "Korean": "ko",
}


def _host_config():
    """The active Hermes profile's merged config, or ``None`` without a host."""
    try:
        from hermes_cli.config import load_config_readonly
    except ImportError:
        return None

    return load_config_readonly()


def _host_setting(*path: str):
    value = _host_config()
    for part in path:
        if not isinstance(value, dict):
            return None
        value = value.get(part)
    return value


def plugin_setting(key: str):
    """Read the active Hermes profile's native Talk settings, when available."""
    return _host_setting("plugins", "entries", "hermes-talk", "settings", key)


def background_review_enabled() -> bool:
    """Whether the host allows automatic reviews (``auxiliary.background_review.enabled``).

    The transcript memory handoff is one more automatic review, so it follows
    the host's switch instead of adding a second one (hermes-talk#293). Values
    are read the way Hermes reads them, and a missing or unreadable setting
    keeps the review on, as it does there.
    """

    try:
        enabled = _host_setting("auxiliary", "background_review", "enabled")
    except Exception:  # noqa: BLE001 - an unreadable setting keeps today's behaviour
        return True
    if enabled is None:
        return True
    if isinstance(enabled, str):
        return enabled.strip().lower() in {"1", "true", "yes", "on"}
    return bool(enabled)


def _experimental_voice_language() -> str | None:
    value = plugin_setting("voice_language")
    return value if isinstance(value, str) and value in _EXPERIMENTAL_LANGUAGE_CODES else None


def transcription_languages() -> tuple[str, ...]:
    """Expected spoken languages for input transcription (``TALK_TRANSCRIPTION_LANGUAGES``).

    Comma-separated ISO codes, for example ``fr`` or ``fr,en``. Unset sends no
    language hint at all, exactly the pre-knob payload. **Fail-closed**: a
    malformed code refuses with the expected format instead of being dropped,
    because a silently ignored hint looks exactly like a working one.
    """

    language = _experimental_voice_language()
    if language is not None:
        return (_EXPERIMENTAL_LANGUAGE_CODES[language],)
    raw = _talk_env_get("TALK_TRANSCRIPTION_LANGUAGES") or ""
    codes = tuple(dict.fromkeys(part.strip().lower() for part in raw.split(",") if part.strip()))
    invalid = [code for code in codes if not _LANGUAGE_CODE_RE.match(code)]
    if invalid:
        raise TalkConfigError(
            f"TALK_TRANSCRIPTION_LANGUAGES has invalid code(s) {', '.join(invalid)}: "
            "use comma-separated ISO 639-1 or 639-3 codes, e.g. 'fr' or 'fr,en'"
        )
    if len(codes) > MAX_TRANSCRIPTION_LANGUAGES:
        raise TalkConfigError(
            f"TALK_TRANSCRIPTION_LANGUAGES lists {len(codes)} languages; "
            f"at most {MAX_TRANSCRIPTION_LANGUAGES} are accepted"
        )
    return codes


def transcription_prompt() -> str | None:
    """Free-text context for input transcription (``TALK_TRANSCRIPTION_PROMPT``).

    Vocabulary, names or "mostly French, sometimes English" help the
    transcription model; they are hints, never required output. Unset or blank
    sends nothing. Control characters and over-long values refuse.
    """

    raw = (_talk_env_get("TALK_TRANSCRIPTION_PROMPT") or "").strip()
    if not raw:
        return None
    if len(raw) > MAX_TRANSCRIPTION_PROMPT_CHARS:
        raise TalkConfigError(
            f"TALK_TRANSCRIPTION_PROMPT is {len(raw)} characters; "
            f"at most {MAX_TRANSCRIPTION_PROMPT_CHARS} are accepted"
        )
    if any(ord(char) < 32 or ord(char) == 127 for char in raw):
        raise TalkConfigError(
            "TALK_TRANSCRIPTION_PROMPT must be one line without control characters"
        )
    return raw


def reply_language() -> str | None:
    """Language the voice speaks to the operator in (``TALK_REPLY_LANGUAGE``).

    A language NAME (``French``, ``français``), not a code: it is rendered into
    the session prompt as written. Unset leaves the prompt byte-identical to a
    session that never had the knob, and the model keeps guessing from the
    first words it hears. Tool arguments and delegation briefs are not
    constrained by it.
    """

    language = _experimental_voice_language()
    if language is not None:
        return language
    raw = (_talk_env_get("TALK_REPLY_LANGUAGE") or "").strip()
    if not raw:
        return None
    if len(raw) > MAX_REPLY_LANGUAGE_CHARS or not _REPLY_LANGUAGE_RE.match(raw):
        raise TalkConfigError(
            "TALK_REPLY_LANGUAGE must be a language name such as 'French' "
            "(letters, spaces, apostrophes or hyphens; "
            f"at most {MAX_REPLY_LANGUAGE_CHARS} characters)"
        )
    return raw


def cascade_tts() -> str:
    """Cascade TTS provider, resolved at call time. Fail-closed.

    ``elevenlabs`` is the default; ``openai`` is the Experimental
    OpenAI-compatible backend. ``TALK_CASCADE_TTS`` wins when set, otherwise
    the plugin setting ``cascade_tts``. The knob is validated so a typo
    refuses with the valid values instead of guessing at a provider (and its
    metered key) the operator did not name.
    """

    raw = _env_or_saved("TALK_CASCADE_TTS", "cascade_tts").lower() or DEFAULT_CASCADE_TTS
    if raw not in TALK_CASCADE_TTS_PROVIDERS:
        raise TalkConfigError(
            f"TALK_CASCADE_TTS '{raw}' is not a cascade TTS provider "
            f"({', '.join(TALK_CASCADE_TTS_PROVIDERS)})"
        )
    return raw


def resolve_elevenlabs_key() -> str:
    """The ElevenLabs key for the cascade TTS leg. Fail-closed, never silent.

    Order: TALK_ELEVENLABS_API_KEY (Talk-scoped) -> ELEVENLABS_API_KEY. Same
    rule as :func:`resolve_openai_key`: a key that is SET but blank is a
    hard refusal, not a fall-through. On this lane the key rides the
    ``xi-api-key`` WebSocket header — never the URL, never a log line.
    """

    scoped = _talk_env_get("TALK_ELEVENLABS_API_KEY")
    if scoped is not None:
        if not scoped.strip():
            raise TalkConfigError(
                "TALK_ELEVENLABS_API_KEY is set but empty — set a real key or unset it"
            )
        return scoped.strip()
    shared = _talk_env_get("ELEVENLABS_API_KEY")
    if shared is not None:
        if not shared.strip():
            raise TalkConfigError(
                "ELEVENLABS_API_KEY is set but empty — set a real key or unset it"
            )
        return shared.strip()
    raise TalkConfigError(
        "no ElevenLabs key for Talk: set TALK_ELEVENLABS_API_KEY or ELEVENLABS_API_KEY"
    )


def elevenlabs_voice_id() -> str:
    """The ElevenLabs voice the cascade speaks with. REQUIRED in cascade mode.

    Callers invoke this only after :func:`voice_mode` returned ``cascade``,
    so unset is never a silent default here — a cascade with no voice id
    would have nothing to synthesize against, and guessing at an account's
    voices would speak with a voice the operator did not choose. The id is
    an identifier, not a secret; the KEY is the secret.
    """

    raw = (_talk_env_get("TALK_ELEVENLABS_VOICE_ID") or "").strip()
    if not raw:
        raise TalkConfigError(
            "TALK_VOICE_MODE=cascade needs TALK_ELEVENLABS_VOICE_ID — set it to a "
            "voice id from your ElevenLabs account (VoiceLab -> your voice -> ID)"
        )
    return raw


def elevenlabs_model() -> str:
    """ElevenLabs TTS model for the cascade lane (``TALK_ELEVENLABS_MODEL``)."""

    return (
        (_talk_env_get("TALK_ELEVENLABS_MODEL") or DEFAULT_ELEVENLABS_MODEL).strip()
        or DEFAULT_ELEVENLABS_MODEL
    )


def elevenlabs_speed() -> float | None:
    """Cascade delivery pace (``TALK_CASCADE_SPEED``), or ``None`` when unset.

    ``None`` means "send no ``speed`` field", which is not the same as
    sending ``1.0``: an omitted field leaves the wire frame byte-identical
    to the pre-knob cascade, so turning the knob on is the only thing that
    changes what ElevenLabs receives.

    Fail-closed like every other cascade knob. Junk and out-of-range values
    REFUSE rather than clamping: a silently clamped 2.0 would speak at a
    pace the operator did not ask for and never say why, and pace is
    audible on every single word.
    """

    raw = (_talk_env_get("TALK_CASCADE_SPEED") or "").strip()
    if not raw:
        return None
    try:
        parsed = float(raw)
    except ValueError:
        raise TalkConfigError(
            f"TALK_CASCADE_SPEED '{raw}' is not a number — set it between "
            f"{ELEVENLABS_SPEED_MIN} and {ELEVENLABS_SPEED_MAX} "
            f"({DEFAULT_ELEVENLABS_SPEED} is normal pace), or unset it"
        ) from None
    if not ELEVENLABS_SPEED_MIN <= parsed <= ELEVENLABS_SPEED_MAX:
        raise TalkConfigError(
            f"TALK_CASCADE_SPEED {parsed:g} is outside the range ElevenLabs "
            f"accepts on this lane ({ELEVENLABS_SPEED_MIN}-"
            f"{ELEVENLABS_SPEED_MAX}, {DEFAULT_ELEVENLABS_SPEED} is normal pace)"
        )
    return parsed


def elevenlabs_voice_settings() -> dict:
    """The cascade's BOS ``voice_settings``, resolved at CALL time.

    Rule 1: this is rebuilt per session start, never bound to a default
    argument, so an operator's live edit to ``TALK_CASCADE_SPEED`` takes
    effect on the next call instead of the next process.
    """

    settings = dict(DEFAULT_ELEVENLABS_VOICE_SETTINGS)
    speed = elevenlabs_speed()
    if speed is not None:
        settings["speed"] = speed
    return settings


def cascade_voice_config(provider: str) -> CascadeVoiceConfig:
    """The resolved cascade TTS triple — (key, voice id, model). Fail-closed.

    Every lane that opens a cascade session resolves through HERE so the
    refusal rules — and their messages — exist exactly once: cascade requires
    the openai provider (its text-output mode is the only one wired and
    verified; guessing at grok/gemini text modes would mute the call), the TTS
    knob validates, the key refuses set-but-blank, and the voice id is
    required. Callers invoke this only after :func:`voice_mode` returned
    ``cascade``, before a single secret or socket is spent.
    """

    if provider != "openai":
        raise TalkConfigError(
            f"TALK_VOICE_MODE=cascade requires TALK_PROVIDER=openai, but "
            f"'{provider}' is configured — grok/gemini text-output modes are "
            "not wired into the cascade yet"
        )
    backend = cascade_tts()
    if backend == "openai":
        return CascadeVoiceConfig(
            resolve_cascade_openai_key(),
            _cascade_openai_required("TALK_CASCADE_OPENAI_VOICE", "cascade_openai_voice", "voice"),
            _cascade_openai_required("TALK_CASCADE_OPENAI_MODEL", "cascade_openai_model", "model"),
            backend=backend,
            base_url=cascade_openai_base_url(),
            response_format=cascade_openai_format(),
            speed=elevenlabs_speed(),
        )
    return CascadeVoiceConfig(
        resolve_elevenlabs_key(),
        elevenlabs_voice_id(),
        elevenlabs_model(),
    )


class CascadeVoiceConfig(tuple):
    """The resolved cascade config: still the ``(key, voice id, model)`` triple
    every lane unpacks, plus the backend and its extras.

    The repr never shows the key — a config that reaches a log line or a test
    failure must not carry the secret with it.
    """

    def __new__(
        cls,
        api_key: str | None,
        voice_id: str,
        model: str,
        *,
        backend: str = DEFAULT_CASCADE_TTS,
        base_url: str | None = None,
        response_format: str = DEFAULT_CASCADE_OPENAI_FORMAT,
        speed: float | None = None,
    ):
        self = super().__new__(cls, (api_key, voice_id, model))
        self.backend = backend
        self.base_url = base_url
        self.response_format = response_format
        self.speed = speed
        return self

    @property
    def api_key(self) -> str | None:
        return self[0]

    @property
    def voice_id(self) -> str:
        return self[1]

    @property
    def model(self) -> str:
        return self[2]

    def __repr__(self) -> str:
        return (
            f"CascadeVoiceConfig(backend={self.backend!r}, voice_id={self.voice_id!r}, "
            f"model={self.model!r}, key={'set' if self.api_key else 'none'})"
        )


def _saved_str(key: str) -> str:
    """One Experimental plugin setting as a stripped string ('' when unset/unreadable)."""

    try:
        value = plugin_setting(key)
    except Exception:  # noqa: BLE001 - an unreadable setting falls back to the env
        return ""
    return value.strip() if isinstance(value, str) else ""


def _env_or_saved(env: str, key: str) -> str:
    """``env`` wins when set; otherwise the Experimental plugin setting ``key``."""

    return (_talk_env_get(env) or "").strip() or _saved_str(key)


def _cascade_openai_required(env: str, key: str, what: str) -> str:
    value = _env_or_saved(env, key)
    if not value:
        raise TalkConfigError(
            f"TALK_CASCADE_TTS=openai needs {env} — the {what} your "
            "OpenAI-compatible TTS server expects"
        )
    return value


def cascade_openai_base_url() -> str:
    """Base URL of the OpenAI-compatible TTS server (``TALK_CASCADE_OPENAI_BASE_URL``).

    Required, e.g. ``http://127.0.0.1:4000/v1`` for a local LiteLLM gateway;
    the request goes to ``{base}/audio/speech``. Plain ``http://`` is refused
    off loopback, like ``TALK_LOCAL_URL``: the reply text and any key would
    cross the network unencrypted. Credentials, queries and fragments in the
    URL refuse too — the key belongs in ``TALK_CASCADE_OPENAI_API_KEY``.
    """

    from urllib.parse import urlsplit

    raw = _env_or_saved("TALK_CASCADE_OPENAI_BASE_URL", "cascade_openai_base_url")
    if not raw:
        raise TalkConfigError(
            "TALK_CASCADE_TTS=openai needs TALK_CASCADE_OPENAI_BASE_URL — e.g. "
            "http://127.0.0.1:4000/v1 for a local LiteLLM gateway"
        )
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        has_userinfo = parts.username is not None or parts.password is not None
    except ValueError:
        parts, host, has_userinfo = None, "", False
    if parts is None or parts.scheme not in ("http", "https") or not host:
        raise TalkConfigError(
            "TALK_CASCADE_OPENAI_BASE_URL must be an http:// or https:// URL with a host"
        )
    if has_userinfo or parts.query or parts.fragment:
        raise TalkConfigError(
            "TALK_CASCADE_OPENAI_BASE_URL must not carry credentials, a query or a "
            "fragment — put the key in TALK_CASCADE_OPENAI_API_KEY"
        )
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise TalkConfigError(
            f"TALK_CASCADE_OPENAI_BASE_URL uses plain http:// to '{host}'; "
            "use https:// off loopback"
        )
    return raw.rstrip("/")


def cascade_openai_format() -> str:
    """Audio format asked of the OpenAI-compatible server (``TALK_CASCADE_OPENAI_FORMAT``)."""

    raw = _env_or_saved("TALK_CASCADE_OPENAI_FORMAT", "cascade_openai_format").lower()
    raw = raw or DEFAULT_CASCADE_OPENAI_FORMAT
    if raw not in CASCADE_OPENAI_FORMATS:
        raise TalkConfigError(
            f"TALK_CASCADE_OPENAI_FORMAT '{raw}' is not supported "
            f"({', '.join(CASCADE_OPENAI_FORMATS)})"
        )
    return raw


def resolve_cascade_openai_key() -> str | None:
    """Optional key for the OpenAI-compatible TTS server, or ``None``.

    Only ``TALK_CASCADE_OPENAI_API_KEY``. Deliberately NO fall-through to
    ``OPENAI_API_KEY``: this endpoint is often a self-hosted or third-party
    gateway, and handing it the operator's real OpenAI key would leak a
    metered secret to a host that never asked for it. Set-but-blank refuses,
    like every other Talk key; the key rides the ``Authorization`` header only.
    """

    scoped = _talk_env_get("TALK_CASCADE_OPENAI_API_KEY")
    if scoped is None:
        return None
    if not scoped.strip():
        raise TalkConfigError(
            "TALK_CASCADE_OPENAI_API_KEY is set but empty — set a real key or unset it"
        )
    return scoped.strip()


def discord_auto_join() -> bool:
    """Experimental: whether ``/talk join`` may join the caller's voice channel.

    Off by default, so ``/talk join`` keeps borrowing only the connection the
    host already holds (hermes-talk#224). ``TALK_DISCORD_AUTO_JOIN`` wins when
    set (junk refuses); otherwise the plugin setting ``discord_auto_join``.
    """

    raw = (_talk_env_get("TALK_DISCORD_AUTO_JOIN") or "").strip().lower()
    if raw:
        if raw in {"1", "true", "yes", "on"}:
            return True
        if raw in {"0", "false", "no", "off"}:
            return False
        raise TalkConfigError(
            f"TALK_DISCORD_AUTO_JOIN '{raw}' is not a switch: use 1/true/on or 0/false/off"
        )
    try:
        saved = plugin_setting("discord_auto_join")
    except Exception:  # noqa: BLE001 - an unreadable setting keeps today's behaviour
        return False
    return saved is True


def agent_timeout_s() -> int:
    """Wall-clock budget for one detached background agent run.

    Bounds both the child process and the watcher that speaks its result, so
    a wedged agent cannot leave a poll loop running for the whole session.
    """

    raw = (_talk_env_get("TALK_AGENT_TIMEOUT_S") or "").strip()
    if raw:
        try:
            parsed = int(raw)
        except ValueError:
            parsed = 0
        if parsed > 0:
            return parsed
    return DEFAULT_AGENT_TIMEOUT_S


def _positive_float(name: str, default: float) -> float:
    """A positive float knob. Junk and non-positive values take the default."""

    raw = (_talk_env_get(name) or "").strip()
    if raw:
        try:
            parsed = float(raw)
        except ValueError:
            return default
        if parsed > 0:
            return parsed
    return default


def api_server_url() -> str:
    """Base URL of the Hermes api_server gateway platform, no trailing slash."""

    raw = (_talk_env_get("TALK_API_SERVER_URL") or "").strip()
    return (raw or DEFAULT_API_SERVER_URL).rstrip("/")


def api_server_key() -> str | None:
    """Bearer key for the api_server, or ``None`` to send no Authorization.

    ``TALK_API_SERVER_KEY`` wins; unset falls back to ``API_SERVER_KEY``, the
    same variable the gateway itself reads (gateway/config.py:1618), so an
    operator who configured the api_server does not configure it twice.

    Set-but-BLANK is an explicit opt out — send no key, do not fall through —
    matching ``TALK_AGENT_PROFILE``. The api_server does accept unauthenticated
    requests when it holds no key of its own (``_check_auth`` returns early),
    so "no key" is a real, reachable configuration rather than a broken one.
    """

    scoped = _talk_env_get("TALK_API_SERVER_KEY")
    if scoped is not None:
        return scoped.strip() or None
    return (_talk_env_get("API_SERVER_KEY") or "").strip() or None


def api_server_probe_timeout_s() -> float:
    """Budget for one availability probe."""

    return _positive_float(
        "TALK_API_SERVER_PROBE_TIMEOUT_S", DEFAULT_API_SERVER_PROBE_TIMEOUT_S
    )


def api_server_probe_ttl_s() -> float:
    """How long a probe verdict is trusted before it is refreshed."""

    return _positive_float("TALK_API_SERVER_PROBE_TTL_S", DEFAULT_API_SERVER_PROBE_TTL_S)


def api_server_poll_s() -> float:
    """Poll interval while a worker thread waits on an api_server run."""

    return _positive_float("TALK_API_SERVER_POLL_S", DEFAULT_API_SERVER_POLL_S)


def capability_catalog_ttl_s() -> float:
    """How long a resolved capability catalog snapshot is trusted."""

    return _positive_float(
        "TALK_CAPABILITY_CATALOG_TTL_S", DEFAULT_CAPABILITY_CATALOG_TTL_S
    )


def catalog_startup_wait_s() -> float:
    """How long a session start may wait for the FIRST catalog read.

    Bounds the head start that makes the live-catalog prompt section
    deterministic on a cold process. ``0`` is honored and disables the wait
    entirely (the pre-#F8 fire-and-forget behavior); junk and negative
    values take the default. On expiry the session starts exactly as before
    — section omitted, never a stall.
    """

    raw = (_talk_env_get("TALK_CATALOG_STARTUP_WAIT_S") or "").strip()
    if raw:
        try:
            parsed = float(raw)
        except ValueError:
            return DEFAULT_CATALOG_STARTUP_WAIT_S
        if parsed >= 0:
            return parsed
    return DEFAULT_CATALOG_STARTUP_WAIT_S


def memory_search_timeout_s() -> float:
    """Wait bound for the in-process remembered-context (Honcho) lookup.

    Only the Honcho tier of ``search_memory`` is bounded: it is a
    network-backed plugin dispatched from inside the serialized tool
    pipeline, where an unbounded wait holds every later tool call hostage.
    ``session_search`` stays unbounded — it is a local FTS5 read.
    """

    return _positive_float(
        "TALK_MEMORY_SEARCH_TIMEOUT_S", DEFAULT_MEMORY_SEARCH_TIMEOUT_S
    )


def audio_input_device() -> str | None:
    """Optional sounddevice input override (Windows/WASAPI proofing)."""

    raw = (_talk_env_get("TALK_INPUT_DEVICE") or "").strip()
    return raw or None


def audio_output_device() -> str | None:
    """Optional sounddevice output override."""

    raw = (_talk_env_get("TALK_OUTPUT_DEVICE") or "").strip()
    return raw or None


def discord_operator_user_ids() -> frozenset[int]:
    """Immutable Discord user IDs allowed to run state-changing Talk tools.

    Unset, blank, or any malformed comma-separated entry returns an empty set.
    A partially valid list never partially authorizes.
    """

    raw = _talk_env_get("TALK_DISCORD_OPERATOR_USER_IDS")
    if raw is None or not raw.strip():
        return frozenset()
    resolved: set[int] = set()
    for part in raw.split(","):
        candidate = part.strip()
        if (
            not candidate
            or len(candidate) > 20
            or not candidate.isascii()
            or not candidate.isdecimal()
        ):
            return frozenset()
        try:
            user_id = int(candidate)
        except ValueError:
            return frozenset()
        if user_id <= 0 or user_id > _MAX_DISCORD_USER_ID:
            return frozenset()
        resolved.add(user_id)
    return frozenset(resolved)


def approval_permit_ttl_s() -> float:
    """How long a spoken approval stays live, measured on the monotonic
    clock from the moment the approving speech ended. Junk or non-positive
    overrides take the default; a permit is never valid forever.
    """

    return _positive_float("TALK_APPROVAL_PERMIT_TTL_S", DEFAULT_APPROVAL_PERMIT_TTL_S)


def approval_prompt_timeout_s() -> float:
    """How long a spoken approval prompt stays open before it is denied.

    Fail closed: an unanswered approval question on a live call resolves as
    deny after this window — silence is not consent. Junk or non-positive
    overrides take the default.
    """

    return _positive_float(
        "TALK_APPROVAL_PROMPT_TIMEOUT_S", DEFAULT_APPROVAL_PROMPT_TIMEOUT_S
    )


def trust_declared_read_only() -> bool:
    """Whether a model's ``parallel_read_only`` declaration is believed.

    Default **off** (hermes-talk#101): the declaration is the delegating
    model's own claim about work it has not done yet — policy input, not a
    sandbox — so by default every delegated run is treated as ``exclusive``
    and two runs sharing a resource key never overlap. Only an explicit
    ``TALK_TRUST_DECLARED_READ_ONLY=true`` lets read-only runs on a shared
    key run together; anything else, junk included, keeps the fence.
    """

    raw = (_talk_env_get("TALK_TRUST_DECLARED_READ_ONLY") or "").strip().lower()
    return raw in {"1", "true", "yes", "on"}


__all__ = [
    "CASCADE_OPENAI_FORMATS",
    "DEFAULT_AGENT_TIMEOUT_S",
    "DEFAULT_API_SERVER_POLL_S",
    "DEFAULT_API_SERVER_PROBE_TIMEOUT_S",
    "DEFAULT_API_SERVER_PROBE_TTL_S",
    "DEFAULT_API_SERVER_URL",
    "DEFAULT_APPROVAL_PERMIT_TTL_S",
    "DEFAULT_APPROVAL_PROMPT_TIMEOUT_S",
    "DEFAULT_CAPABILITY_CATALOG_TTL_S",
    "DEFAULT_CASCADE_OPENAI_FORMAT",
    "DEFAULT_CASCADE_TTS",
    "DEFAULT_CATALOG_STARTUP_WAIT_S",
    "DEFAULT_ELEVENLABS_MODEL",
    "DEFAULT_ELEVENLABS_SPEED",
    "DEFAULT_ELEVENLABS_VOICE_SETTINGS",
    "DEFAULT_GEMINI_EXTENDED_THINKING_LEVEL",
    "DEFAULT_GEMINI_MODEL",
    "DEFAULT_GEMINI_VOICE",
    "DEFAULT_GROK_MODEL",
    "DEFAULT_GROK_VOICE",
    "DEFAULT_LOCAL_MODEL",
    "DEFAULT_LOCAL_URL",
    "DEFAULT_LOCAL_VOICE",
    "DEFAULT_MEMORY_SEARCH_TIMEOUT_S",
    "DEFAULT_NOISE_REDUCTION",
    "DEFAULT_TALK_MODEL",
    "DEFAULT_TALK_PROVIDER",
    "DEFAULT_TALK_VOICE",
    "DEFAULT_VOICE_MODE",
    "DUPLEX_TOOL_COMPATIBLE_MODELS",
    "ELEVENLABS_SPEED_MAX",
    "ELEVENLABS_SPEED_MIN",
    "GEMINI_LIVE_VOICES",
    "GEMINI_THINKING_LEVELS",
    "GROK_REALTIME_VOICES",
    "KNOWN_INCOMPATIBLE_REALTIME_MODELS",
    "MODEL_COMPATIBILITY_POLICY_VERSION",
    "OPENAI_NOISE_REDUCTION_MODES",
    "OPENAI_REALTIME_VOICES",
    "TALK_CASCADE_TTS_PROVIDERS",
    "TALK_PROVIDERS",
    "TALK_VOICE_MODES",
    "CascadeVoiceConfig",
    "TalkConfigError",
    "agent_profile",
    "agent_timeout_s",
    "api_server_key",
    "api_server_poll_s",
    "api_server_probe_timeout_s",
    "api_server_probe_ttl_s",
    "api_server_url",
    "approval_permit_ttl_s",
    "approval_prompt_timeout_s",
    "audio_input_device",
    "audio_output_device",
    "cascade_openai_base_url",
    "cascade_openai_format",
    "cascade_tts",
    "cascade_voice_config",
    "catalog_startup_wait_s",
    "detect_agent_profile",
    "discord_auto_join",
    "discord_operator_user_ids",
    "elevenlabs_model",
    "elevenlabs_speed",
    "elevenlabs_voice_id",
    "elevenlabs_voice_settings",
    "gemini_model_is_extended_thinking",
    "get_hermes_home",
    "identity_include",
    "memory_search_timeout_s",
    "noise_reduction",
    "realtime_model_compatibility",
    "realtime_model_valid",
    "reply_language",
    "resolve_cascade_openai_key",
    "resolve_elevenlabs_key",
    "resolve_gemini_key",
    "resolve_local_key",
    "resolve_openai_key",
    "resolve_xai_key",
    "state_dir",
    "talk_gemini_model",
    "talk_gemini_thinking_level",
    "talk_gemini_voice",
    "talk_grok_model",
    "talk_grok_voice",
    "talk_local_model",
    "talk_local_url",
    "talk_local_voice",
    "talk_model",
    "talk_provider",
    "talk_voice",
    "transcription_languages",
    "transcription_prompt",
    "trust_declared_read_only",
    "turn_detection",
    "voice_mode",
]
