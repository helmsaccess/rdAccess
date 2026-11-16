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
		self.timers = []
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
			"core": SimpleNamespace(callLater=schedule),
			"speech": SimpleNamespace(
				speech=SimpleNamespace(_manager=self.manager, _speechState=self.state), pauseSpeech=pause
			),
			"speech.extensions": SimpleNamespace(pre_speechQueued=self.pre, speechCanceled=self.cancelled),
			"speech.priorities": SimpleNamespace(Spri=SimpleNamespace(NORMAL=0)),
			"speech.types": SimpleNamespace(SpeechSequence=list),
			"synthDriverHandler": SimpleNamespace(synthChanged=self.changed),
			"wx": SimpleNamespace(CallLater=Timer),
			"logHandler": SimpleNamespace(log=SimpleNamespace(warning=self.errors.append)),
		}
		self.speechApi = modules["speech"]
		path = Path(__file__).resolve().parents[1] / "addon/lib/speechAdapter.py"
		spec = importlib.util.spec_from_file_location("lib._speechAdapterTest", path)
		module = importlib.util.module_from_spec(spec)
		# Load protocol dependencies before narrowing the native adapter stubs.
		importlib.import_module("lib.protocol.speech")
		with patch.dict(sys.modules, modules):
			spec.loader.exec_module(module)
		self.adapterModule = module
		self.adapter = module.NativeSpeechAdapter()
		self.a, self.b = object(), object()
		self.addCleanup(self.adapter.close)

	def submit(self, owner, label, prepare=None):
		self.adapter.submit(
			owner, 1, prepare or (lambda: [label, IndexCommand(7)]), lambda i: self.indices.append((label, i))
		)

	def tick(self):
		pending, self.timers = self.timers, []
		for timer in pending:
			if not timer.stopped:
				timer.callback()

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
		self.assertEqual([("A", 7), ("A", 0)], self.indices)
		self.assertEqual([], self.timers)

	def test_pending_peer_cancel_keeps_active_speech(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.adapter.cancel(self.b, 1)
		self.assertEqual([], self.events)
		self.assertEqual([("B", 0)], self.indices)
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
			return ["obsolete remote"]

		self.submit(self.a, "A", prepare)
		self.tick()
		self.assertEqual([["native preparation event"]], self.queued)
		self.assertEqual([("A", 0)], self.indices)

	def test_native_cancel_rejects_all_remote_requests_without_second_cancel(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.tick()
		self.manager.cancel()
		self.cancelled.notify()
		self.tick()
		self.assertEqual(["cancel"], self.events)
		self.assertEqual([("A", 0), ("B", 0)], self.indices)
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
		self.assertEqual([("A", 0), ("B", 0)], self.indices)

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
		self.assertEqual([("A", 0)], self.indices)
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
		self.submit(self.a, "A")
		self.adapter.close()
		self.tick()
		self.manager.speak(["native after close"], 0)
		self.assertEqual([["native after close"]], self.queued)
		self.assertEqual([], self.events)
		self.assertEqual([("A", 0)], self.indices)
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
		self.assertEqual([("A", 7), ("A", 0)], self.indices)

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
		self.submit(self.a, "A")
		self.adapter.pause(self.a, True)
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
		self.assertEqual([("A", 0)], self.indices)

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
		self.assertEqual([("A", 0)], self.indices)
		self.assertEqual(1, len(self.errors))
		self.assertNotIn("private", self.errors[0])
