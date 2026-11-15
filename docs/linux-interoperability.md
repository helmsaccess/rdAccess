# Linux speech servers (experimental)

Branch `orca-interop` adds optional speech-utterance correlation for the Linux
Speech Dispatcher endpoint in the sibling `orca-remote` project. Ordinary NVDA
peers omit `utterance` and retain the upstream protocol. No change to RD Pipe,
DVC names, legacy serialization or braille is necessary.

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

Validated on Windows with NVDA 2026.3, Python 3.13.13 and 230 existing/new unit
tests. Live mstsc-to-XRDP tests cover real synth callbacks, rate, cancellation,
rapid speech replacement, idle replies and client restart. Full Win-to-Win GUI
acceptance and physical braille remain operator acceptance tasks; existing
regressions do not prove those experiences. No upstream publication is implied.
