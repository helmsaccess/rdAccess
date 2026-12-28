* Remote speech is spoken again when this computer is the client. Version 2.0.5-orca.28 stayed silent there, because it used a part of NVDA that the released versions 2026.1 to 2026.3 do not have.
* Protocol version 4 for speech and braille. Earlier versions are not supported; a peer with another version is refused with a message that says which add-on to update.
* Speech from Orca uses the rate, pitch and volume of the local synthesizer; the server sends only how far its user moved them. The synthesizer's settings are not changed for this.
* A voice chosen in Orca speaks one utterance and the local voice is restored afterwards; this needs the option that allows the remote computer to change speech and braille settings.
* The client tells the server its languages, voices and abilities when the session starts and whenever they change.
* Remote sounds are limited to NVDA's own sounds and bounded beeps; a remote system can no longer name a file to play.
* A remote system can read and change only the settings a driver offers, with checked values, for speech and braille.
* All messages are plain JSON and are checked completely before use; the line limit applies to each line.
* A very long text from NVDA on the remote computer is spoken completely instead of being dropped.
* Remote speech and braille come back when the remote desktop client connects to a disconnected session again.
* A refused remote side is announced once, and a refused channel is not detected again at once.
* Remote speech no longer fails when the remote side connects while NVDA opens the channel.
* Connection messages, driver names and window titles of the add-on are translated.
* The settings name what the other computer needs: this add-on, or Orca Remote 0.5.0.
* RD Access Orca Mod: speech and braille between NVDA and the Orca screen reader on Linux through Orca Remote, in both directions.
* Own add-on identifier `rdAccessOrcaMod`; RDAccess settings are kept.
* Remote speech from Orca starts without waiting for the dispatch timer.
* Speech progress (begin, marks, end) reaches Orca without waiting for the delayed NVDA core pump.
* The binary format with pickle, the version negotiation, the version attributes and the capability flags are removed.
* Braille: the display size is one attribute `displayDimensions`; braille input is sent as an action or as a gesture, depending on what the server accepts.
