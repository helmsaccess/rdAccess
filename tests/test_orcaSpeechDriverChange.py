"""Refreshing permissions must not complete a still-speaking remote request."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace


class SpeechDriverChangeTests(unittest.TestCase):
	def setUp(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		)
		cls = next(node for node in ast.parse(path.read_text()).body if isinstance(node, ast.ClassDef))
		methods = [
			node
			for node in cls.body
			if isinstance(node, ast.FunctionDef)
			and node.name in ("_handleDriverChanged", "_notifyDoneSpeaking")
		]
		base = type("Base", (), {"_handleDriverChanged": lambda _self, _driver: None})
		stub = ast.ClassDef(
			name="Handler",
			bases=[ast.Name(id="Base", ctx=ast.Load())],
			keywords=[],
			body=methods,
			decorator_list=[],
		)
		namespace = {
			"Base": base,
			"synthDriverHandler": SimpleNamespace(SynthDriver=object),
			"protocol": SimpleNamespace(
				SpeechAttribute=SimpleNamespace(
					SUPPORTED_COMMANDS="commands",
					LANGUAGE="language",
					AVAILABLE_LANGUAGES="languages",
				)
			),
		}
		tree = ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[]))
		exec(compile(tree, str(path), "exec"), namespace)  # noqa: S102
		self.handler = namespace["Handler"]()
		self.driver = SimpleNamespace(supportedCommands=set(), language="de")
		self.handler._lastSpeechDriver = self.driver
		self.handler._utterances = SimpleNamespace(active=42)
		self.completions = []
		self.attributes = []
		self.handler._sendIndex = lambda index, utterance: self.completions.append((index, utterance))
		self.handler._attributeSenderStore = lambda *args, **kwargs: self.attributes.append((args, kwargs))
		self.handler._getAvailableLanguages = lambda driver: [driver.language]

	def test_permission_refresh_keeps_active_utterance_and_refreshes_capabilities(self):
		self.handler._handleDriverChanged(self.driver)
		self.assertEqual([], self.completions)
		self.assertEqual(["commands", "language", "languages"], [args[0] for args, _ in self.attributes])

	def test_new_equal_driver_completes_old_utterance_once(self):
		new = SimpleNamespace(supportedCommands=set(), language="de")
		self.handler._handleDriverChanged(new)
		self.handler._handleDriverChanged(new)
		self.assertEqual([(0, 42)], self.completions)

	def test_initial_driver_keeps_connection_completion(self):
		self.handler._lastSpeechDriver = None
		self.handler._utterances.active = None
		self.handler._handleDriverChanged(self.driver)
		self.assertEqual([(0, None)], self.completions)
