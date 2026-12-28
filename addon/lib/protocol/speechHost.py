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


def describeSequence(sequence: Iterable[Any]) -> tuple[tuple[Part, ...], list[int]]:
	"""The parts of an utterance for a speech sequence of NVDA, and NVDA's index of each mark.

	Marks are numbered from 1 within the utterance, because NVDA's indexes start
	over after a while. Raises ``ValueError`` if the sequence exceeds the limits of an utterance.
	"""
	parts: list[Part] = []
	indexes: list[int] = []
	language: str | None = None
	by = {"rate": 0, "pitch": 0, "volume": 0}
	characters = False
	size = 0
	breaks = 0
	for item in sequence:
		if isinstance(item, PhonemeCommand):
			text = _plainText(item.text or "")
			if speechMessages.isName(item.ipa, speechMessages.MAX_PHONEMES):
				size += len(text.encode("utf-8"))
				parts.append(Phonemes(item.ipa, text))
				continue
			item = text
		if isinstance(item, str):
			text = _plainText(item)
			if text:
				size += len(text.encode("utf-8"))
				parts.append(Text(text, language, Offsets(**by), characters))
		elif isinstance(item, IndexCommand):
			indexes.append(item.index)
			parts.append(Mark(len(indexes)))
		elif isinstance(item, LangChangeCommand):
			code = (item.lang or "").replace("_", "-")
			language = code if speechMessages.isLanguage(code) else None
		elif isinstance(item, CharacterModeCommand):
			characters = bool(item.state)
		elif isinstance(item, BreakCommand):
			milliseconds = max(0, min(int(item.time), speechMessages.MAX_BREAK_MS - breaks))
			breaks += milliseconds
			parts.append(Break(milliseconds))
		elif type(item) in _PROSODY:
			by[_PROSODY[type(item)]] = _offset(item)
	if len(parts) > speechMessages.MAX_PARTS or size > speechMessages.MAX_TEXT_BYTES:
		raise ValueError("Speech sequence exceeds the limits of an utterance")
	return tuple(parts), indexes


class SentUtterances:
	"""The utterances sent on one connection whose ``done`` is missing, with NVDA's indexes."""

	def __init__(self) -> None:
		self._lock = threading.Lock()
		self._last = 0
		# NVDA's indexes of the marks not reported yet; the mark numbered n is the nth of all.
		self._open: dict[int, tuple[int, list[int]]] = {}

	def begin(self, indexes: list[int]) -> int:
		with self._lock:
			self._last += 1
			self._open[self._last] = (len(indexes), list(indexes))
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
			count, remaining = self._open[utterance]
			if mark > count:
				raise ProtocolError("Progress for a mark the utterance does not have")
			reached = remaining[: max(0, mark - (count - len(remaining)))]
			del remaining[: len(reached)]
			return reached

	def done(self, utterance: int) -> list[int] | None:
		"""NVDA's indexes that were not reported yet, None if the utterance is not open."""
		with self._lock:
			if utterance not in self._open:
				return None
			return self._open.pop(utterance)[1]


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
