"""Speech messages of protocol version 3 on the client and the server side."""

from __future__ import annotations

import ast
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib import protocol

from tests._fakes import FakeHandlerBase, helloLine, jsonLine, speakLine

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
			("_command_speak", "_command_cancel", "_command_pause", "_command_beep", "_command_playWaveFile"),
		)
		self.queued = []
		self.played = []
		from lib.protocol import speechText

		namespace = {
			"Base": FakeHandlerBase,
			"protocol": protocol,
			"speechText": speechText,
			"SpeechSequence": list,
			"tones": SimpleNamespace(beep=lambda *a: self.played.append(("beep", a))),
			"nvwave": SimpleNamespace(
				playWaveFile=lambda *a, **k: self.played.append(("wave", a, k)),
			),
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.handler = namespace["Extracted"]()
		self.handler._peerVerified = True
		self.handler._queueFunctionOnMainThread = lambda *a, **k: self.queued.append((a, k))
		self.handler._speak = object()
		self.handler._cancel = object()
		self.handler._pause = object()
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

	def test_pause_requires_a_boolean_switch(self):
		self.handler._onReceive(jsonLine("pause_speech", switch=True))
		self.handler._onReceive(jsonLine("pause_speech", switch=False))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(
			[args for args, _ in self.queued],
			[(self.handler._pause, True), (self.handler._pause, False)],
		)
		for switch in (1, 0, "true", None):
			with self.subTest(switch=switch):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(jsonLine("pause_speech", switch=switch))
				self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(len(self.queued), 2)

	def test_tone_plays_with_explicit_parameters(self):
		self.handler._onReceive(jsonLine("tone", hz=440.0, length=100))
		self.handler._onReceive(jsonLine("tone", hz=880, length=50, left=10, right=20))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(self.played, [("beep", (440.0, 100, 50, 50)), ("beep", (880, 50, 10, 20))])

	def test_invalid_tone_is_a_protocol_error(self):
		for fields in (
			{"hz": "440", "length": 100},
			{"hz": True, "length": 100},
			{"hz": 440, "length": 1.5},
			{"hz": 440, "length": 100, "left": "50"},
			{"hz": 440, "length": 100, "right": None},
			{"hz": 440, "length": 100, "extra": 1},
			{"hz": 440},
		):
			with self.subTest(fields=fields):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(jsonLine("tone", **fields))
				self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.played, [])

	def test_wave_always_plays_asynchronously(self):
		self.handler._onReceive(jsonLine("wave", fileName="waves\\start.wav", asynchronous=False))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(
			self.played,
			[("wave", ("waves\\start.wav",), {"asynchronous": True, "isSpeechWaveFileCommand": False})],
		)

	def test_invalid_wave_is_a_protocol_error(self):
		for fields in (
			{"fileName": 5},
			{"fileName": ""},
			{"fileName": "a.wav", "asynchronous": "yes"},
			{"fileName": "a.wav", "isSpeechWaveFileCommand": 1},
			{"fileName": "a.wav", "extra": 1},
			{},
		):
			with self.subTest(fields=fields):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(jsonLine("wave", **fields))
				self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.played, [])


class ConnectionStartTests(unittest.TestCase):
	"""Every XON starts a new connection on the server driver."""

	def setUp(self):
		tree, path = _classWithMethods(
			"addon/lib/driver/__init__.py",
			("_markPreRequestedAttributesPending", "_startConnection", "_onReceive"),
		)
		namespace = {
			"Base": FakeHandlerBase,
			"protocol": protocol,
			"inputTime": SimpleNamespace(getTickCount=lambda: 7),
			"log": SimpleNamespace(debugWarning=lambda *_a, **_k: None),
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.driver = namespace["Extracted"]()
		self.driver._attributesToPreRequestOnInit = frozenset({"supportedSettings"})
		self.driver._handleRemoteDisconnect = lambda: None
		self.addCleanup(self.driver.terminate)

	def test_xon_starts_a_fresh_connection(self):
		driver = self.driver
		driver._peerVerified = True
		driver._protocolFailed = True
		driver._peerSoftwareText = "peer"
		driver._receiveBuffer = b"{partial"
		driver._firstByteChecked = True
		processor = driver._attributeValueProcessor
		processor.setAttributeRequestPending("language")
		driver._onReceive(bytes([protocol.MSG_XON]))
		self.assertFalse(driver._peerVerified)
		self.assertFalse(driver._protocolFailed)
		self.assertFalse(driver._firstByteChecked)
		self.assertIsNone(driver.peerSoftware)
		self.assertEqual(driver._receiveBuffer, b"")
		self.assertFalse(processor.isAttributeRequestPending("language"))

	def test_xon_keeps_the_values_the_client_pushes_unrequested(self):
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		processor = self.driver._attributeValueProcessor
		self.assertTrue(processor.isAttributeRequestPending("supportedSettings"))
		self.assertFalse(processor.isAttributeRequestPending("language"))

	def test_xon_drops_cached_values(self):
		processor = self.driver._attributeValueProcessor
		processor._values["language"] = "de"
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.assertEqual(processor._values, {})

	def test_xon_sends_the_hello_and_a_new_connection_is_verified_again(self):
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.assertEqual(len(self.driver._dev.writes), 1)
		self.driver._onReceive(helloLine())
		self.assertTrue(self.driver._peerVerified)
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.assertFalse(self.driver._peerVerified)
		self.driver._onReceive(speakLine(["too early"]))
		self.assertEqual(self.driver.disconnects, 1)

	def test_a_connection_after_a_failed_one_is_accepted(self):
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.driver._onReceive(b"S\x00")
		self.assertEqual(self.driver.disconnects, 1)
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.driver._onReceive(helloLine())
		self.assertTrue(self.driver._peerVerified)
		self.assertEqual(self.driver.disconnects, 1)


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
