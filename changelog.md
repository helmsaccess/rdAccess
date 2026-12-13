* RD Access Orca Mod: speech and braille from the Orca screen reader on Linux servers through Orca Remote.
* Own add-on identifier `rdAccessOrcaMod`; RDAccess settings are kept.
* Remote speech from Orca starts without waiting for the dispatch timer.
* Attribute requests sent before the switch to JSON Lines are repeated, so remote braille no longer stays off for a connection.
* Speech progress (begin, marks, end) reaches Orca without waiting for the delayed NVDA core pump.
