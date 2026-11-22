# Protocol extensions for Linux servers

RD Access Orca Mod adds optional capabilities to RDAccess protocol version 2 for
the [Orca Remote](https://github.com/helmsaccess/orca-remote) extension on Linux
servers. The server requests each capability with `attribute_request`; only an
explicit boolean `true` in the reply enables it. Peers that never ask receive
the unchanged RDAccess protocol. RD Pipe, the virtual channel names and the
legacy protocol are unchanged.

## Speech

| Attribute | Meaning |
| --- | --- |
| `speechUtteranceIds` | `speak` and `cancel` may carry a positive 31-bit `utterance`. Every resulting `index` message, including `index=0` after completion or cancellation, carries the same identifier. A cancel for another or an inactive utterance is acknowledged with `index=0` for that identifier without stopping newer speech. |
| `speechSessionReady` | `false` while the client is initializing, `true` once its connection notifications have been processed on NVDA's main thread. Answering does not speak or change synthesizer settings. The server polls it during startup and as a heartbeat. |
| `orcaTextProcessing` | `speak` may carry `orcaPunctuation` (`none`, `some`, `most`, `all`). Text is processed with `speech.processText` at the matching symbol level in the language of the surrounding `LangChangeCommand`; text in character mode is not expanded. |
| `orcaKeyProcessing` | `speak` with `orcaKey=true` contains key names; single characters are named with NVDA's symbol processing, longer names with NVDA's localized key labels. |
| `orcaCharacterProcessing` | `speak` with `orcaCharacter=true` is spelled with NVDA's spelling speech. |
| `orcaVoiceSelection` | `availableVoices` returns NVDA's voice catalog; `speak` may name a voice in `orcaVoice`. The catalog is empty unless the remote system may control driver settings. |
| `orcaVoiceDefaults` | `speak` with `orcaVoiceDefault=true` uses NVDA's current voice. |

Incoming requests are validated on the I/O thread before anything is queued.
All speech from remote connections passes through one queue on NVDA's main
thread. Only one remote request is given to the synthesizer at a time; local
NVDA speech takes precedence and remote requests continue when the synthesizer
is idle. Cancel and pause affect only the connection that sends them. A request
waiting in the queue is not blocked by a paused manager without native output.
The number of waiting requests is limited; overload is answered with completion
instead of speech.

When a connection closes, its waiting requests and queued main-thread work are
discarded. Callbacks of a closed connection cannot reach a new one. Changing the
permission to control driver settings keeps the running request; only a real
synthesizer change completes it.

## Braille

| Attribute | Meaning |
| --- | --- |
| `orcaBrailleInput` | Braille gestures are sent as named actions instead of raw NVDA gestures: panning, line navigation, routing, dots and basic editing. Gestures without such an action follow the normal NVDA path. While NVDA has virtual braille keyboard modifiers pending, dots and editing keys use NVDA's keyboard emulation. |
| `orcaBrailleDimensions` | `[columns, rows]` as one value, at most 512 cells and 16 rows; `[0, 0]` means no display. Changes are pushed to peers that requested the attribute. |

The server sends ordinary `display` messages with dot patterns already
translated by Orca and BRLTTY; the client checks the cell values and does not
translate them again. A frame whose length belongs to the previous display size
is dropped. The client keeps the last valid frame of the focused connection and
shows it again when focus returns to the remote session. Frames of a closed
connection are discarded.

## Release build

```sh
uv run python tools/build-release.py
```

The wrapper runs the SCons build, compares the manifest with `buildVars.py`,
compares the packaged RD Pipe DLLs with the repository copies, checks the CRC of
every archive entry and rejects bytecode caches. If a step fails, the previous
files in `dist/` stay unchanged. It writes `dist/<addon_name>-<version>.nvda-addon`
and `dist/SHA256SUMS`. No DLL is rebuilt and nothing is published.
