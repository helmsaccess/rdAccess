"""The braille client picks the gesture or the action form of braille_input from brailleInputForms."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib.protocol import brailleActions


class BrailleInputFormTests(unittest.TestCase):
	def setUp(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
		)
		cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
		methods = [
			n
			for n in cls.body
			if isinstance(n, ast.FunctionDef)
			and n.name in ("_handleExecuteGesture", "_sendGestureForm", "_sendActionForm")
		]
		self.modifiers = set()
		self.sent = []
		self.forms = []
		self.gestureType = type("Gesture", (), {})
		namespace = {
			"typing": __import__("typing"),
			"log": SimpleNamespace(warning=lambda *_a, **_k: None),
			"braille": SimpleNamespace(handler=SimpleNamespace(enabled=False)),
			"nvdaCompat": SimpleNamespace(
				BrailleDisplayGesture=self.gestureType,
				BrailleInputGesture=self.gestureType,
				brailleInputHasModifiers=lambda: bool(self.modifiers),
				getRoutingIndex=lambda g: g.routingIndex,
			),
			"scriptHandler": SimpleNamespace(getScriptName=lambda script: script),
			"protocol": SimpleNamespace(
				brailleActions=brailleActions,
				BrailleAttribute=SimpleNamespace(BRAILLE_INPUT_FORMS="brailleInputForms"),
				RdMessageType=SimpleNamespace(BRAILLE_INPUT="braille_input"),
			),
		}
		stub = ast.ClassDef(name="Handler", bases=[], keywords=[], body=methods, decorator_list=[])
		tree = ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[]))
		exec(compile(tree, str(path), "exec"), namespace)  # noqa: S102
		self.remote = namespace["Handler"]()
		self.remote.hasFocus = True
		self.remote._attributeValueProcessor = SimpleNamespace(getValue=lambda *_a, **_k: self.forms)
		self.remote.sendMessage = lambda *a, **k: self.sent.append((a, k))

	def gesture(self, script, dots=1, space=False, routingIndex=None):
		gesture = self.gestureType()
		gesture.script = script
		gesture.dots = dots
		gesture.space = space
		gesture.routingIndex = routingIndex
		gesture.source = "freedomScientific"
		gesture.id = "brailleKey"
		gesture.model = "focus"
		return gesture

	def test_gesture_form_when_the_server_offers_it(self):
		self.forms = ["action", "gesture"]
		self.assertFalse(self.remote._handleExecuteGesture(self.gesture("braille_dots", dots=5)))
		self.assertEqual(
			[
				(
					("braille_input",),
					{
						"gesture": {
							"source": "freedomScientific",
							"id": "brailleKey",
							"routingIndex": None,
							"model": "focus",
							"dots": 5,
							"space": False,
						},
					},
				),
			],
			self.sent,
		)

	def test_action_form_when_the_server_only_offers_actions(self):
		self.forms = ["action"]
		self.assertFalse(self.remote._handleExecuteGesture(self.gesture("braille_dots", dots=5)))
		self.assertEqual([(("braille_input",), {"action": "dots", "argument": 5})], self.sent)

	def test_action_form_before_the_server_answered(self):
		self.forms = []
		self.assertFalse(self.remote._handleExecuteGesture(self.gesture("braille_scrollForward")))
		self.assertEqual([(("braille_input",), {"action": "pan_right", "argument": 0})], self.sent)

	def test_routing_action_carries_the_cell(self):
		self.forms = ["action"]
		self.assertFalse(self.remote._handleExecuteGesture(self.gesture("braille_routeTo", routingIndex=7)))
		self.assertEqual([(("braille_input",), {"action": "route", "argument": 7})], self.sent)

	def test_unmapped_script_stays_local_in_action_form(self):
		self.forms = ["action"]
		self.assertTrue(self.remote._handleExecuteGesture(self.gesture("braille_reportFormatting")))
		self.assertEqual([], self.sent)

	def test_virtual_modifiers_leave_editing_to_native_keyboard_emulation(self):
		self.forms = ["action"]
		for modifier in ("control", "shift", "alt", "windows"):
			for script in ("braille_dots", "braille_enter", "braille_eraseLastCell"):
				with self.subTest(modifier=modifier, script=script):
					self.modifiers.add(modifier)
					self.assertTrue(self.remote._handleExecuteGesture(self.gesture(script)))
					self.assertEqual([], self.sent)
					self.assertEqual({modifier}, self.modifiers)
					self.modifiers.clear()

	def test_pending_modifier_does_not_disable_braille_navigation(self):
		self.forms = ["action"]
		self.modifiers.add("control")
		self.assertFalse(self.remote._handleExecuteGesture(self.gesture("braille_scrollForward")))
		self.assertEqual(1, len(self.sent))
		self.assertEqual({"control"}, self.modifiers)

	def test_gesture_without_focus_stays_local(self):
		self.forms = ["action", "gesture"]
		self.remote.hasFocus = False
		self.assertTrue(self.remote._handleExecuteGesture(self.gesture("braille_dots")))
		self.assertEqual([], self.sent)
