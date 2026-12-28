# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""The messages of the speech channel as typed values.

``parseClientMessage`` and ``parseHostMessage`` check the plain fields of a line
completely before anything uses them; ``messageFields`` writes a value back.
Rules that depend on earlier messages (ascending utterance numbers, the number of
open utterances, a mark the open utterance does not have) belong to the two roles.
Nothing here reads, writes or speaks.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass

from .messages import ProtocolError, RdMessageType

FEATURES = frozenset((
	"rate",
	"pitch",
	"range",
	"volume",
	"characters",
	"break",
	"phonemes",
	"capitals",
	"tone",
	"sound",
	"attributes",
))
PUNCTUATION = ("none", "some", "most", "all")
CAPITALS = ("spell", "icon")
KINDS = ("character", "key")
MAX_UTTERANCE = 2147483646
MAX_TEXT_BYTES = 65536
MAX_LANGUAGES = 512
MAX_VOICES = 1024
MAX_VOICE_ID = 512
MAX_VOICE_NAME = 256
MAX_FEATURES = 32
MAX_FEATURE_NAME = 32
MAX_PARTS = 4096
MAX_KIND_TEXT = 128
MAX_PHONEMES = 1024
MAX_BREAK_MS = 10000
MAX_OPEN = 16
TONE_HZ = (20, 20000)
TONE_MS = (1, 2000)
_LANGUAGE = re.compile(r"[A-Za-z0-9-]{1,64}")
_SOUND = re.compile(r"[A-Za-z0-9_-]{1,64}")

Fields = Mapping[str, object]


@dataclass(frozen=True)
class Voice:
	identifier: str
	name: str
	language: str


@dataclass(frozen=True)
class Output:
	"""What the client can speak; replaces the one before."""

	languages: tuple[str, ...]
	voices: tuple[Voice, ...]
	features: frozenset[str]


@dataclass(frozen=True)
class Progress:
	utterance: int
	mark: int


@dataclass(frozen=True)
class Done:
	utterance: int
	cancelled: bool


@dataclass(frozen=True)
class Pong:
	pass


ClientMessage = Output | Progress | Done | Pong


@dataclass(frozen=True)
class Offsets:
	"""Differences to the client's own values; 0 is the client's value."""

	rate: int = 0
	pitch: int = 0
	range: int = 0
	volume: int = 0


@dataclass(frozen=True)
class Text:
	text: str
	language: str | None = None
	by: Offsets = Offsets()
	characters: bool = False


@dataclass(frozen=True)
class Mark:
	number: int


@dataclass(frozen=True)
class Break:
	milliseconds: int


@dataclass(frozen=True)
class Phonemes:
	phonemes: str
	text: str


Part = Text | Mark | Break | Phonemes


@dataclass(frozen=True)
class Speak:
	utterance: int
	parts: tuple[Part, ...]
	language: str | None = None
	voice: str | None = None
	by: Offsets = Offsets()
	punctuation: str | None = None
	capitals: str | None = None
	kind: str | None = None


@dataclass(frozen=True)
class Cancel:
	pass


@dataclass(frozen=True)
class Pause:
	on: bool


@dataclass(frozen=True)
class Ping:
	pass


@dataclass(frozen=True)
class Tone:
	hertz: int
	milliseconds: int
	left: int
	right: int


@dataclass(frozen=True)
class Sound:
	name: str


HostMessage = Speak | Cancel | Pause | Ping | Tone | Sound


def heard(local: int, *offsets: int) -> int:
	"""The value to speak with: the local one moved by all offsets, limited once at the end."""
	return max(0, min(100, local + sum(offsets)))


def primary(language: str) -> str:
	"""``en`` of ``en-US``."""
	return language.split("-", 1)[0].casefold()


def languagesMatch(one: str, other: str) -> bool:
	return primary(one) == primary(other)


def findLanguage(wanted: str, known: Iterable[str]) -> str | None:
	"""The code to speak a language with, None if the list has not got it.

	That is the list's own code; if it has several other regions of the language,
	the part before the first hyphen, because the synthesizer knows best which of
	its regions is the usual one.
	"""
	same = {code.casefold(): code for code in known if languagesMatch(wanted, code)}
	if len(same) == 1:
		return next(iter(same.values()))
	return same.get(wanted.casefold(), primary(wanted)) if same else None


def isLanguage(value: str) -> bool:
	return _LANGUAGE.fullmatch(value) is not None


def isSoundName(value: str) -> bool:
	return _SOUND.fullmatch(value) is not None


def hasControlCharacters(text: str, allowed: str = "") -> bool:
	return any(unicodedata.category(char) == "Cc" and char not in allowed for char in text)


def isName(value: object, limit: int) -> bool:
	"""Whether the value can be sent as an identifier or a name of at most ``limit`` characters."""
	return isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()


def _fields(fields: Fields, required: tuple[str, ...], optional: tuple[str, ...] = ()):
	names = set(fields)
	if not set(required) <= names or not names <= {*required, *optional}:
		raise ProtocolError("Missing or unknown field")


def _integer(value: object, low: int, high: int) -> int:
	# A truth value is an int in Python, but not in the protocol.
	if type(value) is not int or not low <= value <= high:
		raise ProtocolError("Invalid number")
	return value


def _boolean(value: object) -> bool:
	if type(value) is not bool:
		raise ProtocolError("Invalid truth value")
	return value


def _choice(value: object, allowed: tuple[str, ...]) -> str:
	if not isinstance(value, str) or value not in allowed:
		raise ProtocolError("Invalid choice")
	return value


def _name(value: object, limit: int) -> str:
	if not isName(value, limit):
		raise ProtocolError("Invalid name")
	return value  # ty: ignore[invalid-return-type]


def _language(value: object) -> str:
	if not isinstance(value, str) or not isLanguage(value):
		raise ProtocolError("Invalid language")
	return value


def _list(value: object, limit: int) -> list[object]:
	if not isinstance(value, list) or len(value) > limit:
		raise ProtocolError("Invalid list")
	return value


def _object(value: object) -> dict[str, object]:
	if not isinstance(value, dict):
		raise ProtocolError("Expected an object")
	return value


def _text(value: object) -> str:
	if not isinstance(value, str) or hasControlCharacters(value, "\t\n"):
		raise ProtocolError("Invalid text")
	return value


def _size(text: str) -> int:
	try:
		return len(text.encode("utf-8"))
	except UnicodeEncodeError:
		# JSON can name half of a surrogate pair.
		raise ProtocolError("Invalid text") from None


def _offsets(value: object) -> Offsets:
	fields = _object(value)
	_fields(fields, (), ("rate", "pitch", "range", "volume"))
	return Offsets(**{name: _integer(number, -100, 100) for name, number in fields.items()})


def parseClientMessage(kind: object, fields: Fields) -> ClientMessage:
	"""The message of a client from the fields of its line without ``type``."""
	match kind:
		case RdMessageType.OUTPUT:
			return _parseOutput(fields)
		case RdMessageType.PROGRESS:
			_fields(fields, ("utterance", "mark"))
			return Progress(
				_integer(fields["utterance"], 1, MAX_UTTERANCE),
				_integer(fields["mark"], 1, MAX_UTTERANCE),
			)
		case RdMessageType.DONE:
			_fields(fields, ("utterance", "reason"))
			reason = _choice(fields["reason"], ("end", "cancelled"))
			return Done(_integer(fields["utterance"], 1, MAX_UTTERANCE), reason == "cancelled")
		case RdMessageType.PONG:
			_fields(fields, ())
			return Pong()
	raise ProtocolError("Unknown message")


def _parseOutput(fields: Fields) -> Output:
	_fields(fields, ("languages", "voices", "features"))
	languages = tuple(_language(item) for item in _list(fields["languages"], MAX_LANGUAGES))
	spoken = {primary(language) for language in languages}
	voices: list[Voice] = []
	for item in _list(fields["voices"], MAX_VOICES):
		voiceFields = _object(item)
		_fields(voiceFields, ("id", "name", "lang"))
		voice = Voice(
			_name(voiceFields["id"], MAX_VOICE_ID),
			_name(voiceFields["name"], MAX_VOICE_NAME),
			_language(voiceFields["lang"]),
		)
		if primary(voice.language) not in spoken:
			raise ProtocolError("Voice of a language that is not named")
		voices.append(voice)
	if len({voice.identifier for voice in voices}) != len(voices):
		raise ProtocolError("Ambiguous voice identifier")
	features = [_name(item, MAX_FEATURE_NAME) for item in _list(fields["features"], MAX_FEATURES)]
	return Output(languages, tuple(voices), frozenset(features) & FEATURES)


def parseHostMessage(kind: object, fields: Fields) -> HostMessage:
	"""The message of a server from the fields of its line without ``type``."""
	match kind:
		case RdMessageType.SPEAK:
			return _parseSpeak(fields)
		case RdMessageType.CANCEL:
			_fields(fields, ())
			return Cancel()
		case RdMessageType.PAUSE:
			_fields(fields, ("on",))
			return Pause(_boolean(fields["on"]))
		case RdMessageType.PING:
			_fields(fields, ())
			return Ping()
		case RdMessageType.TONE:
			_fields(fields, ("hz", "ms", "left", "right"))
			return Tone(
				_integer(fields["hz"], *TONE_HZ),
				_integer(fields["ms"], *TONE_MS),
				_integer(fields["left"], 0, 100),
				_integer(fields["right"], 0, 100),
			)
		case RdMessageType.SOUND:
			_fields(fields, ("name",))
			name = fields["name"]
			if not isinstance(name, str) or not isSoundName(name):
				raise ProtocolError("Invalid sound name")
			return Sound(name)
	raise ProtocolError("Unknown message")


def _parsePart(fields: Fields) -> Part:
	if "mark" in fields:
		_fields(fields, ("mark",))
		return Mark(_integer(fields["mark"], 1, MAX_UTTERANCE))
	if "break" in fields:
		_fields(fields, ("break",))
		return Break(_integer(fields["break"], 0, MAX_BREAK_MS))
	if "phonemes" in fields:
		_fields(fields, ("phonemes", "text"))
		return Phonemes(_name(fields["phonemes"], MAX_PHONEMES), _text(fields["text"]))
	_fields(fields, ("text",), ("lang", "by", "characters"))
	return Text(
		_text(fields["text"]),
		_language(fields["lang"]) if "lang" in fields else None,
		_offsets(fields["by"]) if "by" in fields else Offsets(),
		_boolean(fields["characters"]) if "characters" in fields else False,
	)


def _parseSpeak(fields: Fields) -> Speak:
	_fields(
		fields,
		("utterance", "parts"),
		("lang", "voice", "by", "punctuation", "capitals", "kind"),
	)
	message = Speak(
		utterance=_integer(fields["utterance"], 1, MAX_UTTERANCE),
		parts=tuple(_parsePart(_object(item)) for item in _list(fields["parts"], MAX_PARTS)),
		language=_language(fields["lang"]) if "lang" in fields else None,
		voice=_name(fields["voice"], MAX_VOICE_ID) if "voice" in fields else None,
		by=_offsets(fields["by"]) if "by" in fields else Offsets(),
		punctuation=_choice(fields["punctuation"], PUNCTUATION) if "punctuation" in fields else None,
		capitals=_choice(fields["capitals"], CAPITALS) if "capitals" in fields else None,
		kind=_choice(fields["kind"], KINDS) if "kind" in fields else None,
	)
	if not message.parts:
		raise ProtocolError("Empty utterance")
	texts = [part.text for part in message.parts if isinstance(part, (Text, Phonemes))]
	if sum(_size(text) for text in texts) > MAX_TEXT_BYTES:
		raise ProtocolError("Too much text")
	if sum(part.milliseconds for part in message.parts if isinstance(part, Break)) > MAX_BREAK_MS:
		raise ProtocolError("Breaks too long")
	last = 0
	for part in message.parts:
		if isinstance(part, Mark):
			if part.number <= last:
				raise ProtocolError("Marks must ascend")
			last = part.number
	if message.kind is not None:
		only = message.parts[0]
		if len(message.parts) != 1 or not isinstance(only, Text):
			raise ProtocolError("Character or key needs exactly one text")
		if not 0 < len(only.text) <= MAX_KIND_TEXT or hasControlCharacters(only.text):
			raise ProtocolError("Invalid character or key")
	return message


def _offsetFields(by: Offsets) -> dict[str, object]:
	values = {"rate": by.rate, "pitch": by.pitch, "range": by.range, "volume": by.volume}
	return {name: value for name, value in values.items() if value}


def _partFields(part: Part) -> dict[str, object]:
	match part:
		case Mark(number):
			return {"mark": number}
		case Break(milliseconds):
			return {"break": milliseconds}
		case Phonemes(phonemes, text):
			return {"phonemes": phonemes, "text": text}
		case Text(text, language, by, characters):
			fields: dict[str, object] = {"text": text}
			if language is not None:
				fields["lang"] = language
			if by != Offsets():
				fields["by"] = _offsetFields(by)
			if characters:
				fields["characters"] = True
			return fields


def messageFields(message: ClientMessage | HostMessage) -> tuple[RdMessageType, dict[str, object]]:
	"""The type and the fields of the line for a message; what has its default is left out."""
	match message:
		case Output(languages, voices, features):
			return RdMessageType.OUTPUT, {
				"languages": list(languages),
				"voices": [{"id": v.identifier, "name": v.name, "lang": v.language} for v in voices],
				"features": sorted(features),
			}
		case Progress(utterance, mark):
			return RdMessageType.PROGRESS, {"utterance": utterance, "mark": mark}
		case Done(utterance, cancelled):
			reason = "cancelled" if cancelled else "end"
			return RdMessageType.DONE, {"utterance": utterance, "reason": reason}
		case Pong():
			return RdMessageType.PONG, {}
		case Speak():
			fields: dict[str, object] = {"utterance": message.utterance}
			optional = (
				("lang", message.language),
				("voice", message.voice),
				("punctuation", message.punctuation),
				("capitals", message.capitals),
				("kind", message.kind),
			)
			fields.update((name, value) for name, value in optional if value is not None)
			if message.by != Offsets():
				fields["by"] = _offsetFields(message.by)
			fields["parts"] = [_partFields(part) for part in message.parts]
			return RdMessageType.SPEAK, fields
		case Cancel():
			return RdMessageType.CANCEL, {}
		case Pause(on):
			return RdMessageType.PAUSE, {"on": on}
		case Ping():
			return RdMessageType.PING, {}
		case Tone(hertz, milliseconds, left, right):
			return RdMessageType.TONE, {"hz": hertz, "ms": milliseconds, "left": left, "right": right}
		case Sound(name):
			return RdMessageType.SOUND, {"name": name}
