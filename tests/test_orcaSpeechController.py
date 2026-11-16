"""Verify arbitration against a shared backend, including native speech."""

from __future__ import annotations

import unittest

from lib.protocol.speechController import RemoteSpeechController


class Backend:
	def __init__(self):
		self.output = None
		self.events = []

	def idle(self):
		return self.output is None

	def cancel(self):
		self.events.append(("cancel", self.output))
		self.output = None

	def pause(self, switch):
		self.events.append(("pause", self.output, switch))


class SpeechControllerTests(unittest.TestCase):
	def setUp(self):
		self.backend = Backend()
		self.controller = RemoteSpeechController(self.backend)
		self.a, self.b = object(), object()
		self.callbacks = {}
		self.finished = []

	def submit(self, owner, label, utterance=1):
		def start(done):
			self.backend.output = label
			self.callbacks[label] = done

		return self.controller.submit(owner, utterance, start, lambda: self.finished.append(label))

	def finish(self, label):
		self.backend.output = None
		self.callbacks[label]()

	def test_pending_cancel_never_reaches_other_active_backend(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.cancel(self.b, 1)
		self.assertEqual("A", self.backend.output)
		self.assertEqual([], self.backend.events)
		self.assertEqual(["B"], self.finished)

	def test_active_cancel_preserves_pending_other_connection(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.cancel(self.a, 1)
		self.controller.pump()
		self.assertEqual([("cancel", "A")], self.backend.events)
		self.assertEqual("B", self.backend.output)
		self.callbacks["A"]()
		self.assertEqual(["A"], self.finished)
		self.finish("B")
		self.assertEqual(["A", "B"], self.finished)

	def test_native_speech_preempts_remote_before_it_is_queued(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.localSpeechQueued()
		self.backend.output = "local NVDA"
		self.controller.pump()
		self.controller.cancel(self.a, 1)
		self.controller.pause(self.b, True)
		self.assertEqual("local NVDA", self.backend.output)
		self.assertEqual([("cancel", "A")], self.backend.events)
		self.backend.output = None
		self.controller.pause(self.b, False)
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_remote_work_waits_for_existing_local_speech(self):
		self.backend.output = "local NVDA"
		self.submit(self.a, "A")
		self.controller.pump()
		self.assertEqual({}, self.callbacks)
		self.controller.retire(self.a)
		self.assertEqual("local NVDA", self.backend.output)
		self.assertEqual([], self.backend.events)

	def test_pause_only_controls_own_active_request(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.pause(self.b, True)
		self.controller.pause(self.a, True)
		self.controller.pause(self.b, False)
		self.assertEqual([("pause", "A", True)], self.backend.events)

	def test_reentrant_cancel_notification_cannot_start_next_request(self):
		def completed():
			self.controller.pump()
			self.assertIsNone(self.backend.output)

		self.controller.submit(self.a, 1, lambda _done: setattr(self.backend, "output", "A"), completed)
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.cancel(self.a)
		self.assertIsNone(self.backend.output)
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_synchronous_completion_does_not_recursively_submit(self):
		def start(done):
			done()
			self.controller.pump()
			self.assertIsNone(self.backend.output)

		self.controller.submit(self.a, 1, start, lambda: None)
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_failed_start_is_rejected_and_next_request_is_preserved(self):
		def start(_done):
			self.backend.output = "partial A"
			raise RuntimeError("synthetic failure")

		self.controller.submit(self.a, 1, start, lambda: self.finished.append("A"))
		self.submit(self.b, "B")
		with self.assertRaises(RuntimeError):
			self.controller.pump()
		self.assertEqual([("cancel", "partial A")], self.backend.events)
		self.assertEqual(["A"], self.finished)
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_retirement_stops_owned_active_request_and_discards_own_queue(self):
		self.submit(self.a, "A")
		self.submit(self.a, "A2", 2)
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.retire(self.a)
		self.assertEqual(["A", "A2"], self.finished)
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_completion_notification_cannot_recursively_start_other_peer(self):
		callbacks = []

		def completed():
			self.controller.pump()
			self.assertIsNone(self.backend.output)

		self.controller.submit(self.a, 1, callbacks.append, completed)
		self.submit(self.b, "B")
		self.controller.pump()
		callbacks[0]()
		self.assertIsNone(self.backend.output)
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_failed_notification_does_not_lose_other_removed_completions(self):
		def failed():
			self.finished.append("failed")
			raise RuntimeError("completion failed")

		self.controller.submit(self.a, 1, lambda _done: None, failed)
		self.submit(self.a, "A2", 2)
		self.submit(self.b, "B")
		self.controller.pump()
		with self.assertRaises(ExceptionGroup) as caught:
			self.controller.retire(self.a)
		self.assertEqual(["failed", "A2"], self.finished)
		self.assertEqual(1, len(caught.exception.exceptions))
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_cancel_and_notification_failures_are_both_preserved(self):
		def failed_cancel():
			raise OSError("cancel failed")

		def failed_notification():
			raise RuntimeError("completion failed")

		self.controller.submit(self.a, 1, lambda _done: None, failed_notification)
		self.submit(self.a, "A2", 2)
		self.controller.pump()
		self.backend.cancel = failed_cancel
		with self.assertRaises(ExceptionGroup) as caught:
			self.controller.retire(self.a)
		self.assertEqual([OSError, RuntimeError], [type(e) for e in caught.exception.exceptions])
		self.assertEqual(["A2"], self.finished)

	def test_failed_backend_cancel_blocks_other_peer_until_backend_is_idle(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()

		def failed_cancel():
			raise OSError("cancel failed")

		self.backend.cancel = failed_cancel
		with self.assertRaises(ExceptionGroup):
			self.controller.cancel(self.a)
		self.controller.pump()
		self.assertEqual("A", self.backend.output)
		self.assertNotIn("B", self.callbacks)
		self.backend.output = None
		self.controller.pump()
		self.assertEqual("B", self.backend.output)

	def test_synchronous_completion_failure_does_not_cancel_new_local_output(self):
		def completed():
			self.backend.output = "local NVDA"
			raise RuntimeError("completion failed")

		self.controller.submit(self.a, 1, lambda done: done(), completed)
		with self.assertRaises(RuntimeError):
			self.controller.pump()
		self.assertEqual("local NVDA", self.backend.output)
		self.assertEqual([], self.backend.events)

	def test_failed_start_and_failed_cancel_keep_original_error(self):
		def failed_start(_done):
			raise ValueError("submission failed")

		def failed_cancel():
			raise OSError("cancel failed")

		self.controller.submit(self.a, 1, failed_start, lambda: self.finished.append("A"))
		self.backend.cancel = failed_cancel
		with self.assertRaises(ExceptionGroup) as caught:
			self.controller.pump()
		self.assertEqual([ValueError, OSError], [type(e) for e in caught.exception.exceptions])
		self.assertEqual(["A"], self.finished)

	def test_cancel_paused_active_request_allows_next_request_from_same_owner(self):
		self.submit(self.a, "A")
		self.controller.pump()
		self.controller.pause(self.a, True)
		self.controller.cancel(self.a, 1)
		self.submit(self.a, "A2", 2)
		self.controller.pump()
		self.assertEqual("A2", self.backend.output)

	def test_cancel_paused_pending_owner_does_not_leave_future_work_paused(self):
		self.submit(self.a, "A")
		self.submit(self.b, "B")
		self.controller.pump()
		self.controller.pause(self.b, True)
		self.controller.cancel(self.b, 1)
		self.submit(self.b, "B2", 2)
		self.finish("A")
		self.controller.pump()
		self.assertEqual("B2", self.backend.output)
		self.assertEqual([], self.backend.events)

	def test_cancel_pending_request_keeps_same_owners_active_pause(self):
		self.submit(self.a, "A")
		self.submit(self.a, "A2", 2)
		self.controller.pump()
		self.controller.pause(self.a, True)
		self.controller.cancel(self.a, 2)
		self.assertEqual([("pause", "A", True)], self.backend.events)
		self.assertEqual("A", self.backend.output)
