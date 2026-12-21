* RD Access Orca Mod: speech and braille from the Orca screen reader on Linux servers through Orca Remote.
* Own add-on identifier `rdAccessOrcaMod`; RDAccess settings are kept.
* Remote speech from Orca starts without waiting for the dispatch timer.
* Attribute requests sent before the switch to JSON Lines are repeated, so remote braille no longer stays off for a connection.
* Speech progress (begin, marks, end) reaches Orca without waiting for the delayed NVDA core pump.
* Protocol version 3: JSON Lines only, one exact version check when a connection starts.
  Both add-ons must be installed in matching versions; a peer with another protocol version is rejected with a message that names both versions and both programs.
* The binary format with pickle, the version negotiation, `ping`, the version attributes and the capability flags are removed.
* Speech requests always carry an utterance identifier and indexes are reported per utterance.
* Braille: the display size is one attribute `displayDimensions`; braille input is sent as an action or as a gesture, depending on what the server accepts.
