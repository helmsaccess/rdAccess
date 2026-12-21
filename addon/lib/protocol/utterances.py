# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
from __future__ import annotations


class SpeechUtterances:
	"""Keep delayed callbacks attached to their original speech request."""

	def __init__(self) -> None:
		self.active: int | None = None

	@staticmethod
	def validate(utterance: int) -> None:
		if type(utterance) is not int or not 0 < utterance < 2147483647:
			raise ValueError("Invalid speech utterance identifier")

	def begin(self, utterance: int) -> None:
		self.validate(utterance)
		self.active = utterance

	def matches(self, utterance: int) -> bool:
		self.validate(utterance)
		return utterance == self.active

	def finish(self, utterance: int) -> None:
		if self.active == utterance:
			self.active = None
