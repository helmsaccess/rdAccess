# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Native NVDA boundary for connection-owned remote speech.

Create, use and close this adapter on NVDA's main thread. The caller must keep
one shared adapter for all remote speech connections, not one per connection.

The adapter also owns the one voice a server may ask for: there is only one
synthesizer, whichever connection speaks.

Dispatch never waits for a timer when work may be startable. submit, cancel and
pause are reached from an event queue item and pump inline. Everything that runs
below a speech manager callback, inside a pump or outside the event queue only
queues an immediate event queue item: the manager has returned by the time it
runs. The timer is merely the retry poll while the backend stays busy.
"""

from __future__ import annotations

from collections.abc import Callable

import config
import core
import queueHandler
import speech
import synthDriverHandler
import wx
from logHandler import log
from speech.extensions import pre_speechQueued, speechCanceled
from speech.priorities import Spri
from speech.types import SpeechSequence

from .protocol.speech import remapIndexesToCallbacks
from .protocol.speechController import RemoteSpeechController, SpeechRequest, SpeechWork
from .protocol.voiceSelection import HostVoice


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
		self._hostVoice = HostVoice(self._onLocalVoiceNeeded)
		self._voiceRequest: SpeechRequest[SpeechWork] | None = None
		self._submission: SpeechSequence | None = None
		self._timer: wx.CallLater | None = None
		self._closed = False
		# Depth of native callbacks (index reached, speech queued, cancel, synth change).
		self._callbackDepth = 0
		self._pumping = False
		self._pumpQueued = False
		pre_speechQueued.register(self._onSpeechQueued)
		speechCanceled.register(self._onNativeCancel)
		synthDriverHandler.synthChanged.register(self._onSynthChanged)
		synthDriverHandler.synthIndexReached.register(self._onSynthProgress)
		synthDriverHandler.synthDoneSpeaking.register(self._onSynthProgress)
		# NVDA stores the driver's current voice at these two points; be the first to hear of them.
		for action in (config.pre_configProfileSwitch, config.pre_configSave):
			action.register(self._onLocalVoiceNeeded)
			action.moveToEnd(self._onLocalVoiceNeeded, last=False)

	def submit(
		self,
		owner: object,
		utterance: int,
		prepare: Callable[[], tuple[SpeechSequence, str | None]],
		onMark: Callable[[int], None],
		onDone: Callable[[bool], None],
	) -> None:
		""":param prepare: Returns the sequence, empty if nothing of it can be heard,
			and the voice to speak it with, None for the local one.
		:param onDone: Called once with whether the utterance was not spoken completely.
		"""
		if self._closed:
			raise RuntimeError("Remote speech adapter is closed")

		def start(done: Callable[[], None]) -> None:
			sequence, voice = prepare()
			# Preparation may trigger native speech or a synthesizer change.
			# Never submit a request whose ownership ended during that operation.
			if not self._controller.isActive(request):
				return
			if not sequence:
				# Nothing to hear: it ends in its turn, after every earlier utterance.
				done()
				self._queuePump()
				return
			synth = synthDriverHandler.getSynth()
			if voice is not None and synth is not None and self._hostVoice.apply(synth, voice):
				self._voiceRequest = request

			def reached(index: int) -> None:
				# Runs inside SpeechManager._handleIndex, which still owns its queue.
				if not self._controller.isActive(request):
					return
				self._callbackDepth += 1
				try:
					if index == 0:
						done()
					else:
						onMark(index)
				finally:
					self._callbackDepth -= 1
					if index == 0:
						# Start the next request once the manager has returned.
						self._queuePump()

			self._handOver(request, remapIndexesToCallbacks(sequence, reached))

		def finished(cancelled: bool) -> None:
			if self._voiceRequest is request:
				self._voiceRequest = None
				try:
					self._hostVoice.restore()
				except Exception:
					log.warning("Local voice could not be restored")
			onDone(cancelled)

		request = self._controller.submit(owner, utterance, start, finished)
		self._requestPump()

	def _handOver(self, request: SpeechRequest[SpeechWork], prepared: SpeechSequence) -> None:
		"""Give the sequence of the active request to NVDA's speech manager."""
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

	def cancel(self, owner: object) -> None:
		try:
			self._controller.cancel(owner)
		finally:
			self._requestPump()

	def localVoice(self, synth: synthDriverHandler.SynthDriver) -> str:
		"""The voice of the synthesizer as the user set it, also while a server's voice speaks."""
		return self._hostVoice.localVoice(synth)

	def restoreLocalVoice(self) -> None:
		"""End an utterance that speaks with a server's voice, before the voice is changed or stored."""
		if self._hostVoice.applied:
			self._controller.interrupt()
			self._queuePump()

	def _onLocalVoiceNeeded(self) -> None:
		self._callbackDepth += 1
		try:
			self.restoreLocalVoice()
		finally:
			self._callbackDepth -= 1

	def pause(self, owner: object, switch: bool) -> None:
		self._controller.pause(owner, switch)
		self._requestPump()

	def retire(self, owner: object) -> None:
		try:
			self._controller.retire(owner)
		finally:
			# Retirement arrives through wx.CallAfter, outside the event queue.
			self._queuePump()

	def _onSpeechQueued(self, speechSequence: SpeechSequence, priority: Spri) -> None:  # noqa: ARG002
		if speechSequence is not self._submission:
			self._callbackDepth += 1
			try:
				self._controller.interrupt()
			finally:
				self._callbackDepth -= 1
				# Native speech is about to occupy the backend: only the retry poll applies.
				self._schedule()

	def _onNativeCancel(self) -> None:
		self._callbackDepth += 1
		try:
			self._controller.clear(backendAlreadyStopped=True)
		finally:
			self._callbackDepth -= 1

	def _onSynthChanged(self, synth: synthDriverHandler.SynthDriver) -> None:  # noqa: ARG002
		# The old synthesizer has already been replaced by the native operation.
		self._callbackDepth += 1
		try:
			self._controller.clear(backendAlreadyStopped=True)
		finally:
			self._callbackDepth -= 1

	def _onSynthProgress(self) -> None:
		# Runs on the synthesizer's thread. The speech manager has just queued its handling of this
		# event with a delayed core pump; the peer waits for the resulting index, so pump at once.
		if self._controller.hasWork:
			core.requestPump(immediate=True)

	def _requestPump(self) -> None:
		"""Start pending work now, or as soon as the current native callback or pump has returned."""
		if self._callbackDepth or self._pumping:
			self._queuePump()
		else:
			self._pump()

	def _queuePump(self) -> None:
		if self._closed or self._pumpQueued or not self._controller.hasWork:
			return
		self._pumpQueued = True
		queueHandler.queueFunction(queueHandler.eventQueue, self._runQueuedPump, _immediate=True)

	def _runQueuedPump(self) -> None:
		self._pumpQueued = False
		self._pump()

	def _schedule(self) -> None:
		# Retry poll only. It never re-queues immediately: a busy backend must not spin the main thread.
		if not self._closed and self._timer is None and self._controller.hasWork:
			self._timer = core.callLater(20, self._onTimer)

	def _onTimer(self) -> None:
		self._timer = None
		self._pump()

	def _pump(self) -> None:
		if self._closed:
			return
		if self._pumping or self._callbackDepth:
			# Never dispatch below a native callback or a running pump; let the poll retry.
			self._schedule()
			return
		self._pumping = True
		try:
			self._controller.pump()
		except Exception:
			log.warning("Remote speech dispatch failed; request rejected")
		finally:
			self._pumping = False
			self._schedule()

	def close(self) -> None:
		if self._closed:
			return
		self._closed = True
		pre_speechQueued.unregister(self._onSpeechQueued)
		speechCanceled.unregister(self._onNativeCancel)
		synthDriverHandler.synthChanged.unregister(self._onSynthChanged)
		synthDriverHandler.synthIndexReached.unregister(self._onSynthProgress)
		synthDriverHandler.synthDoneSpeaking.unregister(self._onSynthProgress)
		config.pre_configProfileSwitch.unregister(self._onLocalVoiceNeeded)
		config.pre_configSave.unregister(self._onLocalVoiceNeeded)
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


def cancelShared(owner: object) -> None:
	if _sharedAdapter is not None:
		_sharedAdapter.cancel(owner)


def pauseShared(owner: object, switch: bool) -> None:
	# Also before the first utterance: a paused connection must not begin to speak.
	getSharedAdapter().pause(owner, switch)


def localVoiceShared(synth: synthDriverHandler.SynthDriver) -> str:
	return _sharedAdapter.localVoice(synth) if _sharedAdapter is not None else synth.voice


def restoreLocalVoiceShared() -> None:
	if _sharedAdapter is not None:
		_sharedAdapter.restoreLocalVoice()


def retireSharedOwner(owner: object) -> None:
	if _sharedAdapter is not None:
		_sharedAdapter.retire(owner)


def closeSharedAdapter() -> None:
	global _sharedAdapter
	adapter, _sharedAdapter = _sharedAdapter, None
	if adapter is not None:
		adapter.close()
