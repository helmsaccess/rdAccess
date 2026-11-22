# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Main-thread remote speech arbitration at an observable backend boundary.

The backend adapter must call localSpeechQueued before native speech enters the
shared manager (excluding the adapter's own exact submission), poll pump only
outside a manager callback, and report idle only
when no local or remote speech remains queued or speaking. No manager replacement
or mutation of native pending sequences is required.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

from .speechQueue import RemoteSpeechQueue, RemovedSpeech, SpeechRequest


class SpeechBackend(Protocol):
	def idle(self) -> bool: ...
	def cancel(self) -> None: ...
	def pause(self, switch: bool) -> None: ...


@dataclass(frozen=True)
class SpeechWork:
	start: Callable[[Callable[[], None]], None]
	finished: Callable[[], None]


class RemoteSpeechController:
	"""Submit at most one owned request to the shared speech manager at a time.

	All methods run on its main thread. Completion callbacks carry request identity,
	so stale indexes cannot release a different request, even with a reused ID.
	Native speech takes precedence before it is queued. Pending remote requests
	remain outside the native manager until that manager is idle again.
	"""

	def __init__(self, backend: SpeechBackend, maxPending: int = 128) -> None:
		self._backend = backend
		self._queue = RemoteSpeechQueue[SpeechWork](maxPending)
		self._submitting = False
		self._changing = False

	def submit(
		self,
		owner: object,
		utterance: int | None,
		start: Callable[[Callable[[], None]], None],
		finished: Callable[[], None],
	) -> SpeechRequest[SpeechWork]:
		return self._queue.submit(owner, utterance, SpeechWork(start, finished))

	def pump(self) -> None:
		if self._submitting or self._changing or self._queue.active is not None or not self._backend.idle():
			return
		request = self._queue.takeNext()
		if request is None:
			return
		self._submitting = True
		try:
			request.payload.start(lambda: self._complete(request))
		except Exception as error:
			# A completion notification can itself fail after ownership has already
			# ended. Never cancel native output started by that notification.
			if self._queue.active is not request:
				raise
			self._queue.complete(request)
			try:
				self._remove(RemovedSpeech(request, ()))
			except ExceptionGroup as cleanupErrors:
				raise ExceptionGroup(
					"Remote speech submission and cleanup failed",
					[error, *cleanupErrors.exceptions],
				) from None
			raise
		finally:
			self._submitting = False

	def _complete(self, request: SpeechRequest[SpeechWork]) -> None:
		if self._queue.complete(request):
			wasChanging = self._changing
			self._changing = True
			try:
				request.payload.finished()
			finally:
				self._changing = wasChanging

	def _remove(self, removed: RemovedSpeech[SpeechWork], *, stop: bool = True) -> None:
		# Keep reentrant completion notifications from starting another request
		# until backend cancellation and all rejection notifications have finished.
		wasChanging = self._changing
		self._changing = True
		errors: list[Exception] = []
		try:
			if removed.active is not None and stop:
				try:
					self._backend.cancel()
				except Exception as error:
					errors.append(error)
			requests = (removed.active, *removed.pending) if removed.active is not None else removed.pending
			for request in requests:
				try:
					request.payload.finished()
				except Exception as error:
					errors.append(error)
		finally:
			self._changing = wasChanging
		if errors:
			raise ExceptionGroup("Remote speech cleanup failed", errors)

	def cancel(self, owner: object, utterance: int | None = None) -> bool:
		removed = self._queue.cancel(owner, utterance)
		matched = removed.active is not None or bool(removed.pending)
		active = self._queue.active
		if (matched or utterance is None) and (active is None or active.owner is not owner):
			# A cancelled pause must not strand the connection's next utterance.
			# Cancelling only a pending request must preserve its still-active peer.
			self._queue.pause(owner, False)
		self._remove(removed)
		return matched

	def pause(self, owner: object, switch: bool) -> None:
		if self._queue.pause(owner, switch) is not None:
			self._backend.pause(switch)

	def retire(self, owner: object) -> None:
		self._remove(self._queue.retire(owner))

	def localSpeechQueued(self) -> None:
		request = self._queue.active
		if request is not None:
			self._queue.complete(request)
			self._remove(RemovedSpeech(request, ()))

	@property
	def hasWork(self) -> bool:
		return self._queue.hasWork

	def isActive(self, request: SpeechRequest[SpeechWork]) -> bool:
		return self._queue.active is request

	def clear(self, *, backendAlreadyStopped: bool = False) -> None:
		self._remove(self._queue.clear(), stop=not backendAlreadyStopped)
