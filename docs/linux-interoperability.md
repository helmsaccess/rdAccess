# Orca counterpart and protocol version 4

RD Access Orca Mod speaks protocol version 4 with NVDA and with the
[Orca Remote](https://github.com/helmsaccess/orca-remote) extension of Orca on
Linux, in both directions: NVDA connects through the Microsoft Remote Desktop
client to a Linux desktop with Orca, and Orca on Linux connects through FreeRDP
to NVDA in a Windows session. The normative specification is `docs/protokoll.md`
in the Orca Remote project; this document describes how this add-on handles it.
Speech and braille have the same version number. There is one format, JSON
Lines, and one check when a connection starts: each side sends
`protocol_version` with its protocol version, the channel name and its software
(`RD Access Orca Mod` and the add-on version). On a server driver every
transport XON starts a new connection with fresh state.

A peer with another protocol version is refused, and so is a peer whose first
message is anything else. The client, where the user sits, announces which
add-on to update: the one on this computer when the peer's version is higher,
otherwise the one on the remote computer. The server only logs the refusal,
because its announcement would name the two computers from the wrong seat. The
log names both protocol versions and both programs. The version is checked
first; with version 4 an unknown field of `protocol_version` and a second
`protocol_version` on a connection are protocol errors. Earlier
protocol versions are not supported. After the hello, a line that is not a JSON
object, a line of more than 256 KiB, an unknown message type, a missing,
unexpected or out-of-range field and an unknown attribute are protocol errors
that drop the connection without that message. Messages are plain JSON and are
checked completely before anything is queued or applied. RD Pipe and the
virtual channel names are unchanged.

## Speech

### NVDA as the client (speaks for a remote session)

The client sends `output` once its connection notifications have been processed
on NVDA's main thread, and again whenever it changes:

| Field | Content |
| --- | --- |
| `languages` | The language of the current voice first. With automatic language switching also the languages of the other voices; without it NVDA ignores language changes, so only the current one is named. |
| `voices` | The voices of the synthesizer in those languages, only while the remote system may control driver settings. |
| `features` | `rate`, `pitch`, `volume`, `break` and `phonemes` as the synthesizer supports the commands, and always `characters`, `capitals`, `tone`, `sound` and `attributes`. |

NVDA does not report a change of voice or language switching; it is noticed
with the next `ping` of the server and before each utterance.

A `speak` becomes one speech sequence for NVDA:

| Field | Handling |
| --- | --- |
| `lang` | Language of the utterance or of a part. The matching language of `output` is set with a language change command; a language NVDA cannot speak is spoken in the current one. |
| `by` | Offsets for rate, pitch and volume, of the utterance and of a part. Both are added to the value of the local synthesizer, the sum is limited to 0 to 100 once, and the result is given to the synthesizer as a factor of a prosody command. The synthesizer's settings are not changed. The add-on's own pitch change for remote speech is added in the same way. |
| `punctuation` | `none`, `some`, `most` or `all`: the text is processed with `speech.processText` at that symbol level. Without the field the text is spoken as it is. |
| `kind` | `key`: the text contains key names; single characters are named with NVDA's symbol processing, longer names with NVDA's localized key labels. `character`: the text is spelled. |
| `characters` | A part that is spelled. |
| `capitals` | `spell` or `icon`: how capitals are announced in spelled text. It has no effect on running text. |
| `voice` | Used when it is one of the offered voices and speaks the language of a text of the utterance. The synthesizer's voice is changed for this one utterance and set back when it ends, is cancelled, when local speech interrupts it, and before NVDA saves its configuration or the settings of the synthesizer. A profile switch sets the voice of the new profile. Parts in another language are spoken by the synthesizer's voice for that language. |
| marks, `break`, `phonemes` | Marks are reported with `progress`. Breaks and phonemes are passed to synthesizers that support them; otherwise the break is left out and the replacement text of the phonemes is spoken. Phonemes are spoken in the language and with the offsets of the utterance. |

Every utterance ends with exactly one `done`: `end` after it was spoken (also
when nothing of it is audible, in its turn), `cancelled` otherwise. `cancel` is
answered at once for all open utterances, without waiting for the synthesizer.
`pause` holds the speech of this connection and continues at the same place.
`ping` is answered with `pong`. `tone` plays a beep within the limits of the
protocol. `sound` plays one of NVDA's own sounds by its name; the name is never
used as a path, and unknown names play nothing.

All speech from remote connections passes through one queue on NVDA's main
thread. Only one remote request is given to the synthesizer at a time; local
NVDA speech takes precedence and remote requests continue when the synthesizer
is idle. Cancel and pause affect only the connection that sends them. More than
16 open utterances and utterance numbers that do not ascend are protocol errors.

When a connection closes, its waiting requests and queued main-thread work are
discarded. Callbacks of a closed connection cannot reach a new one. Changing the
permission to control driver settings keeps the running request; only a real
synthesizer change ends it.

### NVDA as the server (remote speech synthesizer)

The remote synthesizer speaks once the client has sent `output`; speech before
that is given up. Its supported commands and languages follow `output`. A speech
sequence becomes one `speak`: language changes, prosody commands and character
mode become fields of the following texts, index commands become marks numbered
from 1, control characters become spaces. A prosody offset is sent as it is; a
prosody factor is sent as an offset from the middle of the scale, because the
client's value is not known. A sequence beyond the limits of one utterance,
such as a very long line, continues in further utterances, divided after a
space where there is one; NVDA is told that it is done after the last of them.
Only a sequence that would need more than 16 utterances, about one megabyte of
text, is given up.

`progress` reports the named mark and every earlier one to NVDA, `done` with
`end` the remaining marks and the end. After a `done` with `cancelled` that NVDA
did not ask for, nothing that was sent counts any more and NVDA's speech is
cancelled once, because the missing marks would never arrive. NVDA's beeps are sent as `tone` within the limits, NVDA's own
sounds as `sound`; any other wave file, and both for a client without the
feature, play on the server. The server sends `ping` every half second and
treats five seconds without any message as a lost client.

### Settings between two NVDA

A client that names `attributes` lets an NVDA server read and change the
settings of the client's synthesizer through `supportedSettings`,
`setting_<name>` and `available<Name>s`, as before, while the remote system may
control driver settings. Only settings the driver offers at that moment can be
named; a value must fit the setting (number within its range, boolean, or one
of the available values), and what was stored for a setting is dropped when the
client withdraws it. The same rule applies to the braille display's settings.
While a voice of the server speaks, the `voice` setting reads as the local
voice. A setting whose name is a method of NVDA's driver, a name the remote
driver uses itself (such as `language`) or a name of its accessor is left out
on the server; it cannot be operated remotely.

## Known limits

- A voice the server asks for applies to the whole utterance, because NVDA's
  synthesizer has one voice at a time.
- Phonemes have no language of their own in the protocol; an NVDA server
  cannot pass the language of a phoneme command.
- A peer that floods `speak` and `cancel` while NVDA's main thread is blocked
  makes the work queued for the main thread grow until the thread runs again.
  Each message is bounded and at most 16 utterances are open; the number of
  queued cancels is not bounded.
- The server remembers the names of all settings a client offered during one
  connection, at most 64 with each offer, so that a late answer is not taken
  for a protocol error. The set is emptied with the next connection.
- Outgoing lines are not checked against the limit of 256 KiB. Texts are
  bounded per utterance; lists of voices, settings and gestures are not.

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
