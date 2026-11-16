# Linux speech servers (experimental)

Branch `orca-interop` adds optional speech-utterance correlation for the Linux
Speech Dispatcher endpoint in the sibling `orca-remote` project. Ordinary NVDA
peers omit `utterance` and retain the upstream protocol. No change to RD Pipe,
DVC names or legacy serialization is necessary. Native Orca braille uses the
additional optional capabilities described below.

A v2 server requests the `speechUtteranceIds` attribute. A patched client replies
true. The server may then attach a positive 31-bit `utterance` integer to `speak`
and `cancel`. Every resulting index callback, including index zero after local
speech cancellation, carries that identifier. A cancel for a different active
utterance is ignored. Capture the identifier when creating callbacks: looking
up the currently active identifier later incorrectly labels delayed callbacks.

Linux ignores callbacks for completed/canceled utterances. It does not interpret
an uncorrelated index zero as cancellation of a newer utterance when correlation
has been negotiated. This optional capability is not a protocol-v2 requirement
for existing Win-to-Win NVDA peers.

Test with NVDA 2026.3 and run the existing regression suite. Set `NVDA_SOURCE` to
an explicit upstream NVDA source tree for portable test environments. This branch
is experimental and makes no claim to have been accepted by the upstream author.

The Linux endpoint additionally requests `speechSessionReady`. The client returns
false during initialization, then true after its initial connection notifications
have crossed wx and NVDA's main-thread FIFO. A readiness request does not itself
speak or change synth settings. The server polls this capability for liveness;
connection presence alone must not select a remote synthesizer.

A correlated cancel receives `index=0` with the same utterance identifier after
cancellation. A cancel for an already inactive identifier receives the same
acknowledgment without canceling newer speech. This permits bounded graceful
channel close. Existing peers without identifiers retain their previous behavior.

The speech-only intermediate version was validated on Windows with NVDA
2026.3, Python 3.13.13 and 230 existing/new unit tests. Live mstsc-to-XRDP tests cover real synth callbacks, rate, cancellation,
rapid speech replacement, idle replies and client restart. Full Win-to-Win GUI
acceptance and physical braille remain operator acceptance tasks; existing
regressions do not prove those experiences. No upstream publication is implied.

## Native Orca braille

The optional v2 `orcaBrailleInput` capability opts both endpoints into semantic
Orca input. Without it, ordinary Windows peers keep their existing raw gesture
protocol. Resolved NVDA braille scripts are translated to a bounded allowlist of
pan, line navigation, routing, dots and basic editing actions; unknown bindings
retain the normal NVDA path. Linux does not receive arbitrary NVDA script names,
BRLTTY command numbers or Python objects. When NVDA has virtual braille keyboard
modifiers pending, dots and editing gestures stay in NVDA's native keyboard
emulation path. Dots use NVDA's modifier-aware translation; Enter and Backspace
retain NVDA's own editing and buffer behavior. mstsc carries the resulting
keyboard input. Panning and routing still use the semantic channel
and do not consume a pending modifier. In the isolated NVDA 2026.3/mstsc to
Orca 51.1/GTK test, virtual Control followed by dot 1 selected all 100 known
characters. The next unmodified dot 1 replaced the selection with `a`, confirming
that Control was consumed. Other modifier combinations and physical hardware
remain unverified.

`orcaBrailleDimensions` is an atomic `[columns, rows]` attribute. The Linux peer
requests it during negotiation and heartbeat; zero dimensions mean no local
display. Positive dimensions are bounded by 512 cells and 16 rows. Separate
legacy `numCells`, `numCols` and `numRows` updates are not authoritative for Linux:
fragmented delivery could otherwise briefly describe a nonexistent geometry.
Display changes also push the atomic value to opted-in peers.

Linux sends ordinary v2 `display` messages containing raw dot cells already
translated by Orca/BRLTTY. The client validates bounded integer cell values and
drops an in-flight frame whose length belongs to the previous display geometry.
It does not translate those cells again. The Linux endpoint uses Orca's native
BrlAPI integration and an unprivileged BRLTTY instance; details and current
acceptance limits live in the sibling project's braille report.

The current fork is `2.0.5-orca.6`. `speechSessionReady` now responds to requests
rather than pushing an unsolicited ready transition to ordinary Windows peers.
Linux polls during startup until the main-thread FIFO is ready. The current
Windows regression suite contains 248 tests, including speech correlation,
semantic braille input and atomic dimensions. Real-device and complete Win→Win
comparison remain separate from those regression results.

## Distributable build

```sh
uv run python tools/build-release.py
```

Run in the normal development environment. The wrapper invokes the official
SCons build, checks the manifest against canonical `buildVars.py`, verifies all
three packaged RD Pipe DLLs byte-for-byte against the existing source-tree
artifacts, verifies CRC integrity of every archive entry and rejects bytecode caches.
A failed SCons build or archive validation leaves the previous distribution unchanged. It writes
`dist/rdAccess-<version>.nvda-addon` and `dist/SHA256SUMS`, with `<version>`
read from `addon_version` in `buildVars.py`. The checksum file identifies the
current distributable without duplicating its version in these instructions.

For the packaging-only build on the Linux control host, the already cached
minimal environment was sufficient:

```sh
uv run --offline --no-project --python 3.14 --with scons==4.11.0 --with Markdown==3.10.3 python tools/build-release.py
```

This does not change the tested NVDA runtime target, Python 3.13 on Windows.
No DLL is rebuilt, no system package is installed and no public release is
published by the wrapper.


The Orca client path retains the last valid braille frame for focus return and
checks current focus again when executing a queued display callback. Old-size
frames are discarded. Windows peers keep their existing consuming queue.
Terminated braille handlers discard retained cells and skip queued main-thread
work, including driver-setting updates. A final retirement check also suppresses
a frame captured before termination; an already executing display write is not
interrupted. No NVDA display call is made while holding the frame lock.
The actual main-thread callback invalidates cached focus after I/O-thread focus
replies and restores cells after the current local focus event. The complete
248-test suite passed on Windows/Python 3.13. A live mstsc focus-away/return test
restored an exact 80-cell pattern without a second server display frame.


## Optional Linux text processing

A Linux server requests `orcaTextProcessing`; only an explicit boolean true
allows it to attach `orcaPunctuation` to `speak`. Allowed primitive values are
`none`, `some`, `most`, `all`; omitted metadata preserves the existing Windows
path. The client validates before queueing and processes text on NVDA's main
thread through `speech.processText`, using the corresponding `SymbolLevel`.
Language changes select the processing locale; character-mode strings bypass
symbol expansion. Commands and index positions keep their ordering, and the
existing correlated callback conversion runs afterwards. Linux clears the
capability on disconnect and negotiates it again on a new channel.

Three focused tests execute the actual callback and verify language resets,
character-mode preservation, index/callback forwarding, original sequence
immutability and ordinary Windows opt-out. Primitive validation has three
additional tests. These boundary tests do not prove audible pronunciation or
full live synthesis; the four punctuation levels also completed real RDP speech with both expected
index marks. Exact audible pronunciation remains unverified.


The text-processing build is `2.0.5-orca.5`. After `processText`, normal text
segments receive NVDA's own `CHUNK_SEPARATOR`, matching its normal speech path:
trimming during symbol processing must not concatenate words across index marks.
The complete Windows/Python 3.13 regression suite now passes 247 tests. The live
test profile has the text-processing code plus the subsequent focus correction.

## Windows static validation

The orca.19 speech source passes the full project `ty check` with cached ty 0.0.73,
Python 3.13, wxPython 4.3.2 and pyserial 3.5 on Windows, resolving NVDA
internals against the matching source tree. All 329 Windows unit tests also
pass against a newly transferred archive of the current public source files. Translation names injected by NVDA are declared only under
`TYPE_CHECKING`; the voice catalog is a read-only protocol property. The
settings category list is typed as accepting `SettingsPanel` subclasses.
The unsupported-platform error now reports the actual platform value.
These checks do not replace live RDP, hearing or physical Braille acceptance.

## Permission refresh during speech

Changing the local permission to manage driver settings refreshes capabilities
on every connected handler. It does not replace or stop the synthesizer. The
speech handler now completes its old request only when the synthesizer instance
changes; refreshing permissions on the same instance preserves active speech.
This avoids falsely telling Orca that a still-running utterance has ended.
Initial connection and a real synthesizer replacement keep their completion
notification. Three focused regressions cover these cases; the old code fails
the same-driver refresh and repeated-refresh checks. Live RDP tests with OneCore
and eSpeak also pass: both enabling and revoking the permission are acknowledged
within the first four seconds, while all four progress marks and the normal end
arrive later (about 26 and 19 seconds respectively). OneCore's active request ID
stays unchanged through both updates. The previous permission is restored after
each test. This does not prove other simultaneous synthesizer changes or human
audio acceptance. Details and test-controller timing gates are maintained in the
sibling Orca project's `docs/paritaet.md`.

## Queued work after speech disconnection

Orca.17 checks the speech handler's connection lifetime when each queued main-
thread callback actually executes. Closing a pipe alone does not remove callbacks
from NVDA's event queue. A closed handler must therefore discard its pending
speech, cancel, pause and driver-setting calls before they can affect a new
connection. Active handlers preserve the inherited FIFO and immediate-priority
behavior. The normal disconnection notifications remain unchanged.

Three regression cases execute the actual protocol queue and speech termination
methods. The previous version fails both closed-handler cases; the new version
passes, including independent work for a new handler. This covers work not yet
started at termination, not cancellation of a callback already executing. The isolated test profile now runs orca.18. A live injection into the existing
broken-pipe path closed the actual channel: queued marker and pause callbacks
were discarded, and a follow-up SSIP request completed with all three marks
without restarting NVDA or mstsc. The Braille handler still reported 80 cells.
This controlled channel failure is not a physical network-loss test.

## Independent remote speech ownership (orca.18 candidate)

`lib.protocol.speechQueue.RemoteSpeechQueue` is a bounded main-thread queue for
connection-owned requests. Orca.18 uses it through the native adapter shared by all `RemoteSpeechHandler`
instances. The isolated Windows test profile now runs this candidate; all 120 installed
files match the built package. Per-handler correlation alone does not isolate
simultaneously connected sessions.

The queue compares connection and request identities, rather than assuming that
utterance numbers are globally unique. Cancellation returns the affected active
request separately from removed pending requests. The adapter must stop that
active backend request before taking the next one. Pausing a pending connection
never returns another connection's active request; paused pending work does not
block unpaused peers. Retirement clears only the retiring connection's work and
pause state. A fixed pending-request limit rejects overload explicitly.

`lib.protocol.speechController.RemoteSpeechController` adds ownership-aware
backend control. It submits only one remote request at a time, keeps other
requests outside the shared manager, and sends cancel/pause to the backend only
for its own active request. Native speech can preempt that request before it is
queued; waiting remote requests resume only when the backend reports idle.
Completion and cancellation notifications cannot recursively start another peer.
A failed submission is stopped and rejected before another request is submitted.

Ten queue tests and eighteen controller tests cover correlation reuse, stale completion,
FIFO order, pause, retirement, overload, local speech, partial synthesis failure
and reentrant notifications. The full Windows/Python 3.13 suite passes 324 tests,
with all 72 addon/test Python sources byte-checked against the control checkout.
Full ty validation also passes. Controller tests use an observable backend double;
this is not a parallel-RDP acceptance claim. The installed orca.18 handler now
uses this path. Separate live results are described below.

Cleanup attempts every removed request's completion notification even if another
notification fails. Backend and notification failures are preserved together in
an `ExceptionGroup`, including the original submission error where applicable.
A completion callback that fails after releasing ownership cannot trigger a
backend cancel against new local speech. If cancel fails while the old backend
is still busy, pending peers remain held until it reports idle; the failed cancel
is not treated as proof that synthesis stopped. Five error-path regressions cover
these contracts. Before the fix, the synchronous-completion case demonstrably
cancelled new local output, and an initial notification failure skipped later
removed requests' notifications.

`lib.speechAdapter.NativeSpeechAdapter` now implements that native boundary,
using `pre_speechQueued`, `speechCanceled`, `synthChanged` and `core.callLater`.
It recognizes only the exact sequence it submits itself. Native speech emitted
during preparation therefore remains observable and retires the obsolete remote
request before submission. Existing progress commands are mapped through the
normal NVDA callback commands; delayed callbacks from retired requests are ignored.
Native cancellation rejects all previously queued remote requests without a second
synth cancel. Synthesizer replacement likewise discards old work without cancelling
output from the new synthesizer.

The adapter queries the checked NVDA manager's `_hasNoMoreSpeech()` and
`_synthStillSpeaking()` methods and waits while native output is queued, still
speaking, or not yet initialized. A pause flag on an otherwise empty manager no
longer blocks new remote speech: orca.19 resumes the synthesizer through
`pauseSpeech(False)` before submission and rechecks request ownership after
pause observers run. Actual paused native output and explicitly paused remote
owners remain blocked. Its 20 ms timer exists only while work remains. Closing
removes hooks, stops the timer and retires owned work. Dispatch errors are logged
without exception text, which can contain private utterance content. Sixteen
adapter regressions cover the native boundary, including new native speech
triggered during resume. The fixture initializes protocol imports before its
narrow adapter stubs, so these tests also run independently of suite order.

The empty-pause bug was observed after real RDP Shift+H: the native manager was
empty, its synth was idle, `isPaused` was true, and a remote request remained
pending with no active request or paused remote owner. The new regression fails
against orca.18. With the corrected adapter, an isolated live probe deliberately
paused the empty native manager, then sent the fixed SSIP message “Ende der Probe”
over the real RDP channel. NVDA's `pre_synthSpeak` observed the text, SSIP reported
BEGIN and END, and the final queue was empty and unpaused. This proves the
specific recovery path, not complete browser acceptance or human hearing.
The independent Orca SayAll focus race remains under investigation.

The RDP handler now lazily obtains one shared adapter for all connections.
Speech preparation returns a sequence; only the adapter submits it to NVDA.
Handler termination queues retirement directly onto the main thread, bypassing
the closed-handler work guard. Closing client mode closes the shared adapter.
The handler no longer subscribes independently to global speech cancellation;
the adapter owns completion on native cancellation and synthesizer replacement.
Only initial connection retains its initial completion notification. Late cancels
are acknowledged without touching the backend. Cancelling a paused request
clears that owner's obsolete pause without resuming another active request.

Six handler/adapter regressions exercise the actual handler methods, adapter,
controller and queue, with observable NVDA manager and timer boundaries. Existing
speech-text preparation coverage remains; synthesis failure/rejection checks now
exercise the integrated adapter instead of the removed direct-manager path.
The bounded Win→Win reference sequence and concurrent RDP cancellation tests
now pass (see below). Further streaming and multi-session cases remain open.
The experimental, configurable `_CancellableSpeechCommand` is not used. No NVDA
manager methods or native pending queues have been replaced or patched.

## Orca.18 live RDP validation

The isolated Linux→mstsc→NVDA path completed a marked SSIP request and three
cancel/replacement cycles each with eSpeak and OneCore. Cancelled requests did
not advance or emit END after cancellation; replacements completed normally.
Speech Dispatcher pause/resume passed with eSpeak, with no events during pause.
A controlled broken-pipe injection discarded queued old callbacks, and the next
marked request completed after automatic channel recovery without restarting
NVDA or mstsc. The focused Orca Braille handler reported 80 buffered cells.

Changing driver-settings permission during speech also passed with both synths:
enable and disable were confirmed before all four marks and normal completion.
eSpeak still groups its later marks; OneCore reports them during speech. Timing
and the exact boundaries are maintained in the sibling Orca acceptance report.
The previous permission and test synthesizer were restored. Test connections,
Linux test processes and temporary credentials were removed; production NVDA
and regular XRDP were preserved. Orca.17 remains outside the addon directory as
the test-profile rollback.

The real Windows reference path was also rerun with the orca.18 client and an
unchanged orca.15 server. Both OneCore and eSpeak passed baseline speech,
cancel/replacement, stable pause and all eight continuation marks. The fixed
80-cell Braille pattern reached the client. The canonical reference fixture was
byte-checked before use. OneCore completed at 49.953 seconds and eSpeak at
34.620 seconds from fixture initialization; eSpeak retained its grouped marks.

An initial attempt failed because mstsc started before NVDA registered the DVC.
It had no loaded `rd_pipe.dll`, and both server drivers failed channel opening
with error 31. Only after confirming registration and starting a new mstsc
process was the DLL observed loaded; the two successful runs followed. This is
an explicit test-start ordering requirement, not a successful cold-start test.
The reference VM was shut down and verified off afterward. The temporary proxy,
its account and SELinux overrides, credentials and outer RDP client were removed.

Native local NVDA speech now survives a remote pending-request cancellation
while focus is outside full-screen RDP, with OneCore and eSpeak. The remote
followup completes and the original 80-cell buffer is restored on focus return.

Two actual mstsc connections to independent Linux accounts also pass pending-owner
cancellation with OneCore in both directions and eSpeak in one direction. Queue
snapshots compare handler and RDP process identity and require the other active
request to remain identical. Both requests subsequently complete in order.
The sibling Orca repository owns the bounded actor/controller fixtures and
measured evidence in `docs/paritaet.md`.

One earlier pause/resume cancellation snapshot still held the cancelled pending
request; its precise cause remains unproven. A separate output-module contract defect
has now been fixed in the Orca backend: a terminal event for an unstarted request
first emits the required BEGIN, without inventing text progress. The real Dispatcher
and live RDP tests cover the resulting SSIP event translation. OneCore and eSpeak
pass concurrent pause/resume/cancel with the updated private server. In the eSpeak
run, both connections actually had utterance ID 40; cancelling the pending owner's
40 left the other owner's active 40 unchanged. The ordinary neighbour retained its
previous backend, so this is not a full repeat of all tests on two updated servers.
Two independent Orca guests now also pass six alternating full-screen Braille
focus/routing checks. Native GTK fields produce distinct Orca/BRLTTY content;
the displayed 80-cell hash matches only the focused handler. Each regular NVDA
routing gesture changes only that guest's cursor; the inactive guest's cursor
and change counter remain identical. Closing the background mstsc removes only
its handler, while the focused guest keeps its matching buffer and routing.
These checks use the virtual test display, not physical hardware. The sibling
Orca repository contains the bounded GTK/focus/controller fixtures and evidence.
Loss of the active guest, reconnecting both guests, additional Win→Win streaming
cases, human hearing and physical Braille remain open.
