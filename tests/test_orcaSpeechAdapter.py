"""Actual native adapter with observable NVDA manager and timer boundaries."""

from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from extensionPoints import Action
from speech.commands import IndexCommand


class Timer:
	def __init__(self, callback):
		self.callback = callback
		self.stopped = False

	def Stop(self):
		self.stopped = True


class AdapterFixture:
	def setUp(self):
		self.pre = Action()
		self.cancelled = Action()
		self.changed = Action()
		self.indexReached = Action()
		self.doneSpeaking = Action()
		self.profileSwitch = Action()
		self.configSave = Action()
		self.pumpRequests = []
		self.timers = []
		self.eventQueue = []
		self.immediate = []
		self.queued = []
		self.speaking = False
		self.events = []
		self.indices = []
		self.errors = []
		self.state = SimpleNamespace(isPaused=False, beenCanceled=False)

		def schedule(_delay, callback):
			timer = Timer(callback)
			self.timers.append(timer)
			return timer

		def queueFunction(queue, func, *args, _immediate=False, **kwargs):
			self.assertIs(self.eventQueue, queue)
			self.immediate.append(_immediate)
			self.eventQueue.append(lambda: func(*args, **kwargs))

		def speak(sequence, priority):
			self.pre.notify(speechSequence=sequence, priority=priority)
			self.queued.append(sequence)
			self.speaking = True

		def cancel():
			self.events.append("cancel")
			self.queued.clear()
			self.speaking = False

		def pause(switch):
			self.events.append(("pause", switch))
			self.state.isPaused = switch

		self.manager = SimpleNamespace(
			_hasNoMoreSpeech=lambda: not self.queued,
			_synthStillSpeaking=lambda: self.speaking,
			speak=speak,
			cancel=cancel,
		)
		modules = {
			"config": SimpleNamespace(
				pre_configProfileSwitch=self.profileSwitch, pre_configSave=self.configSave
			),
			"core": SimpleNamespace(callLater=schedule, requestPump=self.requestPump),
			"queueHandler": SimpleNamespace(eventQueue=self.eventQueue, queueFunction=queueFunction),
			"speech": SimpleNamespace(
				speech=SimpleNamespace(_manager=self.manager, _speechState=self.state), pauseSpeech=pause
			),
			"speech.extensions": SimpleNamespace(pre_speechQueued=self.pre, speechCanceled=self.cancelled),
			"speech.priorities": SimpleNamespace(Spri=SimpleNamespace(NORMAL=0)),
			"speech.types": SimpleNamespace(SpeechSequence=list),
			"synthDriverHandler": SimpleNamespace(
				synthChanged=self.changed,
				synthIndexReached=self.indexReached,
				synthDoneSpeaking=self.doneSpeaking,
				getSynth=lambda: None,
			),
			"wx": SimpleNamespace(CallLater=Timer),
			"logHandler": SimpleNamespace(log=SimpleNamespace(warning=self.errors.append)),
		}
		self.speechApi = modules["speech"]
		path = Path(__file__).resolve().parents[1] / "addon/lib/speechAdapter.py"
		spec = importlib.util.spec_from_file_location("lib._speechAdapterTest", path)
		module = importlib.util.module_from_spec(spec)
		# Load protocol dependencies before narrowing the native adapter stubs.
		for name in ("speech", "speechController", "voiceSelection"):
			importlib.import_module(f"lib.protocol.{name}")
		with patch.dict(sys.modules, modules):
			spec.loader.exec_module(module)
		self.adapterModule = module
		self.adapter = module.NativeSpeechAdapter()
		self.a, self.b = object(), object()
		self.addCleanup(self.adapter.close)

	def submit(self, owner, label, prepare=None):
		self.adapter.submit(
			owner,
			1,
			prepare or (lambda: ([label, IndexCommand(7)], None)),
			self.mark(label),
			self.done(label),
		)

	def mark(self, label):
		return lambda index: self.indices.append((label, index))

	def done(self, label):
		return lambda cancelled: self.indices.append((label, "cancelled" if cancelled else "end"))

	def requestPump(self, immediate=False):
		self.pumpRequests.append(immediate)

	def tick(self):
		pending, self.timers = self.timers, []
		for timer in pending:
			if not timer.stopped:
				timer.callback()

	def flush(self):
		"""Run the event queue items queued so far, like one core pump."""
		pending, self.eventQueue[:] = list(self.eventQueue), []
		for item in pending:
			item()

	def finish(self):
		sequence = self.queued[0]
		for command in sequence:
			if hasattr(command, "run"):
				command.run()
		self.queued.pop(0)
		self.speaking = False


class SpeechAdapterTests(AdapterFixture, unittest.TestCase):
	def test_own_submission_does_not_cancel_itself_and_forwards_marks(self):
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([], self.events)
		self.finish()
		self.tick()
		self.assertEqual([("A", 7), ("A", "end")], self.indices)
		self.assertEqual([], self.timers)

	def test_pending_peer_cancel_keeps_active_speech(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.adapter.cancel(self.b)
		self.assertEqual([], self.events)
		self.assertEqual([("B", "cancelled")], self.indices)
		self.assertEqual("A", self.queued[0][0])

	def test_local_speech_preempts_before_queueing_and_is_not_cancelled_by_pending_peer(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.manager.speak(["native"], 0)
		self.assertEqual([["native"]], self.queued)
		self.assertEqual(["cancel"], self.events)
		self.adapter.cancel(self.b)
		self.tick()
		self.assertEqual([["native"]], self.queued)
		self.assertEqual(["cancel"], self.events)

	def test_native_speech_during_preparation_retires_request_before_submission(self):
		def prepare():
			self.manager.speak(["native preparation event"], 0)
			return ["obsolete remote"], None

		self.submit(self.a, "A", prepare)
		self.tick()
		self.assertEqual([["native preparation event"]], self.queued)
		self.assertEqual([("A", "cancelled")], self.indices)

	def test_native_cancel_rejects_all_remote_requests_without_second_cancel(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.manager.cancel()
		self.cancelled.notify()
		self.tick()
		self.assertEqual(["cancel"], self.events)
		self.assertEqual([("A", "cancelled"), ("B", "cancelled")], self.indices)
		self.assertEqual([], self.queued)

	def test_synth_change_rejects_old_work_without_cancelling_new_synth(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.queued = [["new native synth"]]
		self.changed.notify(synth=object())
		self.tick()
		self.assertEqual([], self.events)
		self.assertEqual([["new native synth"]], self.queued)
		self.assertEqual([("A", "cancelled"), ("B", "cancelled")], self.indices)

	def test_retirement_stops_only_own_active_request_then_runs_other_peer(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		old = self.queued[0]
		self.adapter.retire(self.a)
		self.tick()
		for command in old:
			if hasattr(command, "run"):
				command.run()
		self.assertEqual([("A", "cancelled")], self.indices)
		self.assertEqual("B", self.queued[0][0])

	def test_busy_synth_with_empty_queue_still_blocks_remote_submission(self):
		self.speaking = True
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([], self.queued)
		self.speaking = False
		self.tick()
		self.assertEqual("A", self.queued[0][0])

	def test_close_removes_hooks_and_prevents_stale_timer_work(self):
		self.speaking = True
		self.submit(self.a, "A")
		self.adapter.close()
		self.speaking = False
		self.tick()
		self.flush()
		self.manager.speak(["native after close"], 0)
		self.assertEqual([["native after close"]], self.queued)
		self.assertEqual([], self.events)
		self.assertEqual([("A", "cancelled")], self.indices)
		with self.assertRaises(RuntimeError):
			self.submit(self.b, "B")

	def test_pause_pending_peer_does_not_pause_native_speech(self):
		self.manager.speak(["native"], 0)
		self.submit(self.a, "A")
		self.adapter.pause(self.a, True)
		self.tick()
		self.assertFalse(self.state.isPaused)
		self.assertEqual([], self.events)

	def test_empty_native_pause_does_not_strand_new_remote_speech(self):
		self.state.isPaused = True
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual("A", self.queued[0][0])
		self.assertEqual([("pause", False)], self.events)
		self.assertFalse(self.state.isPaused)
		self.finish()
		self.assertEqual([("A", 7), ("A", "end")], self.indices)

	def test_paused_native_output_is_not_resumed_by_pending_remote_speech(self):
		self.manager.speak(["native"], 0)
		self.state.isPaused = True
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([["native"]], self.queued)
		self.assertEqual([], self.events)
		self.assertTrue(self.state.isPaused)

	def test_explicit_remote_pause_keeps_pending_owner_paused(self):
		self.state.isPaused = True
		self.adapter.pause(self.a, True)
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([], self.queued)
		self.assertEqual([], self.events)
		self.assertTrue(self.state.isPaused)

	def test_native_speech_during_empty_pause_resume_retires_remote_request(self):
		self.state.isPaused = True
		original = self.speechApi.pauseSpeech

		def resume(switch):
			original(switch)
			self.manager.speak(["native resume event"], 0)

		self.speechApi.pauseSpeech = resume
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([["native resume event"]], self.queued)
		self.assertEqual([("A", "cancelled")], self.indices)

	def test_uninitialized_speech_does_not_start_remote_work(self):
		self.speechApi.speech._speechState = None
		self.submit(self.a, "A")
		self.tick()
		self.assertEqual([], self.queued)
		self.speechApi.speech._speechState = self.state
		self.tick()
		self.assertEqual("A", self.queued[0][0])

	def test_failed_preparation_is_rejected_without_private_exception_text_logging(self):
		def prepare():
			raise RuntimeError("private utterance content")

		self.submit(self.a, "A", prepare)
		self.tick()
		self.assertEqual([("A", "cancelled")], self.indices)
		self.assertEqual(1, len(self.errors))
		self.assertNotIn("private", self.errors[0])


class ImmediateDispatchTests(AdapterFixture, unittest.TestCase):
	def test_synth_progress_requests_immediate_pump_only_for_remote_work(self):
		self.indexReached.notify(synth=None, index=3)
		self.doneSpeaking.notify(synth=None)
		self.assertEqual([], self.pumpRequests)
		self.submit(self.a, "A")
		self.indexReached.notify(synth=None, index=3)
		self.doneSpeaking.notify(synth=None)
		self.assertEqual([True, True], self.pumpRequests)
		self.finish()
		self.indexReached.notify(synth=None, index=3)
		self.assertEqual([True, True], self.pumpRequests)

	def test_close_stops_pump_requests(self):
		self.submit(self.a, "A")
		self.adapter.close()
		self.indexReached.notify(synth=None, index=3)
		self.doneSpeaking.notify(synth=None)
		self.assertEqual([], self.pumpRequests)

	def test_idle_backend_starts_submission_without_timer_or_queue(self):
		self.submit(self.a, "A")
		self.assertEqual("A", self.queued[0][0])
		self.assertEqual([], self.eventQueue)
		self.assertEqual([], self.events)

	def test_busy_backend_falls_back_to_single_timer_without_immediate_requeue(self):
		self.manager.speak(["native"], 0)
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.assertEqual([["native"]], self.queued)
		self.assertEqual([], self.eventQueue)
		self.assertEqual(1, len(self.timers))
		self.tick()
		self.assertEqual([["native"]], self.queued)
		self.assertEqual([], self.eventQueue)
		self.assertEqual(1, len(self.timers))
		self.queued.clear()
		self.speaking = False
		self.tick()
		self.assertEqual("A", self.queued[0][0])

	def test_cancel_then_speak_starts_replacement_without_timer_tick(self):
		self.submit(self.a, "A")
		self.adapter.cancel(self.a)
		self.adapter.submit(self.a, 2, lambda: (["A2"], None), self.mark("A2"), self.done("A2"))
		self.assertEqual(["cancel"], self.events)
		self.assertEqual(["A2"], [sequence[0] for sequence in self.queued])
		self.assertEqual([("A", "cancelled")], self.indices)
		self.assertEqual([], self.eventQueue)

	def test_cancel_of_active_request_starts_waiting_peer_without_timer_tick(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.adapter.cancel(self.a)
		self.assertEqual(["cancel"], self.events)
		self.assertEqual(["B"], [sequence[0] for sequence in self.queued])
		self.assertEqual([], self.eventQueue)

	def test_final_index_queues_immediate_pump_instead_of_pumping_inside_manager_callback(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		started = []
		original = self.manager.speak

		def speak(sequence, priority):
			started.append(sequence[0])
			original(sequence, priority)

		self.manager.speak = speak
		for command in self.queued[0]:
			if hasattr(command, "run"):
				command.run()
		# Still inside SpeechManager._handleIndex: its queue has not been released yet.
		self.assertEqual([], started)
		self.assertEqual([True], self.immediate)
		self.assertEqual(1, len(self.eventQueue))
		self.queued.pop(0)
		self.speaking = False
		self.flush()
		self.assertEqual(["B"], started)
		self.assertEqual([("A", 7), ("A", "end")], self.indices)

	def test_final_index_without_waiting_work_queues_nothing(self):
		self.submit(self.a, "A")
		self.finish()
		self.assertEqual([], self.eventQueue)
		self.tick()
		self.assertEqual([], self.timers)

	def test_request_from_index_callback_is_deferred_until_manager_returns(self):
		self.adapter.submit(
			self.a,
			1,
			lambda: (["A", IndexCommand(7)], None),
			lambda _index: self.submit(self.b, "B"),
			self.done("A"),
		)
		self.queued[0][1].run()
		self.assertEqual(["A"], [sequence[0] for sequence in self.queued])
		self.assertEqual([True], self.immediate)
		# A is still speaking when the deferred pump runs, so B keeps waiting for A's final index.
		self.flush()
		self.assertEqual(["A"], [sequence[0] for sequence in self.queued])
		self.finish()
		self.flush()
		self.assertEqual("B", self.queued[0][0])

	def test_local_speech_callback_uses_retry_timer_only(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.manager.speak(["native"], 0)
		self.assertEqual([["native"]], self.queued)
		self.assertEqual([], self.eventQueue)
		self.assertEqual(1, len(self.timers))

	def test_submission_during_running_pump_is_queued_not_nested(self):
		def prepare():
			self.submit(self.b, "B")
			self.assertEqual([], self.queued)
			return ["A"], None

		self.submit(self.a, "A", prepare)
		self.assertEqual(["A"], [sequence[0] for sequence in self.queued])
		self.assertEqual([True], self.immediate)
		self.flush()
		self.assertEqual(["A"], [sequence[0] for sequence in self.queued])

	def test_repeated_requests_inside_callbacks_queue_one_pump(self):
		def onMark(_index):
			self.submit(self.b, "B")
			self.submit(self.b, "B2")

		self.adapter.submit(self.a, 1, lambda: (["A", IndexCommand(7)], None), onMark, self.done("A"))
		self.finish()
		self.assertEqual(1, len(self.eventQueue))
		self.flush()
		self.assertEqual("B", self.queued[0][0])

	def test_resume_of_paused_pending_owner_starts_without_timer_tick(self):
		self.adapter.pause(self.a, True)
		self.submit(self.a, "A")
		self.assertEqual([], self.queued)
		self.adapter.pause(self.a, False)
		self.assertEqual("A", self.queued[0][0])

	def test_retirement_defers_next_peer_to_event_queue(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.adapter.retire(self.a)
		self.assertEqual([], self.queued)
		self.assertEqual([True], self.immediate)
		self.flush()
		self.assertEqual("B", self.queued[0][0])

	def test_queued_pump_after_close_does_nothing(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.adapter.retire(self.a)
		self.adapter.close()
		self.flush()
		self.assertEqual([], self.queued)


class RealManagerDispatchTests(unittest.TestCase):
	"""The adapter against NVDA's real SpeechManager and its event queue index dispatch."""

	def setUp(self):
		import queueHandler
		import synthDriverHandler

		manager = importlib.import_module("speech.manager")
		extensions = importlib.import_module("speech.extensions")
		self.queueHandler = queueHandler
		self.spoken = []
		self.timers = []
		self.indices = []
		self.pumpRequests = []
		synth = SimpleNamespace(speak=self.spoken.append, cancel=lambda: None)
		self.synth = synth
		synthDriverHandler._currentSynth = synth
		self.addCleanup(setattr, synthDriverHandler, "_currentSynth", None)
		self.addCleanup(queueHandler.queuedFunctions.clear)
		self.manager = manager.SpeechManager()
		self.addCleanup(synthDriverHandler.synthIndexReached.unregister, self.manager._onSynthIndexReached)
		self.addCleanup(synthDriverHandler.synthDoneSpeaking.unregister, self.manager._onSynthDoneSpeaking)

		def schedule(_delay, callback):
			self.timers.append(callback)
			return Timer(callback)

		modules = {
			"config": SimpleNamespace(pre_configProfileSwitch=Action(), pre_configSave=Action()),
			"core": SimpleNamespace(callLater=schedule, requestPump=self.requestPump),
			"speech": SimpleNamespace(
				speech=SimpleNamespace(
					_manager=self.manager, _speechState=SimpleNamespace(isPaused=False, beenCanceled=False)
				),
				pauseSpeech=lambda _switch: None,
			),
			"speech.extensions": extensions,
			"speech.priorities": importlib.import_module("speech.priorities"),
			"speech.types": SimpleNamespace(SpeechSequence=list),
			"synthDriverHandler": SimpleNamespace(
				synthChanged=Action(),
				synthIndexReached=synthDriverHandler.synthIndexReached,
				synthDoneSpeaking=synthDriverHandler.synthDoneSpeaking,
				getSynth=synthDriverHandler.getSynth,
			),
			"wx": SimpleNamespace(CallLater=Timer),
		}
		path = Path(__file__).resolve().parents[1] / "addon/lib/speechAdapter.py"
		spec = importlib.util.spec_from_file_location("lib._speechAdapterRealManagerTest", path)
		module = importlib.util.module_from_spec(spec)
		for name in ("speech", "speechController", "voiceSelection"):
			importlib.import_module(f"lib.protocol.{name}")
		with patch.dict(sys.modules, modules):
			spec.loader.exec_module(module)
		self.adapter = module.NativeSpeechAdapter()
		self.addCleanup(self.adapter.close)

	def requestPump(self, immediate=False):
		self.pumpRequests.append(immediate)

	def submit(self, label):
		self.adapter.submit(
			object(), 1, lambda: ([label, IndexCommand(7)], None), self.mark(label), self.done(label)
		)

	mark = AdapterFixture.mark
	done = AdapterFixture.done

	def reachAll(self, utterance):
		import synthDriverHandler

		for item in utterance:
			if isinstance(item, IndexCommand):
				synthDriverHandler.synthIndexReached.notify(synth=self.synth, index=item.index)

	def test_next_request_starts_in_the_event_queue_pass_that_handles_the_final_index(self):
		self.submit("A")
		self.submit("B")
		self.assertEqual(1, len(self.spoken))
		self.assertEqual("A", self.spoken[0][0])
		self.reachAll(self.spoken[0])
		# Index handling itself is queued; nothing may start before the manager processed it.
		self.assertEqual(1, len(self.spoken))
		self.queueHandler.pumpAll()
		self.assertEqual([("A", 7), ("A", "end")], self.indices)
		self.assertEqual(2, len(self.spoken))
		self.assertEqual("B", self.spoken[1][0])
		self.reachAll(self.spoken[1])
		self.queueHandler.pumpAll()
		self.assertEqual([("A", 7), ("A", "end"), ("B", 7), ("B", "end")], self.indices)
		self.assertTrue(self.manager._hasNoMoreSpeech())

	def test_cancel_then_speak_reaches_the_synth_without_timer_or_event_queue(self):
		owner = object()
		self.adapter.submit(owner, 1, lambda: (["A"], None), self.mark("A"), self.done("A"))
		self.adapter.cancel(owner)
		self.adapter.submit(owner, 2, lambda: (["A2"], None), self.mark("A2"), self.done("A2"))
		self.assertEqual(["A", "A2"], [utterance[0] for utterance in self.spoken])
		self.assertEqual([("A", "cancelled")], self.indices)
		# Late indexes of the cancelled utterance must not release the replacement.
		self.reachAll(self.spoken[0])
		self.queueHandler.pumpAll()
		self.assertEqual([("A", "cancelled")], self.indices)
		self.reachAll(self.spoken[1])
		self.queueHandler.pumpAll()
		self.assertEqual([("A", "cancelled"), ("A2", "end")], self.indices)
