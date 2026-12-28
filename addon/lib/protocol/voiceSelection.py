# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""The voice a server asks for, set on the local driver for the time of one utterance.

NVDA has no speech command for a voice, so the driver itself is changed. NVDA
stores the driver's current voice when it saves the driver's settings; while a
voice of a server is set, saving therefore first ends the utterance, which
restores the local voice.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Protocol


class VoiceDriver(Protocol):
	voice: str

	@property
	def availableVoices(self) -> Mapping[str, object]: ...

	def saveSettings(self) -> None: ...


class HostVoice:
	def __init__(self, onSave: Callable[[], None]) -> None:
		""":param onSave: Called before the driver saves its settings while a voice is set;
		it must end the utterance and with it restore the local voice.
		"""
		self._onSave = onSave
		self._driver: VoiceDriver | None = None
		self._local: str | None = None
		self._applied: str | None = None

	@property
	def applied(self) -> bool:
		return self._driver is not None

	def apply(self, driver: VoiceDriver, identifier: str) -> bool:
		self.restore()
		local = driver.voice
		if identifier == local:
			return True
		if identifier not in driver.availableVoices:
			return False
		driver.voice = identifier
		if driver.voice != identifier:
			driver.voice = local
			return False
		self._driver, self._local, self._applied = driver, local, identifier
		save = driver.saveSettings

		def saveLocalVoice() -> None:
			self._onSave()
			save()

		# Shadows the method on this driver object only.
		driver.saveSettings = saveLocalVoice  # ty: ignore[invalid-assignment]
		return True

	def restore(self) -> None:
		driver, local, applied = self._driver, self._local, self._applied
		self._driver = self._local = self._applied = None
		if driver is None:
			return
		vars(driver).pop("saveSettings", None)
		# A voice the user chose in the meantime stays.
		if driver.voice == applied and local in driver.availableVoices:
			driver.voice = local  # ty: ignore[invalid-assignment]

	def localVoice(self, driver: VoiceDriver) -> str:
		"""The voice of the driver as the user set it."""
		if driver is self._driver and self._local is not None and driver.voice == self._applied:
			return self._local
		return driver.voice
