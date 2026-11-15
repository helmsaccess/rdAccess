"""Validation of optional Linux punctuation metadata."""
from __future__ import annotations

import unittest

from lib.protocol.orcaText import punctuation


class OrcaTextTests(unittest.TestCase):
	def test_windows_peer_omission_is_distinct_from_none_level(self):
		self.assertIsNone(punctuation(None))
		self.assertEqual("none", punctuation("none"))

	def test_all_four_orca_levels_are_preserved(self):
		for mode in ("none", "some", "most", "all"):
			self.assertEqual(mode, punctuation(mode))

	def test_invalid_remote_values_are_rejected(self):
		for value in (True, 0, [], {}, "ALL", "default", "all" * 100):
			with self.subTest(value=value), self.assertRaises(ValueError):
				punctuation(value)
