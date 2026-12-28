# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""The server of the speech channel: NVDA's speech sequences as utterances of the protocol.

NVDA hands its synthesizer finished text with commands that hold until the
next one. An utterance of the protocol carries language, offsets and spelling
at each text instead, and nothing of it holds for the next utterance.
"""

from __future__ import annotations

import os.path
import threading
import unicodedata
from collections.abc import Iterable
from typing import Any

from speech.commands import (
	BaseProsodyCommand,
	BreakCommand,
	CharacterModeCommand,
	IndexCommand,
	LangChangeCommand,
	PhonemeCommand,
	PitchCommand,
	RateCommand,
	VolumeCommand,
)

from . import speechMessages
from .messages import ProtocolError
from .speechMessages import Break, Mark, Offsets, Output, Part, Phonemes, Text, Tone

_PROSODY: dict[type, str] = {RateCommand: "rate", PitchCommand: "pitch", VolumeCommand: "volume"}
_FEATURE_COMMANDS: dict[str, type] = {
	"rate": RateCommand,
	"pitch": PitchCommand,
	"volume": VolumeCommand,
	"characters": CharacterModeCommand,
	"break": BreakCommand,
	"phonemes": PhonemeCommand,
}
PING_SECONDS = 0.5
LOST_SECONDS = 5.0
OUTPUT_SECONDS = 15.0
PING = "ping"
LOST = "lost"


def supportedCommands(output: Output | None) -> frozenset[type]:
	"""The speech commands that have an effect at the client."""
	commands = {IndexCommand, LangChangeCommand}
	if output is not None:
		commands.update(_FEATURE_COMMANDS[name] for name in output.features if name in _FEATURE_COMMANDS)
	return frozenset(commands)


def _plainText(text: str) -> str:
	"""Text as an utterance may carry it: control characters become spaces."""
	if speechMessages.hasControlCharacters(text, "\t\n"):
		text = "".join(
			" " if unicodedata.category(char) == "Cc" and char not in "\t\n" else char for char in text
		)
	# Half of a surrogate pair cannot be sent.
	return text.encode("utf-8", "replace").decode("utf-8")


def _offset(command: BaseProsodyCommand) -> int:
	# The public properties convert with the value configured for the current
	# synthesizer, which the remote one does not have.
	# The client's value is not known here; a factor counts from the middle of the scale.
	offset = command._offset or round(50 * (command._multiplier - 1))
	return max(-100, min(100, int(offset)))


def _pieces(text: str) -> Iterable[str]:
	"""A text in pieces that each fit into an utterance, divided after a space where there is one."""
	data = text.encode("utf-8")
	limit = speechMessages.MAX_TEXT_BYTES
	while len(data) > limit:
		cut = limit
		while data[cut] & 0xC0 == 0x80:
			# Not within a character.
			cut -= 1
		space = data.rfind(b" ", 0, cut)
		if space > 0:
			cut = space + 1
		yield data[:cut].decode("utf-8")
		data = data[cut:]
	yield data.decode("utf-8")


class _Utterances:
	"""Collects parts and begins a new utterance when the current one is full."""

	def __init__(self) -> None:
		self.finished: list[tuple[tuple[Part, ...], list[int]]] = []
		self._parts: list[Part] = []
		self._indexes: list[int] = []
		self._size = 0
		self.breaks = 0

	def add(self, part: Part, size: int = 0) -> None:
		if self._parts and (
			len(self._parts) >= speechMessages.MAX_PARTS or self._size + size > speechMessages.MAX_TEXT_BYTES
		):
			self.close()
		self._parts.append(part)
		self._size += size

	def mark(self, index: int) -> None:
		if len(self._parts) >= speechMessages.MAX_PARTS:
			self.close()
		self._indexes.append(index)
		# Marks are numbered from 1 within the utterance, because NVDA's indexes start over after a while.
		self._parts.append(Mark(len(self._indexes)))

	def close(self) -> None:
		if self._parts:
			self.finished.append((tuple(self._parts), self._indexes))
		self._parts, self._indexes, self._size, self.breaks = [], [], 0, 0


def describeSequence(sequence: Iterable[Any]) -> list[tuple[tuple[Part, ...], list[int]]]:
	"""The utterances for a speech sequence of NVDA: of each its parts and NVDA's index of each mark.

	Usually that is one utterance. A sequence beyond the limits of an utterance, such as a
	very long line, is continued in further utterances, since every text carries its own
	language and offsets. Raises ``ValueError`` if it needs more utterances than may be open.
	"""
	utterances = _Utterances()
	language: str | None = None
	by = {"rate": 0, "pitch": 0, "volume": 0}
	characters = False
	for item in sequence:
		if isinstance(item, PhonemeCommand):
			text = _plainText(item.text or "")
			size = len(text.encode("utf-8"))
			if speechMessages.isName(item.ipa, speechMessages.MAX_PHONEMES) and (
				size <= speechMessages.MAX_TEXT_BYTES
			):
				utterances.add(Phonemes(item.ipa, text), size)
				continue
			item = text
		if isinstance(item, str):
			text = _plainText(item)
			if text:
				for piece in _pieces(text):
					part = Text(piece, language, Offsets(**by), characters)
					utterances.add(part, len(piece.encode("utf-8")))
		elif isinstance(item, IndexCommand):
			utterances.mark(item.index)
		elif isinstance(item, LangChangeCommand):
			code = (item.lang or "").replace("_", "-")
			language = code if speechMessages.isLanguage(code) else None
		elif isinstance(item, CharacterModeCommand):
			characters = bool(item.state)
		elif isinstance(item, BreakCommand):
			milliseconds = max(0, min(int(item.time), speechMessages.MAX_BREAK_MS - utterances.breaks))
			utterances.add(Break(milliseconds))
			utterances.breaks += milliseconds
		elif type(item) in _PROSODY:
			by[_PROSODY[type(item)]] = _offset(item)
	utterances.close()
	if len(utterances.finished) > speechMessages.MAX_OPEN:
		raise ValueError("Speech sequence needs more utterances than may be open")
	return utterances.finished


class SentUtterances:
	"""The utterances sent on one connection whose ``done`` is missing, with NVDA's indexes."""

	def __init__(self) -> None:
		self._lock = threading.Lock()
		self._last = 0
		# NVDA's indexes of the marks not reported yet; the mark numbered n is the nth of all.
		# The last entry tells whether NVDA's speech sequence ends with this utterance.
		self._open: dict[int, tuple[int, list[int], bool]] = {}

	def begin(self, indexes: list[int], final: bool = True) -> int:
		with self._lock:
			self._last += 1
			self._open[self._last] = (len(indexes), list(indexes), final)
			return self._last

	def clear(self) -> None:
		"""After a cancel and at the end of a connection nothing is reported for what was sent."""
		with self._lock:
			self._open.clear()

	def progress(self, utterance: int, mark: int) -> list[int]:
		"""NVDA's indexes up to the mark that were not reported yet: synthesizers leave marks out."""
		with self._lock:
			if utterance not in self._open:
				# Crossed with a cancel.
				return []
			count, remaining, _final = self._open[utterance]
			if mark > count:
				raise ProtocolError("Progress for a mark the utterance does not have")
			reached = remaining[: max(0, mark - (count - len(remaining)))]
			del remaining[: len(reached)]
			return reached

	def done(self, utterance: int) -> tuple[list[int], bool] | None:
		"""NVDA's indexes that were not reported yet and whether its speech sequence ends here.

		None if the utterance is not open.
		"""
		with self._lock:
			if utterance not in self._open:
				return None
			_count, remaining, final = self._open.pop(utterance)
			return remaining, final


class ClientWatch:
	"""Decides when the client is asked for a sign of life and when it counts as lost."""

	def __init__(self) -> None:
		self._opened: float | None = None
		self._ready = False
		self._silentSince: float | None = None

	def connected(self, now: float) -> None:
		self._opened = now
		self._ready = False
		self._silentSince = None

	def disconnected(self) -> None:
		self._opened = None

	def heard(self, output: bool = False) -> None:
		"""Any message of the client; ``output`` when it tells that it can speak."""
		self._silentSince = None
		if output:
			self._ready = True

	def tick(self, now: float) -> str | None:
		"""Called every ``PING_SECONDS``: ``PING`` to send one, ``LOST`` once when the client is gone."""
		if self._opened is None:
			return None
		if not self._ready:
			if now - self._opened < OUTPUT_SECONDS:
				return None
		elif self._silentSince is None or now - self._silentSince < LOST_SECONDS:
			if self._silentSince is None:
				# Silence counts from a ping that could have been answered.
				self._silentSince = now
			return PING
		self._opened = None
		return LOST


def toneMessage(hz: float, length: float, left: float, right: float) -> Tone:
	"""A tone within the limits of the protocol."""

	def limited(value: float, low: int, high: int) -> int:
		return max(low, min(high, round(value)))

	return Tone(
		limited(hz, *speechMessages.TONE_HZ),
		limited(length, *speechMessages.TONE_MS),
		limited(left, 0, 100),
		limited(right, 0, 100),
	)


def soundName(fileName: str, wavesDirectory: str) -> str | None:
	"""The name of one of NVDA's own sounds for its wave file, None for any other file."""
	directory, baseName = os.path.split(os.path.abspath(fileName))
	name, extension = os.path.splitext(baseName)
	if (
		os.path.normcase(directory) == os.path.normcase(os.path.abspath(wavesDirectory))
		and extension.lower() == ".wav"
		and speechMessages.isSoundName(name)
	):
		return name
	return None
