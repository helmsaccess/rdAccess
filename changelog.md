* Remote speech and braille come back when the remote desktop client connects to a disconnected session again.
* A refused remote side is announced once, and a refused channel is not detected again at once.
* Remote speech no longer fails when the remote side connects while NVDA opens the channel.
* Connection messages, driver names and window titles of the add-on are translated.
* The settings name what the other computer needs: this add-on, or Orca Remote 0.4.0.
* RD Access Orca Mod: speech and braille between NVDA and the Orca screen reader on Linux through Orca Remote, in both directions.
* Own add-on identifier `rdAccessOrcaMod`; RDAccess settings are kept.
* Remote speech from Orca starts without waiting for the dispatch timer.
* Speech progress (begin, marks, end) reaches Orca without waiting for the delayed NVDA core pump.
* Protocol version 3: JSON Lines only, one exact version check when a connection starts.
  Both add-ons must be installed in matching versions; a peer with another protocol version is refused with a message that names both add-ons and says which one to update; the log names both protocol versions.
* The binary format with pickle, the version negotiation, `ping`, the version attributes and the capability flags are removed.
* Speech requests always carry an utterance identifier and indexes are reported per utterance.
* Braille: the display size is one attribute `displayDimensions`; braille input is sent as an action or as a gesture, depending on what the server accepts.
