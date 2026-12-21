"""Validation of optional Linux punctuation metadata."""

from __future__ import annotations

import unittest

from lib.protocol.speechText import punctuation


class SpeechTextTests(unittest.TestCase):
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


class KeyNameTests(unittest.TestCase):
	def test_documented_ssip_combinations(self):
		from lib.protocol.speechText import keyParts

		self.assertEqual(("control", "alt", "delete"), keyParts("control_alt_delete"))
		self.assertEqual(("shift", "numpadenter"), keyParts("shift_kp-enter"))
		self.assertEqual(("pageup",), keyParts("prior"))
		self.assertEqual(("leftarrow",), keyParts("left"))

	def test_special_symbols_reach_symbol_processing_as_characters(self):
		from lib.protocol.speechText import keyParts

		self.assertEqual(("_",), keyParts("underscore"))
		self.assertEqual(('"',), keyParts("double-quote"))
		self.assertEqual(("control", "_"), keyParts("control_underscore"))

	def test_keypad_keys_preserve_keypad_identity(self):
		from lib.protocol.speechText import keyParts

		for symbol, name in (
			("*", "multiply"),
			("+", "plus"),
			("-", "minus"),
			(".", "decimal"),
			("/", "divide"),
		):
			self.assertEqual((f"numpad{name}",), keyParts(f"kp-{symbol}"))
		for digit in range(10):
			self.assertEqual((f"numlocknumpad{digit}",), keyParts(f"kp-{digit}"))

	def test_unknown_names_and_case_are_preserved(self):
		from lib.protocol.speechText import keyParts

		for name in ("Return", "custom_key", "shift_A", "é"):
			expected = ("shift", "A") if name == "shift_A" else (name,)
			self.assertEqual(expected, keyParts(name))

	def test_unbounded_and_control_input_rejected(self):
		from lib.protocol.speechText import keyParts

		for value in (None, 42, "", "x" * 129, "a\n", "\x7f"):
			with self.subTest(value=value), self.assertRaises(ValueError):
				keyParts(value)
