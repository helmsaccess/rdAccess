# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Bounded main-thread ownership of remote speech, independent of NVDA's manager.

The caller must stop an active backend request before starting the next one.
This queue does not make a global synthesizer cancellation selective.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass


@dataclass(frozen=True, eq=False)
class SpeechRequest[PayloadT]:
	owner: object
	utterance: int | None
	payload: PayloadT


@dataclass(frozen=True)
class RemovedSpeech[PayloadT]:
	active: SpeechRequest[PayloadT] | None
	pending: tuple[SpeechRequest[PayloadT], ...]


class RemoteSpeechQueue[PayloadT]:
	"""Keep FIFO order while allowing independent cancellation and pause.

	Owner comparison uses identity: correlation numbers are only unique inside
	one connection. Request identity also prevents a delayed completion from
	finishing a replacement request with the same correlation number.
	"""

	def __init__(self, maxPending: int = 128) -> None:
		if type(maxPending) is not int or maxPending < 1:
			raise ValueError("maxPending must be a positive integer")
		self._maxPending = maxPending
		self._pending: deque[SpeechRequest[PayloadT]] = deque()
		self._paused: list[object] = []
		self.active: SpeechRequest[PayloadT] | None = None

	def submit(self, owner: object, utterance: int | None, payload: PayloadT) -> SpeechRequest[PayloadT]:
		if len(self._pending) >= self._maxPending:
			raise BufferError("Remote speech queue is full")
		request = SpeechRequest(owner, utterance, payload)
		self._pending.append(request)
		return request

	def takeNext(self) -> SpeechRequest[PayloadT] | None:
		if self.active is not None:
			return None
		for request in self._pending:
			if not any(owner is request.owner for owner in self._paused):
				self._pending.remove(request)
				self.active = request
				return request
		return None

	def complete(self, request: SpeechRequest[PayloadT]) -> bool:
		if self.active is not request:
			return False
		self.active = None
		return True

	def cancel(self, owner: object, utterance: int | None = None) -> RemovedSpeech[PayloadT]:
		def matches(request: SpeechRequest[PayloadT]) -> bool:
			return request.owner is owner and (utterance is None or request.utterance == utterance)

		removed = tuple(request for request in self._pending if matches(request))
		self._pending = deque(request for request in self._pending if not matches(request))
		active = self.active
		if active is not None and matches(active):
			self.active = None
		else:
			active = None
		return RemovedSpeech(active, removed)

	def pause(self, owner: object, switch: bool) -> SpeechRequest[PayloadT] | None:
		self._paused = [paused for paused in self._paused if paused is not owner]
		if switch:
			self._paused.append(owner)
		# Only this request may be paused/resumed in the backend. In particular,
		# a paused pending owner must never pause another owner's active output.
		return self.active if self.active is not None and self.active.owner is owner else None

	def retire(self, owner: object) -> RemovedSpeech[PayloadT]:
		removed = self.cancel(owner)
		self._paused = [paused for paused in self._paused if paused is not owner]
		return removed

	@property
	def hasWork(self) -> bool:
		return self.active is not None or bool(self._pending)

	def clear(self) -> RemovedSpeech[PayloadT]:
		removed = RemovedSpeech(self.active, tuple(self._pending))
		self.active = None
		self._pending.clear()
		self._paused.clear()
		return removed
