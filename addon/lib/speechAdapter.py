# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Native NVDA boundary for connection-owned remote speech.

Create, use and close this adapter on NVDA's main thread. The caller must keep
one shared adapter for all remote speech connections, not one per connection.
"""

from __future__ import annotations

from collections.abc import Callable

import core
import speech
import synthDriverHandler
import wx
from logHandler import log
from speech.extensions import pre_speechQueued, speechCanceled
from speech.priorities import Spri
from speech.types import SpeechSequence

from .protocol.speech import remapIndexesToCallbacks
from .protocol.speechController import RemoteSpeechController


class NativeSpeechBackend:
	def idle(self) -> bool:
		manager = speech.speech._manager
		state = speech.speech._speechState
		# Shift can leave the native pause flag set after the manager is empty.
		# Actual paused native output still blocks through the two manager checks.
		return state is not None and manager._hasNoMoreSpeech() and not manager._synthStillSpeaking()

	def cancel(self) -> None:
		speech.speech._manager.cancel()
		# This is called only for output owned by the controller. Native cancel
		# notifications must not recursively cancel other pending remote owners.
		state = speech.speech._speechState
		if state is not None:
			state.isPaused = False
			state.beenCanceled = True

	def pause(self, switch: bool) -> None:
		speech.pauseSpeech(switch)


class NativeSpeechAdapter:
	def __init__(self) -> None:
		self._controller = RemoteSpeechController(NativeSpeechBackend())
		self._submission: SpeechSequence | None = None
		self._timer: wx.CallLater | None = None
		self._closed = False
		pre_speechQueued.register(self._onSpeechQueued)
		speechCanceled.register(self._onNativeCancel)
		synthDriverHandler.synthChanged.register(self._onSynthChanged)

	def submit(
		self,
		owner: object,
		utterance: int | None,
		prepare: Callable[[], SpeechSequence],
		onIndex: Callable[[int], None],
	) -> None:
		if self._closed:
			raise RuntimeError("Remote speech adapter is closed")

		def start(done: Callable[[], None]) -> None:
			sequence = prepare()
			# Voice preparation may trigger native speech or a synthesizer change.
			# Never submit a request whose ownership ended during that operation.
			if not self._controller.isActive(request):
				return

			def reached(index: int) -> None:
				if not self._controller.isActive(request):
					return
				if index == 0:
					done()
				else:
					onIndex(index)

			prepared = remapIndexesToCallbacks(sequence, reached)
			self._submission = prepared
			try:
				state = speech.speech._speechState
				if state is None:
					raise RuntimeError("NVDA speech is not initialized")
				if state.isPaused:
					speech.pauseSpeech(False)
					# Pause observers may queue native speech or replace the synth.
					if not self._controller.isActive(request):
						return
				state.isPaused = False
				state.beenCanceled = False
				speech.speech._manager.speak(prepared, priority=Spri.NORMAL)
			finally:
				self._submission = None

		request = self._controller.submit(owner, utterance, start, lambda: onIndex(0))
		self._schedule()

	def cancel(self, owner: object, utterance: int | None = None) -> bool:
		try:
			return self._controller.cancel(owner, utterance)
		finally:
			self._schedule()

	def pause(self, owner: object, switch: bool) -> None:
		self._controller.pause(owner, switch)
		self._schedule()

	def retire(self, owner: object) -> None:
		try:
			self._controller.retire(owner)
		finally:
			self._schedule()

	def _onSpeechQueued(self, speechSequence: SpeechSequence, priority: Spri) -> None:  # noqa: ARG002
		if speechSequence is not self._submission:
			self._controller.localSpeechQueued()
			self._schedule()

	def _onNativeCancel(self) -> None:
		self._controller.clear(backendAlreadyStopped=True)

	def _onSynthChanged(self, synth: synthDriverHandler.SynthDriver) -> None:  # noqa: ARG002
		# The old synthesizer has already been replaced by the native operation.
		self._controller.clear(backendAlreadyStopped=True)

	def _schedule(self) -> None:
		if not self._closed and self._timer is None and self._controller.hasWork:
			self._timer = core.callLater(20, self._pump)

	def _pump(self) -> None:
		self._timer = None
		if self._closed:
			return
		try:
			self._controller.pump()
		except Exception:
			log.warning("Remote speech dispatch failed; request rejected")
		finally:
			self._schedule()

	def close(self) -> None:
		if self._closed:
			return
		self._closed = True
		pre_speechQueued.unregister(self._onSpeechQueued)
		speechCanceled.unregister(self._onNativeCancel)
		synthDriverHandler.synthChanged.unregister(self._onSynthChanged)
		if self._timer is not None:
			self._timer.Stop()
			self._timer = None
		self._controller.clear()


_sharedAdapter: NativeSpeechAdapter | None = None


def getSharedAdapter() -> NativeSpeechAdapter:
	global _sharedAdapter
	if _sharedAdapter is None:
		_sharedAdapter = NativeSpeechAdapter()
	return _sharedAdapter


def cancelShared(owner: object, utterance: int | None = None) -> bool:
	return _sharedAdapter.cancel(owner, utterance) if _sharedAdapter is not None else False


def pauseShared(owner: object, switch: bool) -> None:
	if _sharedAdapter is not None:
		_sharedAdapter.pause(owner, switch)


def retireSharedOwner(owner: object) -> None:
	if _sharedAdapter is not None:
		_sharedAdapter.retire(owner)


def closeSharedAdapter() -> None:
	global _sharedAdapter
	adapter, _sharedAdapter = _sharedAdapter, None
	if adapter is not None:
		adapter.close()
