# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Message catalog for protocol version 4 (JSON Lines)."""

from __future__ import annotations

from enum import IntEnum, StrEnum

PROTOCOL_VERSION: int = 4
# The release of Orca Remote on a Linux computer that speaks the same protocol.
ORCA_REMOTE_VERSION = "0.5.0"

# rd_pipe transport flow control bytes, sent outside any message framing.
MSG_XON = 0x11
MSG_XOFF = 0x13

# A line with its line end, however the reads divide the stream.
MAX_LINE_BYTES = 256 * 1024


class ProtocolError(ValueError):
	"""The peer violated the protocol; the connection must be dropped.

	The text never contains anything the peer sent.
	"""


class DriverType(IntEnum):
	SPEECH = ord(b"S")
	BRAILLE = ord(b"B")


CHANNEL_NAMES: dict[DriverType, str] = {
	DriverType.SPEECH: "NVDA-SPEECH",
	DriverType.BRAILLE: "NVDA-BRAILLE",
}


class GenericAttribute(StrEnum):
	TIME_SINCE_INPUT = "timeSinceInput"
	SUPPORTED_SETTINGS = "supportedSettings"
	CAPS_LOCK_TOGGLE = "capsLockToggle"


class RdMessageType(StrEnum):
	PROTOCOL_VERSION = "protocol_version"

	# Speech, from the server
	SPEAK = "speak"
	CANCEL = "cancel"
	PAUSE = "pause"
	PING = "ping"
	TONE = "tone"
	SOUND = "sound"

	# Speech, from the client
	OUTPUT = "output"
	PROGRESS = "progress"
	DONE = "done"
	PONG = "pong"

	# Braille
	DISPLAY = "display"
	BRAILLE_INPUT = "braille_input"

	ATTRIBUTE_REQUEST = "attribute_request"
	ATTRIBUTE_VALUE = "attribute_value"
