# License: GNU General Public License version 2.0 or later
"""Regressions for per-utterance speech correlation."""

from __future__ import annotations

import unittest

from lib.protocol.serializer import RdJSONSerializer
from lib.protocol.utterances import SpeechUtterances


class OrcaUtteranceTests(unittest.TestCase):
	def test_delayed_completion_does_not_clear_new_request(self):
		state = SpeechUtterances()
		state.begin(11)
		state.begin(22)
		state.finish(11)
		self.assertEqual(22, state.active)
		state.finish(22)
		self.assertIsNone(state.active)

	def test_cancel_for_old_request_is_not_applied(self):
		state = SpeechUtterances()
		state.begin(22)
		self.assertFalse(state.matches(11))
		self.assertTrue(state.matches(22))

	def test_invalid_identifiers(self):
		for value in [None, True, False, 0, -1, 2147483647, "12"]:
			with self.subTest(value=value), self.assertRaises(ValueError):
				SpeechUtterances.validate(value)

	def test_utterance_survives_index_serialization(self):
		serializer = RdJSONSerializer()
		wire = serializer.serialize(type="index", index=0, utterance=22)
		self.assertEqual({"type": "index", "index": 0, "utterance": 22}, serializer.deserialize(wire))
