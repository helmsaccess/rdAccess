"""Remote request ownership across overlapping connections."""

from __future__ import annotations

import unittest

from lib.protocol.speechQueue import RemoteSpeechQueue


class SpeechQueueTests(unittest.TestCase):
	def setUp(self):
		self.queue = RemoteSpeechQueue[str](maxPending=3)
		self.a, self.b = object(), object()

	def test_same_id_in_other_connection_survives_cancel(self):
		first = self.queue.submit(self.a, 1, "A")
		second = self.queue.submit(self.b, 1, "B")
		self.assertIs(self.queue.takeNext(), first)
		removed = self.queue.cancel(self.b, 1)
		self.assertIsNone(removed.active)
		self.assertEqual((second,), removed.pending)
		self.assertIs(self.queue.active, first)

	def test_cancel_active_preserves_other_pending_requests_and_order(self):
		first = self.queue.submit(self.a, 1, "A1")
		second = self.queue.submit(self.b, 1, "B1")
		third = self.queue.submit(self.a, 2, "A2")
		self.queue.takeNext()
		self.assertIs(self.queue.cancel(self.a, 1).active, first)
		self.assertIs(self.queue.takeNext(), second)
		self.assertTrue(self.queue.complete(second))
		self.assertIs(self.queue.takeNext(), third)

	def test_stale_completion_does_not_finish_replacement_with_reused_id(self):
		old = self.queue.submit(self.a, 1, "old")
		self.queue.takeNext()
		self.queue.cancel(self.a, 1)
		new = self.queue.submit(self.a, 1, "new")
		self.queue.takeNext()
		self.assertFalse(self.queue.complete(old))
		self.assertIs(self.queue.active, new)

	def test_paused_pending_owner_cannot_pause_active_other_owner(self):
		first = self.queue.submit(self.a, 1, "A")
		second = self.queue.submit(self.b, 1, "B")
		self.queue.takeNext()
		self.assertIsNone(self.queue.pause(self.b, True))
		self.queue.complete(first)
		self.assertIsNone(self.queue.takeNext())
		self.queue.pause(self.b, False)
		self.assertIs(self.queue.takeNext(), second)

	def test_pause_active_returns_only_its_own_backend_request(self):
		first = self.queue.submit(self.a, 1, "A")
		self.queue.takeNext()
		self.assertIs(self.queue.pause(self.a, True), first)
		self.assertIsNone(self.queue.pause(self.b, False))
		self.assertIs(self.queue.pause(self.a, False), first)
		self.assertIsNone(self.queue.takeNext())

	def test_paused_owner_does_not_block_other_connection_fifo(self):
		first = self.queue.submit(self.a, 1, "A")
		second = self.queue.submit(self.b, 1, "B1")
		third = self.queue.submit(self.b, 2, "B2")
		self.queue.pause(self.a, True)
		self.assertIs(self.queue.takeNext(), second)
		self.queue.complete(second)
		self.assertIs(self.queue.takeNext(), third)
		self.queue.complete(third)
		self.queue.pause(self.a, False)
		self.assertIs(self.queue.takeNext(), first)

	def test_retire_removes_only_owner_and_clears_pause(self):
		first = self.queue.submit(self.a, None, "A")
		second = self.queue.submit(self.b, None, "B")
		self.queue.takeNext()
		self.queue.pause(self.a, True)
		self.assertIs(self.queue.retire(self.a).active, first)
		self.assertIs(self.queue.takeNext(), second)
		self.queue.complete(second)
		new = self.queue.submit(self.a, 1, "new")
		self.assertIs(self.queue.takeNext(), new)

	def test_unconditional_cancel_still_scoped_to_connection(self):
		first = self.queue.submit(self.a, None, "A")
		second = self.queue.submit(self.b, None, "B")
		self.assertEqual((first,), self.queue.cancel(self.a).pending)
		self.assertIs(self.queue.takeNext(), second)

	def test_queue_bound_is_not_bypassed_by_pause(self):
		self.queue.pause(self.a, True)
		for index in range(3):
			self.queue.submit(self.a, index, "pending")
		with self.assertRaises(BufferError):
			self.queue.submit(self.b, 1, "overflow")
		self.queue.retire(self.a)
		new = self.queue.submit(self.b, 1, "available")
		self.assertIs(self.queue.takeNext(), new)

	def test_invalid_queue_bounds(self):
		for value in (True, 0, -1):
			with self.subTest(value=value), self.assertRaises(ValueError):
				RemoteSpeechQueue(value)
