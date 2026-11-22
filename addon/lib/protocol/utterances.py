# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
from __future__ import annotations

from collections.abc import Callable


class SpeechUtterances:
	"""Keep delayed callbacks attached to their original speech request."""

	def __init__(self) -> None:
		self.active: int | None = None

	@staticmethod
	def validate(utterance: int | None) -> None:
		if utterance is not None and (type(utterance) is not int or not 0 < utterance < 2147483647):
			raise ValueError("Invalid speech utterance identifier")

	def begin(self, utterance: int | None) -> None:
		self.validate(utterance)
		self.active = utterance

	def bind(self, callback: Callable[[int, int | None], None]) -> Callable[[int], None]:
		captured = self.active
		return lambda index: callback(index, captured)

	def matches(self, utterance: int | None) -> bool:
		self.validate(utterance)
		return utterance is None or utterance == self.active

	def finish(self, utterance: int | None) -> None:
		if self.active == utterance:
			self.active = None
