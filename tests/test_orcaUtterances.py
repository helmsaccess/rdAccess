# License: GNU General Public License version 2.0 or later
"""Regressions for optional per-utterance speech correlation."""

from __future__ import annotations

import unittest

from lib.protocol.serializer import RdJSONSerializer
from lib.protocol.utterances import SpeechUtterances


class OrcaUtteranceTests(unittest.TestCase):
	def test_delayed_callback_keeps_original_utterance(self):
		state = SpeechUtterances()
		events = []
		state.begin(11)
		old = state.bind(lambda index, utterance: events.append((index, utterance)))
		state.begin(22)
		old(7)
		self.assertEqual([(7, 11)], events)
		self.assertEqual(22, state.active)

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

	def test_ordinary_nvda_peers_still_allow_unconditional_cancel(self):
		state = SpeechUtterances()
		state.begin(None)
		self.assertTrue(state.matches(None))
		values = []
		state.bind(lambda index, utterance: values.append((index, utterance)))(0)
		self.assertEqual([(0, None)], values)

	def test_invalid_identifiers(self):
		for value in [True, False, 0, -1, 2147483647, "12"]:
			with self.subTest(value=value), self.assertRaises(ValueError):
				SpeechUtterances.validate(value)

	def test_optional_field_survives_v2_index_serialization(self):
		serializer = RdJSONSerializer()
		wire = serializer.serialize(type="index", index=0, utterance=22)
		self.assertEqual({"type": "index", "index": 0, "utterance": 22}, serializer.deserialize(wire))
