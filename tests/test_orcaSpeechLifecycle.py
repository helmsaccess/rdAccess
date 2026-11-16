"""Queued work from a closed speech connection must not affect a new peer."""

from __future__ import annotations

import ast
import typing
import unittest
from functools import wraps
from pathlib import Path
from types import SimpleNamespace


class SpeechLifecycleTests(unittest.TestCase):
	def setUp(self):
		root = Path(__file__).resolve().parents[1]
		protocol_path = root / "addon/lib/protocol/__init__.py"
		protocol_class = next(
			n
			for n in ast.parse(protocol_path.read_text()).body
			if isinstance(n, ast.ClassDef) and n.name == "RemoteProtocolHandler"
		)
		queue_method = next(
			n
			for n in protocol_class.body
			if isinstance(n, ast.FunctionDef) and n.name == "_queueFunctionOnMainThread"
		)
		path = root / "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
		methods = [
			n
			for n in cls.body
			if isinstance(n, ast.FunctionDef) and n.name in ("terminate", "_queueFunctionOnMainThread")
		]
		self.pending = []
		self.priorities = []

		def queue(_queue, callback, *args, **kwargs):
			self.priorities.append(kwargs.pop("_immediate", False))
			self.pending.append((callback, args, kwargs))

		base = type("Root", (), {"terminate": lambda self: setattr(self, "closed", True)})
		tree = ast.Module(
			body=[
				ast.ClassDef(
					name="Base",
					bases=[ast.Name(id="Root", ctx=ast.Load())],
					keywords=[],
					body=[queue_method],
					decorator_list=[],
				),
				ast.ClassDef(
					name="Handler",
					bases=[ast.Name(id="Base", ctx=ast.Load())],
					keywords=[],
					body=methods,
					decorator_list=[],
				),
			],
			type_ignores=[],
		)
		namespace = {
			"Root": base,
			"typing": typing,
			"wraps": wraps,
			"log": SimpleNamespace(debug=lambda *_args, **_kwargs: None),
			"queueHandler": SimpleNamespace(queueFunction=queue, eventQueue=object()),
			"synthDriverHandler": SimpleNamespace(synthChanged=SimpleNamespace(unregister=lambda _cb: None)),
			"wx": SimpleNamespace(CallAfter=lambda *_args: None),
			"speechAdapter": SimpleNamespace(retireSharedOwner=lambda _owner: None),
		}
		exec(compile(ast.fix_missing_locations(tree), str(path), "exec"), namespace)  # noqa: S102
		self.handler_class = namespace["Handler"]
		self.effects = []

	def handler(self):
		handler = self.handler_class()
		handler._speechTerminated = False
		handler._sessionReady = True
		handler._orcaSerial = 1
		handler._handleDriverChanged = object()
		handler._notifyDoneSpeaking = object()
		return handler

	def drain(self):
		while self.pending:
			callback, args, kwargs = self.pending.pop(0)
			callback(*args, **kwargs)

	def test_closed_peer_cannot_speak_cancel_pause_or_change_settings(self):
		old, new = self.handler(), self.handler()
		for action in ("speech", "cancel", "pause", "setting"):
			old._queueFunctionOnMainThread(self.effects.append, action, _immediate=True)
		old.terminate()
		new._queueFunctionOnMainThread(self.effects.append, "new peer")
		self.drain()
		self.assertEqual(["new peer"], self.effects)
		self.assertTrue(old.closed)
		self.assertFalse(old._sessionReady)

	def test_work_received_after_termination_is_also_ignored(self):
		handler = self.handler()
		handler.terminate()
		handler._queueFunctionOnMainThread(self.effects.append, "late")
		self.drain()
		self.assertEqual([], self.effects)

	def test_live_peer_preserves_queue_priority_and_arguments(self):
		handler = self.handler()
		handler._queueFunctionOnMainThread(self.effects.append, "active", _immediate=True)
		self.assertEqual([], self.effects)
		self.assertEqual([True], self.priorities)
		self.drain()
		self.assertEqual(["active"], self.effects)
