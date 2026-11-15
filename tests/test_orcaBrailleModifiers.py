from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace


class OrcaBrailleModifierTests(unittest.TestCase):
	def setUp(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
		)
		cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
		method = next(
			n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "_handleExecuteGesture"
		)
		self.modifiers = set()
		self.sent = []
		self.gestureType = type("Gesture", (), {})
		namespace = {
			"braille": SimpleNamespace(handler=SimpleNamespace(enabled=False)),
			"nvdaCompat": SimpleNamespace(
				BrailleDisplayGesture=self.gestureType,
				BrailleInputGesture=self.gestureType,
				brailleInputHasModifiers=lambda: bool(self.modifiers),
				getRoutingIndex=lambda _g: None,
			),
			"scriptHandler": SimpleNamespace(getScriptName=lambda script: script),
			"protocol": SimpleNamespace(
				brailleActions=SimpleNamespace(
					fromGesture=lambda *_args: SimpleNamespace(action="dots", argument=1)
				),
				RdMessageType=SimpleNamespace(BRAILLE_INPUT="braille_input"),
			),
		}
		exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		self.handle = namespace[method.name]
		self.remote = SimpleNamespace(
			hasFocus=True,
			_attributeValueProcessor=SimpleNamespace(getValue=lambda *_a, **_k: True),
			sendMessage=lambda *a, **k: self.sent.append((a, k)),
		)

	def gesture(self, script):
		gesture = self.gestureType()
		gesture.script = script
		gesture.dots = 1
		gesture.space = False
		return gesture

	def test_virtual_modifiers_leave_editing_to_native_keyboard_emulation(self):
		for modifier in ("control", "shift", "alt", "windows"):
			for script in ("braille_dots", "braille_enter", "braille_eraseLastCell"):
				with self.subTest(modifier=modifier, script=script):
					self.modifiers.add(modifier)
					self.assertTrue(self.handle(self.remote, self.gesture(script)))
					self.assertEqual([], self.sent)
					self.assertEqual({modifier}, self.modifiers)
					self.modifiers.clear()

	def test_unmodified_dots_still_go_to_orca(self):
		self.assertFalse(self.handle(self.remote, self.gesture("braille_dots")))
		self.assertEqual(1, len(self.sent))

	def test_pending_modifier_does_not_disable_braille_navigation(self):
		self.modifiers.add("control")
		self.assertFalse(self.handle(self.remote, self.gesture("braille_scrollForward")))
		self.assertEqual(1, len(self.sent))
		self.assertEqual({"control"}, self.modifiers)
