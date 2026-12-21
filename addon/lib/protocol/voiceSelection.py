# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Conditional ownership of voice changes made by one remote connection."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol


class VoiceDriver(Protocol):
	voice: str

	@property
	def availableVoices(self) -> Mapping[str, object]: ...


class VoiceSelection:
	def __init__(self) -> None:
		self._driver: VoiceDriver | None = None
		self._original: str | None = None
		self._applied: str | None = None

	def select(self, driver: VoiceDriver, identifier: str | None, allowed: bool) -> bool:
		"""None restores our previous change, without taking over local changes."""
		if self._driver is not driver:
			self._driver = driver
			self._original = None
			self._applied = None
		if identifier is None and self._applied is None:
			# Default speech needs no voice API when we have no change to restore.
			# NVDA synthesizers are allowed to omit the voice setting entirely.
			return True
		current = driver.voice
		if self._applied is not None and current != self._applied:
			# A local selection supersedes the previous baseline.
			self._original = None
			self._applied = None
		if identifier is None:
			if self._original is None:
				return True
			if self._original not in driver.availableVoices:
				self._original = None
				self._applied = None
				return True
			target = self._original
		else:
			if not allowed or identifier not in driver.availableVoices:
				return False
			target = identifier
		if current != target:
			driver.voice = target
		if driver.voice != target:
			return False
		if identifier is None:
			self._original = None
			self._applied = None
		else:
			if self._original is None:
				self._original = current
			self._applied = target
		return True
