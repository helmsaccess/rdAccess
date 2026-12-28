# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""The client of the speech channel: what it tells the server and how it speaks an utterance.

The server describes what is to be said, this side decides how it sounds: a value
is the local one moved by the offsets of the server. Nothing here changes the
synthesizer; offsets become speech commands with an explicit factor.
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterable, Mapping, Set as AbstractSet
from dataclasses import dataclass
from typing import Any, Protocol

from speech.commands import (
	BreakCommand,
	IndexCommand,
	LangChangeCommand,
	PhonemeCommand,
	PitchCommand,
	RateCommand,
	SynthCommand,
	VolumeCommand,
)

from . import speechMessages
from .messages import ProtocolError
from .speechMessages import Break, Done, Mark, Output, Phonemes, Progress, Speak, Text, Voice

# The sounds a server can name: the wave files that come with NVDA.
SOUNDS = frozenset((
	"browseMode",
	"clipboardPush",
	"clipboardReceive",
	"connected",
	"controlled",
	"controlling",
	"disconnected",
	"error",
	"exit",
	"focusMode",
	"screenCurtainOff",
	"screenCurtainOn",
	"start",
	"suggestionsClosed",
	"suggestionsOpened",
	"textError",
))
_PROSODY: tuple[tuple[str, type[Any]], ...] = (
	("rate", RateCommand),
	("pitch", PitchCommand),
	("volume", VolumeCommand),
)
_COMMAND_FEATURES: tuple[tuple[str, type[Any]], ...] = (
	*_PROSODY,
	("break", BreakCommand),
	("phonemes", PhonemeCommand),
)
# These need no command of the synthesizer.
_OWN_FEATURES = ("characters", "capitals", "tone", "sound", "attributes")


class Synthesizer(Protocol):
	@property
	def supportedCommands(self) -> AbstractSet[type]: ...

	@property
	def availableVoices(self) -> Mapping[str, Any]: ...

	@property
	def rate(self) -> int: ...

	@property
	def pitch(self) -> int: ...

	@property
	def volume(self) -> int: ...


def wireLanguage(language: str | None) -> str | None:
	"""A language of NVDA such as ``en_US`` in the form of the protocol, None if it has none."""
	code = (language or "").replace("_", "-")
	return code if speechMessages.isLanguage(code) else None


def describeOutput(synth: Synthesizer, language: str, switchLanguages: bool, offerVoices: bool) -> Output:
	"""What this computer can speak.

	:param language: The language of the current voice.
	:param switchLanguages: Whether NVDA follows the language of a text. Without it
		NVDA drops every change of language, so only the current one is named.
	:param offerVoices: Whether the server may ask for a voice.
	"""
	try:
		available = synth.availableVoices
	except NotImplementedError:
		available = {}
	languages = [code for code in (wireLanguage(language),) if code]
	if switchLanguages:
		others = {wireLanguage(info.language) for info in available.values()}
		known = {code.casefold() for code in languages}
		languages += sorted(code for code in others if code and code.casefold() not in known)
	del languages[speechMessages.MAX_LANGUAGES :]
	voices: list[Voice] = []
	if offerVoices:
		spoken = {speechMessages.primary(code) for code in languages}
		for identifier, info in available.items():
			code = wireLanguage(info.language)
			if (
				code
				and speechMessages.primary(code) in spoken
				and speechMessages.isName(identifier, speechMessages.MAX_VOICE_ID)
				and speechMessages.isName(info.displayName, speechMessages.MAX_VOICE_NAME)
			):
				voices.append(Voice(identifier, info.displayName, code))
		del voices[speechMessages.MAX_VOICES :]
	features = {name for name, command in _COMMAND_FEATURES if command in synth.supportedCommands}
	return Output(tuple(languages), tuple(voices), frozenset(features.union(_OWN_FEATURES)))


def chooseVoice(message: Speak, output: Output) -> str | None:
	"""The voice the server asks for, if this side offered it and it speaks a text of the utterance."""
	voice = next((voice for voice in output.voices if voice.identifier == message.voice), None)
	if voice is None:
		return None
	# Phonemes have no language of their own: they are spoken in the one of the utterance.
	wanted = {
		(part.language if isinstance(part, Text) else None) or message.language
		for part in message.parts
		if isinstance(part, (Text, Phonemes))
	}
	if any(code and speechMessages.languagesMatch(code, voice.language) for code in wanted):
		return voice.identifier
	return None


@dataclass(frozen=True)
class LocalSpeech:
	"""What speaking an utterance needs from NVDA."""

	synth: Synthesizer
	# The languages of the last output, to look a language of the server up in.
	languages: tuple[str, ...]
	# NVDA's language for text the server names no language for.
	defaultLanguage: str
	# This side's own raise of the pitch for speech from a remote session.
	pitchRaise: int
	# Language, text and level of punctuation to the text to speak.
	processText: Callable[[str, str, str], str]
	# Text, language and the announcement of capitals to the sequence that spells the text.
	spell: Callable[[str, str, str | None], Iterable[Any]]
	# Name of a key and language to the text to speak.
	keyName: Callable[[str, str], str]


def _spoken(part: Text | Phonemes, message: Speak, local: LocalSpeech, language: str) -> Iterable[Any]:
	"""What NVDA is given to speak for one part, in a language it has."""
	if isinstance(part, Phonemes):
		return [PhonemeCommand(part.phonemes, text=part.text or None)]
	if part.characters or message.kind == "character":
		return local.spell(part.text, language, message.capitals)
	if message.kind == "key":
		return [local.keyName(part.text, language)]
	if message.punctuation is not None:
		return [local.processText(language, part.text, message.punctuation)]
	# The server has prepared this text completely.
	return [part.text]


def buildSequence(message: Speak, local: LocalSpeech) -> list[Any]:
	"""The speech sequence of an utterance; empty if nothing of it can be heard."""
	supported = local.synth.supportedCommands
	values = {name: getattr(local.synth, name) for name, _command in _PROSODY}
	factors = dict.fromkeys(values, 1.0)
	language = local.defaultLanguage
	sequence: list[Any] = []
	audible = False
	for part in message.parts:
		if isinstance(part, Mark):
			sequence.append(IndexCommand(part.number))
			continue
		if isinstance(part, Break):
			sequence.append(BreakCommand(part.milliseconds))
			continue
		if isinstance(part, Phonemes) and PhonemeCommand not in supported:
			# Without phonemes the replacement is spoken as ordinary text of the utterance.
			part = Text(part.text)
		if isinstance(part, Text) and (
			not part.text or not (part.text.strip() or part.characters or message.kind)
		):
			continue
		# Phonemes have neither language nor offsets of their own.
		wanted = (part.language if isinstance(part, Text) else None) or message.language
		code = speechMessages.findLanguage(wanted, local.languages) if wanted else None
		partLanguage = code.replace("-", "_") if code else local.defaultLanguage
		if partLanguage != language:
			language = partLanguage
			sequence.append(LangChangeCommand(language))
		for name, command in _PROSODY:
			offsets = [getattr(message.by, name)]
			if isinstance(part, Text):
				offsets.append(getattr(part.by, name))
			if name == "pitch":
				offsets.append(local.pitchRaise)
			# A value of 0 has no factor that leads away from it.
			factor = speechMessages.heard(values[name], *offsets) / values[name] if values[name] else 1.0
			if factor != factors[name]:
				factors[name] = factor
				sequence.append(command(multiplier=factor))
		sequence.extend(_spoken(part, message, local, language))
		audible = True
	if not audible:
		return []
	sequence.extend(command() for name, command in _PROSODY if factors[name] != 1.0)
	return [
		item
		for item in sequence
		if not isinstance(item, SynthCommand) or isinstance(item, IndexCommand) or type(item) in supported
	]


class OpenUtterances:
	"""The utterances of one connection that have no ``done`` yet.

	The I/O thread opens them and ends all of them with a cancel at once, however
	long the synthesizer takes; the main thread reports marks and the other ends.
	Whatever comes later for an utterance that has its ``done`` is not sent.
	"""

	def __init__(self, send: Callable[[Progress | Done], None]):
		self._send = send
		self._lock = threading.Lock()
		self._last = 0
		self._open: list[int] = []

	def open(self, utterance: int):
		with self._lock:
			if utterance <= self._last:
				raise ProtocolError("Utterance numbers must ascend")
			if len(self._open) >= speechMessages.MAX_OPEN:
				raise ProtocolError("Too many open utterances")
			self._last = utterance
			self._open.append(utterance)

	def isOpen(self, utterance: int) -> bool:
		with self._lock:
			return utterance in self._open

	def progress(self, utterance: int, mark: int):
		with self._lock:
			if utterance in self._open:
				self._send(Progress(utterance, mark))

	def done(self, utterance: int, cancelled: bool):
		with self._lock:
			if utterance in self._open:
				self._open.remove(utterance)
				self._send(Done(utterance, cancelled))

	def cancelAll(self):
		with self._lock:
			ended, self._open = self._open, []
			for utterance in ended:
				self._send(Done(utterance, True))
