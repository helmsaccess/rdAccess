"""Refreshing permissions must not complete a still-speaking remote request."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib.protocol import speechClient, speechMessages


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
			if isinstance(node, ast.FunctionDef) and node.name in ("_handleDriverChanged", "_refreshOutput")
		]
		stub = ast.ClassDef(name="Handler", bases=[], keywords=[], body=methods, decorator_list=[])
		namespace = {
			"synthDriverHandler": SimpleNamespace(SynthDriver=object),
			"speech": SimpleNamespace(getCurrentLanguage=lambda: "de"),
			"config": SimpleNamespace(conf={"speech": {"autoLanguageSwitching": False}}),
			"configuration": SimpleNamespace(getDriverSettingsManagement=lambda: False),
			"speechClient": speechClient,
		}
		tree = ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[]))
		exec(compile(tree, str(path), "exec"), namespace)  # noqa: S102
		self.handler = namespace["Handler"]()
		self.driver = SimpleNamespace(supportedCommands=set(), availableVoices={})
		self.sent = []
		self.handler._sessionReady = True
		self.handler._speechTerminated = False
		self.handler._output = None
		self.handler._sendSpeechMessage = self.sent.append
		self.utterances = speechClient.OpenUtterances(self.sent.append)
		self.utterances.open(42)
		self.handler._utterances = self.utterances

	def test_permission_refresh_keeps_active_utterance_and_refreshes_capabilities(self):
		self.handler._handleDriverChanged(self.driver)
		self.assertTrue(self.utterances.isOpen(42))
		self.assertEqual([speechMessages.Output], [type(message) for message in self.sent])

	def test_new_equal_driver_leaves_completion_to_shared_adapter(self):
		new = SimpleNamespace(supportedCommands=set(), availableVoices={})
		self.handler._handleDriverChanged(new)
		self.handler._handleDriverChanged(new)
		self.assertTrue(self.utterances.isOpen(42))
		self.assertNotIn(speechMessages.Done, [type(message) for message in self.sent])


if __name__ == "__main__":
	unittest.main()
