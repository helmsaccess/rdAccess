"""Actual handler methods driving the actual native adapter and controller."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace

from lib import protocol
from lib.protocol import speechClient, speechMessages

from .test_orcaSpeechAdapter import AdapterFixture


class SpeechHandlerAdapterTests(AdapterFixture, unittest.TestCase):
	def setUp(self):
		super().setUp()
		self.adapterModule._sharedAdapter = self.adapter
		self.deferred = []
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		)
		cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
		methods = [
			n
			for n in cls.body
			if isinstance(n, ast.FunctionDef)
			and n.name
			in (
				"_speak",
				"_prepare",
				"_sendSpeechMessage",
				"_command_speak",
				"_command_cancel",
				"_command_pause",
				"terminate",
			)
		]
		# The dispatch decorators are not part of what is exercised here.
		for method in methods:
			method.decorator_list = []
		namespace = {
			"Base": type("Base", (), {"terminate": lambda _self: None}),
			"SpeechSequence": list,
			"speechAdapter": self.adapterModule,
			"speech": SimpleNamespace(getCurrentLanguage=lambda: "de"),
			"languageHandler": SimpleNamespace(normalizeLanguage=lambda language: language),
			"configuration": SimpleNamespace(getIncomingSpeechPitchChange=lambda **_kw: 0),
			"log": SimpleNamespace(
				DEBUG=10,
				isEnabledFor=lambda _level: False,
				warning=lambda *_args, **_kw: None,
			),
			"protocol": protocol,
			"speechClient": speechClient,
			"speechMessages": speechMessages,
			"synthDriverHandler": SimpleNamespace(synthChanged=self.changed),
			"wx": SimpleNamespace(CallAfter=lambda cb, *args: self.deferred.append((cb, args))),
		}
		tree = ast.Module(
			body=[
				ast.ClassDef(
					name="Handler",
					bases=[ast.Name(id="Base", ctx=ast.Load())],
					keywords=[],
					body=methods,
					decorator_list=[],
				)
			],
			type_ignores=[],
		)
		exec(compile(ast.fix_missing_locations(tree), str(path), "exec"), namespace)  # noqa: S102
		self.handlerType = namespace["Handler"]
		self.first, self.firstEvents = self.handler()
		self.second, self.secondEvents = self.handler()

	def handler(self):
		handler = self.handlerType()
		handler._speechTerminated = False
		handler._handleDriverChanged = lambda _synth: None
		handler._refreshOutput = lambda: None
		handler._output = speechClient.Output((), (), frozenset())
		handler._driver = SimpleNamespace(
			supportedCommands=set(), availableVoices={}, rate=50, pitch=50, volume=50
		)
		handler._processText = handler._spell = handler._keyName = None
		handler._queueFunctionOnMainThread = lambda func, *args, _immediate=False: func(*args)
		handler._utterances = speechClient.OpenUtterances(handler._sendSpeechMessage)
		events = []
		handler.sendMessage = lambda kind, **payload: events.append((kind, payload))
		return handler, events

	def speak(self, handler, text, utterance):
		handler._command_speak(utterance=utterance, parts=[{"text": text}])

	def done(self, utterance, reason):
		return (protocol.RdMessageType.DONE, {"utterance": utterance, "reason": reason})

	def test_two_handlers_with_same_id_cancel_only_the_requested_peer(self):
		self.speak(self.first, "A", 1)
		self.speak(self.second, "B", 1)
		self.tick()
		self.second._command_cancel()
		self.assertEqual("A", self.queued[0][0])
		self.assertEqual([], self.events)
		self.assertEqual([self.done(1, "cancelled")], self.secondEvents)
		self.finish()
		self.assertEqual([self.done(1, "end")], self.firstEvents)

	def test_late_cancel_does_not_cancel_native_speech(self):
		self.manager.speak(["native"], 0)
		self.first._command_cancel()
		self.assertEqual([], self.events)
		self.assertEqual([["native"]], self.queued)
		self.assertEqual([], self.firstEvents)

	def test_pause_from_waiting_handler_cannot_pause_active_other_handler(self):
		self.speak(self.first, "A", 1)
		self.speak(self.second, "B", 1)
		self.tick()
		self.second._command_pause(on=True)
		self.assertFalse(self.state.isPaused)
		self.first._command_pause(on=True)
		self.assertTrue(self.state.isPaused)

	def test_termination_schedules_cleanup_outside_closed_handler_guard(self):
		self.speak(self.first, "A", 1)
		self.speak(self.second, "B", 1)
		self.tick()
		self.first.terminate()
		self.assertTrue(self.first._speechTerminated)
		self.assertEqual(1, len(self.deferred))
		for callback, args in self.deferred:
			callback(*args)
		self.tick()
		self.assertEqual("B", self.queued[0][0])
		self.assertEqual([], self.firstEvents)

	def test_synth_failure_rejects_once_and_preserves_other_handler(self):
		original = self.manager.speak

		def fail(sequence, priority):
			original(sequence, priority)
			raise RuntimeError("private synth text")

		self.manager.speak = fail
		self.speak(self.first, "A", 1)
		self.assertEqual([self.done(1, "cancelled")], self.firstEvents)
		self.assertNotIn("private", self.errors[0])
		self.manager.speak = original
		self.speak(self.second, "B", 1)
		self.assertEqual("B", self.queued[0][0])
		self.assertEqual([], self.secondEvents)

	def test_cancel_then_speak_from_handler_starts_without_timer_tick(self):
		self.speak(self.first, "A", 1)
		self.first._command_cancel()
		self.speak(self.first, "A2", 2)
		self.assertEqual(["cancel"], self.events)
		self.assertEqual(["A2"], [sequence[0] for sequence in self.queued])
		self.assertEqual([self.done(1, "cancelled")], self.firstEvents)
		self.assertEqual([], self.eventQueue)

	def test_native_cancel_completes_each_handler_once(self):
		self.speak(self.first, "A", 1)
		self.speak(self.second, "B", 1)
		self.tick()
		self.manager.cancel()
		self.cancelled.notify()
		self.assertEqual([self.done(1, "cancelled")], self.firstEvents)
		self.assertEqual([self.done(1, "cancelled")], self.secondEvents)
		self.assertEqual(["cancel"], self.events)
