# Operating hermes-talk

The [README](../README.md) says what this is and why it's built the way it
is. This page says how to run it — and, because that's the house style, how
to **prove** it's running instead of assuming it is.

For GPT-Live subscription/API setup, Codex workers, task binding, the microphone
acceptance matrix and rollback, use [GPT-LIVE.md](GPT-LIVE.md). The legacy
provider checks below are not acceptance proof for those new capabilities.

## Prerequisites

- **Python ≥ 3.11** (the host's Python; `pyproject.toml` enforces it).
- **Hermes Agent ≥ v0.17** for the legacy voice lanes.
  One verb is version-gated: `redirect_agent`'s clean-abort path needs the
  host's public `AIAgent.redirect()` (**0.20+**). Below that it degrades
  to the steer queue and the spoken reply says queued — never a fake
  abort. (See [redirecting work](BACKGROUND-WORK.md#redirecting-work-thats-already-running).)
  Subagent completion announcements have a second compatibility boundary:
  they require a Hermes host exposing
  `PluginContext.active_parent_session_id`. No Hermes release exposes it
  today; the upstream proposal was closed without merging. Without it the
  rest of Talk remains compatible, but those announcements fail closed and
  stay silent rather than risking a foreign session's result being spoken.
- **Task features**: GPT-Live and shared task attachment require a host with
  authenticated task history, linked-child execution/control and native binding.
  Codex workers also require `PluginContext.register_task_worker_provider`; Discord
  requires host-issued speaker/audience proofs. See [prerequisites](GPT-LIVE.md#prerequisites).
- **Audio**: the terminal session needs the `[audio]` extra
  (`sounddevice` + PortAudio). The dashboard tab uses the browser's mic
  instead and needs nothing installed locally.
- **One credential, any of three lanes**: a Talk-scoped key
  (`TALK_OPENAI_API_KEY`), a shared key (`OPENAI_API_KEY`), or a ChatGPT
  subscription via Codex CLI OAuth (`codex login`). No key is required if
  the third lane is signed in.

## Install

```bash
hermes plugins install TheSmokeDev/hermes-talk --enable
pip install "hermes-talk[audio]"   # terminal audio; skip if dashboard-only
hermes talk
```

## Upgrade

### OpenAI speech hook in 0.26.0

This change applies when Hermes selects `tts.provider: talk_openai`.
The built-in `openai` provider, transcription, third-party compatible TTS
servers and Desktop GPT-Live use separate settings.

[OpenAI retires the older speech models on January 6, 2027](https://developers.openai.com/api/docs/deprecations).
Talk now sends one text message over a Realtime WebSocket and requests
`gpt-realtime-2.1-mini`. Saved `tts-1`, `tts-1-hd` and `gpt-4o-mini-tts` settings
(including the March and December 2025 snapshots) migrate at request time.
No configuration file is rewritten.

For an explicit selection, set these values in your existing Hermes profile.

```yaml
tts:
  provider: talk_openai
  model: gpt-realtime-2.1-mini
  voice: cedar
  speed: 1.0
  output_format: wav
```

- This hook uses a paid Platform key. `TALK_OPENAI_API_KEY` takes precedence
  over `OPENAI_API_KEY`. A blank scoped key stops the request. The hook never
  uses the Codex subscription. Allow outbound WebSocket connections to
  `wss://api.openai.com/v1/realtime`.
- Choose a Realtime voice. If you pinned `nova`, `onyx` or `fable`, switch to
  a supported voice such as `cedar` or `marin`. Speed ranges from 0.25 to 1.5.
- WAV and raw PCM use 24 kHz mono signed 16-bit audio. MP3 (the default),
  Ogg Opus, FLAC and AAC use FFmpeg on the host. Without FFmpeg, Talk returns
  a path ending in `.wav`. Use that returned path. Failed or incomplete
  responses raise an error before Talk writes an audio file.
- [OpenAI’s speech guide](https://developers.openai.com/api/docs/guides/text-to-speech)
  requires disclosing AI-generated speech to listeners. Check the full audio
  against the source text when exact wording matters. Realtime can paraphrase.

### Versioned voice instructions for Git deployments

An optional `TALK.md` next to `talk_identity.py` adds deployment-specific voice
preferences to both Realtime and GPT-Live session instructions. Commit it in
your fork: production, staging and development branches can carry different
interlocutors and workflows without changing shared Python code. The file is
resolved from the plugin checkout, never from the agent's working directory.
This file convention targets Git/source installations, not standalone wheels.

The file supplements the built-in execution and tool contracts. Its style and
workflow preferences specialize defaults and older remembered preferences; they
cannot grant tools or host permissions. Current operator constraints still apply.
Do not put credentials in this versioned file. Changes affect new sessions only:
leave and rejoin Talk after editing it. The gateway log reports `Loaded TALK.md`
and its character count, without printing its contents.

Use UTF-8, at most 6,000 characters. Missing or blank files retain the default
prompt. Invalid, oversized or unreadable files prevent session setup rather than
silently discarding deployment instructions. Source archives include the file
when present. Keep runtime task progress in Hermes history, not in this file.

Keep the loader commit separate from deployment-content commits. Cherry-pick
shared fixes onto each environment branch and update that branch's `TALK.md`
independently. Neither this file nor a prompt guarantees nonblocking execution:
Hermes may still fall back to synchronous delegation when capacity is exhausted.

### Updating the plugin

```bash
hermes plugins update hermes-talk
```

Two traps, both named:

1. **`install` refuses on an existing plugin** — upgrading is `update`,
   not a second `install`.
2. **A running gateway keeps executing the OLD code** until you restart
   it. The plugin is loaded at process start; the files on disk changing
   does nothing to a live process. After any plugin update:

   ```bash
   hermes gateway restart   # or restart however you run your gateway
   ```

If you installed the pip package too, update it alongside:
`pip install -U "hermes-talk[audio]"`. GPT-Live subscription audio on terminal or
Discord also needs `[live]`: `python -m pip install -U "hermes-talk[audio,live]"`.

A pinned Git install must be moved with an explicit full commit SHA; `update`
will not move that pin. Preserve local changes before any replacement. Use the
[stack upgrade and rollback procedure](GPT-LIVE.md#upgrade-and-rollback) when
changing the host, plugin, dependencies or Codex together.

## Use

```bash
hermes talk       # terminal duplex voice session
hermes talk setup # detect → ask only missing decisions → confirm/write → verify
hermes talk doctor # strictly read-only configuration and host diagnostics
hermes talk check  # doctor + one live provider turn + one bounded Hermes run; exit 0 = proven
hermes talk diagnostics --bundle  # redacted support bundle for issue reports, written owner-only
```

Setup's confirmation, transaction and rollback behavior is
[section 2](#2-hermes-talk-setup--confirmation-gated-configuration) below;
doctor never delegates to setup.

Or `/talk` inside an interactive Hermes session, which additionally reaches the
agent-loop-only tools (`memory`, `session_search`, `honcho_search`,
`delegate_task`). A spoken memory lookup tries the transcript first
(`session_search`) and remembered profile facts second (`honcho_search`), and
says which of the two it answered from — a recollection can be stale in a way
a verbatim line cannot, and nothing is on screen to check it against.

**Pause the microphone without hanging up.** Say "stop listening" (or "mute
the mic") and the model calls `pause_voice_input`: the call stays connected,
playback keeps playing, background work keeps running and its results are
still announced — only your speech stops reaching the provider. A paused
microphone cannot hear the word "resume", so the way back is your own control,
and **the pause is offered only where that control is guaranteed to exist**:

- **`hermes talk` in a real terminal** — **Enter** toggles (`p` and `r` are
  explicit; on Windows they are single keys, elsewhere type the word and
  Enter). The connected line says `Enter to pause or resume the microphone`
  when the key is live. With a piped or non-tty stdin (Git Bash's mintty
  reports no tty to Python; launcher wrappers) there is no key, so no pause is
  offered and a pause call is refused with a receipt that says why.
- **`/talk` typed at the Hermes prompt** — the prompt owns that terminal for
  the whole call, so the session never watches it for a key, and offers no
  pause either. Use `hermes talk` on its own when you want the control.
- **Discord** — `/talk pause` and `/talk resume`, typed. The model-side tool
  is offered on the legacy provider-owned lane; on the `provider-host-tools`
  lane the host supplies the tool list and the typed commands are the path.

Both directions get a spoken receipt, the receipt names the control for the
room you are in, and Ctrl+C still hangs up.

**In Discord**, `/talk join` runs the call in the voice channel Hermes is
already in — same conversation, same tools, same steering, in a room other
people can hear. Talk now reports speaker transitions to the model using the
member's immutable Discord user ID; display names are quoted as untrusted data,
and an unknown SSRC stays unresolved and unauthorized. Configure immutable IDs
with `TALK_DISCORD_OPERATOR_USER_IDS=<id>[,<id>...]`. Only those speakers may
run `delegate_task`, `steer_agent`, `redirect_agent`, or `stop_work`; everyone
may still converse and use read-only tools — including `pause_voice_input`,
which can only narrow what the session does; `/talk resume` (text) brings
listening back. Unset, blank, or any malformed list
authorizes nobody. Talk binds permission to the exact Discord PCM, VAD input
item, and opaque Realtime response metadata — never a display name, SSRC,
model argument, or whichever person spoke most recently. Mixed, missing, or
unresolved attribution fails closed with a spoken denial. Terminal microphone
and dashboard sessions retain their existing behavior. Talk borrows the host's
own voice connection rather than opening a second one. Details:
[Discord voice](#discord-voice--talking-in-the-channel-hermes-is-already-in).

What can you actually say? The full say-this → hear-this card, with what
each spoken receipt commits to: [VOICE-COMMANDS.md](VOICE-COMMANDS.md).

## Verify — the receipts

Nothing below requires talking. Each step has an expected output; if you
see it, that layer is proven.

### 1. Registration

```bash
hermes plugins list      # → hermes-talk · enabled · <version>
hermes talk --help       # → the talk command's own help text
```

The second command is the deeper receipt: the CLI surface only exists if
the plugin registered inside the host.

### 2. `hermes talk setup` — confirmation-gated configuration

```bash
hermes talk setup
```

Setup first runs the read-only detector, asks only decisions that are unresolved
(auth, incompatible/unknown model, or invalid voice), and shows the exact
`.env` key plus winning Hermes-home path before each write. Every setting needs
its own `yes`; declined settings are untouched. The complete confirmed set is
staged in a unique, securely created sibling file and committed to that home's
`.env` with one atomic replacement while the current process environment is
updated under the same rollback boundary. Existing permissions are preserved;
new secret files use POSIX `0600` or a protected owner-only Windows DACL. Any
apply error is caught, every staged path is cleanup-attempted and independently
verified, and file/environment changes are rolled back when possible. A temp
that survives denied cleanup counts as a surviving mutation: the value-free
receipt says `failed` and emits only its redacted staged slot plus error class.
Otherwise the receipt says `applied` or `rolled-back`. Setup reruns doctor
immediately after the transaction attempt and uses that report plus the apply
receipt as its verification/exit result. API-key input is hidden and never
echoed. If an existing metered key is blocked only by
`TALK_PREFER_CODEX_OAUTH=true`, choosing the key reuses it and separately asks
to write the required `false` policy transition. If the only missing action is
`codex login`, setup names it and writes nothing.

Dotenv setting names follow the target platform: Windows matching is
case-insensitive and collapses duplicate case variants to one canonical entry;
POSIX matching remains case-sensitive.

### 3. `hermes talk doctor` — read-only readiness

```bash
hermes talk doctor
hermes talk doctor --json
```

Both forms run the same deterministic checks: plugin registration receipts,
the winning auth lane, model compatibility/voice validity, audio dependency availability,
identity section counts plus active profile/root provenance, Discord operator
configuration, and host capability surfaces. The JSON envelope is versioned
with `schema_version: 1` and marks `read_only: true`.

Doctor performs no setup or repair. In particular it does not refresh expired
OAuth, rewrite `auth.json`, create Hermes state directories, open audio devices,
start services, or probe an api-server sidecar. Remediations are instructions
only. Identity content, credentials, and Discord IDs are never included; only
section/operator counts and lane/state receipts are emitted.

### 3b. `hermes talk check` — the existing provider lane

This command exercises `TALK_PROVIDER`; it does not verify GPT-Live, task-bound
Codex work, or microphone behavior. Follow [operator acceptance](GPT-LIVE.md#operator-acceptance)
for the new stack.

```bash
hermes talk check            # doctor + one live provider turn + one bounded Hermes run
hermes talk check --json     # per-step pass/fail/skip + durations; exit 0 only if every step passed
hermes talk check --no-run   # provider session only
```

Three steps in order: `static` (the doctor checks, ids/statuses/summaries
only — details are dropped because they name the Hermes home), `provider_session`
(a real session on `TALK_PROVIDER` through the same adapter and credential
resolution a voice session uses: connect → `SessionReady` → one text turn →
`ResponseFinished`), and `hermes_run` (one task through the same delegation
path the voice uses; the agent's output must contain `HERMES_TALK_CHECK_OK`).
A failing doctor check skips the live steps. Every live step is wall-clock
bounded (provider turn 60s; run step `--timeout`, default 180s, and a run
that outlives it is stopped through the same verb the voice uses). The
report carries no tokens and no paths.

Unlike doctor it is **not** read-only: it spends one short provider turn
and one short agent run (recorded in the run history under a check-owned
ticket with no Hermes session id, so no later voice session adopts or
speaks it), and resolves credentials exactly as a session would. A mock
cannot go green: `--provider` accepts only live lanes, the report's provider
is validated against the same fail-closed list `TALK_PROVIDER` uses, and the
live steps refuse under a test harness. When filing an issue, paste
`hermes talk check --json` — it says which half is broken.

### 4. `talk_status` — the in-session command

In any session (voice, or the dashboard's tool relay), ask for a status
report. The model calls `talk_status` and reads back a JSON object. What
good looks like, field by field:

| Field | Healthy value | If not |
|---|---|---|
| `version` | the version you just installed | old version → the gateway wasn't restarted (see Upgrade) |
| `model` / `voice` | your configured model and voice | a config error raises before this point |
| `attached_to_hermes` | `true` inside a Hermes process | `false` standalone is normal |
| `agent_lane` | `"attached"`, `"api-server"`, or `"out of process"` | this is the lane a real delegation would take RIGHT NOW — not a boolean that was true for a different reason |
| `audio_available` | `true` | `false` → the `[audio]` extra or a device is missing (terminal lane only) |
| `identity` | section names with character counts — never content | empty → no identity files resolved (fine standalone) |
| `auth` | `{configured: true, source: ..., detail: ...}` | `configured: false` → no credential on any lane |
| `registration_failures` | **absent** | present → a surface failed to register; each line names which |

### 5. Dashboard

With the Hermes dashboard running, `GET /api/plugins/hermes-talk/status`
returns the plugin version and configured voice lane. The host's authentication
wraps these routes; the Talk token/loopback gate is an additional check. Task
reads and controls also authorize the selected task. An open local port is not
a grant to another task or profile.

### 6. Connection evidence

An established port-443 connection proves only that a transport connected. It
cannot prove the selected billing option, provider readiness, microphone audio,
or a completed task. Use `hermes talk check --no-run` for the existing provider
session, and an operator-started call for audio. For GPT-Live, record the selected
auth/model and complete the [six acceptance rows](GPT-LIVE.md#operator-acceptance).
Stop a terminal call with Ctrl+C, a dashboard call with **Stop**, or Discord with
`/talk leave`. Closing voice leaves accepted background jobs running.

### 7. `hermes talk diagnostics` — the redacted support bundle

```bash
hermes talk diagnostics            # human summary: versions, variable NAMES, devices, doctor outcomes
hermes talk diagnostics --json     # the same bundle as JSON on stdout
hermes talk diagnostics --bundle   # write it owner-only to the Talk state dir and print the path
hermes talk diagnostics --bundle ./talk-bundle.json   # or to a path you choose
```

When filing an issue, run `--bundle` and paste the file: it is the one
artifact that makes "it doesn't work" reproducible, and it is safe to
attach to a public issue by construction. It carries versions (Python,
hermes-talk, the Hermes host, the OS), the **names** of the `TALK_*` and
`HERMES_*` variables you have set plus a fixed list of shared ones
(`OPENAI_API_KEY`, `XAI_API_KEY`, `GEMINI_API_KEY`, `ELEVENLABS_API_KEY`,
`CODEX_HOME`, …) — presence only, values are never read — audio device
counts and default device names, host capability facts, and every doctor
check's id, status, summary, remediation, and an allowlisted subset of its
details. No logs, prompts, transcripts, task results, audio, or secret
values, and no paths: the doctor identity check's resolved home and root
are not on the list.

The serializer is **default-deny**: `talk_diagnostics.BUNDLE_ALLOWLIST`
names every key the bundle may carry and the shape its value must have —
identifier-shaped `token` leaves are dropped outright if secret redaction
would have changed them, `text` leaves (summaries, remediations) pass secret
redaction, a path scrub, and a length cap, and anything not on the list is
dropped. A key doctor grows next year cannot leak by inheritance.

`--bundle` writes with the same owner-only discipline as the setup wizard's
secret files — POSIX `0600`, a protected owner-only DACL on Windows, applied
to the empty temp before any bytes land — and verifies the permissions after
the move; a bundle whose permissions cannot be proven is deleted, not left
behind. Exit status is 1 only when a requested write failed: a bundle that
documents a broken install is the successful outcome.

## Reaching a real agent — the three lanes

Everything that needs an actual Hermes agent — a memory lookup, a delegated
task — goes down the same chain, and **every fall-through is said out loud**:

1. **Attached** — the agent loop this session is running inside. Only `/talk`
   has one. Answers come back inline, in the same breath.
2. **api-server** — a real, fully-tooled Hermes agent reached over the
   [api_server gateway platform](#turning-the-api-server-lane-on). This is what
   makes the dashboard tab and a standalone `hermes talk` more than a fallback.
3. **Out of process** — no agent lane. Delegation still spawns a detached
   `hermes -z` one-shot; a memory lookup refuses, naming exactly what's missing.

Lanes 2 and 3 answer with a receipt rather than the answer, and speak the
result when it lands. That is not a shortcut: an agent run takes seconds to
minutes, and the tool call that starts it runs on the same thread carrying your
microphone. Waiting there wouldn't be patience, it would be dead air.

What the session does with those lanes — delegation, admission control,
steering, and the capability bridge — is in
[BACKGROUND-WORK.md](BACKGROUND-WORK.md).

### Turning the api-server lane on

```bash
# in your gateway environment (HERMES_HOME/.env works)
API_SERVER_KEY=<a strong key you choose — 16+ characters>
```

Restart the gateway. The platform enables itself when a usable key exists —
current hosts require the key (an unauthenticated api-server refuses to
start), so `API_SERVER_ENABLED` alone does nothing. Talk finds it by itself — no Talk-side configuration is
needed, because `API_SERVER_KEY` is the same variable the gateway reads. If you
want Talk to use a *different* key or a non-default address, set
`TALK_API_SERVER_KEY` / `TALK_API_SERVER_URL`.

Talk probes `GET /v1/capabilities` (which is authenticated, on purpose) at
session start, so a wrong key is reported as **"running but rejected my key"**
rather than as "not reachable" — those send you to two different places.

## Configuration — every knob

All variables are resolved at call time, never cached at import. This is every
one of them. Canonical sources include `talk_config.py`, `talk_auth.py` and
`talk_live_config.py`. Live and native task variables are grouped in
[the Live guide](GPT-LIVE.md#choose-billing-and-voice).

### Experimental plugin settings

Open **Hermes → Plugins → Hermes Talk → Settings** on a host that supports
plugin settings. Ordinary Talk starts with the same defaults.

- **Call journal** starts off. Turn it on before a new standalone dashboard
  or Desktop Realtime call to save its text. Read it with `hermes talk journal`.
- **Voice language** starts on **Auto**. Pick a language to guide OpenAI
  transcription and replies for new calls. Auto uses the usual voice behavior
  or any language overrides explicitly set in the environment.

Amazon Echo settings (**Use saved Echo** and **Echo address**) also live in
Hermes Talk plugin settings and stay off by default; see
[Amazon Echo — hassmic over Wyoming](#amazon-echo--hassmic-over-wyoming).

On a dashboard with host-verified sign-in, that sign-in opens Talk. A server
owner can explicitly require a separate Talk password with
`TALK_DASHBOARD_TOKEN`.

### Session

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_MODEL` | `gpt-realtime-2.1` | Doctor certifies only exact ids in its bounded duplex-audio + function-calling policy. Known transcription/translation-only models fail; other Realtime-shaped ids are an honest `syntax-only` / compatibility-unknown warning, not a validity claim. |
| `TALK_VOICE` | `cedar` | **Fail-closed**: any id outside the known voice list refuses with the valid names rather than letting the API pick silently. |
| `TALK_NOISE_REDUCTION` | `near_field` (`far_field` on Echo) | OpenAI Realtime input noise reduction: `near_field` (headsets/close mics), `far_field` (room/desk speakers), or `off` (disabled). Unset defaults to `far_field` on `hermes talk echo` and `near_field` everywhere else. **Fail-closed** on unknown values. |
| `TALK_CALL_JOURNAL` | off | `1` or `on` keeps a **text-only** journal for dashboard or Desktop Realtime calls without a bound task. The Hermes host writes final utterances, interruptions, tool calls and results, errors and hang-up events to `$HERMES_HOME/state/talk-calls/<call_id>.jsonl`. Read it with `hermes talk journal`. A saved Call journal switch in Hermes Talk plugin settings takes precedence. |
| `TALK_CALL_JOURNAL_DAYS` | `30` | Days a call journal is kept (1–3650). The host prunes older journals whenever a dashboard or Desktop call starts, even with the journal off; a malformed value skips pruning with a log line and refuses only a journaled call. |
| `TALK_TRANSCRIPTION_LANGUAGES` | unset | Comma-separated ISO 639-1/639-3 codes the operator speaks, e.g. `fr` or `fr,en` (OpenAI lanes). One code rides the transcription `language` field; several are sent as `languages` only to `gpt-live-transcribe` models and otherwise left to automatic detection (put the hint in the prompt below). **Fail-closed**: a malformed code refuses at mint. Unset sends no hint — the payload is byte-identical to before the knob. |
| `TALK_TRANSCRIPTION_PROMPT` | unset | One-line context for the input transcriber (≤ 1000 characters): vocabulary, names, "mostly French, sometimes English". A hint, never required output. `hermes talk doctor` reports its length, never its text. |
| `TALK_REPLY_LANGUAGE` | unset | Language **name** the voice speaks to the operator in (`French`, `français`). Adds one sentence after the preamble; function-call arguments and delegation briefs stay unconstrained. Letters, spaces, apostrophes and hyphens only (≤ 40), so the value cannot become a second instruction channel. Unset keeps the prompt byte-identical. |
| `TALK_PROVIDER` | `openai` | Realtime voice provider: `openai`, `grok`, `gemini`, or `local` (a self-hosted server; see [LOCAL.md](LOCAL.md)). **Fail-closed** on any other value; never inferred from which keys exist. Terminal and Discord lanes honor it — except Gemini on Discord, which refuses: the gated-response authorization flow (`automatic_response=False`) has no Live wire equivalent, so connect fails closed rather than answering unvetted speakers. The dashboard lane does not honor the knob (Phase 2). |
| `TALK_GROK_MODEL` | `grok-voice-latest` | Grok realtime model. Rides the socket URL query, never the session update. |
| `TALK_GROK_VOICE` | `ara` | **Fail-closed** against all 28 built-in [Grok voices](PROVIDERS.md#provider-details--openai-default-grok-or-gemini), including `carina`, `zagan`, `luna`, and `liora`. Case-insensitive friendly names only — the wire prefix is the adapter's job. |
| `TALK_XAI_API_KEY` / `XAI_API_KEY` | unset | xAI key for the Grok lane, Talk-scoped first. Set-but-blank is a hard refusal, same rule as the OpenAI keys. Unset both to ride the host's `xai-oauth` login (`hermes auth add xai-oauth`, a SuperGrok / X Premium+ subscription). |
| `TALK_PREFER_XAI_OAUTH` | unset | Absent/`false` keeps keys ahead of the xAI login. `true` requires the login and ignores keys; a missing/unusable login refuses. Blank or invalid values refuse. |
| `TALK_GEMINI_MODEL` | `gemini-3.1-flash-live-preview` | Gemini Live model. Configure the bare id — the adapter adds the `models/` wire prefix. Fallback line: `gemini-2.5-flash-native-audio-latest`; `gemini-3.8-live` also supports tool calls and live context updates. `*-extended-thinking` variants currently do not deliver tool calls over the Live client protocol (#280), so `hermes talk doctor` warns on them. |
| `TALK_GEMINI_THINKING_LEVEL` | unset (`low` on `*-extended-thinking`) | Optional Gemini Live `thinkingConfig.thinkingLevel`: `minimal`, `low`, `medium`, or `high`. Unset omits `thinkingConfig` for regular models and defaults to `low` for `*-extended-thinking` models (#280). **Fail-closed** on unknown values. |
| `TALK_GEMINI_VOICE` | `Puck` | **Fail-closed** against the Gemini Live voice list: `Puck`, `Charon`, `Kore`, `Fenrir`, `Aoede`. **Case-sensitive** — the knob never case-folds, because the wire does not. |
| `TALK_GEMINI_API_KEY` / `GEMINI_API_KEY` | unset | Gemini key for the Gemini lane, Talk-scoped first (free-tier keys work). Set-but-blank is a hard refusal, same rule as the OpenAI keys. The key rides the WebSocket URL query on this lane, so the URL is treated as a secret: assembled at connect, never logged, scrubbed out of transport errors. The Live protocol has no client cancel/truncate command — barge-in degrades to local playback handling with a logged receipt. |
| `TALK_LOCAL_URL` | `ws://127.0.0.1:8765/v1/realtime` | Local lane server socket. **Fail-closed**: plain `ws://` only to loopback hosts; anything else must be `wss://`; no query string. |
| `TALK_LOCAL_MODEL` | `local` | Sent as the local server's `?model=` query; speech-to-speech uses its own `--model_name` instead. |
| `TALK_LOCAL_VOICE` | `default` | `default` keeps the server's speaker; other names pass through to the server's TTS unchanged. |
| `TALK_LOCAL_API_KEY` | unset | Optional local-server bearer. Unset sends no `Authorization` header; set-but-blank refuses. |

### Gemini diagnostics and setup

With `TALK_PROVIDER=gemini`, `hermes talk doctor` checks Gemini's key,
`TALK_GEMINI_MODEL`, and `TALK_GEMINI_VOICE`. It does not require OpenAI
credentials or a Codex login. Key precedence matches the session:
`TALK_GEMINI_API_KEY` before `GEMINI_API_KEY`, with an explicitly blank
override refusing rather than falling through. `hermes talk setup` repairs
the Gemini settings and asks for confirmation before each write.

Doctor and support bundles report configuration only; they do not connect
to Google or verify that a key/model is accepted. Custom Gemini models
produce a warning about unverified availability. Use
`hermes talk check --provider gemini --no-run` for a bounded live provider
turn without a delegated Hermes run. That command uses the real provider
and may consume API quota. OpenAI/Grok auth behavior and Gemini's existing
surface restrictions are unchanged.

### GPT-Live and task attachment

Selected separately from `TALK_PROVIDER`, by `TALK_VOICE_MODE=live`. The full
set, with the validated model/voice choices, is in
[the Live guide](GPT-LIVE.md#choose-billing-and-voice).

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_LIVE_AUTH` | `subscription` | GPT-Live billing: `subscription` or explicit `api`; no automatic paid fallback. |
| `TALK_LIVE_SUBSCRIPTION_MODEL` / `TALK_LIVE_SUBSCRIPTION_VOICE` | `gpt-live-1.2-codex` / `cove` | Subscription-only Live settings; [validated choices](GPT-LIVE.md#choose-billing-and-voice). |
| `TALK_LIVE_API_MODEL` / `TALK_LIVE_API_VOICE` | `gpt-live-1.2` / `marin` | API-only Live settings. |
| `TALK_TASK_API_URL` / `TALK_TASK_TARGET` | unset | Authenticated Hermes dashboard origin and explicit terminal task; [attachment guide](GPT-LIVE.md#start-and-control-a-task). |

### Custom voice (cascade lane)

The operator-facing walkthrough — what the cascade is, the latency trade, and
how it speaks on each surface — is in [CASCADE.md](CASCADE.md).

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_VOICE_MODE` | `native` | `native` = provider voice; `cascade` = ElevenLabs speaks the provider's text; `live` = the separate GPT-Live adapter. Invalid modes refuse. Cascade requires `TALK_PROVIDER=openai`; Live configuration is [separate](GPT-LIVE.md#choose-billing-and-voice). |
| `TALK_CASCADE_TTS` | `elevenlabs` | Cascade TTS provider: `elevenlabs`, or the Experimental `openai` (any OpenAI-compatible `/audio/speech` server, below). **Fail-closed**: any other value refuses. Plugin setting: *Experimental · Cascade voice backend*. |
| `TALK_ELEVENLABS_API_KEY` / `ELEVENLABS_API_KEY` | unset | ElevenLabs key for the cascade lane, Talk-scoped first. Set-but-blank is a hard refusal, same rule as the other provider keys. The key rides the `xi-api-key` WebSocket header — never the URL, never a log line, never an error string. |
| `TALK_ELEVENLABS_VOICE_ID` | unset | Voice the cascade speaks with. **Required in cascade mode** — unset or blank refuses with remediation, because a cascade with no voice would have nothing to synthesize against and guessing at an account's voices would speak with a voice the operator did not choose. Voice ids are semi-public identifiers (printing them is fine; the KEY is the secret). Stock and cloned voices both work; cloning is done in ElevenLabs VoiceLab, not here. |
| `TALK_ELEVENLABS_MODEL` | `eleven_flash_v2_5` | ElevenLabs TTS model for the cascade lane. `eleven_flash_v2_5` probed at ~490ms to first audio on PCM 24kHz (2026-08-28), which is the cascade's latency trade: roughly one extra half-second on the first sentence versus native; later sentences pipeline under playback. |
| `TALK_CASCADE_SPEED` | unset | Delivery pace for the cascade voice, `0.7`–`1.2` (`1.0` is normal). **Fail-closed**: junk and out-of-range values refuse with the range rather than clamping, because a silently clamped pace is audible on every word and never says why. Unset sends no `speed` field at all — the wire frame stays byte-identical to a cascade that never had the knob, so turning it on is the only thing that changes what ElevenLabs receives. The bounds are the stream-input `RealtimeVoiceSettings` schema's own; the REST endpoint's wider `0.25`–`4.0` belongs to a different schema this lane never speaks. |

#### Experimental: OpenAI-compatible cascade TTS

Requested in #151. Off unless `TALK_CASCADE_TTS=openai` (or the plugin
setting) is chosen; ElevenLabs stays the default. Each sentence chunk becomes
one `POST {base}/audio/speech` with `{"model", "voice", "input",
"response_format"}` (plus `speed` when `TALK_CASCADE_SPEED` is set), so
self-hosted servers and LiteLLM gateways work without a new dependency.
Chunking, barge-in and the text-only fallback are the same as the ElevenLabs
lane. Each env variable wins over its plugin setting.

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_CASCADE_OPENAI_BASE_URL` | unset | **Required**, e.g. `http://127.0.0.1:4000/v1`. Plain `http://` is refused off loopback, and so are credentials, a query or a fragment in the URL. Redirects are not followed. |
| `TALK_CASCADE_OPENAI_MODEL` / `TALK_CASCADE_OPENAI_VOICE` | unset | **Required**: the model and voice ids your server expects. |
| `TALK_CASCADE_OPENAI_API_KEY` | unset | Optional. Sent only as `Authorization: Bearer`, never in a URL, log or error. Set-but-blank refuses. It does **not** fall back to `OPENAI_API_KEY`, so your OpenAI key is never sent to a gateway you did not give it to. |
| `TALK_CASCADE_OPENAI_FORMAT` | `pcm` | `pcm` (raw 24 kHz mono 16-bit, streamed to the speaker as it arrives) or `wav` (must be 24 kHz mono 16-bit; any other WAV refuses that answer). |

`hermes talk doctor` checks these offline. On failure, the answer stays
text-only and the receipt names only the HTTP status.

Cascade mode applies to every Talk surface — terminal, Discord, and the
dashboard tab share the same knobs and the same fail-closed resolution. On the
dashboard the ElevenLabs key stays server-side: the tab relays the model's text
deltas to `POST /api/plugins/hermes-talk/cascade-tts` (same
`TALK_DASHBOARD_TOKEN` / loopback gate as the mint) and plays the PCM24k that
streams back. One NDJSON `{"delta": ...}` line per text delta, one terminal
`{"done": ...}` line per response; an aborted stream (barge-in, tab closed)
cancels the answer's TTS rather than flushing it.

Generation happens once per TURN, not once per sentence: chunks go out as bare
text with no generation trigger, so ElevenLabs buffers on its own
`chunk_length_schedule` and gets enough context to carry intonation across a
sentence boundary. Forcing a generation per chunk is documented as producing
lower quality audio, and it is why a multi-sentence answer used to read as a
series of unrelated fragments.

Nothing replaces that trigger, and nothing needs to. The cascade opens and
closes one socket per RESPONSE, and closing is documented to generate whatever
is still buffered — so the empty-text EOS frame that already ended every turn
is the end-of-turn flush. Latency where it is audible is unchanged. (There is
deliberately no explicit `flush: true` frame: on this endpoint `text` is
required on `SendText` and an empty-text frame means `CloseConnection`, so a
combined frame is not a documented shape. A lane that held ONE socket across
turns would need the sibling `multi-stream-input` endpoint and its
`FlushContextClient` message instead.)

SSML parsing is enabled explicitly on the socket, so `<break time="0.4s" />`
in an answer is a real pause (up to 3s) instead of being silently dropped.

One trap that is not fixable here: `eleven_flash_v2_5` ships with number
normalization DISABLED for latency, and re-enabling it
(`apply_text_normalization: "on"`) is Enterprise-gated on v2.5 models. Their
own worked example is `$1,000,000` read as "one thousand thousand dollars". A
lane that speaks currency, phone numbers, or times should tell the model to
emit number-words in its instructions, or run `eleven_multilingual_v2` where
latency matters less. Tracked in
[#116](https://github.com/TheSmokeDev/hermes-talk/issues/116) — it needs a
live listen, not a code change.

### Audio (terminal lane)

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_INPUT_DEVICE` | auto | sounddevice input override. List devices: `python -c "import sounddevice; print(sounddevice.query_devices())"` |
| `TALK_OUTPUT_DEVICE` | auto | sounddevice output override. |
| `TALK_ECHO_GATE` | on | The software echo gate: while model audio is playing, microphone blocks below the echo floor are treated as playback leakage and dropped. `0`, `off`, `false`, `no`, or `disabled` (case-insensitive) turns it off; **anything else, junk included, leaves it on** — this gate is the default, not an opt-in. Turn it off on headphones, where there is no echo to suppress and the gate can only cost you a quiet word. |
| `TALK_ECHO_GATE_OUTPUT_ACTIVE_LEVEL` | `0.015` | Playback RMS above which the gate considers the speaker "active" at all. Below it nothing is dropped. |
| `TALK_ECHO_GATE_MIN_BARGE_IN_LEVEL` | `0.04` | Absolute floor a microphone block must clear to count as barge-in, however quiet the playback is. |
| `TALK_ECHO_GATE_RATIO` | `0.65` | Fraction of the current playback RMS a block must also clear. The effective threshold is the **larger** of this and the floor above, so raising either only makes the gate stricter. |
| `TALK_ECHO_GATE_HOLD_MS` | `0` (off) | Experimental. Keeps the gate closed this many milliseconds after playback goes quiet. For loudspeakers with output latency (a TV over HDMI, some Bluetooth speakers), where the model's words come back through the microphone after they were written and the tail of its speech would otherwise be taken as you talking. Start around `300`-`700`; values are capped at `5000`. While the hold runs, playback is already quiet, so a block only has to clear `TALK_ECHO_GATE_MIN_BARGE_IN_LEVEL` — you can still interrupt by speaking up. `0` is exactly the gate as it always was. Also settable as **Experimental · Speaker echo hold (ms)** in the plugin settings; the variable wins when set. |

All five are read when the audio stream is CONSTRUCTED — once per session, not
per block and not at import — so a change lands on the next call, never the
live one. The four numeric knobs fail soft: blank, unparseable, or negative
silently takes the default (`0` is honored, and on the ratio it means "the
floor decides alone"). There is no receipt for a typo, so read them back with
`hermes talk diagnostics` — it reports the NAMES you have set.

**Linux gets a real canceller first, and then skips the gate.** On Linux,
when both device overrides are unset and `pactl` is on `PATH`, a terminal
call loads
PulseAudio's own `module-echo-cancel` (`aec_method=webrtc`, with noise
suppression on) into a per-process source/sink and routes through it. While
that route is active the software gate above is **bypassed entirely** — the
canceller has already removed the echo, and gating cancelled input again is
what clipped quiet words (#81, [@kvnloo](https://github.com/kvnloo)). Every
failure is silent and non-fatal: no `pactl`, a refused module, a five-second
timeout, or a device that will not open through the route all fall back to
your original devices and the software gate. Pinning either
`TALK_INPUT_DEVICE` or `TALK_OUTPUT_DEVICE` opts out of the route by
construction — an explicit device is an explicit device.

### Identity

What a session knows before you say anything, and where each part comes from:

| Section | Source | Absent when |
|---|---|---|
| `PERSONA` | `SOUL.md`, through Hermes's own loader (which injection-scans it) | hermes-agent is not importable, or SOUL.md is empty |
| `USER` | `<hermes_home>/memories/USER.md`, read directly | the file is missing or blank |
| `MEMORY` | `<hermes_home>/memories/MEMORY.md`, then a one-line pointer at `search_vault` | no file **and** no usable memory provider |
| `WORKING` | `<hermes_home>/memories/WORKING.md` — operator-curated identity, repos, aliases — then a one-line pointer at `search_memory` | no file **and** no bound plugin context |

`USER`, `MEMORY` and `WORKING` are read from disk rather than through an
agent, so they work on all three lanes. The gateway and the dashboard have no
agent and no plugin context, and those are the lanes most likely to be asked
"what do you know about X".

`WORKING.md` is the only one of the three you write by hand — nothing fills
it for you (no producer writes installed plugins or recent work into it). It
is scanned per entry anyway: the scan is about who can WRITE to the path, not
who was supposed to. Conflicting entries — two lines claiming the same alias —
are deliberately BOTH kept, so the model asks which you meant instead of
binding your words to whichever line came first; the ask-before-acting rule
itself rides the voice preamble on every lane, not any section. All identity
sections are resolved once at session mint and stay frozen for the call — an
edit lands on the next session, never the live one. Format and examples are in
[the include list below](#talk_identity_include--what-the-session-starts-knowing).

Two budgets apply in order: the host's own `memory.user_char_limit` /
`memory.memory_char_limit` / `memory.working_char_limit` from `config.yaml`
(its WRITE budget, reused here as a read cap), then this plugin's per-section
cap. A key your `config.yaml` does not declare reads as "no host opinion", not
as zero — `working_char_limit` needs no host-side change to work. A section
that resolves empty is omitted entirely rather than rendering a header with
nothing under it. `talk_status` reports character COUNTS per section and never
content.

The session instructions also carry the current date and time, built per
session — a voice assistant that cannot say what day it is fails the first
obvious question.

**Discord speaker attribution is the authorization floor.** For
each decoded audio packet, Talk snapshots the receiver's current SSRC mapping and
PCM together under the receiver lock, then gives the model the immutable Discord
user ID plus display name immediately before that exact audio. The display name
is JSON-quoted, bounded, and explicitly marked as untrusted profile data inside
a persistent `role=system` context item; it is never a `role=user` turn. Speaker
transitions replace the previous context in the same serialized outgoing batch
as the PCM, without creating a response. If an SSRC is unknown, Talk reports it
as unresolved and unauthorized and never guesses that it belongs to the
operator. Attribution changes are deduplicated by immutable user ID even when
Discord changes SSRC, and stop/rejoin/remap invalidates stale queued callbacks.

Authorization itself is enforced outside the model at tool execution time.
Discord sessions disable VAD's automatic response creation, resolve the exact
`audio_start_ms`/`audio_end_ms` interval against the packet ledger, and create
the response with an opaque binding token. A function call must carry a server
response ID that resolves through that token to exactly one immutable Discord
user ID. Tool continuations preserve the same token; bounded item/response
ledgers are released on completion and cleared on teardown. Display names,
SSRC alone, model arguments, and "last speaker" state are never authority.

Configured IDs may run the four state-changing tools: `delegate_task`,
`steer_agent`, `redirect_agent`, and `stop_work`. Other speakers retain normal
conversation and the read-only tools (`search_memory`, `search_vault`,
`check_work`, `list_agents`, `talk_status`, `talk_capabilities`, and
`pause_voice_input` — a pause changes nothing outside the session and can only
narrow what it does; `/talk resume`, typed, brings listening back). Missing
response correlation,
an unresolved speaker, two speakers in one VAD turn, or a speaker outside the
allowlist returns a non-sensitive spoken denial without running the handler.

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_IDENTITY_INCLUDE` | all sections | Comma-separated section list. **REPLACES the default set, does not extend it** — the trap and the budgets are [below](#talk_identity_include--what-the-session-starts-knowing). Unknown names are dropped silently. **Upgrade trap:** a list pinned before `WORKING` existed silently drops the curated operator context; one warning is logged at session mint when a pinned list lacks `WORKING`. |
| `TALK_DISCORD_OPERATOR_USER_IDS` | nobody | Comma-separated immutable decimal Discord user IDs authorized for mutating tools in Discord voice. Unset/blank = nobody. **Any** blank or malformed entry invalidates the whole list and authorizes nobody; valid entries are never partially accepted. Example: `TALK_DISCORD_OPERATOR_USER_IDS=<your-user-id>,<another-user-id>`. |

#### `TALK_IDENTITY_INCLUDE` — what the session starts knowing

Each section is resolved at session start, independently and optionally:

- **`PERSONA`** — your `SOUL.md`, read through Hermes's own loader (so it gets
  the same injection scan the text agent's copy does).
- **`MEMORY`** — the system-prompt block your configured memory provider
  contributes. Inside `/talk` this is the live agent's already-assembled
  block; standalone, Talk loads the configured provider itself, reads the
  block, and shuts it down again.
- **`WORKING`** — `memories/WORKING.md`, the one identity file **you** write
  rather than the model: who you are, which repos and plugins you mean by
  name, what an alias maps to. Entries are separated by `\n§\n`, the same
  delimiter Hermes uses for `MEMORY.md`, and each is threat-scanned
  independently — one bad entry costs that entry, not your whole table. When
  a host is attached, one sentence is appended pointing at `search_memory`
  for names *not* in the file. The rule to ASK when a spoken name could match
  more than one thing rides the voice preamble itself, on every lane — it
  depends on no file, no tool, and no include list, so nothing can drop it.

A broken or missing provider costs that section and nothing else — the call
still starts. `talk_status` reports which sections resolved and how many
characters each contributes, never their content.

`WORKING.md` is what stops a voice session asking who you are every call.
Nothing fills it for you — no producer writes installed plugins or recent
work into it; what you curate by hand is all a session gets. It is read once
at session mint and stays frozen for the call: an edit lands on the NEXT
session, never the live one. Keep it short — the resolved prompt is resident
and paid for on every turn:

```markdown
Pedro, solo operator. Ships at night, prefers blunt answers.
§
"Talk" or "hermes-talk" means TheSmokeDev/hermes-talk (this plugin).
§
"Dograh" (often heard as "Dobra" or "Dog Bras") is the voice stack.
```

Conflicting entries are left alone on purpose. Two lines claiming the same
alias both travel, because resolving that by file order would silently bind
your words to whichever line you happened to write first — the model is told
to ask instead.

Set `TALK_IDENTITY_INCLUDE=MEMORY,PERSONA` to pin the list. **The trap: this
REPLACES the default rather than extending it** — `TALK_IDENTITY_INCLUDE=MEMORY`
means memory *and nothing else*, and the only symptom is a session that has
quietly stopped knowing who it's talking to. Unknown names are dropped
silently, so a typo narrows the prompt instead of taking voice down.
**The upgrade trap is the same trap, aged:** a list pinned before `WORKING`
existed (e.g. `MEMORY,PERSONA`) keeps working verbatim and silently drops
your curated context after upgrading — the session logs one warning at mint
when a pinned list lacks `WORKING`.

Sections are capped (`PERSONA` 4,000 chars, `MEMORY` 6,000, `WORKING` 2,000).
A Realtime session's instructions are resident for the whole call and paid on
every turn, so these are a budget, not a nicety. Caps trim from the tail, and
each section puts what is KNOWN before what can be looked up — so an oversized
file loses its lookup pointer before it loses your facts.

### Agent lanes

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_AGENT_PROFILE` | auto-detect | Hermes profile for the detached spawn. **Set-but-blank = explicit opt-out** (never pass `--profile`). Full story: [BACKGROUND-WORK.md](BACKGROUND-WORK.md#talk_agent_profile--which-profile-the-background-agent-runs-under). |
| `TALK_AGENT_TIMEOUT_S` | `1800` | Wall-clock budget for one background run and its watcher. Junk or ≤0 silently takes the default. |
| `TALK_TRUST_DECLARED_READ_ONLY` | `false` | Whether a delegated task's `parallel_read_only` declaration is believed (hermes-talk#101). Off (the default, and anything other than `1`/`true`/`yes`/`on`): every run is admitted as `exclusive`, so two runs sharing a `resource_key` never overlap. On: read-only runs may share a key; a read-only run still never overlaps an exclusive holder. Read at admission time — turning it off closes overlaps admitted earlier. The only knob that can widen behavior; [BACKGROUND-WORK.md](BACKGROUND-WORK.md#two-jobs-one-checkout--admission-control) has the model-facing contract. |
| `TALK_APPROVAL_PROMPT_TIMEOUT_S` | `60.0` | How long a spoken approval question (the capability bridge) stays open before it resolves as **deny** — fail closed, silence is not consent. Sized under the host's own approval wait (300s) so the voice lane's deny lands first and the run unwinds on the operator's answer-or-silence. Junk or ≤0 silently takes the default. |
| `TALK_CATALOG_STARTUP_WAIT_S` | `2.5` | Bounded head start a session start gives the first capability-catalog read, so a cold process still mints the live-catalog prompt section deterministically. `0` is honored and disables the wait (fire-and-forget); on expiry the session starts with the section omitted — logged, never a stall. Junk or negative silently takes the default. |
| `TALK_MEMORY_SEARCH_TIMEOUT_S` | `10.0` | Wait bound for the in-process remembered-context (Honcho) tier of `search_memory`. On timeout the model speaks a retryable failure instead of the tool pipeline blocking; the transcript tier (`session_search`, a local FTS5 read) is not bounded. Junk or ≤0 silently takes the default. |

#### Admission declarations — arguments, not variables

`TALK_TRUST_DECLARED_READ_ONLY` above is the operator half of a two-part
contract; the other half is two OPTIONAL arguments the model may attach to
`delegate_task`, which no environment variable sets:

| Argument | Values | What it does |
|---|---|---|
| `resource_keys` | up to 8 strings | Names what the task touches — an absolute repo path, a deployment target, a service name. Whitespace-collapsed and case-folded, so two spellings of one path are one key. **Omitted means no fence in either direction**: a run naming nothing is exactly the run Talk always did. More than eight after normalization is refused, never truncated — a key dropped on the floor would be a silent hole. |
| `execution_mode` | `exclusive` (default) / `parallel_read_only` | Whether this run may share its keys. Two live runs sharing any key never overlap unless BOTH are read-only *and* the trust knob is on; `parallel_read_only` is otherwise downgraded to `exclusive` and recorded that way. |

The check runs before a run id is minted and before an acceptance record is
written, so a refused job burns nothing and can never surface later as
`lost`. The refusal is a spoken tool result naming the run in the way and the
shared key ("wait for it, stop it, or re-delegate without that key") — never a
hang, never a silent queue. The fence is per PROCESS: it covers the
api-server and detached lanes whose runs this registry owns, and inside
`/talk` a job is still checked against the keys this registry holds but holds
none itself afterwards. Model-facing contract:
[BACKGROUND-WORK.md](BACKGROUND-WORK.md#two-jobs-one-checkout--admission-control).

### api-server lane

Only a remote `completed` status produces a successful Talk result. Remote
`failed`, `cancelled`, and `interrupted` statuses map to Talk's local `failed`
state with the remote status and reason in the report. Memory handoffs also
require `completed`; a failed handoff keeps its transcript for a later retry.
Completion announcements use the recorded local outcome and claim delivery
once. The words follow the proven outcome: "Background run #N finished",
"failed", "was stopped" (remote `cancelled`, which is how a `stop_work` stop
ends; a detached run that `stop_work` signalled), or "was interrupted" (remote
`interrupted`: the gateway shut down or restarted). `check_work` reports a
stopped or interrupted run the same way. If a local terminal transition races a remote result, the first recorded
transition wins.

The confirmed remote failure status is stored as terminal metadata in that
same transition and retained in history. Spoken reports keep that status even
when a long reason is shortened to the 1,500-character announcement budget;
successful answer text is never interpreted as a remote failure status.

A connection loss or polling deadline ends local tracking as `failed`, with
an explicit unknown remote outcome; it does not prove the remote work stopped.
The API run id remains in the run metadata for addressing that same run.
Automatic reconnection is not added. A terminal parent does not prove its
delegated children finished or stopped. Existing result truncation still
applies (4,000 characters from the API lane, 2,000 in Talk's run history).
These rules use the existing run endpoints without a new capability or
submission field; they do not require an inline-delegation host contract.

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_API_SERVER_URL` | `http://127.0.0.1:8642` | Gateway base URL; trailing slash stripped. |
| `TALK_API_SERVER_KEY` | falls back to `API_SERVER_KEY` | Bearer key for the lane. **Set-but-blank = send no Authorization header.** |
| `API_SERVER_KEY` | unset | The gateway's own variable, reused as fallback so you configure the key once. |
| `TALK_SESSION_KEY` | unset | Sent as `X-Hermes-Session-Key` on run submission (`POST /v1/runs`) only — never on the read/control routes, which address a run that already exists. Scopes the memory a run may read and write, so it survives the `/clear` that ends a `session_id`. **Set-but-blank = send no header**, which is the pre-0.9 behaviour exactly. One static operator-set value: nothing derives a default, because a key that changed between runs would silently lose the one property this knob exists for, with no symptom to read it off. **This is an operator scope, not a session boundary: every voice-channel participant shares it.** The authority ledger gates mutating tools, never memory reads, and speaker identity does not reach the memory dispatch — so in a Discord channel anyone present can drive lookups (and delegated runs) that read from and write into this scope. Do not set it in multi-user channels until per-speaker scoping lands; per-Discord-channel and per-dashboard-session keys are not derived yet. |
| `TALK_API_SERVER_PROBE_TIMEOUT_S` | `1.5` | Budget for one availability probe — tight on purpose; it runs on the mic's event loop. |
| `TALK_API_SERVER_PROBE_TTL_S` | `30.0` | How long a probe verdict is trusted before an off-hot-path refresh. |
| `TALK_API_SERVER_POLL_S` | `1.0` | Poll interval while waiting on a run. |

### Capability catalog

The REST fallback for `/v1/skills` and `/v1/toolsets` accepts bare lists,
named envelopes (`{"skills": [...]}` / `{"toolsets": [...]}`), and `data`
envelopes, including `{"object": "list", "data": [...]}`. A list under the
endpoint's named key takes precedence over `data`, even when empty; otherwise
a `data` list is used. Entries that are not objects are ignored. Unrecognized
response shapes remain errors, rather than reporting an empty catalog.

In-process registry discovery waits at most `TALK_API_SERVER_PROBE_TIMEOUT_S`
before falling through to the API-server catalog. This also bounds the
background-refresh path. A timed-out registry read continues on one daemon
worker; repeated probes share that pending read rather than spawning more
workers while it is stuck. When it finishes, the next probe takes its result
(if younger than `TALK_CAPABILITY_CATALOG_TTL_S`) and starts the following
read, so a host that is always slower than the budget still answers from the
in-process tier. Reads are kept per profile (per resolved Hermes home): on a
multiplexed gateway one profile's stuck read never blocks or answers another,
and each read runs in its caller's profile context.

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_CAPABILITY_CATALOG_TTL_S` | `30.0` | How long a resolved `talk_capabilities` snapshot (skills, toolsets, capabilities, health) is trusted before a background refresh, whichever source answered it. Junk or ≤0 silently takes the default. |

### Dashboard

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_DASHBOARD_TOKEN` | unset | Unset = the four routes answer **loopback only**. Set = the token is required from everywhere, compared constant-time. Set-but-blank reads as unset. Details: [below](#talk_dashboard_token--the-tabs-own-gate). |

### Auth

The following precedence applies to OpenAI Realtime. GPT-Live subscription mode
ignores API keys, while explicit Live API mode uses only the configured API key;
see [Live billing](GPT-LIVE.md#choose-billing-and-voice).

| Variable | Default | Effect / failure mode |
|---|---|---|
| `TALK_OPENAI_API_KEY` | unset | Talk-scoped key, first in order. **Set-but-empty is a hard refusal, never a fall-through.** |
| `OPENAI_API_KEY` | unset | Shared key, second in order. Same set-but-empty refusal. |
| `CODEX_HOME` | `~/.codex` | Where the Codex OAuth lane (third in order) reads `auth.json` from. |
| `TALK_PREFER_CODEX_OAUTH` | unset | Absent/`false` preserves the order above. `true` requires Codex OAuth and ignores API keys; missing/unusable OAuth refuses. Blank or invalid values also refuse. |

Grok (`TALK_PROVIDER=grok`) resolves its own bearer the same shape:
`TALK_PREFER_XAI_OAUTH` → `TALK_XAI_API_KEY` → `XAI_API_KEY` → the host
`xai-oauth` login. When the host is importable its resolver owns refresh
and quarantine; otherwise `HERMES_HOME/auth.json` is parsed read-only.
That parse reads both shapes the host keeps a login in, in the host's own
order: a `providers` block with the tokens under `tokens`, then the
`credential_pool` list — where a current host writes a device-code login,
with the tokens flat on the row. Both tokens are required either way, which
is also what rejects a quarantined login.
Talk never writes either store. Doctor's auth check names the winning lane
(`xai-oauth=valid|expired|invalid|missing`, plus `(via providers)` or
`(via credential_pool)` when a login was found) without refreshing anything;
`hermes talk doctor --probe` is the one opt-in network call — a `POST
/v1/realtime/client_secrets` plus a socket handshake against `api.x.ai`
that prints status codes and the first event type, never the token.

### Host

| Variable | Default | Effect / failure mode |
|---|---|---|
| `HERMES_HOME` | platform default | Hermes resolves context override → process `HERMES_HOME` → platform default. Doctor compares host API results using the host's exact `Path(value)` semantics, including literal tilde/relative values and Windows defaults; it reports unknown provenance when those semantics cannot be established. Determines the state dir (`HERMES_HOME/state/`, home of `talk-runs.jsonl`) and is inherited by spawned children. |

One Hermes `config.yaml` setting also applies to Talk.
`auxiliary.background_review.enabled: false` turns off Hermes's automatic
reviews, and with them the transcript review Talk starts after a terminal or
Discord session. Talk then writes no transcript file for that review. The value
is read for each session, so a change needs no restart. If it is missing or
unreadable, the review stays on. Transcripts that were already waiting stay in
`HERMES_HOME/state/talk-transcripts/` until reviews are on again.

(One internal: the presence of `PYTEST_CURRENT_TEST` disables the durable
run-history tee so test suites can't write into a real Hermes home.)

## Hermes core realtime contract

NousResearch/hermes-agent#101808 proposed a provider-neutral speech-to-speech
contract for Hermes core (`agent/realtime_voice_provider.py`, API v2) that
drives any registered backend from `hermes realtime`. That PR was closed without
merging, so no Hermes release carries the contract or the `hermes realtime`
command today. On a host that does carry it, hermes-talk publishes all three of
its lanes there, so the same OpenAI, Grok, and Gemini sessions this plugin
already speaks are available to core's own orchestrator:

```bash
hermes realtime --list
# hermes-talk/openai   ready        OpenAI Realtime (hermes-talk)
# hermes-talk/grok     needs setup  xAI Grok Realtime (hermes-talk)
# hermes-talk/gemini   ready        Gemini Live (hermes-talk)

hermes realtime --provider hermes-talk/gemini
```

There is nothing to configure. The registration is feature-detected: on a
Hermes that does not expose the contract — every released version today —
hermes-talk loads exactly as it always has, with one debug line and no warning.
The names are namespaced so they can never shadow core's bundled `openai`.

**Capabilities are declared, never faked.** Core asks each session what it can
do and degrades explicitly rather than being told a comfortable lie:

| | OpenAI | Grok | Gemini Live |
|---|---|---|---|
| tool calling | yes | yes | yes |
| input / output transcripts | yes | yes | yes |
| explicit response | yes | yes | — |
| cancel response | yes | yes | — |
| truncate output | yes | yes¹ | — |
| dynamic context | yes | yes | — |
| tool-call cancellation | — | — | yes |

¹ Grok does put `conversation.item.truncate` on the wire; if the server answers
that it is unimplemented, that session degrades to cancel-only and says so once.

Gemini Live has no client-side cancel, no output truncate, and no
conversation-item delete, so it advertises none of them and core drops playback
locally on barge-in instead of being handed a truncation that never happened.
What it has and the others do not is `toolCallCancellation`, which now reaches
the host as a real cancelled-tool event — so results for a call the server
retracted are never submitted.

Auth is unchanged, and readiness stays offline: `hermes realtime --list` reads
each lane's own read-only diagnostic and never opens a socket, refreshes a
token, or writes an auth store.

## Discord voice — talking in the channel Hermes is already in

The following describes the legacy voice lane. Task-bound GPT-Live uses the
[Discord commands and audience checks](GPT-LIVE.md#discord) in the Live guide.

Inside the gateway, `/talk join` runs the call in the Discord voice
channel the host is already sitting in. `/talk leave` ends it, `/talk
status` reports whether a session is live. `/talk pause` (or `mute`) stops
the session listening without leaving the channel, and `/talk resume` (or
`unmute`) brings it back — typed, not spoken, because a paused session
hears nobody, and `/talk status` says so while it is paused. Outside the
gateway (a plain terminal) `/talk` still means the terminal session, and
those subcommands say so.

Before inviting Talk into a shared voice room, set the operator list in the
gateway environment and restart the gateway:

```bash
TALK_DISCORD_OPERATOR_USER_IDS=<your-immutable-discord-user-id>
```

Use Discord's numeric user ID, not a username or display name. With the variable
unset, every participant can converse and use read-only tools, while every
mutating tool is denied.

**Experimental: auto-join (#224).** Off by default, so `/talk join` keeps
using only a voice connection the bot already holds (run `/voice join` first).
Turn on *Experimental · Discord auto-join* in the plugin settings, or set
`TALK_DISCORD_AUTO_JOIN=1`. When the bot is not yet in voice on that server,
`/talk join` then connects to **your** current voice channel through the host's
own join helper, using the invoking profile's bot only, and starts Talk. It
refuses, and does not join, when you are not in
`TALK_DISCORD_OPERATOR_USER_IDS` (an empty list refuses), when you are not in
a voice channel on that server, when you run it from a DM, or when the bot
lacks Connect and Speak permission. If the bot is already connected there,
that connection is reused and never moved. A connection auto-join opened is
closed when the start is refused or the Talk session ends. A connection that
existed before is left alone.

**Experimental: private-room auto-follow.** Separate from auto-join. This
starts a potentially metered provider session **without a command** on a new
voice-channel entry. Only use it in access-controlled rooms dedicated to Talk.
Disable other join listeners and competing realtime voice sessions first.
Set all of the following in the default gateway profile, then restart:

```bash
TALK_DISCORD_AUTO_FOLLOW=1
TALK_DISCORD_AUTO_FOLLOW_CHANNEL_IDS=<comma-separated-numeric-voice-channel-ids>
TALK_DISCORD_OPERATOR_USER_IDS=<comma-separated-numeric-operator-user-ids>
TALK_DISCORD_AUTO_FOLLOW_IDLE_S=300  # optional, 30..3600
```

- Requires the host's Discord platform handler, a fresh operator entry,
  host permission for this user, Connect + Speak, and no other participant
  except the bot itself. Empty or malformed lists grant nothing. No scans,
  startup calls, or retries. Existing voice connections are not borrowed.
- Uses the provider-owned session, not a native task or a command attachment.
  `TALK_VOICE_MODE=live` and `TALK_TASK_TARGET` are excluded. Only the
  operator's identified audio is admitted. Unknown sources are dropped;
  you may need to speak again after joining. The ordinary tool gates apply.
- A second participant ends the call, even another operator. Leaving stops
  the call immediately. Moving to another allowed room can start a new one.
  `/talk pause`, `/talk resume`, `/talk leave` still apply. The timer runs
  from startup or the last provider speech-start event, even when paused.
  To restart after leave or idle, exit and re-enter. Disable auto-follow by
  unsetting its switch and restarting. For shared rooms use manual join.

Native Discord replies finish on a 20 ms playback frame: when provider output
ends, Talk pads any final partial frame with silence. The response boundary is
preserved even when the playback queue is full, and queued announcements can
resume once the admitted audio drains. Canonical native sessions, and Live
sessions whose provider reports output turns, use their output-completion events
too. Barge-in discards pending audio and its boundary. Cascade TTS runs
asynchronously: the provider's text-completion event does not signal that its
audio has finished, so a cascade reply ends when its ElevenLabs stream settles
instead. A partial frame whose reply sends no end marker at all (GPT-Live does
not report output turns) plays after ten silent 20 ms reads, about 200 ms, so
it cannot hold announcements back.

We do **not** open a second Discord connection. Hermes already has one,
already decrypts DAVE, and already decodes Opus in this process — we
borrow it, so it is one bot, one connection, and the host's own E2EE.
Hermes exposes no plugin hook for voice, so for the duration of a call
the plugin takes over three host surfaces and hands them back on stop:
the voice receive listener, `play_in_voice_channel` (so the host does
not fight us for the speaker), and the inactivity-timer mode getter.

**One asterisk on "hands them back": the ambient mixer is not restored,
deliberately.** Taking over playback makes Discord close that mixer
permanently — and a closed mixer still reports itself as speaking, so
returning it would make every later host voice reply stall for the full
playback timeout and then vanish. Dropping it instead falls back to the
host's plain playback path, which works. The practical consequence: if
you had the ambient bed enabled (`discord.voice_fx`), it is gone until
the bot next rejoins the channel. That is the smaller permanent loss,
chosen over the larger one.

Known limitation: if the bot leaves and rejoins the channel (manually,
or through a voice-server reconnect) while a session is live, the bridge
is left pointing at the old connection and the call goes quiet — it
fails to silence, never to a wrong answer. Say `/talk leave` and rejoin.
Tracked as [#8](https://github.com/TheSmokeDev/hermes-talk/issues/8).

## Amazon Echo — hassmic over Wyoming

`hermes talk echo HOST` puts the session on an Amazon Echo running
[echo-dot-assist](https://github.com/Gamer92000/echo-dot-assist)'s
hassmic, with no Home Assistant between. The Echo keeps Amazon's echo
canceller, beamforming and wake word engine; Talk is the Wyoming client
that Home Assistant would otherwise be. Each wake word starts one session
on the Echo's microphone and speaker, and the session ends after `--idle`
seconds with nobody speaking and nothing playing.

On the Echo, in `/data/local/hassmic/hassmic.conf`:

```bash
PROTO=wyoming
ARGS="-D"
```

`-D` keeps the microphone streaming while a reply plays, so you can talk
over it. Without it hassmic stops the microphone at the first reply and
each wake word gives one exchange.

On the Hermes host:

```bash
hermes talk echo 192.168.1.50              # the Echo's address
hermes talk echo 192.168.1.50 --idle 30    # end after 30 s of quiet (default 20)
```

Or enable **Use saved Echo** and set **Echo address** in Hermes Talk plugin
settings (off by default), then run `hermes talk echo` with no address.

| Flag | Default | What it does |
|---|---|---|
| `--port` | `16700` | hassmic's Wyoming port |
| `--idle` | `20` | seconds of quiet before the session ends |
| `--barge-in-level` | `0.02` | while the Echo speaks, microphone chunks quieter than this RMS are replaced with silence. Raise it if the session answers its own replies, lower it if talking over a reply is not heard |

On the OpenAI Realtime lane, `hermes talk echo` defaults input noise reduction
to `far_field` so casual room speech is not suppressed by close-mic filtering
(override with `TALK_NOISE_REDUCTION=off` or `near_field`). Each session ends
with one line on the microphone level while the Echo spoke and otherwise, which
is what to tune `--barge-in-level` from.

The Hermes host connects to the Echo, so the only network rule needed is TCP
16700 from the host to the Echo. A dropped link is retried with backoff
(1 s up to 30 s).

Boundaries: Wyoming is plain TCP with no authentication, so keep the Echo
and the host on a network you trust. The Echo hears a room, not a person:
like the terminal lane, the session treats whoever speaks as the operator,
and there is no per-speaker authorization as there is on Discord.

## Dashboard tab

The demo in the [README](../README.md) is this tab. Start the dashboard and Talk
appears in the nav:

```bash
hermes plugins enable hermes-talk   # already done by `install --enable`
hermes dashboard                    # then open the Talk tab
```

Hit **Start**, allow the microphone, and talk. The page mints an ephemeral
secret server-side, dials OpenAI directly over WebRTC, relays every function
call back into the plugin's real tool surface, and shows the transcript plus a
live list of background runs. Nothing to install — the bundle ships with the
plugin and the host serves it.

**Memory writeback currently covers terminal and Discord Talk sessions.** Those
rooms share the server-side Realtime relay, which durably captures completed
turns. The dashboard's Realtime events stay in the browser, so matching durable
capture requires a separate authenticated transcript endpoint; until that lane
exists, the tab does not claim to write its conversation back to memory.

The tile at the top of the tab reads **attached**, **api-server**, or **out of
process** — which of the [three agent lanes](#reaching-a-real-agent--the-three-lanes)
this session would actually use. It is not a guess; it is the lane the next
tool call will take.

### `TALK_DASHBOARD_TOKEN` — the tab's own gate

Dashboard routes already sit behind the dashboard's session auth, but this
plugin's routes mint real credentials, so they carry a second check that never
fails open:

- **Unset (default): loopback only.** A browser on the same machine works with
  no configuration. Anything else is refused with a message naming this
  variable — including a request whose peer address this process cannot read
  at all, which is treated as remote rather than trusted.
- **Set: the token is required**, on loopback too, compared with
  `hmac.compare_digest`. Paste it into the field the tab offers when it gets
  refused; it's held in `sessionStorage`, so it dies with the tab.

Set it whenever the dashboard is reachable from anywhere but this machine.

## Current boundaries

Stated here so nobody has to discover them on a call:

- **No self-hosted realtime lane.** All three providers are hosted. The
  provider contract (`talk_realtime.py`) is where a local model plugs in, and
  the core registration already declares capabilities per lane — so a local
  lane can ship honestly as talk-without-tools the day a model can carry it.
  Today none is shipped.
- **The dashboard tab is OpenAI-only**, and the cascade voice is OpenAI-only.
  Grok has no WebRTC offer endpoint; only OpenAI's text-output mode is wired
  and verified for the cascade.
- **Discord refuses Gemini.** The gated-response authorization flow has no
  Live wire equivalent, so connect fails closed rather than answering
  unvetted speakers.
- **Memory writeback covers terminal and Discord, not the dashboard tab**
  (its Realtime events stay in the browser).
- **Result delivery is bound to the session that started the work.** Same
  Hermes session reconnecting: spoken exactly once. A different session, or a
  run from a previous process: reported `lost`, never "still running".
- **Steering reaches subagents only.** api-server and detached runs are
  stop-only; the refusal says so and offers the stop that works.
- **Open mic with server-side turn detection.** No wake word, no push-to-talk.
  `TALK_SESSION_KEY` is a shared memory scope, not a speaker boundary — leave
  it unset in multi-user channels.
- **No latency instrumentation.** The plugin emits no first-audio metric; the
  timings quoted in the [cascade guide](CASCADE.md) are not something it
  measures for you on a call.

## Troubleshooting

**"Invalid length for parameter modelId, value: 0"** — the detached agent
spawned without a model config because yours lives in a profile. Set
`TALK_AGENT_PROFILE=<name>`, or check why auto-detection didn't find it.
[Full story in BACKGROUND-WORK.md.](BACKGROUND-WORK.md#talk_agent_profile--which-profile-the-background-agent-runs-under)

**"OpenAI Realtime auth failed (401)" on the Codex lane** — the OAuth
token expired. Run `codex login` to refresh the ChatGPT sign-in, then
start the session again.

**"xAI OAuth token rejected" on the Grok lane** — the subscription login
expired or was revoked. Run `hermes auth add xai-oauth` and start again.
**"your xAI subscription tier does not include realtime API access"** —
the login is valid but xAI answered 403 on the realtime surface; set
`XAI_API_KEY` for Grok voice, or use another provider.

**"401" with a key configured** — the key itself was rejected. Remember
the order: `TALK_OPENAI_API_KEY` beats `OPENAI_API_KEY` beats Codex OAuth,
and a set-but-empty variable REFUSES rather than falling through — an
empty `TALK_OPENAI_API_KEY` blocks a perfectly good key below it.

**No audio device / sounddevice errors** — install the extra:
`pip install "hermes-talk[audio]"`. Still failing: list devices (command
in the Audio table above) and pin `TALK_INPUT_DEVICE`/`TALK_OUTPUT_DEVICE`.
The check runs before any network call — a missing mic never wastes a mint.

**"TALK_VOICE must be one of…"** — fail-closed by design. Pick from the
listed names; the error text is the complete menu.

**Dashboard returns 401/403** — from a remote machine with no
`TALK_DASHBOARD_TOKEN` set, that's the loopback-only default doing its
job. Set the token on the gateway and present it from the browser.

**A run reports `lost`** — it started under a previous process. The
detached child may well have finished its work; what died was the watcher
that would have spoken the result. `lost` means "this process cannot know
either way" — an honest answer, not a failure.

**`[talk] an update has been waiting 30s for a safe opening`** — an
announcement (a finished run, a landed note) is queued and being held back
because the model is mid-response or the speaker has not finished the
previous answer. Deferring is correct — the alternative is two voices at
once — and the update is delayed, never dropped. The warning fires once per
held update, after `ANNOUNCE_STARVATION_WARN_S`. That is a module constant
in `talk_cli.py` (30 seconds; `0` disables the warning, not the deferral),
**not an environment variable** — there is no knob to set here. Seeing it
repeatedly means a gate that is not clearing: check whether a tool call is
stuck or playback is wedged, because a pump that never opens is otherwise
indistinguishable from a quiet session.

**"I can't watch for delivery on this build"** — the steer queued fine,
but neither delivery artifact is observable in this process, so
confirmation will never upgrade past queued. Everything still works; you
just won't hear "landed."

**Plugin updated but behavior didn't change** — the gateway is still
running the old code. Restart it (see Upgrade).

## Dashboard routes (reference)

Four routes, mounted at `/api/plugins/hermes-talk/`, every one gated by
the same auth check by construction (a guard-coverage test fails the suite
if a new route ships ungated):

| Route | What it does |
|---|---|
| `GET /status` | Auth lane, model, voice list, plugin version, and the live `agentLoop` lane tile. The page's first call — and deliberately the one that pays for the cold api-server probe. |
| `POST /session` | Mints one ephemeral Realtime session. The raw key/OAuth token never leaves the server process — the browser only ever sees the ephemeral secret. 503 = no credential; 502 = wire error. |
| `POST /tool` | Relays one model function call into the tool surface. Unknown tool = 400 (client bug); a known tool that fails = 200 with speakable failure text. |
| `GET /runs` | Recent background runs, history included, so a run from a previous process surfaces as `lost` rather than vanishing. |

One honest caveat: the dashboard's backend runs in the web-server process,
which has no attached plugin context — agent-loop-only capabilities
degrade to their announced fallbacks there, exactly as `talk_status`
reports.
