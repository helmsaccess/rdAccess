# License: GNU General Public License version 2.0 or later
"""Mapping of resolved NVDA braille scripts to the action form of braille_input."""

from __future__ import annotations

import unittest

from lib.protocol.brailleActions import BrailleAction, dimensions, fromGesture


class OrcaBrailleActionTests(unittest.TestCase):
	def test_atomic_dimensions_normalize_no_device(self):
		self.assertEqual([80, 1], dimensions(80, 1))
		self.assertEqual([20, 2], dimensions(20, 2))
		self.assertEqual([0, 0], dimensions(0, 1))

	def test_atomic_dimensions_are_bounded(self):
		for columns, rows in ((True, 1), (-1, 1), (513, 1), (40, 17)):
			with self.subTest(columns=columns, rows=rows), self.assertRaises(ValueError):
				dimensions(columns, rows)

	def test_navigation_uses_the_resolved_binding(self):
		for name, action in (
			("braille_scrollBack", "pan_left"),
			("braille_scrollForward", "pan_right"),
			("braille_previousLine", "line_up"),
			("braille_nextLine", "line_down"),
			("braille_toFocus", "focus"),
		):
			with self.subTest(name=name):
				self.assertEqual(BrailleAction(action), fromGesture(name))

	def test_route_is_zero_based_and_bounded(self):
		self.assertEqual(BrailleAction("route", 39), fromGesture("braille_routeTo", 39))
		for index in (None, True, -1, 512):
			with self.subTest(index=index):
				self.assertIsNone(fromGesture("braille_routeTo", index))

	def test_unknown_and_keyboard_bindings_remain_local(self):
		for name in (None, "kb:tab", "dateTime", "braille_toggleTether", "exec"):
			self.assertIsNone(fromGesture(name, routingIndex=4))

	def test_dots_and_space_are_explicit_native_input(self):
		self.assertEqual(BrailleAction("dots", 1), fromGesture("braille_dots", dots=1))
		self.assertEqual(BrailleAction("dots", 255), fromGesture("braille_dots", dots=255))
		self.assertEqual(BrailleAction("dots", 0), fromGesture("braille_dots", space=True))
		self.assertIsNone(fromGesture("braille_dots"))
		self.assertIsNone(fromGesture("braille_dots", dots=1, space=True))
		self.assertIsNone(fromGesture("braille_dots", dots=256))

	def test_editing_keys_have_fixed_semantics(self):
		self.assertEqual(BrailleAction("key", 3), fromGesture("braille_eraseLastCell"))
		self.assertEqual(BrailleAction("key", 1), fromGesture("braille_enter"))
