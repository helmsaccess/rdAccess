# Orca counterpart and protocol version 3

RD Access Orca Mod speaks protocol version 3 with NVDA and with the
[Orca Remote](https://github.com/helmsaccess/orca-remote) extension of Orca on
Linux, in both directions: NVDA connects through the Microsoft Remote Desktop
client to a Linux desktop with Orca, and Orca on Linux connects through FreeRDP
to NVDA in a Windows session. The normative specification is `docs/protokoll.md`
in the Orca Remote project; this document describes how this add-on handles it.
There is one format, JSON Lines, and one check when a connection starts: each
side sends `protocol_version` with its protocol version, the channel name and
its software (`RD Access Orca Mod` and the add-on version). The first byte of a
connection must open a JSON object; anything else is a peer of an earlier
protocol and is not buffered. On a server driver every transport XON starts a
new connection with fresh state.

A peer with another protocol version is refused. The user hears which add-on to
update: the one on this computer when the peer's version is higher, otherwise
the one on the remote computer; the log names both protocol versions and both
programs. A message before the peer's `protocol_version`, a hello with the
right version but another channel or invalid software, a line that is not a JSON
object, an unknown message type, a missing or unexpected field and an unknown
attribute are protocol errors that drop the connection without that message. RD
Pipe and the virtual channel names are unchanged.

## Speech

Every `speak` carries `utterance`, a positive 31-bit identifier. Every resulting
`index` message, including `index=0` after completion or cancellation, carries
the same identifier. A `cancel` for another or an inactive utterance is
acknowledged with `index=0` for that identifier without stopping newer speech;
`cancel` without `utterance` cancels everything. The fields of `speak`:

| Field | Meaning |
| --- | --- |
| `punctuation` | `none`, `some`, `most` or `all`. Text is processed with `speech.processText` at the matching symbol level in the language of the surrounding `LangChangeCommand`; text in character mode is not expanded. |
| `kind` | `key`: the text contains key names; single characters are named with NVDA's symbol processing, longer names with NVDA's localized key labels. `character`: the text is spelled with NVDA's spelling speech. |
| `voice` | A voice from `availableVoices`, which returns NVDA's voice catalog. The catalog is empty unless the remote system may control driver settings. |
| `voiceDefault` | `true` uses NVDA's current voice. Excludes `voice`. |

`speechSessionReady` is `false` while the client is initializing and `true` once
its connection notifications have been processed on NVDA's main thread.
Answering does not speak or change synthesizer settings. The server polls it
during startup and as a heartbeat.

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
| `displayDimensions` | `[columns, rows]` of the local display as one value, at most 512 cells and 16 rows; `[0, 0]` means no display. Sent when the connection starts and after every change. |
| `brailleInputForms` | Requested by the client from the server when the connection starts. A server that lists `gesture` receives the gesture form of `braille_input`, which lets NVDA's gesture map of the user apply on the server. Otherwise the client sends the action form. |

The action form names panning, line navigation, routing, dots and basic editing
(`pan_left`, `pan_right`, `line_up`, `line_down`, `route`, `focus`, `dots`,
`key`). Gestures without such an action follow the normal NVDA path. While NVDA
has virtual braille keyboard modifiers pending, dots and editing keys use NVDA's
keyboard emulation. An NVDA server executes an action through the matching NVDA
script (`braille_scrollBack`, `braille_scrollForward`, `braille_previousLine`,
`braille_nextLine`, `braille_routeTo`, `braille_toFocus`, `braille_dots`,
`braille_enter`, `braille_eraseLastCell`); out-of-range values are protocol
errors.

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
