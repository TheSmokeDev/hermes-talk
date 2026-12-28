"""Pure OpenAI Realtime wire layer — session payloads and ephemeral mints.

Ported from a prior proven Talk Mode implementation.
This module knows the OpenAI Realtime wire format and NOTHING about the
host: no Hermes imports, no identity assembly, no tool handlers. Callers
pass instructions, tools, and an auth token in; only the ephemeral client
secret ever travels onward to a client.

Invariants carried from the source system:
- Fail-closed on upstream errors — a mint failure is an exception with a
  bounded upstream excerpt, never a silent fallback.
- The raw API key is used exactly once (the Authorization header here) and
  never appears in any returned descriptor. On the ChatGPT-subscription lane
  there is no key at all: Hermes signs the mint (``talk_auth.codex_request``).
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

try:
    from . import talk_auth, talk_config
    from . import talk_realtime as rt
    from .talk_config import DEFAULT_TALK_MODEL, DEFAULT_TALK_VOICE
except ImportError:  # pragma: no cover - flat-module fallback (Hermes file-path load)
    import talk_auth
    import talk_config
    import talk_realtime as rt
    from talk_config import DEFAULT_TALK_MODEL, DEFAULT_TALK_VOICE

OPENAI_REALTIME_OFFER_URL = "https://api.openai.com/v1/realtime/calls"
OPENAI_REALTIME_WS_URL = "wss://api.openai.com/v1/realtime"
CLIENT_SECRETS_URL = "https://api.openai.com/v1/realtime/client_secrets"
INPUT_TRANSCRIPTION_MODEL = "gpt-4o-mini-transcribe"
MINT_TIMEOUT_S = 30.0
_DEFAULT_TURN_DETECTION = rt.RealtimeTurnDetection()


class TalkWireError(Exception):
    """Base wire-layer error."""


class TalkUpstreamError(TalkWireError):
    """OpenAI Realtime returned an unusable response."""


@dataclass(frozen=True, slots=True)
class TalkSessionDescriptor:
    """Client-facing session metadata — ephemeral secret ONLY."""

    client_secret: str
    expires_at_ms: int | None
    offer_url: str
    model: str
    voice: str

    def to_wire(self) -> dict:
        return {
            "clientSecret": self.client_secret,
            "expiresAt": self.expires_at_ms,
            "offerUrl": self.offer_url,
            "model": self.model,
            "voice": self.voice,
        }


def encode_turn_detection(
    turn_detection: rt.RealtimeTurnDetection,
    *,
    automatic_response: bool,
) -> dict:
    """Encode neutral endpointing as an OpenAI Realtime turn detector."""

    mode = turn_detection.mode
    eagerness = turn_detection.semantic_eagerness
    if mode is rt.RealtimeTurnDetectionMode.SEMANTIC_VAD:
        return {
            "type": "semantic_vad",
            "eagerness": (
                eagerness.value
                if eagerness is not None
                else rt.RealtimeSemanticEagerness.AUTO.value
            ),
            "create_response": automatic_response,
            "interrupt_response": True,
        }
    if eagerness is not None:
        raise ValueError("semantic eagerness is valid only for semantic turn detection")
    if mode in {
        rt.RealtimeTurnDetectionMode.PROVIDER_NATIVE,
        rt.RealtimeTurnDetectionMode.SERVER_VAD,
    }:
        return {
            "type": "server_vad",
            "create_response": automatic_response,
            "interrupt_response": True,
        }
    raise ValueError(f"unsupported OpenAI turn detection mode: {mode!r}")


def encode_input_transcription(
    *,
    model: str = INPUT_TRANSCRIPTION_MODEL,
    languages: tuple[str, ...] = (),
    prompt: str | None = None,
) -> dict:
    """Encode the input-transcription block of a Realtime session.

    ``gpt-live-transcribe`` takes the plural ``languages`` list and rejects the
    singular field; the older transcription models take one ``language``.
    With several expected languages on such a model no code is sent: forcing
    one of them would mis-transcribe the other, so detection stays automatic
    and the ``prompt`` carries the hint instead.
    """

    block: dict = {"model": model}
    if languages:
        if model.startswith("gpt-live-transcribe"):
            block["languages"] = list(languages)
        elif len(languages) == 1:
            block["language"] = languages[0]
    if prompt:
        block["prompt"] = prompt
    return block


def build_session_payload(
    *,
    model: str = DEFAULT_TALK_MODEL,
    voice: str = DEFAULT_TALK_VOICE,
    instructions: str,
    tools: list[dict] | None = None,
    automatic_response: bool = True,
    turn_detection: rt.RealtimeTurnDetection = _DEFAULT_TURN_DETECTION,
    text_output: bool = False,
    transcription_languages: tuple[str, ...] | None = None,
    transcription_prompt: str | None = None,
    noise_reduction: str | None = None,
) -> dict:
    """OpenAI Realtime session config — server VAD, barge-in enabled.

    ``text_output`` switches the session to ``output_modalities: ["text"]``
    for the cascade voice lane: the model keeps listening, thinking, and
    calling tools, but emits text deltas instead of synthesized audio. The
    ``audio.output`` block carries no voice then — there is no provider
    voice to configure, and sending one would pretend a choice nobody made.

    ``transcription_languages`` left at ``None`` is resolved at CALL time from
    ``TALK_TRANSCRIPTION_LANGUAGES`` / ``TALK_TRANSCRIPTION_PROMPT``, so every
    OpenAI lane (terminal, Discord, dashboard, Desktop, core) gets the same
    hint without each caller re-implementing it. Unset knobs leave the block
    byte-identical to the pre-knob payload.
    """

    if transcription_languages is None:
        transcription_languages = talk_config.transcription_languages()
        if transcription_prompt is None:
            transcription_prompt = talk_config.transcription_prompt()
    if noise_reduction is None:
        noise_reduction = talk_config.noise_reduction()
    elif noise_reduction not in talk_config.OPENAI_NOISE_REDUCTION_MODES:
        raise ValueError(f"unsupported OpenAI noise reduction mode: {noise_reduction!r}")

    audio: dict = {
        "input": {
            "noise_reduction": (
                None if noise_reduction == "off" else {"type": noise_reduction}
            ),
            "turn_detection": encode_turn_detection(
                turn_detection,
                automatic_response=automatic_response,
            ),
            "transcription": encode_input_transcription(
                languages=transcription_languages,
                prompt=transcription_prompt,
            ),
        },
    }
    if not text_output:
        audio["output"] = {"voice": voice}
    payload: dict = {
        "type": "realtime",
        "model": model,
        "instructions": instructions,
        "audio": audio,
    }
    if text_output:
        payload["output_modalities"] = ["text"]
    if tools:
        payload["tools"] = tools
        payload["tool_choice"] = "auto"
    return payload


def _client_secret_payload(status: int, text: str, decode) -> dict:
    if status != 200:
        raise TalkUpstreamError(f"OpenAI Realtime client secret failed ({status}): {text[:300]}")
    try:
        payload = decode()
    except Exception as exc:
        raise TalkUpstreamError("OpenAI Realtime client secret returned non-JSON") from exc
    if not isinstance(payload, dict):
        raise TalkUpstreamError("OpenAI Realtime client secret returned invalid payload")
    return payload


def post_client_secret(auth_token: str, session: dict) -> dict:
    """POST the session to the client_secrets endpoint with an API key. Isolated for tests."""

    response = httpx.post(
        CLIENT_SECRETS_URL,
        json={"session": session},
        headers={
            "Authorization": f"Bearer {auth_token}",
            "Content-Type": "application/json",
        },
        timeout=MINT_TIMEOUT_S,
    )
    return _client_secret_payload(
        response.status_code, response.text or response.reason_phrase, response.json
    )


def post_signed_client_secret(session: dict) -> dict:
    """Mint on the profile's Codex sign-in: Hermes attaches the credential, Talk never sees it."""

    signed = talk_auth.codex_request(
        "POST",
        CLIENT_SECRETS_URL,
        json={"session": session},
        headers={"Content-Type": "application/json"},
        timeout=MINT_TIMEOUT_S,
    )
    return _client_secret_payload(signed.status, signed.text, signed.json)


def parse_client_secret(payload: dict) -> tuple[str, int | None]:
    """Accept both flat ``{value, expires_at}`` and nested client_secret shapes."""

    value = payload.get("value")
    nested = payload.get("client_secret")
    if not isinstance(value, str) or not value:
        value = nested.get("value") if isinstance(nested, dict) else None
    if not isinstance(value, str) or not value:
        raise TalkUpstreamError("OpenAI Realtime client secret response did not include a value")
    expires_at = payload.get("expires_at")
    if not isinstance(expires_at, (int, float)) and isinstance(nested, dict):
        expires_at = nested.get("expires_at")
    expires_at_ms = int(expires_at * 1000) if isinstance(expires_at, (int, float)) else None
    return value, expires_at_ms


def mint_ephemeral_session(
    *,
    auth_token: str,
    model: str,
    voice: str,
    instructions: str,
    tools: list[dict] | None = None,
    automatic_response: bool = True,
    turn_detection: rt.RealtimeTurnDetection = _DEFAULT_TURN_DETECTION,
    text_output: bool = False,
    hermes_signed: bool = False,
    transcription_languages: tuple[str, ...] | None = None,
    transcription_prompt: str | None = None,
    noise_reduction: str | None = None,
) -> TalkSessionDescriptor:
    """Mint an ephemeral Realtime client secret for one client session.

    The caller resolves auth and assembles instructions; this function owns
    only the wire exchange. The returned descriptor carries the ephemeral
    secret — never the auth token that minted it. A caller that already
    resolved the transcription knobs (the dashboard, which must refuse a
    malformed one with a 400 before it spends anything) passes them here;
    left at ``None`` they resolve at call time as before.
    """

    session = build_session_payload(
        model=model,
        voice=voice,
        instructions=instructions,
        tools=tools,
        automatic_response=automatic_response,
        text_output=text_output,
        turn_detection=turn_detection,
        transcription_languages=transcription_languages,
        transcription_prompt=transcription_prompt,
        noise_reduction=noise_reduction,
    )
    payload = (
        post_signed_client_secret(session)
        if hermes_signed
        else post_client_secret(auth_token, session)
    )
    secret, expires_at_ms = parse_client_secret(payload)
    return TalkSessionDescriptor(
        client_secret=secret,
        expires_at_ms=expires_at_ms,
        offer_url=OPENAI_REALTIME_OFFER_URL,
        model=model,
        voice=voice,
    )


__all__ = [
    "CLIENT_SECRETS_URL",
    "INPUT_TRANSCRIPTION_MODEL",
    "OPENAI_REALTIME_OFFER_URL",
    "OPENAI_REALTIME_WS_URL",
    "TalkSessionDescriptor",
    "TalkUpstreamError",
    "TalkWireError",
    "build_session_payload",
    "encode_input_transcription",
    "encode_turn_detection",
    "mint_ephemeral_session",
    "parse_client_secret",
    "post_client_secret",
    "post_signed_client_secret",
]
