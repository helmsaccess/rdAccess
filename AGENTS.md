# AGENTS.md

This file provides guidance to coding agents when working with code in this repository.

## Project

RDAccess (Remote Desktop Accessibility): NVDA add-on bridging speech and braille between NVDA on a remote-desktop server and NVDA on the client. Supports Microsoft Remote Desktop / AVD / Cloud PC, Citrix Workspace, Parallels RAS, VMware Horizon. Min NVDA 2025.1, Python 3.13.

Sibling source repos (paths relative to this repo):

* `..\nvda` — NVDA source. Look here for any NVDA-side API used by this add-on (`hwIo.ioThread`, `braille`, `synthDriverHandler`, `extensionPoints`, `winBindings.kernel32`, etc.). The add-on imports many internal NVDA modules; check there before guessing signatures.
* `..\rd_pipe-rs` — `rd_pipe.dll` source (Rust). Implements the Windows RDS Dynamic Virtual Channel COM server and bridges each DVC to a named pipe `\\.\pipe\RdPipe\<session>\<channel>`. The DLL is shipped pre-built under `addon/dll/{x86,x64,arm64}/rd_pipe.dll` and registered as in-proc COM server (CLSID `{D1F74DC7-9FDE-45BE-9251-FA72D4064DA3}`) on the **client** side. Channels: `NVDA-SPEECH`, `NVDA-BRAILLE`. The `arm64` folder holds the upstream **ARM64X** build (a hybrid image containing both ARM64 and ARM64EC code), because on ARM64 Windows the single registered path under the 64-bit registry view is loaded by both native ARM64 and x64-emulated client processes. `.github/workflows/update_rd_pipe_dlls.yml` therefore sources that folder from the upstream zip's `arm64x/`, not `arm64/`.

## Build / Lint

Toolchain: `uv` + SCons. Run from repo root.

| Task | Command |
|---|---|
| Install dev deps | `uv sync` |
| Build add-on (`.nvda-addon`) | `uv run scons` |
| Translation template | `uv run scons pot` |
| Merge POT | `uv run scons mergePot` |
| Dev (timestamped) build | `uv run scons dev=1` |
| Lint + format + type check | `uv run prek run --all-files` (ruff + ty, configured in `prek.toml` / `pyproject.toml`) |
| Type check only | `uv run ty check` |
| Clean | `uv run scons -c` |

Git hooks run via **prek** (Rust pre-commit alternative; config in `prek.toml`). Run `uv run prek install -f` once to wire the git hooks.

Unit tests live in `tests/` (stdlib unittest): `uv run python -m unittest discover -s tests -t .`. They run without NVDA by stubbing NVDA runtime modules in `sys.modules` (`tests/_stubs.py`) and reusing the real `baseObject`/`extensionPoints` from the sibling `..\nvda\source` checkout, which must therefore be present. `..\nvda` is usually newer than every NVDA release, and the stand-ins offer whatever a test gives them: `tests/test_nvdaNames.py` therefore checks every name the add-on takes from an NVDA module against the source of the oldest supported release in `..\nvda-minimum\source` (CI clones the release tag; skipped when absent). Stand-ins for NVDA modules offer only names that release has. `tests/test_speechBothEnds.py` and `tests/test_brailleBothEnds.py` connect the add-on's server role to its client role. Tests cover `addon/lib/protocol`; integration behavior (pipes, drivers, NVDA core) is still validated manually against NVDA on a real RDP/Citrix session. The suite also runs as a prek hook and in the dedicated `unitTests.yml` CI workflow.

Type checking uses **ty** (`[tool.ty]` in `pyproject.toml`), scoped to `addon/` + `buildVars.py`. NVDA internals are resolved against a sibling `..\nvda\source` checkout, so type checking requires the NVDA source repo alongside this one (CI clones it). `wx` / `serial.win32` resolve from the `wxPython` / `pyserial` dev deps.

Indentation is **tabs** (ruff `indent-style=tab`, `W191` ignored). Line length 110. `from __future__ import annotations` is enforced (`future-annotations = true`).

## Architecture

### Two operating modes (a single NVDA instance can run both)

Configured in `addon/lib/configuration.py` as `OperatingMode` flags. `globalPlugins/rdAccess/__init__.RDGlobalPlugin` chooses what to initialize based on the bitmask.

* **CLIENT** (local NVDA, RDP/Citrix viewer process): registers `rd_pipe.dll` under HKCU so the RDP/Citrix client loads it as a DVC plugin. Watches `\\.\pipe\` for `RdPipe_NVDA-{SPEECH,BRAILLE}*` pipes appearing (created when the server end opens the DVC), and for each pipe spawns a `RemoteSpeechHandler` or `RemoteBrailleHandler`. Output (speech/braille) read from the pipe is rendered on the local synth/display.
* **SERVER** (NVDA inside the remote session): exposes a synth driver (`addon/synthDrivers/remote.py`) and a braille display driver (`addon/brailleDisplayDrivers/remote.py`) that open the DVC end and forward NVDA's speech/braille over it. Server-side speech driver auto-detection runs via `globalPlugins/rdAccess/synthDetect.py` when `recoverRemoteSpeech` is on.

Client-side detection of new pipes uses `directoryChanges.DirectoryWatcher` (ReadDirectoryChangesW) on `\\.\pipe\` with glob `RdPipe_NVDA-*` (`addon/lib/namedPipe.py`).

### Protocol (`addon/lib/protocol/`)

Protocol version 4 (JSON Lines only), one version number for speech and braille. The normative specification is `docs/protokoll.md` of the orca-remote project; both add-ons are always installed in matching versions, so there is no compatibility code. One UTF-8 JSON object per `\n`-terminated line (at most 256 KiB per line, no duplicate keys, no `NaN`/`Infinity`) with a mandatory `"type"` field. Message types are `RdMessageType(StrEnum)` in `messages.py`. `serializer.py` reads and writes plain JSON only (`RdJSONSerializer`, `LineReader`); no object is built from a class name on the wire. Every message is validated before anything is queued or applied:

* `speechMessages.py`: the typed messages of the speech channel with their limits (`parseClientMessage`, `parseHostMessage`, `messageFields`), `heard` and `findLanguage`.
* `speechClient.py` (client role, used by `handlers/remoteSpeechHandler.py`): `describeOutput`, `chooseVoice`, `buildSequence`, `OpenUtterances`, the fixed list of sound names.
* `speechHost.py` (server role, used by `synthDrivers/remote.py`): `describeSequence`, `SentUtterances`, `ClientWatch`, `toneMessage`, `soundName`.
* `settings.py`: the validated plain forms of driver settings, their available values and the gesture map.

Speech: the client announces `output` (languages, voices, features); the server sends `speak` with parts and offsets (`by`), the client answers `progress` and `done`. Offsets are applied to the local value as explicit factors of prosody commands; the driver is changed only for a requested voice, for one utterance, and only with the permission to control driver settings. `tone` is bounded, `sound` names one of NVDA's own wave files and is never a path. Attributes exist on the speech channel only between two NVDA and only when the client names `attributes`.

Settings: `setting_<name>` and `available<Name>s` are allowlisted in the common bases (`RemoteHandler._offeredSettings`, `RemoteDriver._offeredSetting`): only settings the driver offers at that moment, only with the permission, values checked against the setting. A setting whose id is a name of the remote driver itself is left out (`RemoteDriver._isOwnName`). This covers braille as well.

The shared examples of the protocol live unchanged in `tests/protocol/` and run against both roles in `tests/test_protocolExamples.py`.

**Version check**: `sendHello()` sends `protocol_version` (`version`, `channel`, `software`) as the first message: the client when its pipe connects, the server after each XON. A peer with another version, or one whose first message is not a `protocol_version` line, is refused: the handler logs both versions and software strings, the client also announces them (`ui.message`), and the connection is dropped; a second `protocol_version` is a protocol error; the peer's software is available as `peerSoftware`. After the hello, a line that is not a JSON object or is too long, an unknown or malformed message, an unknown attribute and an invalid value are `ProtocolError`s: logged without the payload, then `_disconnectOnProtocolError()` (drivers call `_handleRemoteDisconnect`, client handlers go through `_onReadError`).

`RemoteProtocolHandler` (in `protocol/__init__.py`) is the abstract base, used by both driver classes (server side) and handler classes (client side). All dispatch funnels through `_handleMessage(messageType, kwargs)` → `_commandHandlerStore`; the built-in message types (`attribute_request`/`attribute_value`/`protocol_version`) are ordinary `@commandHandler` methods on the base, so subclasses can override any message type through the same registry. Sends go through `sendMessage(messageType, **payload)`. Three decorator-driven registries are populated at `__new__` time by introspecting the class:

* `@commandHandler(RdMessageType.X)` → `CommandHandlerStore` — dispatch incoming messages; handlers receive decoded kwargs, and a message whose fields do not fit the handler signature is a `ProtocolError`.
* `@attributeSender(attr)` → `AttributeSenderStore` — return the Python value when peer requests `attr`.
* `@attributeReceiver(attr, defaultValue=…)` → `AttributeValueProcessor` — accept the decoded value when peer pushes `attr`; `.defaultValueGetter` and `.updateCallback` are settable via the returned descriptor. When the decoded value needs no transformation, assign a bare `AttributeReceiver(attr, defaultValue=…)` as a class attribute instead of decorating an identity method.

Attributes are `str`; wildcards are allowed (`*` matched via `fnmatch`) — `_incoming_setting` is the catch-all for `setting_*` attributes used to forward driver settings (voice, pitch, dot-firmness, etc.) bidirectionally.

Incoming messages, attribute receivers and update callbacks all run inline on the device's IO thread, in arrival order. Handlers must therefore never block: anything touching NVDA core state hops via `_queueFunctionOnMainThread` (queues onto `queueHandler.eventQueue`), and calling `getRemoteAttribute`/`_safeWait` on the IO thread raises `RuntimeError` (the reply could never be processed there).

### Handlers (client side, `addon/globalPlugins/rdAccess/handlers/`)

* `_remoteHandler.RemoteHandler` — base, holds an `IoThread`-backed `NamedPipe` IO object, owns a local NVDA `_driver` (synth or braille display) onto which incoming attributes/commands are projected.
* `RemoteSpeechHandler`, `RemoteBrailleHandler` — driverType-specific subclasses. `RemoteBrailleHandler` keeps the local braille handler's display in sync via `extensionPoints` (`pre_writeCells`, `post_setDisplay`, etc.).

### Drivers (server side)

* `addon/synthDrivers/remote.py` — `synthDriverHandler.SynthDriver` subclass that opens the DVC, reflects the remote synth's `supportedSettings`/`availableVoices`/etc. as its own.
* `addon/brailleDisplayDrivers/remote.py` — `braille.BrailleDisplayDriver` subclass; supports auto-detect via the standard NVDA mechanism.

### `rd_pipe.dll` integration (`addon/lib/rdPipe.py`)

`dllInstall(install, comServer, rdp, citrix, architecture=…)` runs `regsvr32 /s [/u] /i:"<flags> NVDA-SPEECH NVDA-BRAILLE" rd_pipe.dll`. Flags follow the rd_pipe-rs `DllInstall` contract:

* `c` COM in-proc server, `r` RDP/MSTS, `x` Citrix (x86 only), `m` HKLM (omit for HKCU).

Citrix support is x86-only (Citrix Workspace is 32-bit), so on AMD64/ARM64 hosts `_updateRegistryForRdPipe` issues two calls: native arch for `r`, x86 DLL for `x`. `isCitrixSupported()` requires both `HKLM\…\CitrixOnlinePluginPackWeb` and a writable `HKCU\…\ICA Client\Engine\Configuration\Advanced\Modules` (the latter only exists after the user has launched a Citrix session at least once).

Persistent vs. transient registration: when `persistentRegistration` is off (default), `atexit` unregisters on NVDA exit — required for portable NVDA copies and unprivileged installs.

### Lifecycle gotchas

* `RDGlobalPlugin.__init__` short-circuits on secure desktop (`isRunningOnSecureDesktop()`); v1.7 dropped secure-desktop support entirely.
* `_handlePostConfigProfileSwitch` diffs old vs. new config to surgically (de)initialize client/server halves and re-register the DLL when the RDP/Citrix flags change. Don't bypass this when adding new config keys.
* `terminate()` on a `RemoteProtocolHandler` sleeps `timeout/10` before closing the pipe — otherwise the remote end can be left in an unrecoverable state. Preserve this when refactoring.

## buildVars / manifest

`buildVars.py` is the single source of truth for add-on metadata (name, version, NVDA min/lastTested, included files). `manifest.ini.tpl` and `manifest-translated.ini.tpl` are rendered by SCons via `site_scons/site_tools/NVDATool`. Bump `addon_version` and `addon_lastTestedNVDAVersion` here, not in the manifest.

## Translations

User-facing strings via `_()` / `pgettext()` / `ngettext()` / `npgettext()` with a preceding `# Translators:` comment. `scons pot` regenerates `addon/locale/<addon>.pot`. Translations are managed via Crowdin (deps `crowdin-api-client` etc. in `pyproject.toml`).
