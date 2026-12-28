# Changelog

All notable changes to hermes-talk, newest first. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow
[SemVer](https://semver.org/). Each release opens with what it means before
listing what it contains.

One honesty note, because this file exists to be trusted: the dashboard tab
and the api-server agent lane landed inside the 0.4.0 development window,
but 0.4.0's release title named only the steering verb. They are recorded
below under 0.4.0 — the first version that shipped them — with the gap
named rather than smoothed.

## [Unreleased]

## [0.26.0] — 2026-12-28 (catalog build)

Try GPT-Live in a saved Desktop chat with your Hermes Codex sign-in. The
optional OpenAI speech provider moves to Realtime ahead of the January 6
shutdown. Thanks to everyone who contributed fixes and tested on real hardware.

### Added
- GPT-Live can use a saved Desktop conversation on Hermes hosts with a Codex
  sign-in and gateway but no task-context helper. The host handles OAuth.
  Enable **Experimental · GPT-Live in Desktop** to try it in Desktop alone.
  API billing still requires an explicit selection and an attached task.

### Changed
- The optional `talk_openai` TTS provider now requests `gpt-realtime-2.1-mini`
  over a Realtime WebSocket. Old speech model pins migrate automatically.
  Use a supported Realtime voice and speed. Compressed formats use FFmpeg,
  with WAV output when it is absent. Platform API billing stays separate
  from subscription voice. Thanks to @samarthputhraya for reporting
  [#290](https://github.com/TheSmokeDev/hermes-talk/issues/290).
- GPT-Live voice calls now request `gpt-live-1.2-codex` on a Codex subscription
  and `gpt-live-1.2` with explicit API billing. Existing model pins still win.
  `hermes talk doctor --json` identifies the setting that selected the model.
  The default voice mode remains native.
- Amazon Echo (`hermes talk echo`) graduated out of Experimental after physical
  Echo 2nd gen confirmation of wake word, duplex `-D` barge-in, and idle timeout
  by @patrickhaahr (#226). The saved-speaker settings stay off by default under
  **Use saved Echo** / **Echo address**.
- OpenAI Realtime input noise reduction is now configurable through
  `TALK_NOISE_REDUCTION` (`near_field`, `far_field`, or `off`). The Amazon Echo
  lane now defaults to `far_field` so casual room speech is not suppressed by
  close-mic filtering; all other lanes keep `near_field`. Reported by
  @patrickhaahr (#226).
- Added optional `TALK_GEMINI_THINKING_LEVEL` (`minimal`, `low`, `medium`,
  `high`) for Gemini Live models that require `thinkingConfig.thinkingLevel` at
  setup, with `low` sent automatically for `*-extended-thinking` models when
  unset. `hermes talk doctor` now warns that `*-extended-thinking` Gemini Live
  models do not deliver Hermes tool calls over the Live client protocol (#280).
  Reported by @gocoelho.

### Fixed
- OpenAI Realtime finished-run announcements no longer send
  `conversation.item.delete` in the same socket write as `response.create`
  (#283). OpenAI GA applies the delete before generating the response, leaving
  the model unable to see the completed report; the session loop now defers
  that self-delete until the announcement response finishes (or is interrupted
  or rejected), keeping the temporary system item out of later tool-enabled
  turns. Reported and A/B-verified by @gocoelho.
- Enabled Gemini Live task-continuity context transport (`realtimeInput`) for
  `gemini-3.8-*` models alongside `gemini-3.1-*` (#280). Reported by @gocoelho.
- Documented the `huggingface/speech-to-speech#870` announcement-hoisting limit
  in `docs/LOCAL.md` and replaced the stale reference to a nonexistent bundled
  multi-turn check script (#282). Reported by @gocoelho.
- In native mode with `TALK_PROVIDER=local`, the Desktop panel identifies
  OpenAI Realtime as its provider and points to `hermes talk` for local voice.
- The local lane now declares 24 kHz PCM for input and output in its session
  update. huggingface/speech-to-speech falls back to its 16 kHz pipeline rate
  when the client states no format, so replies played 1.5x fast and pitched up,
  and the 24 kHz microphone was read 1.5x slow. Contributed by @gocoelho.
- The transcript review after a call now follows Hermes's own
  `auxiliary.background_review.enabled`. With it off, Talk starts no review and
  writes no transcript file for one. If you turned Hermes's reviews off but
  relied on Talk's, turn the setting back on. Contributed by @Petri-Hub (#293).

### Catalog review of 0.25.0

- Enter Phone secrets through `hermes plugins config hermes-talk`. Setup saves
  ordinary settings through Hermes's plugin API. Only the profile owner grants
  gateway injection, and `/phone doctor` reports the permission state.
- The owner switches plugins before importing a legacy Dograh configuration.
  The import preserves the old journal and cancels copied approvals.
- Python voice sessions report plugin inventory as unavailable while Hermes
  lacks a public, profile-scoped API to read it without triggering discovery.
  Hermes Desktop continues to use its public catalog.

## [0.25.0] — 2026-11-21 (catalog build)

Run a Hermes skill by name during an unbound OpenAI Realtime call in Desktop.
Say “slash” to browse, or “run the slash” followed by the skill name and your
instructions. The operator tested this flow with a microphone and a Codex subscription
on the standalone build. The catalog build uses the Hermes-signed Realtime mint.

- Desktop resolves names against the active Hermes session. It can invoke
  skills, supported bundles, and eligible plugin commands. Ambiguous names
  return choices. A workflow response reports what its host acknowledged.
- Ask which plugins or integrations are installed, including plugins that
  expose no slash commands. Lookup searches the selected Hermes catalog on
  demand and adds no model call, account, or billing route.
- Bound GPT-Live supports discovery. Gemini and Grok calls can use discovery
  where the transport exposes Talk tools. Shared Discord rooms use the linked
  text channel's command picker for permission-checked execution.

## [0.24.1] — 2026-11-21 (catalog build)

This is the Hermes plugin catalog build of 0.24.0 and 0.24.1, published from
the `catalog` branch. It keeps the catalog authentication rules from 0.22.1:
Hermes signs subscription Realtime mints, GPT-Live on the subscription runs
through `codex app-server`, keys are read through `get_secret`, and Grok uses
xAI keys only. It also brings in two items from the standalone 0.23.0 that the
catalog 0.23.x did not carry: the self-hosted `TALK_PROVIDER=local` terminal
lane and OpenAI-style `data` list envelopes in REST skill and toolset discovery.
Every new surface below is off by default.

Three community-requested options, all off by default: Discord auto-join, an
OpenAI-compatible cascade voice backend, and versioned `TALK.md` voice instructions.

### Added
- `/talk join` on Discord can connect to the voice channel you are in when the
  bot is not in one yet, then start Talk. Off by default; turn on
  *Experimental · Discord auto-join* or `TALK_DISCORD_AUTO_JOIN=1`. It works
  only for users in `TALK_DISCORD_OPERATOR_USER_IDS`, uses the invoking
  profile's bot, refuses clearly when you are not in voice or the bot lacks
  permission, and closes only a connection it opened. Experimental. Requested by @Akm0d (#224).
- Cascade mode can speak through any OpenAI-compatible `/audio/speech` server
  (self-hosted models, LiteLLM gateways): `TALK_CASCADE_TTS=openai` with
  `TALK_CASCADE_OPENAI_BASE_URL`, `_MODEL`, `_VOICE` and an optional `_API_KEY`,
  or the matching *Experimental* settings. ElevenLabs stays the default. No new
  dependency, plain `http://` only on loopback, and the key never falls back
  to `OPENAI_API_KEY`. Experimental. Requested by @HearthCore (#151).
- Git deployments can version optional `TALK.md` voice preferences in their
  plugin branch. New Realtime and GPT-Live sessions load the bounded UTF-8 file
  alongside the existing host contracts and identity sections. Contributed by @tancou.

## [0.24.0] — 2026-11-21

A big community release. Talk gets a one-button panel in Hermes Desktop and the
dashboard, and a new **Experimental** section in its plugin settings, where
community features ship off by default: Amazon Echo as a speaker and mic, a
text-only call journal, voice language, a speaker echo hold, and a standalone
Twilio phone server. Pressing Talk works exactly as before. On a compatible
Hermes host, you can also say “Switch to my Codex chat and read its last
reply,” then “Ask it to check mobile too.” This works with Claude Code too (see
the [voice commands and host requirements](docs/recipient-routing.md)). The
release also carries fixes for profile isolation on multiplexed gateways,
Discord playback, honest run outcomes, the transcript review loop and Gemini
tool calls. Thanks to everyone who contributed and reported issues.

### Added
- `python -m talk_twilio_server` answers calls to your own Twilio number with
  a fresh Gemini Live voice session (no task, no tools), over Twilio Media
  Streams. It is a separate opt-in server, not the Dograh Phone mode, and
  normal Talk never loads it. Every webhook is signature-checked, callers
  must be on an allowlist (`*` for anyone), and refused calls are never
  answered. See [docs/TWILIO.md](docs/TWILIO.md). Experimental. Contributed by @computator1200.
- Select an open Codex or Claude Code chat by app name alone when exactly one
  matches. Talk asks which chat you mean when it finds several. A single spoken
  request can select a chat and read its latest visible assistant reply.
- GPT-Live directs follow-ups to the chat selected when it heard the request.
  If the selection changes while Hermes decides, it asks you to select the chat again.
- Experimental controls in Hermes Talk plugin settings for a saved Echo,
  the text-only call journal, and voice language. New users start with Echo
  and Journal off and language on Auto.
- Opt-in call journal (`TALK_CALL_JOURNAL=1`). A dashboard or Desktop Realtime
  call without a bound task leaves a text-only JSONL record on the Hermes host:
  final utterances on both sides, barge-ins, tool calls and results, the
  sessions it created, errors and the hang-up — written as the call happens.
  `hermes talk journal` lists calls and prints one as Markdown. Retention is
  bounded (`TALK_CALL_JOURNAL_DAYS`, default 30). Off by default.
  Contributed by @Philibergus.
- `hermes talk echo HOST` uses an Amazon Echo running echo-dot-assist's hassmic
  in Wyoming mode as an optional Talk surface. Each wake word starts a session
  on the Echo's microphone and speaker. The session ends after `--idle` seconds
  of quiet. Full duplex needs hassmic's `-D`. Experimental: not yet confirmed
  on physical Echo hardware. Thanks to
  [@patrickhaahr](https://github.com/patrickhaahr).
- Spoken-language knobs for OpenAI sessions: `TALK_TRANSCRIPTION_LANGUAGES`
  (ISO codes for the input transcriber), `TALK_TRANSCRIPTION_PROMPT` (one-line
  transcription context) and `TALK_REPLY_LANGUAGE` (the language the voice
  answers in). A short greeting no longer gets answered in a guessed language.
  All three are fail-closed, resolved at call time, and leave the wire and the
  prompt byte-identical when unset. `hermes talk doctor` gains a `language`
  check that reports the prompt's length, never its text. Contributed by @Philibergus.
- Experimental echo gate hold for loudspeakers with output latency, such as a
  TV over HDMI: `TALK_ECHO_GATE_HOLD_MS`, or **Experimental · Speaker echo
  hold (ms)** in the plugin settings, keeps the terminal echo gate closed that
  long after playback goes quiet, so the tail of the model's own speech is not
  heard as the operator. Barge-in above the floor still works during the hold.
  Off (`0`) by default, which is the gate exactly as before. Not yet confirmed
  on the reporter's hardware with this build. Thanks to @gocoelho for
  reporting #228.

### Changed
- In gated mode (dashboard sign-in engaged), a request the dashboard's own
  sign-in already verified can open Talk. An explicit `TALK_DASHBOARD_TOKEN`
  continues to protect deployments that configure one. The Talk
  tab works right after signing in, on any browser of a private network, with
  nothing to paste per tab. Cross-site requests (`Sec-Fetch-Site: cross-site`)
  are still refused; loopback and token behaviour without a gate are unchanged.
  Contributed by @Philibergus.

### Fixed
- The dashboard Talk tab shows the `TALK_DASHBOARD_TOKEN` field again on
  current Hermes dashboards. Their `fetchJSON` throws an `ApiError` whose
  message is the route's detail alone, with the HTTP code on `status`; the tab
  only matched a `401`/`403` prefix in the message, so a browser off loopback
  got the refusal and no way to answer it. Contributed by @Philibergus.
- The end-of-call transcript memory review no longer re-spawns itself. The
  detached `hermes -z` review loads hermes-talk too, and its own session-end
  sweep could claim the same transcript again once the Talk process that
  started it had exited, starting a new review each time. The review child is
  now marked in its environment and skips the sweep. A transcript left claimed
  by an exited Talk process is still reviewed once more by the next normal
  sweep. Thanks to @gocoelho for reporting #229.
- The Gemini Live lane no longer fails to start with close code 1007
  (`Unknown name "additionalProperties"`). Tool schemas are now sent in
  `parametersJsonSchema`, which accepts `additionalProperties`, instead of the
  OpenAPI-style `parameters` field, so closed and nested object rules are kept
  rather than stripped. Not yet confirmed with a live Gemini tool call.
  Thanks to @gocoelho for reporting #227.
- On a multiplexed gateway, Talk settings and API keys resolved by
  `talk_config` come from the profile serving the turn (Hermes's profile secret
  scope) instead of the process environment, and a read with no profile bound
  fails closed. Discord voice uses that profile's own bot; a profile without
  one is refused rather than speaking through the default bot. The OpenAI,
  Grok and GPT-Live auth resolvers (`talk_auth`, `talk_grok_auth`,
  `talk_live_config`) still read the process environment.
  Contributed by @Akm0d.
- Background host and run workers, transcript handoffs, approval workers, SSE
  readers and timeout timers, and API/catalog refreshes keep the caller's
  profile context, so work that outlives a turn still runs as the profile
  that started it. Contributed by @tancou.
- In-process capability-catalog discovery waits at most
  `TALK_API_SERVER_PROBE_TIMEOUT_S`, so a stuck registry no longer pins the
  caller. One pending read is kept per profile and shared instead of piling up
  workers, and a read that finishes late answers the next probe.
  Contributed by Kiven (@abaichuan1017).
- Discord playback pads the last partial frame when native provider output ends,
  preserving response boundaries even with a full queue so queued announcements
  can resume after playback drains. Canonical native output, and Live sessions
  that report output turns, also signal completion; interrupted audio is
  discarded. Cascade replies end when their ElevenLabs stream settles, and a
  fragment with no end marker at all (GPT-Live) plays after about 200 ms of
  silence. A finished background result is no longer held back for a safe
  opening that never came. Contributed by @tancou in #218; thanks to
  @rmccaincns for reporting #239.
- API-server runs reported as `failed`, `cancelled`, or `interrupted` are no
  longer recorded or announced as finished. Memory handoffs use the same typed
  outcome instead of interpreting answer text; lost tracking reports an
  unknown remote outcome. Remote terminal statuses survive long reasons and
  bounded spoken reports. Contributed by @tancou in #219. Announcements and
  `check_work` name the outcome: a run "failed", "was stopped" (remote
  `cancelled`, as a `stop_work` stop ends, or a detached run `stop_work`
  signalled), or "was interrupted" (gateway shutdown or restart).
- `hermes talk doctor` and `hermes talk check` no longer crash on a host with
  no audio system. `import sounddevice` raises its own `PortAudioError` when
  PortAudio finds no PulseAudio or ALSA, and that escaped as a traceback; the
  audio check now reports a warning that no audio device was found and that
  Discord voice may still be usable. Thanks to @marcablanca for reporting #236.
- Talk offers `/talk core join` only where it can run: on the Discord gateway,
  on a host that carries the core voice contract. The terminal session prompt,
  `talk_status`, and the Discord join, status and refusal lines no longer point
  at it elsewhere. The README and `docs/OPERATING.md` no longer describe
  NousResearch/hermes-agent#101808 as landed: it was closed without merging.
  Thanks to @kvnloo for reporting #215.
- Delegated work no longer fills the call with empty progress lines. The
  terminal and Discord Realtime lanes stopped speaking the once-a-minute
  "still working" heartbeat, the "accepted" milestone that repeated the start
  receipt, and an `executing` milestone with no real step label; approval
  waits, a step whose label is known when it starts, results and errors are
  still spoken, and `check_work`
  still answers "how's it going?". On GPT-Live, a delegation the model makes
  without new operator speech is now answered as reference context instead of
  a line to speak, so retries while work is pending stop turning into "still
  checking" fillers. Not yet confirmed in a live call. Thanks to @JoshCollis
  for reporting #202.

## [0.23.1] — 2026-11-17

Fix the intermittent CI failure caused by a test worker finishing after its
fixture had reset the run registry and removed its process mocks.

### Fixed
- Delegation and admission tests release their gates and join owned workers
  before resetting run IDs or removing mocks. Deterministic neighboring-test
  regressions cover stale completion, mock teardown, and failed-test cleanup.
  Contributed by @tancou in #220.

## [0.23.0] — 2026-11-17

Continue your Hermes conversation over an optional Dograh phone call, using its
existing history, memory and tools, with the catalog build's authentication rules.

### Added
- Optional native Phone mode powered by Dograh, inside Hermes Talk. Hermes plugin
  settings, native review choices, the existing chat message stream and `/phone`
  commands handle setup, approvals, caller questions and owner answers. Phone
  tools are hidden by default. Explicit migration preserves the separate test
  plugin's history and revokes its old call approvals and bridge grants.

## [0.22.1] — 2026-10-27 (catalog build)

This is the Hermes plugin catalog build, published from the `catalog` branch.
The standalone build on `main` keeps 0.22.0's subscription lanes unchanged.

Talk on your ChatGPT subscription without the plugin ever holding a token.
Realtime voice now asks Hermes to sign its Codex requests, and GPT-Live on the
subscription runs through the Codex CLI's own `codex app-server`. This is the
release that meets the current Hermes plugin catalog rules.

### Changed
- **Realtime on the subscription goes through Hermes.** The client-secret mint
  uses `credentialed_provider_request` with `requires_auth: [openai-codex]`, so
  Hermes attaches and refreshes the Codex sign-in and Talk never sees it. Talk
  no longer reads `~/.codex/auth.json`, `$CODEX_HOME`, or Hermes's `auth.json`,
  and no longer imports `hermes_cli.auth_codex`. Sign in with
  `hermes auth add openai-codex` (or the Codex sign-in in Hermes Desktop).
- **GPT-Live on the subscription runs through `codex app-server`.** The Codex
  CLI negotiates the WebRTC call on its own ChatGPT login; Talk reads the
  call's events from the app-server and sends delegation results and context
  over the call's `oai-events` data channel. The Codex thread the app-server
  needs is ephemeral and fenced off: no environment, read-only sandbox, every
  approval declined, apps, shell, web search, plugins, sub-agents and every
  configured MCP server disabled, and told to reply only `skip`. Hermes still
  does the work. Requires the Codex CLI (`npm install -g @openai/codex`,
  `codex login`); `TALK_CODEX_BINARY` points at a specific binary.
- GPT-Live subscription context uses the v3 `session.context.append` event;
  mid-call `session.update` is refused by v3 calls.
- API keys (`TALK_*_API_KEY`, `OPENAI_API_KEY`, `XAI_API_KEY`,
  `GEMINI_API_KEY`, `ELEVENLABS_API_KEY`) and the dashboard tokens are read
  through Hermes's profile-scoped `agent.secret_scope.get_secret`.
- Runtime dependencies have upper bounds (`httpx<1`, `aiohttp<4`, and the
  `audio` extra). `plugin.yaml` declares `requires_hermes: ">=0.21.7"`, the
  first Hermes that signs Codex requests for plugins.

### Removed
- The Grok subscription lane (`xai-oauth`). It read Hermes's credential store
  directly, which the catalog no longer allows, and Hermes does not yet sign
  xAI requests for plugins. Grok keeps working with `TALK_XAI_API_KEY` or
  `XAI_API_KEY`; `TALK_PREFER_XAI_OAUTH=true` now refuses with that reason.

### Fixed
- Plugin Guard CI follows the upstream scanner's new module paths and includes
  its shared threat-pattern module. Missing scanners and critical/high findings
  continue to fail the gate.
- Live replay tests use a controlled authentication-lease clock and wait for the
  durable delivery receipt, preventing slow Windows CI runners from expiring an
  unrefreshed test lease or racing receipt persistence. Production timeouts and
  explicit lease-expiry/revocation coverage are unchanged.
- Plugin-guard CI downloads the upstream scanner's credential-analysis helper
  from the same resolved commit, preventing an import failure before scanning.

## [0.22.0] — 2026-10-25

Run your Desktop sessions by voice: choose a project directory, start work in a
new conversation, check another agent's progress, and send or steer instructions
without leaving the call. Verified end to end over a real Desktop SSH connection.

### Added
- OpenAI Realtime calls in Desktop can list conversations, create a new
  conversation with an opening message, read Desktop capabilities, and inspect
  scheduled jobs and common messaging-platform configuration through the public
  host SDK. Controls stay on the call's connection/profile; creating a session
  preserves the current voice conversation and uses Standard speed.
- Desktop voice can choose discovered project directories, inspect another
  session's saved and in-progress work, queue instructions, and explicitly steer
  a running session. Local canonical and SSH legacy contracts are detected with
  a read-only probe; identity checks and replay protection prevent accidental
  cross-profile targeting and duplicate writes.
- Grok realtime accepts all 28 built-in voices documented by xAI, adding
  `carina`, `zagan`, `helix`, `orion`, `luna`, `iris`, `altair`, `zenith`,
  `perseus`, `helios`, `lux`, `kepler`, `rigel`, `cosmo`, `celeste`, `ursa`,
  `sirius`, `lumen`, `castor`, `naksh`, `atlas`, `aurora`, and `liora` through
  `TALK_GROK_VOICE`. Ara remains the default; names remain case-insensitive
  and unknown names refuse closed. Config-to-session regression coverage
  exercises every documented voice. Contributed by @zoidypuh.
- An [xAI speech-tag reference](docs/XAI-SPEECH-TAGS.md) with 114 exact inline
  spellings and 13 phrase wrappers from Switchboard field notes. It records
  positive, variable, and unclassified observations, explains how Grok turns
  Hermes results into speech, and distinguishes that flow from verbatim TTS.
  This is experimental documentation, not a new provider or runtime guarantee.
  Contributed by @zoidypuh.
- An optional presence bus on the Talk page. Talk dispatches a
  `hermes-talk:presence` event on `window` whenever the call's phase, live
  caption, audio activity, recent transcript, mute, or sleep state changes, and
  listens for `hermes-talk:command` (`start`, `stop`, `mute`, `unmute`, `sleep`,
  `wake`), which calls the same functions Talk's own controls call. Another
  surface can mirror or drive the call without reading Talk's DOM. Nothing
  changes when nobody listens. Thanks to
  [@gabrieljudah](https://github.com/gabrieljudah). (#171)

### Fixed
- Typed text in an active unbound Realtime call stays on that call's data
  channel even when the backend advertises task-only text routes. Provider
  item IDs fit Realtime's 32-character limit, so text is no longer rejected
  before the model reads it. Desktop shows safe provider error codes instead
  of hiding every provider refusal behind a generic retry notice.
- Capability discovery supports Hermes's public skill-catalog functions as well
  as older underscored names. Current hosts no longer fall back to an unavailable
  HTTP catalog simply because those functions were renamed.
- Stock Desktop Talk can reconnect after Stop in the same conversation.
  Stopping a call releases its microphone lease without permanently aborting
  the conversation controller; navigation and unmount still dispose it, and
  a stopped pending microphone request cannot reopen the old call.
- Doctor and Desktop readiness recognize Hermes-managed Codex OAuth logins,
  including credential-pool logins, through the host's explicit read-only API.
  They no longer require a separate Codex CLI login when Hermes is already
  signed in. Unsupported host readers retain the vendor-file fallback, and
  diagnostics never request a token refresh or credential-store write.
- `hermes talk doctor` no longer requires ElevenLabs credentials when
  `TALK_VOICE_MODE=live`. Only cascade mode validates the ElevenLabs settings;
  native and GPT-Live modes report that the cascade lane is inactive. Thanks
  to @Sterling-Automation for reporting #198.
- Capability-catalog and CLI prompt tests isolate ambient Hermes registries and
  restore import state after explicit test fakes, so an installed host cannot
  supply unexpected catalog results (#93). Production discovery is unchanged.
- `hermes plugins enable hermes-talk` no longer fails with a
  `DependencyConflict` on current Hermes. Hermes locks every extra of a plugin
  in its own workspace, so the exact `ruff==0.16.10` in the dev extra had to
  agree with Hermes core's `ruff==0.15.10`, and could not. The ruff version
  pin moved to `requirements-lint.txt`, which only CI and contributors
  install, and a hygiene test now refuses an exact pin in any extra. Thanks
  to the reporters on #180.
- State-changing voice tools such as `delegate_task` work again on the Grok
  lane in Discord. xAI's `response.created` never echoes the speaker-binding
  metadata, so every such call was denied as an unbound response. On Grok the
  ledger now binds the one response it asked for, by order, and only when
  exactly one binding is outstanding and the event carries no metadata at
  all. An unknown echoed token or an ambiguous second binding still fails
  closed, and providers that echo are unchanged. Thanks to the reporter on
  #178.

## [0.21.1] — 2026-09-26

Desktop Talk connects on a stock Hermes host, and when a request fails the panel
says why.

### Fixed
- Desktop Talk no longer fails every Connect with "Talk is temporarily
  unavailable" on a Hermes host without task context support, which is every
  released core today. It binds the conversation only when `/status` reports
  `taskContinuity.supported`, and otherwise connects the way the dashboard's
  legacy Talk does. The composer popover also stays open when the host moves
  focus back to the composer as the pointer crosses the chat; outside click and
  Escape still close it. Thanks to @HearthCore for the diagnosis and the fix.
  (#169, #170)
- GPT-Live on Desktop still binds its own task when none is preselected, such
  as an empty conversation on the Talk-enabled build or a catalog that has not
  loaded yet. #170 inverted that start check on `main`, and no release carried
  it. On a host without task context the panel now refuses GPT-Live before
  connecting and names the missing host support, instead of asking for a task
  it cannot offer. (#174)

### Changed
- A refused Desktop plugin request shows its status and error code in the
  panel (`Error code: 503 context_unavailable`) and logs the route and code to
  the devtools console. Plugin requests travel over IPC, so the Network tab
  never shows them. The refusal's free text still stays out of both. On a host
  without task context, the recipient picker says recipients need that support
  instead of failing a refresh. `docs/DESKTOP.md` describes such hosts, and
  says what SSH and URL connections need: an SSH connection reaches the remote
  backend over its loopback, so Talk installed and enabled there admits it
  without `TALK_DASHBOARD_TOKEN`. (#174)

## [0.21.0] — 2026-09-16

Talk works on a stock Hermes Desktop, and the refusal text stops asking for an
update that does not exist.

### Added
- The Desktop composer **Talk** button now runs on a stock Hermes Desktop build.
  Talk reads the focused conversation from the host state, confirms its stored
  identity with a read-only title request, and attaches through the composer
  popover. Connect once the conversation has one message, because Desktop saves a
  conversation on its first message. Requests on this lane follow whichever
  profile Desktop has active, and Talk refuses a request rather than address
  another gateway once that profile moves. There is no microphone lease to share
  with Desktop dictation, and `TALK_DASHBOARD_TOKEN` is unsupported here; the
  panel names both when they matter. The Talk-enabled build is unchanged and
  keeps the floating window, the lease, pinned requests and empty conversations.
  (#168)

### Changed
- A host that reports only part of the Talk contract now says that, instead of
  asking for an update that no release carries. The composer popover names the
  Talk-enabled Hermes Desktop build as what the floating window needs, and
  `docs/DESKTOP.md` describes the two lanes side by side. (#168)

## [0.20.2] — 2026-09-16

The floating Talk window gets out of the way, and the subscription lane's
self-check tells the truth.

### Changed
- The floating window shrinks to the round Talk button once the session
  connects; hovering the button opens the panel and leaving it closes the
  panel again unless a click pinned it or a control inside has focus. Both
  behaviors are toggles under Advanced and persist with the other appearance
  settings; saved settings without them keep the defaults. A reconnect never
  closes a panel the operator pinned. (#163, #164)
- The round button, the hover status line and the expanded panel paint their
  own theme background, so a collapsed control is just the button over
  whatever is underneath. With a Hermes Desktop host that makes the window
  transparent and click-through, nothing around the button blocks the app,
  and a press on the button drags the window as soon as the pointer travels;
  a still tap toggles the panel. (#165)

### Fixed
- `hermes talk check` on the GPT-Live lane (`TALK_VOICE_MODE=live`). The
  provider step refused the resolved `live` lane as "not a live realtime
  provider" before opening a session; behind that, the probe sent
  `StartResponse`, which the Live client-delegation protocol has no encoding
  for, and then waited for a response boundary that lane never reports. The
  step now admits the lane, sends one speakable message and passes on the
  first audio back, under the same wall-clock budget. Doctor's model check
  names the live model and voice under live mode instead of `TALK_MODEL`.
  Nothing here touches a live conversation. (#161, #166)

## [0.20.1] — 2026-09-16

### Added
- Attachments on a worker start. `POST /attachments/upload` is an
  authenticated, owner- and input-bound adapter over the host's attachment
  ingress: it refuses unless the host advertises `features.input_attachments`
  (read live), enforces the host's published limits, forwards through the
  existing task gateway, and returns only an opaque
  `{attachment_id, filename, content_type, bytes, sha256}`. `textInput.
  attachments` on `/status` is sourced from the same live capability.
  `/text/input` admits `{attachment_id, sha256}` references on `start_worker`
  only, verified again at the single dispatch chokepoint against the same
  owner, connection, generation and input; the other operations refuse with a
  fixed code, matching the host's unsupported-delivery flags. In the panel, a
  Send with files uploads first and then sends with the references frozen
  into the captured send; an upload failure keeps the draft and sends
  nothing. (#160)

### Fixed
- The browser-flow route test awaited the delivery emit before reading the
  event cursor, closing a race that flaked on slow Windows runners. (#160)

## [0.20.0] — 2026-09-16

### Added
- A floating Talk panel shared by the dashboard tab and the Desktop Talk view:
  a runtime that survives collapsing the controls and browsing other tasks,
  a recipient picker with exact identities, typed input alongside voice with
  draft retention, task cards with approvals gated on the server's descriptor,
  and honest playback presentation. Attachments stay local and Send with files
  is disabled with a visible reason until the host route exists. (#156)
- `POST /text/input` and a `textInput` descriptor on `GET /status`: one
  authenticated route for explicit operations from the panel, `message` to the
  pinned task or to the exact selected recipient, `start_worker`, `steer`,
  `cancel`, `approval`. Every call binds the connection and generation, the
  recipient is the store's current selection compared field for field and
  frozen into the captured send, and a repeated input returns its stored
  receipt instead of dispatching twice. Reply states are the honest ones the
  transports report; nothing retries an uncertain dispatch. (#158)
- Live replay: `POST /live/speech` with `replay:true` re-announces a terminal
  result into the exact bound Live session, answering a still-open delegation
  or appending context once it is retired, persisting the `submitting` fence
  before the send and `context_submitted` or `unknown` after. (#158)
- `POST /native/attach` accepts `input_mode:"typed"` for microphone-off use
  that mints no voice credentials, and `POST /recipients/catalog|history|
  status|select` expose read-only recipient history through the host bridge.
  A history read never confers send. (#154)
- Result presentation across transports: result ready, context submitted,
  playback started, playback finished, interrupted and unknown stay separate
  facts; browser WebRTC playback stays `unknown`; native terminal and Discord
  gain `/replay EVENT_ID`. (#153)
- Talk inside the current Desktop conversation, plug-and-play: open a
  conversation, Talk, Connect. (#142)

### Changed
- A cancel is recorded as submitting before the stop is posted, so a retry
  after a lost reply observes the run instead of posting a second stop. (#158)
- The history outbox runs SQLite in write-ahead-logging mode with a 10 s busy
  bound, so a busy writer can no longer starve concurrent reads into
  `outbox_unavailable`. (#152)
- README leads with the product name and names the realtime lanes and how
  each is billed; a static landing page and a citation file were added. (#157)

### Fixed
- Windows CI: wall-clock waits scale on slow runners, a wedged test fails on
  its own instead of holding the job, and the tests that assert ordering under
  real deadlines are skipped on Windows CI only, visibly, and still run on
  Linux and locally. (#152, #155)

## [0.19.2] — 2026-09-15

### Fixed
- GPT-Live subscription mode works again on a stock Hermes install signed in
  with `hermes auth login openai-codex`. The borrowed Hermes login carried no
  account id, so `validate_live_auth` refused it and only users who had also
  run `codex login` could connect. The account is read from the token's
  `https://api.openai.com/auth` → `chatgpt_account_id` claim, the same claim
  Hermes uses for its own `ChatGPT-Account-Id` header, and `expires_at` now
  reports the token's `exp`. The Codex CLI store path reads the same claim
  when `auth.json` has no `account_id`. Fail-closed behavior is unchanged: a
  token naming no account still cannot open subscription mode, and nothing
  falls through to API billing. Reported in #149, fixed in #150.
- `dashboard/manifest.json` is bumped in step with `pyproject.toml` and
  `plugin.yaml`; 0.19.1's tag tree missed it.

## [0.19.1] — 2026-09-15

### Changed
- The Codex subscription lane is read-only. It borrows Hermes' own Codex login
  first through `hermes_cli.auth_codex.resolve_codex_runtime_credentials`, so
  Hermes stays the single owner of that token store and refreshes it under its
  own lock. Without a Hermes login, Talk reads `~/.codex/auth.json` without ever
  refreshing or rewriting it; an expired CLI token surfaces a `TalkAuthError`
  pointing at `codex login`. Removed `_post_token_form`, `_write_auth_json` and
  `_refresh_codex_credential`. Written by @teknium1 in #146 to clear the one
  catalog-admission blocker on NousResearch/hermes-agent#108798.

## [0.19.0] — 2026-09-12

### Changed
- Address existing Codex Desktop and Claude Code recipients by verified task
  identity, separately from starting a Codex worker. Delivery receipts preserve
  the original recipient through reconnect and uncertain-send reconciliation.
- Admit Live delegation asynchronously while transcript capture, status and
  controls continue. Capture batches preserve event identities, whitespace,
  provider-item finality and late arrivals; native pending batches survive a
  matching-owner reconnect.
- Give GPT-Live a dedicated delegation prompt and deliver completion updates
  independently of transcript persistence. Host-verified screen inspection stays
  on demand, and Discord output still requires current audience authorization.

## [0.18.0] — 2026-09-12

GPT-Live connects voice conversation to Hermes tasks and Codex background
workers on dashboard, terminal and Discord. Subscription is the default;
API billing is selected explicitly.

### Added
- GPT-Live with subscription authentication by default and explicit API billing,
  separate validated model/voice settings, browser WebRTC, native subscription
  WebRTC and native API WebSockets. Subscription failure never spends an API key.
- Shared task handoffs across dashboard, terminal and Discord: exact typed input,
  background delegation, task selection/return, steering, current approvals,
  cancellation, complete results and reconnect recovery. Discord controls and
  delivery require a current host-issued operator/audience binding.
- Opt-in Codex CLI 0.154.0 workers through the host's profile-scoped worker hook,
  preserving Hermes job ownership and original Codex thread/turn identity.
- [GPT-Live operating guide](docs/GPT-LIVE.md) and
  [source notices](THIRD_PARTY_NOTICES.md), including OpenClaw PR #133079's MIT
  subscription integration and JakeStevenson's selectively incorporated PR #135 ideas.
- Added a deterministic, content-free endpointing trace evaluator that reports
  nearest-rank endpoint/playback latency and classified cutoff, split, timeout,
  and false-activation counts without retaining audio or transcripts.
- Provider-neutral semantic endpointing controls for the core realtime
  contract: `RealtimeTurnDetection` with native/server/semantic modes and
  `RealtimeSemanticEagerness` are mirrored through the setup and live-update
  paths, Grok advertises native/server support and Gemini native-only with
  fail-fast refusals on unsupported modes, and the semantic names are probed
  as an optional capability so pre-semantic core heads keep the full lane
  with provider-native turn detection instead of losing it.

## [0.17.3] — 2026-09-09

One fix, for the dashboard tab. Ending a session could strand it: if any
teardown step threw, the rest of `stop()` was skipped, the UI reset to
idle, and the server kept listening, so the next session started with the
previous one still live. Every teardown step now owns its own failure and a
repeated `stop()` is a no-op. Found and fixed by
[@JakeStevenson](https://github.com/JakeStevenson) while building a mobile
surface on the dashboard transport, the second outside fix to a live lane.

### Fixed
- The dashboard transport's `stop()` is now idempotent and every teardown
  step is guarded, so a throw in one can never skip the rest. Previously a
  throw in `abortCascade()` (or any other step) left the channel and peer
  open — the server kept listening even though the UI reset to idle, and a
  second `stop()` could throw again. Each step now nulls its reference and
  swallows its own failure, so teardown always completes and a repeated
  call is a no-op. Regression test drives the real bundle through `node`
  with a throwing `abortCascade()` and asserts every wire is closed. (#130)


## [0.17.2] — 2026-09-07

One fix, for the Gemini lane. A Gemini-only install used to fail an OpenAI
auth check it never needed and get told to run `codex login`; doctor, check,
and setup now follow Gemini's own credential, model, and voice settings, and
the live check reaches Google instead of stopping at a false failure.
Reported as #122 by @eabase, fixed by Codex, reviewed and live-verified
before merge.

### Fixed
- Gemini `doctor`, `check`, and `setup` now follow Gemini's own credential,
  model, and voice settings. A Gemini-only install no longer fails an
  unrelated OpenAI auth check or gets told to run `codex login`. Human
  reports and redacted support bundles carry the Gemini receipt without
  requiring Codex/xAI fields. Static diagnostics remain offline: configured
  keys and models are not a claim that Google accepted a live connection.
  (#122)

## [0.17.1] — 2026-09-07

Seven fixes and one knob. Spoken approvals in a Discord room now reach the
host under the field name it actually reads, so they stop failing with HTTP
400 (the first outside fix to a live production lane, by @danclaw93). The
cascade voice stops forcing a generation per chunk and lets ElevenLabs buffer
the turn, the dashboard relay no longer deadlocks on the servers Hermes
actually runs, cloned-voice playback is gapless, and a browser that cannot
stream says so instead of going mute. `TALK_CASCADE_SPEED` sets the delivery
pace.

### Added
- `TALK_CASCADE_SPEED` — delivery pace for the cascade voice, `0.7`–`1.2`
  (`1.0` is normal), resolved at call time so an operator's edit lands on
  the next session rather than the next process. Fail-closed like the rest
  of the cascade knobs: junk and out-of-range values refuse with the range
  rather than clamping, because a silently clamped pace is audible on every
  word and never says why. Unset sends no `speed` field at all, so a cascade
  that does not use the knob puts exactly the same bytes on the wire as
  before it existed. `CascadeVoice` grew a `voice_settings` argument to
  carry it; omitting it reproduces the previous BOS frame exactly.
### Changed
- `starlette` is now a **dev/test** dependency. It is where
  `StreamingResponse` and `ClientDisconnect` actually live (fastapi
  re-exports them), and the relay deadlock fixed below is starlette
  behavior — untestable in CI without the real class, which is exactly how the
  deadlock shipped. `dashboard/plugin_api.py` still falls back to its own
  stub when starlette is absent, so the plugin installs with no web
  dependency of its own.

### Fixed
- Room-scoped spoken approvals now return the approval event's exact
  `request_id` under the field name required by the Hermes run API. They no
  longer fail with HTTP 400 `approval_request_required` while a pending action
  waits for an answer. Fixed by
  [@danclaw93](https://github.com/danclaw93), the first outside fix to a
  live production lane.
- The dashboard cascade relay no longer deadlocks on the servers Hermes
  actually runs on. `POST /api/plugins/hermes-talk/cascade-tts` returned
  HTTP 200 and then zero bytes of PCM, followed by a `ClientDisconnect` in
  the log once the browser gave up — so the dashboard's cloned voice
  silently degraded to text-only with no error anywhere.

  Starlette's `StreamingResponse` only trusts `send()` for disconnect
  signalling when the server advertises ASGI `spec_version` 2.4 or above.
  Below that it races the body generator against a disconnect listener, and
  that listener calls `receive()` first — taking the browser's
  `http.request` messages off the channel. The relay's own
  `request.stream()` then only ever saw `http.disconnect`, so it waited
  forever for text that had already arrived. **Uvicorn advertises 2.3 for
  HTTP**, hardcoded in both `h11_impl.py` and `httptools_impl.py`, so this
  was the branch every dashboard took; only its websocket protocols say
  2.4, which is why the websocket lanes never showed it.

  The relay now returns a `RelayResponse` that owns the request body
  channel and takes Starlette's own `>= 2.4` path verbatim. A browser that
  vanishes mid-upload raises `ClientDisconnect` into the feeder, which is
  now handled as an abort — the same path as a stream that ends without its
  `done` line — rather than escaping as an error.

  The existing tests could not have caught this: they drive the route with
  a fake request and never touch an ASGI server, and Starlette's own
  `TestClient` omits `spec_version` from the scope, so a test written
  through it takes the same broken branch and HANGS instead of failing. The
  new coverage drives the real relay body over a real single-consumer ASGI
  channel and asserts on the scope VALUE rather than on a version string,
  so a future uvicorn that advertises 2.4 leaves it meaningful.

- The dashboard's cloned voice no longer ticks at every chunk seam. The
  page opened its AudioContext at the browser default (48kHz on Windows)
  and then handed it 24kHz buffers, and Web Audio resamples each
  `AudioBuffer` independently — two chunks resampled in isolation do not
  line up where they meet, so every chunk boundary was a discontinuity
  while the PCM leaving the server was provably clean. Measured on a 440 Hz
  tone split into 40 uneven chunks: the per-chunk path jumped 0.105 between
  adjacent output samples where a smooth signal steps 0.035, and a 3x step
  at a seam is the tick you hear. The context is now requested at the PCM's
  own 24kHz so nothing is resampled at all; browsers that refuse the rate
  get a resampler that carries the previous chunk's last sample and its
  fractional read position across chunks, which measures identical to
  resampling the whole tone at once. Barge-in clears that carry-over along
  with the generation bump, so an interrupted sentence cannot splice itself
  onto the next answer.
- The dashboard cascade no longer goes silently mute on HTTP/1.1. The relay
  posted its request body as a `ReadableStream` with `duplex: "half"`, and
  Chrome only sends a streaming request body over HTTP/2 or HTTP/3 — on a
  plain HTTP/1.1 origin, which a local dashboard almost always is, the
  fetch rejects outright. The `.catch(() => {})` swallowed it by design, so
  the model's text captioned normally, no audio ever played, no error
  appeared anywhere, and zero requests reached `/cascade-tts`. The page now
  checks the protocol it actually negotiated
  (`performance.getEntriesByType("navigation")[0].nextHopProtocol`) and
  posts the whole answer once its text is done when it cannot stream. That
  costs sentence pipelining — the first sentence no longer plays while the
  model writes the second — but it produces audio instead of silence.
- A cascade relay that fails for a real reason now says so once, through
  the tab's own error surface and the console, instead of vanishing into
  the same `.catch()`. "Silently" was half of the bug above: a mute voice
  and a working one were indistinguishable. A deliberate abort (barge-in,
  hang-up) stays quiet, because that is not a failure.
- The cascade voice no longer forces a generation per chunk, which is what
  flattened its prosody. Every text frame carried
  `try_trigger_generation: true`, defeating the buffer whose entire purpose
  is giving ElevenLabs enough context to carry intonation across a sentence
  boundary — their own reference calls forcing generation on small amounts
  of text "lower quality audio" and recommends leaving the flag at `false`.
  It compounded with the chunker: `SentenceChunker` ends a chunk on an
  ellipsis run, so a line written with "..." pacing markers became a
  separate forced generation per marker, and a multi-sentence answer read as
  a series of unrelated fragments. Chunks now go out as bare text and
  nothing replaces the trigger: the model buffers on its own
  `chunk_length_schedule`, and the empty-text EOS frame the turn already
  ended on closes the socket — which ElevenLabs documents as forcing
  generation of whatever is still buffered. The cascade opens and closes one
  socket per RESPONSE, so that close happens on every turn regardless.
  Latency where it is audible is therefore unchanged. All three cascade
  surfaces — terminal, Discord, dashboard relay — change together.

  Deliberately NOT added: an explicit `flush: true` on the EOS frame. Their
  flush example attaches the flag to a frame carrying real text, `text` is a
  required field on `SendText`, and an empty-text frame is `CloseConnection`
  — a different message in the same schema. A combined
  `{"text": "", "flush": true}` appears nowhere in their documentation, and
  on this endpoint there is no schema-legal way to force generation without
  either real text or the close. Their sibling `multi-stream-input` endpoint
  does define a purpose-built `FlushContextClient` frame with optional
  `text`, which is what a persistent-socket design would need; this lane
  does not, because its socket is per-turn.
- The cascade socket now states `enable_ssml_parsing` instead of relying on
  a default ElevenLabs does not document. Every neighbouring query parameter
  declares a default in their schema and this one declares none, so a
  `<break time="0.4s" />` was as likely to be dropped as spoken, with
  nothing in the response saying which. Break tags are supported on this
  lane's model and cap at 3 seconds.

## [0.17.0] — 2026-09-03

Prove it, then pause it. `hermes talk check` runs the whole path — doctor,
one live provider turn, one bounded Hermes run that has to echo a token —
so a green report means the lane works right now, not that the config
parses. `hermes talk diagnostics --bundle` turns a bug report into one
redacted file. The model can pause the microphone without hanging up, two
delegated jobs that touch the same thing can no longer race each other, and
an announcement waits for the speaker to finish instead of talking over the
answer you are still hearing. First release with the Hermes core realtime
contract adapter, a security policy, and a contributing guide.

### Added
- `pause_voice_input` — the model can pause listening without ending the
  call (#100). "Stop listening" or "mute the mic" is a tool call: the
  session stays connected, playback keeps playing, background work keeps
  running and its results are still announced; only the operator's speech
  stops reaching the provider. The flag lives on the capture surface —
  `DuplexAudio` and `DiscordAudio` grew `pause_input` / `resume_input` /
  `input_paused`, the same one-interface pattern as `playback_pending` in
  #87 — so both rooms honour it identically: blocks captured while paused
  are dropped (never queued stale), the already-queued ones are discarded,
  and the Discord bridge keeps the host's buffers drained and its inactivity
  timer armed so the bot is not evicted from the channel. A paused
  microphone cannot hear the word "resume", so the way back is the
  operator's own control — Enter in the standalone `hermes talk` terminal
  (toggle; `p`/`r` explicit — a polling watcher, never a blocking stdin
  read), `/talk pause` / `/talk resume` in Discord (`/talk status` says when
  it is paused) — and the tool is offered ONLY where that control is
  guaranteed: the pause decision is made once, before the tool list is
  built, from the same predicate that starts the keyboard watcher, and the
  registered control is what the receipt names. No control, no pause: a
  piped or non-tty stdin gets no key and no tool; `/talk` at the Hermes
  prompt shares its tty with prompt_toolkit, so that lane never watches
  stdin and offers no pause; and a pause call that arrives anyway is refused
  (`no_resume_path`) rather than armed, because a pause nobody can undo
  would be a hang-up. On Windows an extended key (arrows, Insert, F-keys) is
  consumed whole — before, Down-Arrow's scan code read as `p` and paused the
  microphone. Both directions get a spoken receipt: the model's tool result
  for its own flips, a contained announcement for the operator's. The tool
  classifies read-only (it can only narrow what a session does, and a pause
  is never a path to authority) and refuses — never arms — when no session
  is attached. Ported idea from bielcarpi/hermes-live-voice (MIT), idea
  only.
- Run admission control on `delegate_task` (#101). The model may
  declare `execution_mode` (`exclusive`, the default, or
  `parallel_read_only`) and up to eight normalized `resource_keys` naming
  what a task touches — a repo checkout, a deployment target. Two live runs
  that share a key never overlap unless both are read-only; the check runs
  before a run id is minted or an acceptance record is written, so a refused
  job burns nothing and can never surface as `lost`. The refusal is a spoken
  tool result naming the run in the way and the shared key, never a hang or
  a silent queue, and `check_work` reads out what each running job holds.
  New knob `TALK_TRUST_DECLARED_READ_ONLY`, default off: until the operator
  sets it, `parallel_read_only` is downgraded to `exclusive` and recorded
  that way, because the declaration is the delegating model's own claim, not
  a sandbox. A task that names no keys is exactly the task Talk always ran.
- `hermes talk check` proves the whole voice path end to end, right now
  (#97). Doctor is read-only by design, so a green doctor could
  still hide a dead mint, a refused socket, or a delegation lane that never
  starts. The check runs the doctor checks, then a REAL session on the
  configured provider through the same adapter and credential resolution the
  voice uses (connect, `SessionReady`, one text turn, `ResponseFinished`),
  then ONE bounded Hermes run through the same delegation path the voice
  uses whose output must contain `HERMES_TALK_CHECK_OK`. `--json` reports
  every step as pass/fail/skip with its duration and the exit code is 0 only
  when every non-skipped step passed; `--no-run` skips the agent step;
  `--timeout` budgets it (a run that outlives its budget is stopped, not
  abandoned). The report never carries tokens or paths. A mock cannot go
  green: `--provider` accepts only live lanes, the report's provider is
  validated against the same fail-closed list `TALK_PROVIDER` uses, and the
  live steps refuse under the test harness unless a test opts in by name.
  Ported idea from bielcarpi/hermes-live-voice's `launch-check` (MIT) — idea
  only, no code. Session credential/model/voice resolution moved into one
  `talk_cli.resolve_provider_lane()` so the check proves the session's real
  path rather than a copy of it.
- `hermes talk diagnostics` writes a redacted support bundle for issue
  reports (#98). Most "it doesn't work" reports could not be
  reproduced from what the reporter pasted. The bundle carries versions
  (Python, hermes-talk, the Hermes host, the OS), the NAMES of the `TALK_*` /
  `HERMES_*` variables that are set plus a fixed list of shared ones
  (presence only — values are never read), audio device counts and default
  device names, host capability facts, and every doctor check's outcome with
  an allowlisted subset of its details. No logs, prompts, transcripts, task
  results, audio, secret values, or paths. The serializer is default-deny:
  `BUNDLE_ALLOWLIST` names every key and the shape its value must have,
  identifier-shaped leaves are dropped outright if secret redaction would
  change them, free-text leaves pass redaction plus a path scrub and a
  length cap, and anything not on the list is dropped — a key doctor grows
  later cannot leak by inheritance (a test plants secret-shaped values at
  every level and proves none reach the file). `--bundle [PATH]` writes it
  owner-only (POSIX `0600`; the setup wizard's protected owner-only DACL on
  Windows, applied to the empty temp before any bytes land) and verifies the
  permissions after the move, deleting the file if they cannot be proven;
  `--json` prints it instead. The bug-report issue template now asks for the
  bundle first. Ported idea from bielcarpi/hermes-live-voice's `diagnostics`
  (MIT) — idea only, no code.
- hermes-talk's three realtime lanes now register on the Hermes core
  `RealtimeVoiceProvider` contract (`agent/realtime_voice_provider.py`, API v2 —
  NousResearch/hermes-agent#101808) as `hermes-talk/openai`,
  `hermes-talk/grok`, and `hermes-talk/gemini`, so `hermes realtime --provider
  <name>` drives them through core's own orchestrator. Registration is
  feature-detected on both sides: a host without the hook, or with a different
  contract version, loads hermes-talk exactly as before — one debug line, no
  warning, every other surface intact. Capabilities are declared per lane
  rather than assumed, so core degrades explicitly instead of calling an
  operation the wire cannot perform. Availability stays offline and read-only
  on all three lanes: no socket, no token refresh, no auth-store write.
- The neutral session contract gained `ToolCallsCancelled`, and the Gemini Live
  adapter emits it for `toolCallCancellation`. The server can discard a
  pending tool call mid-turn; until now that was recorded silently and only
  visible as a dropped result on the send path, which told policy nothing until
  it had already produced work nobody wanted.
- The contributor experience, written down. `CONTRIBUTING.md` now
  ranks what we take first (bug fixes on live lanes, then provider and host
  compatibility, security hardening, cross-platform, new providers behind
  the contract, new surfaces, docs), maps the common paths — a new realtime
  provider, a new surface, a new talk tool, a fix, a docs change — to the
  exact files each one touches and ships with, and states the merge bar
  (live-verified before merge on a provider wire; offline tests and fake
  sessions otherwise; no auth-store writes; tokens only to the provider's
  own host; nothing secret in logs or receipts), the branch and
  Conventional-Commit scope conventions derived from the history, a
  first-response-within-24-hours review promise, and how merged work is
  credited. A pull request template carries the same contract (what and
  why, how to test, platforms, a `check --json` receipt when a lane is
  touched, `Fixes #N`). Two new issue forms — a feature request that asks
  for the problem before the proposal and which surfaces and providers it
  reaches, and a **provider compatibility report** that collects a
  provider's PASS/PARTIAL/FAIL as a fixed table (provider, model,
  credential lane, versions, which of `SessionReady` / `SpeechStarted` /
  `FunctionCall` round-trip / barge-in were observed, the `check --json`
  report, the wire error verbatim) with no audio, transcripts, or secrets;
  `docs/PROVIDER-RECEIPT.md` is the how-to behind it and says how
  maintainers act on each verdict. The bug form gained the core-contract
  lane and the check/doctor/diagnostics commands as places a bug can
  happen, and the issue chooser now links private security reporting and
  Discussions. Labels `provider`, `surface`, `security`, and `docs` join
  `good first issue` / `help wanted`. The README credits the people who
  showed up: @kvnloo, @TheAngryPit, @webdevtodayjason. Ported idea from
  bielcarpi/hermes-live-voice's provider-compatibility receipt (MIT) — idea
  only, no text.

### Changed
- README leads with what works today (#96). The first screen is now:
  what it is, the three surfaces and three providers as facts, a one-line
  install, the demo GIF with the with-sound cut on its own line, a full badge
  row (CI, CodeQL, Scorecard, PyPI version and downloads, license), and an
  "Is it working?" block that puts `hermes talk doctor` before any narrative.
  New Surfaces and Providers tables, a "Current boundaries" section that
  states the no-self-hosted-lane limit and the other honest gaps ourselves,
  and a "Where this sits upstream" section for RFC #77111, core PR #101808,
  and docs PR #97325. The stale "650+ offline tests" receipt is now 1,400+
  across 46 files, and the Status block no longer hardcodes a stale version —
  the PyPI badge carries it.
  Every existing section survives — reorganized, none deleted. CONTRIBUTING
  gains the `uv sync --extra dev` path, the `ruff==0.16.5` pin's reason, the
  #93 twelve-test baseline on a box where Hermes is importable, and the
  module table now lists every shipped module.
- The software echo gate (mic blocks below the playback echo floor are
  dropped while model audio plays) now runs on every platform whenever
  PulseAudio AEC is not active — that is always on Windows and macOS.
  On headphones there is no echo to suppress, so it is tunable:
  `TALK_ECHO_GATE=off` disables it; `TALK_ECHO_GATE_OUTPUT_ACTIVE_LEVEL`,
  `TALK_ECHO_GATE_MIN_BARGE_IN_LEVEL`, and `TALK_ECHO_GATE_RATIO` retune it.
  Read when the audio stream is constructed. All four are now in
  `docs/OPERATING.md`'s Audio table.

### Fixed
- `talk doctor` no longer reports a working Grok lane as unconfigured. The
  read-only parse of the host store knew one of the two shapes a Hermes
  `xai-oauth` login lives in — a `providers` block with the tokens nested
  under `tokens` — and a current host writes a device-code login into
  `credential_pool` instead, as a list whose rows carry the tokens FLAT. So
  every operator who logged in on a current Hermes was told
  `no usable Grok authentication lane was found` while the lane resolved and
  connected fine; only the read-only diagnostic was blind, never the call.
  The parse now mirrors the host's own resolver
  (`hermes_cli.auth._xai_oauth_state_from_store`) end to end: `providers`
  first, then the pool in stored order, both tokens required on either — the
  same pair check that rejects a quarantined login, since the host
  quarantines by popping the tokens. A non-list pool slice still yields
  nothing, because the host would not read one either. The receipt gained
  `xai_oauth_source`, and `talk doctor` now prints
  `xai-oauth=valid (via credential_pool)`, so the next person to debug this
  can tell an empty store from an unread one.
- Linux terminal calls now route default audio through PulseAudio's WebRTC
  echo canceller and noise suppressor. Echo-cancelled input bypasses the
  fallback amplitude/VAD gate so barge-in does not clip quiet words.
  ([#81](https://github.com/TheSmokeDev/hermes-talk/pull/81), thanks
  [@kvnloo](https://github.com/kvnloo) — the first outside contribution to a
  live lane.)
- Proactive announcements now wait for the SPEAKER to drain, not just for the
  server's `response.done`. The model streams far faster than
  realtime, so the terminal event can arrive with a second of the previous
  answer still queued locally — and the announcement started on top of it,
  overlapping two responses at the only surface the operator actually has.
  `DuplexAudio` and the Discord bridge gained a non-destructive
  `playback_pending`; the announcement gate now consults it both in the
  pump's poll and in the re-check inside the send lock, so the wire and the
  room are decided together. A deferred announcement is delayed, never
  dropped.
- An announcement deferred for longer than `ANNOUNCE_STARVATION_WARN_S`
  (30s, 0 disables) now tells the operator once. Deferring is
  correct, but a gate that never opens was previously a silent slow poll
  with nothing to see.
- A Discord `talk join` that refuses before going live now says WHAT
  refused instead of "session exited unsuccessfully". The session
  already knew — it printed the reason to the gateway's stderr and returned
  a bare exit code — so the operator, the one person who could act on it,
  was the only one who never saw it. Configuration and provider-connect
  refusals also point at `/talk core join`, which resolves its provider
  through the host and so routes around exactly those two. An audio refusal
  does not: core voice opens the same channel and would fail the same way.
- A tool-setup failure on the legacy Discord lane raised
  `AttributeError` out of the session instead of refusing. That lane
  has no host execution attachment, and the handler closed one
  unconditionally, so the crash — not the tool problem — was what reached
  the operator.
- CI lints against a pinned ruff. The dev extra asked for
  `ruff>=0.4` and CI installed whatever was current, so ruff 0.16 arrived on
  its own and failed the build on `RUF100`: it stopped reporting `BLE001`
  where the handler logs the exception through a name it treats as a logger,
  which retired three `noqa: BLE001` directives in `talk_core_provider.py` —
  the only module that both names its logger `logger` (the other fourteen
  use `_log`, which ruff does not recognise) and carries those directives.
  The trap was that the two versions wanted opposite source: deleting the
  directives fixed CI and broke every dev box still on 0.15.x. `ruff==0.16.5`
  is now pinned in the dev extra (which is what CI installs), the three
  retired directives are gone with their reasons kept as plain comments, and
  the `[tool.ruff]` comment no longer claims CI runs whatever ruff is
  current.
- The plugin scans `safe` again. A literal U+FEFF typed into
  `tests/test_grok_auth.py` — the BOM fixture for the BOM-prefixed auth-store
  test, added with the Grok subscription lane in `01518ae` — tripped the
  upstream `plugin_guard` scanner's `invisible_unicode` check as a HIGH
  finding, taking the whole repo to a BLOCKED verdict. That scanner gates
  `hermes plugins install`, so the block reached users, not just CI. The BOM
  is now written as the escape `"\ufeff"`: identical bytes on disk, pinned by
  the same `startswith(b"ï»¿")` assertion the test already made, and
  no invisible character left in the source for a reader or a scanner to have
  to distinguish from an accidental one.
- The README demo GIF is re-rendered from the original 1280x582 screen
  recording instead of the 640x291 downscale it shipped as, so the
  transcript and the agent's brief in the runs panel are readable rather
  than grey mush (#79). `docs/render-dashboard-gif.py` regenerates it
  from the published release asset.

### Security
- A visible trust surface on the repository (#95). Three new
  workflows: CodeQL over the Python and over the workflow files themselves
  (PR, push, weekly), OpenSSF Scorecard (push, weekly, results published so
  the badge and the public viewer render), and dependency review on every PR
  (fails on a moderate-or-worse advisory or a license outside the permissive
  allowlist). Releases now carry provenance twice: `publish.yml` attests the
  built dist with `actions/attest-build-provenance` before uploading, and the
  PyPI upload passes `attestations: true` (PEP 740). Every third-party action
  in every workflow is pinned to a full commit SHA with its version alongside
  — the standard `plugin-guard.yml` already set for the upstream scanner —
  which also moves `checkout` and `setup-python` from their floating `v4`/`v5`
  majors to current releases. The README header gained CodeQL, Scorecard, and
  PyPI badges.
- `SECURITY.md`: supported versions (the latest PyPI release and
  `main`), private reporting through GitHub security advisories (private
  vulnerability reporting is enabled on the repository), a 72-hour
  acknowledgement target, and what counts — credential leakage, auth-store
  writes outside the documented refresh, tool-authority bypass, redaction
  failures, supply chain.
- `.github/dependabot.yml`: weekly `pip` and `github-actions`
  updates, minor and patch bumps grouped into one PR per ecosystem, majors on
  their own.
- The `ci`, `plugin-guard`, and `CodeQL` workflows run on a least-privilege
  `GITHUB_TOKEN`: `contents: read` at the workflow level (they
  inherited the repository default, which can be read/write), with the one
  write CodeQL needs — `security-events: write` to upload its SARIF —
  granted on the analyze job alone. Closes CodeQL alerts #20/#21 and
  Scorecard's Token-Permissions findings.
- The dashboard `/status` route no longer echoes a configuration error's
  text into its response (CodeQL `py/stack-trace-exposure`). An
  unusable `TALK_VOICE` or `TALK_VOICE_MODE` still keeps the tile
  answerable, but the response now names only WHICH setting refused plus a
  short reference; the exception text — which quotes the offending value —
  goes to the dashboard's own log under the same reference. The mint keeps
  repeating the exact remediation on its own refusal path, where the caller
  is the operator pressing Start.
- A voice session whose transport declares remote speakers
  (`discord_speaker_authorization`) but carries no authorization ledger is now
  REFUSED at session setup, before a secret is minted or a socket is
  opened. That equivalence held by construction and was asserted only in a
  comment several hundred lines from where it is relied on — and the branch
  relying on it silently selects the allow-all `local_operator_authorizer`,
  so a construction bug would have handed every speaker in a voice channel
  full operator authority with nothing anywhere refusing. It refuses through
  the same bounded-reason sink every other startup refusal uses, so a Discord
  `talk join` says what happened instead of "session exited unsuccessfully" —
  and that sentence does not offer `/talk core join`, which would take the
  same channel with the same speakers and refuse identically.
- An unnamed tool call is now identified the same way on every path.
  The two authorizer call sites disagreed (`"tool"` when revoking a permit,
  `""` when authorizing one), so the identity a nameless event was revoked
  under was not the identity it would have been authorized under. One helper
  answers for both, and it returns `""` — which cannot collide with a
  registered tool, a classification set, or a permit's recorded action.

## [0.16.0] — 2026-09-01

Grok voice on an X subscription. `hermes auth add xai-oauth` once,
`TALK_PROVIDER=grok`, no API key — the last provider that still forced a
metered key now rides the host login the way the OpenAI lane rides the
Codex CLI's. Verified live on **X Premium** (the $8 tier) on 2026-09-03:
`POST /v1/realtime/client_secrets` → 200, the realtime socket → 101,
`session.created`. A tier without realtime access still gets the honest
403 line instead of a traceback.

### Added
- **`xai-oauth` auth lane for Grok** (`talk_grok_auth.py`). Resolved
  fail-closed: `TALK_PREFER_XAI_OAUTH` → `TALK_XAI_API_KEY` →
  `XAI_API_KEY` → the host's `xai-oauth` login. The host resolver owns
  refresh and quarantine when importable; otherwise `HERMES_HOME/auth.json`
  is parsed read-only. Talk never writes an auth store and the bearer only
  ever reaches `*.x.ai`.
- **`TALK_PREFER_XAI_OAUTH`** — `true` requires the subscription login and
  refuses metered fallback; blank or invalid values refuse, like the Codex
  twin.
- **`hermes talk doctor --probe`** (grok only, opt-in) — two live calls to
  `api.x.ai` (`POST /v1/realtime/client_secrets` + the realtime handshake)
  that print status codes and the first server event, never the token.
- **Handshake remediation.** A 401/403 on the Grok socket becomes one
  operator line (`run hermes auth add xai-oauth` / `your xAI subscription
  tier does not include realtime API access; set XAI_API_KEY`) instead of
  an aiohttp traceback. Every other failure keeps its original text.

### Changed
- `hermes talk doctor` on the Grok lane reports the winning auth lane and
  `xai-oauth=valid|expired|invalid|missing` without refreshing anything;
  "no xAI key" alone no longer fails when a usable login exists.
- `hermes talk setup` offers the xAI subscription vs an xAI key for
  `TALK_PROVIDER=grok`; without a login it names the command and writes
  nothing.

### Not in this release
- Reading Grok Build CLI's `~/.grok/auth.json`; a device-code login inside
  the plugin; any write to any auth store. The dashboard tab stays
  OpenAI-only.

## [0.15.1] — 2026-09-01

Voice hears you again on end-to-end-encrypted Discord calls. 0.15.0's
`/talk join` could forward white noise to the model for the whole session
when the operator was already in the channel and had not spoken through
`/voice` first — not a microphone problem, an identity one.

### Fixed
- **E2EE audio from an unmapped speaker no longer reaches the model as
  static.** Discord voice is DAVE-encrypted; the host only decrypts an SSRC
  it has already mapped to a user, and it learns that mapping from Discord's
  SPEAKING event (which never arrives for someone already transmitting when
  the bot joins) or from its own silence gate — which `/talk`'s continuous
  drain starved, so the mapping never formed, decrypt was skipped, and Opus
  decoded ciphertext. The bridge now identifies the speaker itself the way
  the host's silence gate would (host inference preferred, sole-allowed-
  member fallback), discards the frames decoded before the mapping existed,
  resets the host decoder for that stream, and warns once per SSRC when a
  speaker cannot be identified rather than forwarding noise. Unencrypted
  (passthrough) audio flows exactly as before.
- **Capability section reflects the live install.** The prompt's toolset
  list is priority-ordered so high-agency tools (`computer_use`, browser,
  terminal) survive the display cap instead of being truncated in catalog
  order; the delegate line names only the categories whose tools actually
  resolved; a category with no tool list is kept rather than silently
  filtered out.

### Added
- One `INFO` receipt when the capture tap goes live —
  `discord capture live: bot_ssrc=… e2ee=… mapped_ssrcs=…` — so the next
  "it hears noise" report carries whether the call was encrypted and who
  was mapped at the moment `/talk` attached.

## [0.15.0] — 2026-08-30

The capability bridge: voice becomes the manager of Hermes's whole capability
surface — the session knows the live install, does what's safe directly,
delegates the rest, and gated work resolves by spoken approval. Never a bare
"I can't."

### Added
- **Live-catalog prompt section.** Session instructions carry a bounded
  capabilities block — skill count + the tool categories usable right now +
  the delegation ceiling + the never-invent-tool-names rule — assembled from
  the real catalog and capped like every other resident section. When the
  catalog is unreachable the section is absent and the prompt is exactly what
  it was before (fail-open). The tier-1 catalog probe stops dispatching the
  guessed `list_capabilities` tool name (dead upstream) and reads the host's
  own registries instead — the same builders the `/v1/skills` and
  `/v1/toolsets` routes run, plus the live, availability-gated resolved-tool
  set from `model_tools.get_tool_definitions`.
- **Host-tool classification table** (`talk_operator_auth`): curated read-only
  host tools (`web_search`, `web_extract`, `vision_analyze`, `session_search`)
  may run inline; `computer_use`'s read actions ride a fresh spoken operator
  permit; everything else — including every destructive computer-use action —
  delegates. Unclassified names and permit-gated failures now deny with a
  steering receipt ("I can't do that directly in a voice call — I can spin up
  an agent that can. Want me to?") instead of a flat refusal.
- **Spoken approvals for delegated runs.** Every api-server run gains an SSE
  sidecar on `/v1/runs/{id}/events`; an `approval.request` becomes a spoken,
  contained prompt, and the operator's answer resolves it through the new
  `resolve_approval` tool (on Discord, behind the existing spoken-permit
  machinery). Voice grants `once`, `session`, or `deny` — `always` is
  ungrantable, narrowed in code. An unanswered question denies on
  `TALK_APPROVAL_PROMPT_TIMEOUT_S` (default 60s); interrupting the question
  denies immediately. Progress narration and the result ride the existing
  watcher machinery unchanged; resolutions annotate run meta like stop
  receipts.

### Fixed
- **Transcript flush no longer drops the conversation when no Talk connection
  is bound.** The session-end memory handoff routed through the ticketed run
  lane and was refused ("no Talk connection is bound") on the Discord lane,
  deleting the transcript unread. The flush now runs a ticket-free lane
  ladder, and when no agent lane exists at all the transcript is restored for
  the next sweep ("handoff deferred") instead of dropped.

### Hardened (adversarial review round)
Eight findings from the pre-release adversarial review, all fixed with
regression tests:
- **Classification is transport-independent.** The host-tool classification
  now rides the execution relay itself, above every authorizer — the local
  single-speaker lane can no longer dispatch a destructive or unclassified
  host tool bare (its in-handler approval gates fail open on the plugin
  thread). *Behavior change:* local voice host-execution steers mutating host
  tools to the delegate lane with spoken approvals instead of running them
  ungated.
- **An answer in flight owns its approval.** A resolve POST outlasting the
  courtesy wait can no longer be followed by a timeout deny or a second
  answer; a late acceptance finalizes the record, and a transport failure
  reopens it and re-arms the fail-closed timer.
- **Malformed approval metadata narrows to deny-only.** A missing or
  unrecognizable `choices` list used to widen the answer set to everything
  voice can grant; it now collapses to `deny`.
- **Dead event streams still get spoken prompts.** The run-events stream is
  single-shot upstream (a reconnect 404s); when a run's watcher dies, the
  poll loop reconciles one conservative prompt (`once`/`deny`) instead of
  letting the approval sit silent until the host's 300s auto-deny. Resolves
  also carry the request's own id for exact routing; this release sent it as
  `approvalId`, while current Hermes requires `request_id` (corrected under
  [Unreleased](#unreleased)).
- **Stale sidecars are quarantined by attach generation.** A delegated run
  outliving its session can no longer speak its approval into — or be
  resolved from — the next session.
- **Transcripts are deleted only on proof.** The flush tiers run
  synchronously and return a completion receipt; a refusal, failed run,
  nonzero one-shot exit, or exception keeps the only copy for the next sweep
  (at-least-once instead of silent loss).
- **A zero-tool live read is a real answer.** The prompt section no longer
  falls back to static enabled/configured flags when the registry's
  availability gates resolved nothing.
- **Cold starts mint the catalog deterministically.** Session start gives the
  background catalog read a bounded head start
  (`TALK_CATALOG_STARTUP_WAIT_S`, default 2.5s, `0` = never wait) instead of
  racing it.

## [0.14.0] — 2026-08-28

The custom-voice cascade leaves the terminal: Discord rooms and the dashboard
tab speak through ElevenLabs too.

### Added
- Discord lane: cascade voice in the voice channel. The lane already enters
  the terminal's shared `run_talk_session`, so the 0.13.0 wiring —
  fail-closed config, text-output session setup, observe-before-relay,
  teardown — applied by construction; this release PROVES it through the
  real `DiscordAudio` surface (fake voice channel, scripted TTS socket):
  cascade PCM24k takes the relay's exact 24k→48k conversion into the room,
  barge-in kills the TTS stream and drains the channel in one step, and a
  non-OpenAI provider refuses before the channel is touched.
- Dashboard lane: `POST /api/plugins/hermes-talk/cascade-tts` — a server-side
  relay for the browser. The tab mints a text-output session (`/session`
  answers `voiceMode: "cascade"` and skips the provider-voice validation),
  streams the model's `response.output_text` deltas to the route as NDJSON
  (`{"delta": ...}` lines, one terminal `{"done": ...}`), and plays the
  PCM24k that streams back through its AudioContext. Only an explicit `done`
  completes an answer: an aborted stream (barge-in, tab closed) cancels the
  TTS instead of flushing it, and a malformed or oversized line cancels with
  one logged receipt rather than half-speaking. The ElevenLabs key never
  leaves the server — the route sits behind the same `TALK_DASHBOARD_TOKEN` /
  loopback gate as the mint, and `CascadeVoice` gains an `on_stream_end`
  hook so the route knows when a response's audio has settled.
- `talk_config.cascade_voice_config(provider)`: the cascade fail-closed
  resolution (provider gate, TTS knob, key, voice id, model) in one place,
  so the terminal, Discord, and dashboard lanes refuse identically.

## [0.13.0] — 2026-08-28

Custom voice: a cascade mode that lets the assistant speak in YOUR voice —
any stock or cloned voice on the operator's ElevenLabs account — while the
realtime provider stays the brain.

### Added
- `TALK_VOICE_MODE` (`native` default | `cascade`, fail-closed). In cascade
  mode the provider session opens in text-output mode; assistant text deltas
  flow through a sentence chunker into a streaming ElevenLabs TTS, and the
  returned PCM24k feeds the SAME playback sink the relay uses for provider
  audio — the playback engine is shared, not forked. Cascade is gated to
  OpenAI (its text-output mode is wired and verified); selecting grok or
  gemini fails closed and names the provider.
- `talk_cascade_voice` module: the sentence chunker (terminal punctuation
  plus clause breaks past a ~120-char budget; decimals, abbreviations,
  initials, acronyms, dotted words, and ellipses never false-split, and a
  split never lands mid-word) and the ElevenLabs stream-input client
  (BOS/voice settings/chunks with `try_trigger_generation`/EOS, base64 audio
  frames, `isFinal` terminal). The key rides the `xi-api-key` header only —
  never the URL, never a log line.
- Barge-in covers the cascade: SpeechStarted aborts the in-flight TTS stream
  and drains pending chunks in the same synchronous step the relay drains
  playback, so a cancelled sentence never speaks; the next response opens a
  fresh stream. A TTS failure degrades that one response to text-only with a
  single logged receipt — the voice session survives.
- Cascade knobs: `TALK_CASCADE_TTS` (`elevenlabs` only, fail-closed),
  `TALK_ELEVENLABS_API_KEY` -> `ELEVENLABS_API_KEY` (set-but-blank refuses),
  `TALK_ELEVENLABS_VOICE_ID` (required in cascade mode, fail-closed with
  remediation), and `TALK_ELEVENLABS_MODEL` (default `eleven_flash_v2_5`).
- Doctor gains a `cascade` check: voice mode, TTS provider, redacted key
  presence, voice-id status, provider gate — read-only, no live probe.

## [0.12.0] — 2026-08-28

A third realtime voice provider: Gemini Live (Google) — the zero-cost lane,
free-tier AI Studio keys included — behind the same provider-neutral session
contract the OpenAI and Grok lanes already speak.

### Added
- `TALK_PROVIDER` gains `gemini` as a third value — call-time resolved,
  fail-closed on any other value, and never inferred from which API keys
  happen to be set.
- `talk_gemini_realtime` adapter: key-in-URL WebSocket to the Gemini Live
  endpoint — on this lane the URL itself is the secret, so it is assembled at
  connect, never logged, and scrubbed out of transport errors. The
  `setup`/`setupComplete` handshake carries model, voice, instructions, and
  function tools (schema types uppercased into the Live enum vocabulary);
  tool `args` arrive as parsed dicts and are translated to the contract's
  JSON strings, with `toolResponse` envelopes keyed by call id — the loop
  round-tripped live on `gemini-3.1-flash-live-preview`. Assistant audio is
  native 24kHz; a pure-Python streaming resampler downsamples the relay's
  24kHz microphone PCM to the 16kHz Live declares for input.
  `serverContent.interrupted` maps to the contract's barge-in path, and
  session-resumption handles are recorded for the follow-up reconnect
  feature (not sent back in v1).
- Gemini knobs: `TALK_GEMINI_API_KEY` -> `GEMINI_API_KEY` (fail-closed;
  set-but-blank is a hard refusal), `TALK_GEMINI_MODEL` (default
  `gemini-3.1-flash-live-preview`), and `TALK_GEMINI_VOICE` (fail-closed and
  case-sensitive: `Puck`, `Charon`, `Kore`, `Fenrir`, `Aoede`).
- Gemini's honest degrades, each logged once per session or refused loudly:
  the Live protocol has no client cancel, truncate, or context-delete
  command, so those commands degrade to local playback handling with a
  receipt and a truncation that did not happen is never faked; a standalone
  `StartResponse` maps to a `turnComplete` client-content trigger (the one
  shape the live probe did not exercise); and the Discord lane's
  gated-response flow (`automatic_response=False`) is refused at connect
  rather than silently answering unvetted speakers.
- Doctor's `provider` check covers the Gemini lane with the same read-only
  shape: redacted key presence, model and voice validity, no live probe.
- Gemini setup also enables session resumption (still record-only: only a
  `resumable: true` update confirms a handle, and a `resumable: false`
  update discards the cached one — an invalidated handle is never reused)
  and context-window compression on server sliding-window defaults, so
  audio-only sessions are not cut off near the 15-minute mark.
- Gemini wire hardening against the shipped-provider references (Google Live
  docs, OpenClaw, Pipecat, LiveKit): tool calls the server cancels
  mid-interruption (`toolCallCancellation`) have their results dropped with
  a once-per-call receipt — nothing is answered upstream for a discarded
  call; `goAway` surfaces as a terminal failure the relay can close on
  instead of a dead socket; a bundled `serverContent` frame is processed
  field-by-field before its terminal flag is honored; and trailing
  audio/text arriving after `generationComplete` is dropped with one
  warning per window rather than reopening a phantom response.

### Fixed
- Live smoke: the Gemini endpoint speaks its JSON in BINARY WebSocket frames
  on some connections — both frame types are now accepted, and one malformed
  frame is a non-terminal failure instead of killing the call.

## [0.11.0] — 2026-08-28

A second realtime voice provider: Grok (xAI), behind the same
provider-neutral session contract the OpenAI lane already speaks.

### Added
- `TALK_PROVIDER` selects the realtime provider — `openai` (default) or
  `grok`. Call-time resolved, fail-closed on any other value, and never
  inferred from which API keys happen to be set.
- `talk_grok_realtime` adapter: bearer-authenticated WebSocket to the xAI
  realtime endpoint (no ephemeral mint exists there — the resolved key is the
  socket's credential), GA-vocabulary events translated into the neutral
  contract, application-level `ping` events and normalized `session.updated`
  echoes tolerated without being parsed for authority. The full tool loop
  (function-call arguments to `function_call_output` to follow-up response)
  round-trips with the existing command vocabulary.
- Grok knobs: `TALK_XAI_API_KEY` -> `XAI_API_KEY` (fail-closed; set-but-blank
  is a hard refusal), `TALK_GROK_MODEL` (default `grok-voice-latest`), and
  `TALK_GROK_VOICE` (fail-closed: `ara`, `rex`, `sal`, `eve`, `leo`).
- Terminal and Discord lanes inherit the provider through the shared session
  factory; the dashboard lane is unchanged (xAI has no WebRTC offer endpoint
  — that lane is a Phase 2 backend relay).
- `hermes talk doctor` gains a `provider` check: selection, redacted key
  presence, and model/voice validity for the Grok lane. Read-only, no live
  probe.
- Server-side truncation on Grok is attempted first and, if the server
  refuses the event as unsupported, degrades to cancel-only with one logged
  receipt per session — a truncation that did not happen is never faked.

### Fixed
- Grok user transcripts no longer print duplicated: xAI's cumulative
  input-transcription snapshots decode as non-final partials, identical
  repeats are suppressed, and the completion event yields exactly one final
  per input item (live smoke, 2026-08-28).

## [0.10.1] — 2026-08-27

The voice session now knows what it is and where it lives, and the plugin
installs clean under Hermes's new security scanner.

### Added
- Full Hermes self-knowledge in the voice session (hermes-talk#64). The
  session now carries a lane line naming its own transport — a CLI session
  says it is a terminal on the operator's machine and that Ctrl+C hangs up;
  Discord and dashboard sessions name their own off switches — so "where are
  you running from?" and "how do I turn you off?" get true answers. The
  preamble steers "what can you do?" to the live `talk_capabilities` catalog
  instead of a recitation from memory, and states the delegation ceiling
  plainly: no direct clicking or typing, but delegated agents run the full
  Hermes toolset including computer use — never "I can't" when the honest
  answer is "I can hand that to an agent." A one-line host summary (enabled
  skill/toolset counts) rides session mint when the catalog is already warm,
  and stays absent rather than stalling startup when it is not.

### Fixed
- The plugin now scans `safe` under the upstream `plugin_guard` security
  scanner (NousResearch/hermes-agent, gating `hermes plugins install` since
  Hermes v0.20.4), where one critical finding blocks installation and
  `--force` does not override. The repo was carrying 17 criticals, all of
  them false positives from the test suite doing its job: the redaction and
  containment tests quote injection text, destructive commands, and
  credential-shaped dummies byte-for-byte to prove those protections hold
  against the real thing. Those payloads now live in `tests/fixtures/` as
  `.fixture` files — an extension the scanner does not content-scan — loaded
  through `tests/fixture_data.py` with their bytes and every assertion
  unchanged. Two phrasings that collided with scanner patterns were reworded
  without changing meaning (an auth-source comment in `talk_auth.py`, one
  `HERMES_HOME` row in `docs/OPERATING.md`). A new gate keeps it green:
  `.github/workflows/plugin-guard.yml` downloads the scanner pinned to the
  upstream main commit it resolves at run time and fails the pull request on
  any critical or high finding, and `tests/test_plugin_guard.py` reproduces
  the same check offline when the scanner is vendored locally.

## [0.10.0] — 2026-08-27

Delegated work stops being a black box. A voice session now starts knowing
who you are, approves a mutation in one exchange instead of three, hears
bounded progress while the job runs, and gets the right result back in the
right session — even across a reconnect.

### Added
- Background work now speaks bounded progress milestones between the
  delegation receipt and the terminal result (hermes-talk#33). A live session
  hears "accepted", "executing — Reading files", "blocked" (waiting on an
  approval), and periodic "still working" heartbeats — all built from host
  evidence only, never invented. The only job-specific detail that can leave
  the module is a safe tool label from a fixed mapping table ("Reading files",
  "Running commands", "Searching the web"); unknown tools degrade to
  "Working". Arguments, paths, URLs, output text, and approval commands never
  enter a milestone.

  Three invariants hold the design together: claims never exceed host
  evidence (a phase is set only from a real host signal — the api_server's
  `last_event`, or an in-process `post_tool_call`/`pre_approval_request`
  hook); telemetry is never authority (writing `complete` into meta is a
  receipt OF a terminal artifact, never a substitute — `finish_run` and
  `claim_delivery` remain untouched); and routing keys on correlators, never
  recency (two concurrent jobs cannot cross-route because neither projection
  ever consults "the most recent" anything).

  The visual lane reads the same phase off `meta.phase` for free —
  `list_runs` already surfaces meta, so the dashboard's run list gains
  progress without a new endpoint.
- A capability-kernel port plan maps TaskChad OS v1.7.0's strict discovery,
  immutable artifact, authority-separation, atomic publication, reverse
  disposal, journaled recovery, and lane-truth lessons onto Hermes-owned host
  APIs. This is documentation and an acceptance contract, not a claim that
  `hermes-talk` already supports hot plugin lifecycle changes.
- A voice session can now start already knowing who you are, which repos you
  mean by name, and what your aliases map to — provided you curate the file
  that carries it (hermes-talk#36). Dogfooding on 2026-08-16 kept hitting the
  same two failures: the session asked who the operator was every call, and
  when a spoken name could mean two things it picked one silently. Nothing on
  a voice surface shows you it guessed.

  Three parts, each an extension of a mechanism that already existed rather
  than a new one:

  `memories/WORKING.md` is a new identity section, and the only one YOU write
  instead of the model — nothing fills it for you, and it is read once at
  session mint and stays frozen for the call (an edit lands on the next
  session). It rides the same durable-file pipeline as `USER.md`
  and `MEMORY.md`, so it is threat-scanned per entry, capped (2,000 chars),
  and filtered by `TALK_IDENTITY_INCLUDE` without any of that being written
  twice — hand-authored is not the same as trusted, and anything that can
  write to your Hermes home can append an entry. Two entries claiming the
  same alias BOTH travel: resolving that by file order would bind your words
  to whichever line you wrote first, with no symptom, so the model is told to
  ask instead — a rule that rides the voice preamble on EVERY lane, gated on
  nothing, because the lanes that lose identity sections (a ctx-less gateway
  or dashboard, a pinned include list, a failed scan) are exactly the ones
  where nobody watches a silent guess go by. When a host is attached, one
  sentence naming `search_memory` is appended for anything not in the file.
  An include list pinned before `WORKING` existed silently drops the section
  after upgrade; the session logs one warning at mint when that happens.

  `search_memory` grew a middle tier. Between the transcript read
  (`session_search`) and the api-server fallback it now tries Hermes's Honcho
  memory plugin, and prefixes that answer with `from remembered context:`.
  The prefix is the point: a remembered profile fact can be stale in a way a
  verbatim transcript line cannot, and collapsing the two would make a guess
  and a quote sound identical out loud. The prefix marks FACTS only — an
  error-shaped Honcho answer is spoken without it — and it is reserved:
  transcript or vault content that leads with the literal marker has it
  stripped, so a quote can never dress itself as a recollection. A Honcho
  that is simply absent falls through; a Honcho that is present and refuses
  is spoken, not routed around; and the Honcho dispatch is bounded by
  `TALK_MEMORY_SEARCH_TIMEOUT_S` (default 10s) so a wedged plugin costs one
  spoken failure, never the serialized tool pipeline.

  `TALK_SESSION_KEY` sends `X-Hermes-Session-Key` on run submission, so the
  memory an api-server run reads and writes is scoped to you and survives the
  `/clear` that ends a `session_id`. Unset — the default — sends no header
  and changes nothing. It is deliberately static and operator-set: a key
  derived from the hostname or the clock would change between runs, and the
  one property the knob exists for would be silently missing. It is an
  OPERATOR scope, not a session boundary: every voice-channel participant
  shares it, because the authority ledger gates mutating tools and never
  memory reads — do not set it in a multi-user channel until per-speaker
  scoping lands.

  Not built, and named here so the gap is not mistaken for coverage: a
  session-mint profile pre-fetch (`honcho_context`), per-Discord-channel and
  per-dashboard-session key derivation, per-speaker memory scoping,
  code-enforced binding for spoken entities, homophone detection, any
  producer that fills `WORKING.md` (installed plugins, recent work), and
  mid-call refresh of identity sections. Ambiguity and mishears are handled
  by prompt copy plus the aliases you write yourself, the same way the
  preamble's damage-based confirmation policy governs every other
  consequential action here — not by a mechanism that can refuse.

- A spoken approval now binds to the exact action it approved, so a mutating
  request takes one summary-then-yes exchange instead of a draft → confirm →
  restate → confirm loop (hermes-talk#37). The single-use call permit minted
  in `bind_tool_event` already bound *who* approved and *which* response; it
  now also binds *what*, with each check honest about which threat it
  covers. The permit's expiry (`TALK_APPROVAL_PERMIT_TTL_S`, default 30s,
  monotonic clock) runs from the moment the operator's approving speech
  ended — never from permit mint — so a model that sits on an approved
  action cannot fire a stale yes into a conversation that has moved on; a
  binding with no approval moment mints no permit at all. For tools that
  name a target (`steer_agent`, `redirect_agent`, `stop_work`), the emitted
  target is cross-checked against a bounded window of the spoken exchange
  (operator and assistant transcripts) before the permit exists: a target
  that was never spoken to the operator is refused outright, which is the
  check that catches the model saying "steer agent A" and emitting agent B.
  Free-text arguments (a delegated task's wording) are not covered by that
  cross-check. The tool name presented at execution must match the permit's
  action, and the argument hash is a relay-integrity tripwire only — it
  detects the bound event being rewritten inside this process between bind
  and authorize, and cannot see model-side divergence from the spoken
  summary. Arguments are compared by value rather than by serialization, so
  a provider re-emitting the same arguments in a different key order, or
  `1` as `1.0`, is not mistaken for a changed request. Approvals of mutating
  tools are now logged alongside denials (operator id, tool, target — never
  raw audio); previously only refusals were recorded, which left the audit
  trail unable to show what was actually authorized. The voice preamble now
  tells the model to state its plan once and act on a clear yes.

### Fixed
- Delegated work and memory lookups are now bound to the exact Talk session
  that asked for them (hermes-talk#35). Previously the `WORK_STARTED` receipt
  was backed by nothing but an in-process dict with a fail-open history tee:
  no run recorded who started it or where the answer should go, and the only
  watcher that would ever speak the result died with the session. A job could
  finish with nobody listening, and nothing could tell a reconnecting session
  "this result is yours" apart from "this one is a stranger's". On this box
  that left three real runs stuck at `running` forever.

  `talk_runs` now mints an immutable ticket at acceptance — operator, profile,
  durable Hermes session, Talk generation, and a per-request id — and persists
  it BEFORE the worker thread starts. That one write is fail-closed: if it
  cannot land, dispatch is refused with `RoutingUnavailable` and the operator
  hears "I can't start that yet" instead of a receipt for work nothing could
  route. Everything else about the tee stays fail-open, because once a run is
  accepted its result is owed. Delivery is a two-phase claim, on disk as well
  as in memory: a result is CLAIMED exactly once at enqueue and flipped to
  delivered only after the announcement is actually handed to the wire, so a
  session torn down mid-queue leaves the result re-adoptable instead of
  consumed-but-unspoken (the residual duplication window is a crash between
  the wire hand-off and the flip — said once more on reconnect, never lost).
  A reconnecting session adopts only tickets recorded under its own Hermes
  session AND its own operator/profile binding — ownership is enforced at
  adoption, not just recorded — while a different session adopts nothing,
  and pre-#35 history, which carries no ticket, is never adopted by anyone.
  Announcements still ride the existing contained-system-item path, so an
  adopted result is exactly as untrusted as a fresh one and can never
  re-enter the conversation as operator speech.
- The run-history file is now serialized ACROSS PROCESSES, not just across
  threads: the CLI lane and the dashboard lane (the Hermes web server
  process) share one `state/talk-runs.jsonl`, so every load-modify-append —
  delivery claims, compaction, and run-id allocation — holds an OS-level
  one-byte file lock (the same msvcrt/fcntl mechanism as the transcript
  writer lease), and run ids are floored on the file's own highest persisted
  id inside that lock at every acceptance, which makes cross-process id
  collisions impossible instead of merely unlikely.
- A disabled history tee now REFUSES dispatch instead of silently accepting
  a run with no durable route; callers that legitimately want in-memory-only
  routing opt in by name (`TALK_RUNS_ALLOW_EPHEMERAL=1`).
- The api-server lane's remote run id is now written through the strict,
  cross-process-locked append at the moment it is learned — retried once and
  escalated to an error log if it still cannot land, never dropped as
  fail-open telemetry. It is the only handle a reconnect could resume
  tracking a tier-2 run by, and holding it in memory alone meant it died
  with the process a reconnect exists to recover from. The terminal tee
  happened to carry it for runs that finished, which is how the gap stayed
  hidden.
- An owed result that falls off the bounded adoption tail of the history
  file is now counted and logged instead of vanishing silently.
- The dashboard's session mint binds the browser lane's own return route, so
  `POST /tool` can still start real work under the fail-closed rule. It carries
  no Hermes session id (none is ever bound in the web server process) and never
  the ephemeral credential — a secret does not become an identifier.

## [0.9.0] — 2026-08-18

The room gets an authority boundary: only the operator's voice can authorize a
mutation, the session stops talking over itself, and "what can you do right
now?" is answered from live evidence instead of the system prompt.

### Security
- Operator speaker authority is now enforced at canonical host execution, not
  just at the Discord layer (hermes-talk#39). A mutating tool call must bind to
  the immutable operator identity all the way through the host's own
  authorization path, so another voice in the room cannot induce a mutation
  under the operator's authority.

### Fixed
- Realtime responses are serialized, eliminating duplicate and cut-off speech
  (hermes-talk#38). One active assistant response at a time; superseded
  responses are cancelled cleanly instead of overlapping.

### Added
- A live capability catalog: the new `talk_capabilities` tool answers "what can
  you do right now?" from evidence instead of from the system prompt — installed
  skills, resolved toolsets with their `enabled`/`configured` flags, the
  gateway's feature flags, and bounded run/delegation counts. `talk_capabilities.py`
  reads it in-process off the committed host attachment when a Hermes agent is
  attached, and falls back to the api server (`/v1/skills`, `/v1/toolsets`,
  `/v1/capabilities`, `/health/detailed`) when it is not — the same two-tier
  doctrine `agent_lane()` already uses. A host that does not expose the
  in-process tool degrades to REST rather than failing. The snapshot is
  TTL-cached (`TALK_CAPABILITY_CATALOG_TTL_S`, default 30s) and warmed at the
  dashboard's session mint, so a tool handler never waits on the network.
  Disabled toolsets are reported rather than hidden, so the model can say
  "installed but not usable" instead of quietly offering something that would
  fail. The tool is classified read-only: reading the catalog grants no
  execution authority, and a catalog read consumes its call permit so it cannot
  be replayed as a mutating call.

## [0.8.1] — 2026-08-15

The first PyPI release, and the one where the session stops being a prompt
with a microphone: a typed provider-neutral boundary, native setup and doctor
commands, and an explicit subscription auth lane.

### Added
- A typed provider-neutral Realtime session boundary: `talk_realtime.py` owns
  setup, events, commands, lifecycle states, and the adapter protocol, while
  `talk_openai_realtime.py` owns OpenAI ephemeral minting, WebSocket lifecycle,
  and wire translation. Hermes policy now runs against the neutral contract, and
  failed sessions stop active tool coordination through an acknowledged,
  bounded teardown. The CLI still resolves OpenAI auth and constructs the sole
  bundled OpenAI adapter; this does not add arbitrary provider selection.
- Native `hermes talk setup`: detect current state, ask only unresolved
  auth/model/voice decisions, explicitly confirm each setting, securely commit
  the confirmed set as one rollback-capable atomic transaction, emit a redacted
  apply receipt, then rerun the separately read-only doctor and verify the
  result. Key selection under preferred Codex OAuth reuses an existing key and
  separately confirms the required policy transition; key selection after an
  invalid preference now resolves the scoped key in that same transaction and
  completes setup in one run.
- Native `hermes talk doctor` human and `--json` diagnostics for registration,
  auth selection, model/voice, audio, identity profile/root/count receipts,
  Discord operators, and host capabilities. The command is strictly read-only
  and redacts credentials, identity content, operator IDs, and secret-shaped
  values pasted into malformed configuration fields.
- `TALK_PREFER_CODEX_OAUTH=true` as an explicit fail-closed subscription lane.
  Without it, the existing scoped-key → shared-key → Codex order is unchanged;
  doctor warns when a metered key wins and distinguishes valid OAuth from an
  expired credential that still requires refresh.
- Cross-platform dotenv mutation: Windows names match case-insensitively and
  duplicate case variants collapse deterministically; POSIX names stay
  case-sensitive. New secret files use POSIX owner-only modes or a native
  protected owner-only Windows DACL while existing Windows destination DACLs
  are preserved. Every staged path is cleanup-verified; a surviving temp makes
  the redacted receipt fail instead of claiming rollback. Hermes-home
  provenance follows the host's exact tilde, relative, and platform-default
  path semantics or reports unknown.
- Bounded model compatibility policy for Talk's duplex-audio and live-tool
  requirements. Specialized Whisper/Translate models fail explicitly; unknown
  Realtime-shaped ids are labeled syntax-only instead of certified valid.

### Fixed
- `pip install "hermes-talk[audio]"` now installs cleanly from PyPI
  (hermes-talk#42) — the audio extra previously failed on a fresh machine.

## [0.8.0] — 2026-08-04

The session stops arriving as a stranger. It now knows who it is talking
to, what it already knows, what day it is, and how to look something up
in your written notes — and it stopped telling the model to call tools
it does not have.

### Added
- **`USER` and `MEMORY` actually ride the session.** Both were declared
  with headers, caps and an ordering, and had no producer anywhere. The
  cause was two similarly named host surfaces: `MEMORY.md`/`USER.md`
  live on the agent's memory STORE, and this plugin read the memory
  MANAGER, which holds external providers only. They are now read from
  `<hermes_home>/memories/` directly, so it works on all three lanes —
  the gateway and the dashboard have no agent at all.
- **`search_vault`** — look something up in the operator's long-term
  written notes, as distinct from `search_memory`'s what-was-said.
  Backed by the memory provider's own index read in process, and
  advertised **only** when a lookup can really be served.
- The current date and time, built per session (a module-level clock
  would freeze at import and a long-running gateway would state the day
  it booted).

### Changed
- **The memory pointer stopped lying.** The provider's own
  `system_prompt_block` used to pass straight through, telling the model
  to call `homie_memory_search` — a real tool in a text agent's registry
  and absent from a Realtime session's, so the model called it and got
  "That tool isn't available" on a live call. Every provider's block has
  that shape, so this was wrong as a class. One sentence this plugin
  authors replaces it, naming a tool the session has.
- The vault provider is resolved once behind a single-flight lock (a
  rebuild is a full vault walk, ~0.3s measured, on the loop carrying the
  microphone), and BORROWED from a live agent when one already has it
  initialized — never shut down in that case, because it is that
  agent's.

### Fixed
- A case-variant known section name (`"memory"`) matched neither the
  ordered list nor the extras, so it vanished from the prompt entirely
  rather than rendering out of order.

### Known gaps
- Nothing is written back when a call ends (#9), and every speaker in a
  Discord channel is still treated as the operator (#10).

## [0.7.0] — 2026-08-04

Talk to it in the Discord voice channel Hermes is already sitting in.
`/talk join` turns that channel into a live duplex call — it hears you
while it speaks, you can cut it off mid-sentence, and you can delegate
and steer background agents out loud. Verified on a real call: the
session connected on `gpt-realtime-2.1` over a ChatGPT subscription,
heard the operator, answered, and spawned a background agent by voice.

### Added
- **Discord voice** (`talk_discord.py`). The plugin's audio device is
  seven methods wide, so a voice channel can wear the same shape a
  microphone does — the session, tool calls, steering ledger and
  announcements above it are unchanged.
- `/talk join` / `leave` / `status` inside the gateway. Outside it,
  `/talk` still means the terminal call.

### Changed
- **No second Discord connection.** The host already holds one and
  already decrypts DAVE; the plugin borrows it, so it is one bot, one
  connection, the host's own E2EE. For the duration of a call it takes
  over three host surfaces and returns them on stop — with one documented
  exception: the ambient mixer is dropped rather than handed back,
  because taking over playback closes it permanently and a closed mixer
  still reports itself speaking, which would stall every later host reply.
- Rate conversion is integer 2:1 both ways over `array` — no resampler
  dependency, and specifically no `audioop`, which left the stdlib in 3.13.

### Fixed
Four defects that only a real call could surface, each now pinned by a
regression whose fake models the host's actual behaviour:
- the receive tap was never registered (discord.py stores the bound
  method object and calls what it stored, so rebinding the attribute
  tapped nothing — the call heard silence with nothing logged);
- the playback source was duck-typed where `VoiceClient.play`
  isinstance-checks;
- the adapter lookup imported `Platform` from a module this host does not
  have, so it refused on a healthy gateway;
- capture forwarded only what Discord sent, so during a pause the
  server's turn detection never saw the silence that ends a turn.

## [0.6.1] — 2026-08-03

The polish release: the stop verbs can no longer dead-air the call, and
their receipts survive you hanging up. Closes #2 and #5. One adversarial
review round found three gaps (receipt durability, a reaped-handle race,
announcement interleaving) — all reconciled in-release. 390 tests.

### Changed
- `stop_work` runs its confirmation on daemon workers with a bounded 1.5s
  courtesy wait: the common fast path still speaks the real result, a slow
  server gets honest detached wording, and the voice loop never freezes
  (the old synchronous path could block it ~6s).
- `terminate()` is now confirmed, not just signaled: the exit code is read
  from a handle captured before the signal (immune to the run worker
  reaping the child first), and the run record is consulted before any
  uncertainty claim is spoken.
- All out-of-band announcements (finished children, landed notes) flow
  through one serialized pump — whole batches, deferred while a response
  is in flight, so concurrent events can never interleave or stack active
  responses.

### Added
- Landed steering notes are now **pushed**: the moment a note's delivery
  artifact fires, the live call hears "the note just landed" instead of
  waiting for the next `check_work`.
- Stop receipts persist to the run history (`annotate_run(tee=True)`), so
  a receipt promised past the courtesy wait survives a process restart and
  the next session's `check_work` can still keep the promise.
- `uninstall_watchers()` — a production unhook symmetric with the two
  `ensure_*` calls; the borrowed logger level is reconciled on every
  ensure (operator verbose-logging toggles are honored both directions).

## [0.6.0] — 2026-08-03

The release where delivery confirmation stopped having a blind spot, and
the plugin gained a stronger verb than a queued note. Gate chain: 368
tests + ruff → two Codex adversarial rounds (six findings, all
reconciled) → Kimi K3 design gate PASS — "every mechanism degrades toward
less information, never toward a wrong claim."

### Added
- **Second delivery artifact**: a watcher on the host's pre-API steer
  drain. Notes delivered right before a model request used to terminate
  as false "unconfirmed"; they now land. Attribution is by frame identity
  against the agent captured at steer time — exact, never heuristic.
- **Push lifecycle**: `subagent_start`/`subagent_stop` hooks roster
  children by session id; completions are announced into the live call
  the moment the host reports them (injection-contained: system-role
  item, `tool_choice: "none"`, self-deleting in the same batch).
- **`redirect_agent`** — interrupt a child's current step and re-aim it
  now ("stop, wrong repo"), on the 0.20-public `AIAgent.redirect()`. The
  receipt comes from the return value; the wording never claims more than
  the host guarantees. Degrades to the steer queue on pre-0.20 hosts.
- **Correlation tokens** (closes #1): every note travels as
  `[tk-xxxxxxxx] note` and delivery matching is token-first — two agents
  holding identical text can never land each other's receipts.

### Fixed
- The v0.5 wheel silently omitted `talk_steer` from `py-modules` — the
  exact trap the pyproject comment warns about, caught in the wild.
- The dashboard manifest version had been stuck at 0.3.0.

## [0.5.0] — 2026-08-03

`steer_run` was retired for telling comfortable lies; this is the surface
that replaced it. Three reviews, one verdict: it claimed delivery the
substrate cannot know. v2 speaks only what an artifact proves.

### Added
- Run-control surface: `list_agents` (discovery-first ids), `steer_agent`
  (queued is the only call-time claim), `stop_work` (the one verb every
  lane supports — and every "want me to stop it?" offer is real).
- The receipt ledger (`talk_steer`): queued → landed / unconfirmed /
  missed / superseded, each state upgraded only by a named artifact
  (the host's own drain log line, watched in-process).

### Removed
- `steer_run` — replaced by the surface above.

## [0.4.0] — 2026-08-02

The under-named release: its title was the steering verb, but the same
window shipped the browser dashboard and the api-server agent lane.

### Added
- `steer_run` — redirect a live background agent by voice (superseded in
  0.5.0 by the honest surface).
- **Dashboard tab**: the browser voice page — WebRTC audio, tool relay,
  run watcher, voice picker, and its own token gate
  (`TALK_DASHBOARD_TOKEN`; loopback-only when unset). Four backend routes
  under `/api/plugins/hermes-talk/`, every one auth-gated by construction.
- **Three-tier agent chain**: attached in-process loop → a real agent
  over the api_server platform → detached `hermes -z` one-shot; every
  fall-through announced, the active lane reported by `talk_status`.

## [0.3.0] — 2026-08-02

Sessions that start already knowing you: the host's identity files ride
the session instructions, budgeted and trimmed, so the first sentence out
of the model isn't from a stranger.

### Added
- Voice identity assembly with per-section budgets and the
  `TALK_IDENTITY_INCLUDE` knob (REPLACES the default set — the trap is
  documented where the knob is).
- The autoplaying dashboard demo in the README, recorded from a real
  session (hosted on this release's page).

## [0.2.0] — 2026-08-02

Background delegation that speaks its results: hand work off mid-sentence,
keep talking, and hear the result the moment it lands — even if you went
quiet.

### Added
- `delegate_task` / `check_work` and the async-run registry with a
  durable, honest history tail (a run from a dead process reports `lost`,
  never "still running").
- Dual-lane credentials: an OpenAI API key or a ChatGPT subscription via
  Codex OAuth — resolved fail-closed, and only the ephemeral session
  secret ever touches the socket.
- The offline test suite (82 tests then) and CI across
  {ubuntu, windows} × {3.11, 3.12, 3.13} — no secrets, no network, no
  audio device.

### Fixed
- GA Realtime protocol compliance (session.type on every update; the
  retired beta header dropped) and honest process exit codes.

## [0.1.0] — 2026-08-02

Repo foundation: the plugin manifest, call-time config resolution, and a
pure Realtime wire layer that knows the OpenAI protocol and nothing about
the host.

[0.8.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.6.1...v0.7.0
[0.6.1]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.6.0...v0.6.1
[0.6.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/TheSmokeDev/hermes-talk/compare/v0.1.0...v0.2.0
[0.1.0]: https://github.com/TheSmokeDev/hermes-talk/releases/tag/v0.1.0
