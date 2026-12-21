"""Speech messages of protocol version 3 on the client and the server side."""

from __future__ import annotations

import ast
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib import protocol

from tests._fakes import FakeHandlerBase, jsonLine, speakLine

ROOT = Path(__file__).resolve().parents[1]


def _classWithMethods(relativePath: str, names: tuple[str, ...], className: str = "Extracted"):
	"""Compile the named methods and class-level assignments of the first class in a source file."""
	path = ROOT / relativePath
	cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
	body = [
		n
		for n in cls.body
		if (isinstance(n, ast.FunctionDef) and n.name in names)
		or (isinstance(n, ast.Assign) and any(getattr(t, "id", None) in names for t in n.targets))
	]
	assert {getattr(n, "name", None) or n.targets[0].id for n in body} == set(names)
	stub = ast.ClassDef(
		name=className,
		bases=[ast.Name(id="Base", ctx=ast.Load())],
		keywords=[],
		body=body,
		decorator_list=[],
	)
	return ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[])), str(path)


class SpeechClientTests(unittest.TestCase):
	"""The speak and cancel handlers of the speech client, reached through the dispatcher."""

	def setUp(self):
		tree, path = _classWithMethods(
			"addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py",
			("_command_speak", "_command_cancel"),
		)
		self.queued = []
		from lib.protocol import orcaText

		namespace = {
			"Base": FakeHandlerBase,
			"protocol": protocol,
			"orcaText": orcaText,
			"SpeechSequence": list,
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.handler = namespace["Extracted"]()
		self.handler._peerVerified = True
		self.handler._queueFunctionOnMainThread = lambda *a, **k: self.queued.append((a, k))
		self.handler._speak = object()
		self.handler._cancel = object()
		self.addCleanup(self.handler.terminate)

	def test_speak_without_utterance_is_a_protocol_error(self):
		self.handler._onReceive(jsonLine("speak", sequence=["x"]))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.queued, [])

	def test_speak_with_invalid_utterance_is_a_protocol_error(self):
		for utterance in (0, -1, 2147483647, "1", True, 1.5, None):
			with self.subTest(utterance=utterance):
				handler = self.handler
				handler.disconnects = 0
				handler._protocolFailed = False
				handler._onReceive(speakLine(["x"], utterance))
				self.assertEqual(handler.disconnects, 1)
		self.assertEqual(self.queued, [])

	def test_renamed_fields_reach_the_same_processing(self):
		self.handler._onReceive(speakLine(["a"], 5, punctuation="all", kind="key", voice="v1"))
		self.handler._onReceive(speakLine(["b"], 6, kind="character", voiceDefault=True))
		self.handler._onReceive(speakLine(["c"], 7))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(
			[args for args, _ in self.queued],
			[
				(self.handler._speak, ["a"], 5, "all", True, False, "v1", False),
				(self.handler._speak, ["b"], 6, None, False, True, None, True),
				(self.handler._speak, ["c"], 7, None, False, False, None, False),
			],
		)

	def test_retired_field_names_are_protocol_errors(self):
		for field in ("orcaPunctuation", "orcaKey", "orcaCharacter", "orcaVoice", "orcaVoiceDefault"):
			with self.subTest(field=field):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(speakLine(["x"], 1, **{field: True}))
				self.assertEqual(self.handler.disconnects, 1)

	def test_invalid_values_are_protocol_errors(self):
		for fields in (
			{"kind": "word"},
			{"punctuation": "many"},
			{"voice": "a", "voiceDefault": True},
			{"voiceDefault": "yes"},
		):
			with self.subTest(fields=fields):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(speakLine(["x"], 1, **fields))
				self.assertEqual(self.handler.disconnects, 1)

	def test_cancel_with_and_without_utterance(self):
		self.handler._onReceive(jsonLine("cancel"))
		self.handler._onReceive(jsonLine("cancel", utterance=9))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(
			[args for args, _ in self.queued],
			[(self.handler._cancel, None), (self.handler._cancel, 9)],
		)
		self.handler._onReceive(jsonLine("cancel", utterance="9"))
		self.assertEqual(self.handler.disconnects, 1)


class SpeechServerTests(unittest.TestCase):
	"""Utterance tracking of the remote synth driver."""

	def setUp(self):
		tree, path = _classWithMethods(
			"addon/synthDrivers/remote.py",
			(
				"_MAX_UTTERANCE",
				"_beginUtterance",
				"speak",
				"cancel",
				"_command_indexReached",
				"_handleRemoteDisconnect",
			),
		)
		self.reached = []
		self.done = []
		notifications = SimpleNamespace(
			synthIndexReached=SimpleNamespace(notify=lambda **kw: self.reached.append(kw["index"])),
			synthDoneSpeaking=SimpleNamespace(notify=lambda **_kw: self.done.append(True)),
		)
		namespace = {
			"Base": FakeHandlerBase,
			"protocol": protocol,
			"synthDriverHandler": notifications,
			"log": SimpleNamespace(error=lambda *_a, **_k: None, warning=lambda *_a, **_k: None),
			"threading": threading,
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.driver = namespace["Extracted"]()
		self.driver._utteranceLock = threading.Lock()
		self.driver._lastUtterance = 0
		self.driver._outstandingUtterances = set()
		self.driver._peerVerified = True
		self.remoteDisconnects = []
		self.driver.synthRemoteDisconnected = SimpleNamespace(
			notify=lambda **kw: self.remoteDisconnects.append(kw["synth"]),
		)
		self.addCleanup(self.driver.terminate)

	def written(self) -> list[dict]:
		import json

		return [json.loads(line) for line in self.driver._dev.writes]

	def test_every_speak_carries_an_ascending_utterance(self):
		self.driver.speak(["a"])
		self.driver.speak(["b"])
		self.assertEqual([m["utterance"] for m in self.written()], [1, 2])
		self.assertEqual(self.driver._outstandingUtterances, {1, 2})

	def test_utterance_ids_wrap_before_the_limit(self):
		self.driver._lastUtterance = 2147483645
		self.driver.speak(["a"])
		self.driver.speak(["b"])
		self.assertEqual([m["utterance"] for m in self.written()], [2147483646, 1])

	def test_index_zero_completes_the_utterance(self):
		self.driver.speak(["a"])
		self.driver._onReceive(jsonLine("index", index=3, utterance=1))
		self.assertEqual(self.reached, [3])
		self.assertEqual(self.driver._outstandingUtterances, {1})
		self.driver._onReceive(jsonLine("index", index=0, utterance=1))
		self.assertEqual(self.done, [True])
		self.assertEqual(self.driver._outstandingUtterances, set())

	def test_stale_indexes_are_ignored(self):
		self.driver.speak(["a"])
		self.driver.cancel()
		self.driver._onReceive(jsonLine("index", index=2, utterance=1))
		self.driver._onReceive(jsonLine("index", index=0, utterance=1))
		self.driver._onReceive(jsonLine("index", index=1, utterance=99))
		self.assertEqual((self.reached, self.done, self.driver.disconnects), ([], [], 0))

	def test_completed_utterance_ignores_late_indexes(self):
		self.driver.speak(["a"])
		self.driver._onReceive(jsonLine("index", index=0, utterance=1))
		self.driver._onReceive(jsonLine("index", index=4, utterance=1))
		self.assertEqual(self.reached, [])
		self.assertEqual(self.done, [True])

	def test_cancel_without_utterance_cancels_all(self):
		self.driver.speak(["a"])
		self.driver.speak(["b"])
		self.driver.cancel()
		self.assertEqual(self.driver._outstandingUtterances, set())
		self.assertEqual(self.written()[-1], {"type": "cancel"})

	def test_remote_disconnect_forgets_outstanding_utterances(self):
		self.driver.speak(["a"])
		self.driver._handleRemoteDisconnect()
		self.assertEqual(self.driver._outstandingUtterances, set())
		self.assertEqual(self.remoteDisconnects, [self.driver])
		self.driver._onReceive(jsonLine("index", index=0, utterance=1))
		self.assertEqual(self.done, [])

	def test_index_without_utterance_is_a_protocol_error(self):
		self.driver._onReceive(jsonLine("index", index=0))
		self.assertEqual(self.driver.disconnects, 1)

	def test_invalid_index_types_are_protocol_errors(self):
		for fields in (
			{"index": "1", "utterance": 1},
			{"index": 1, "utterance": "1"},
			{"index": -1, "utterance": 1},
		):
			with self.subTest(fields=fields):
				self.driver._protocolFailed = False
				self.driver.disconnects = 0
				self.driver._onReceive(jsonLine("index", **fields))
				self.assertEqual(self.driver.disconnects, 1)
