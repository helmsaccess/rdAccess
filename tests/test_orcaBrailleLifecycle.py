"""Queued work from a closed braille connection must not affect a new peer."""

from __future__ import annotations

import ast
import threading
import typing
import unittest
from functools import wraps
from pathlib import Path
from types import SimpleNamespace


class BrailleLifecycleTests(unittest.TestCase):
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
		path = root / "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
		cls = next(n for n in ast.parse(path.read_text()).body if isinstance(n, ast.ClassDef))
		methods = [
			n
			for n in cls.body
			if isinstance(n, ast.FunctionDef)
			and n.name in ("terminate", "_queueFunctionOnMainThread", "_performLocalWriteCells")
		]
		self.effects = []
		self.pending = []
		self.priorities = []

		def queue(_queue, callback, *args, **kwargs):
			self.priorities.append(kwargs.pop("_immediate", False))
			self.pending.append((callback, args, kwargs))

		base = type(
			"Root",
			(),
			{"terminate": lambda self: (setattr(self, "closed", True), setattr(self, "orca", False))},
		)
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
			"braille": SimpleNamespace(
				handler=SimpleNamespace(enabled=False, displaySize=4, _writeCells=self.effects.append)
			),
			"inputCore": SimpleNamespace(decide_executeGesture=SimpleNamespace(unregister=lambda _cb: None)),
			"postBrailleViewerToolToggledAction": SimpleNamespace(unregister=lambda _cb: None),
			"nvdaCompat": SimpleNamespace(
				braille_displayChanged=SimpleNamespace(unregister=lambda _cb: None),
				braille_decide_enabled=SimpleNamespace(unregister=lambda _cb: None),
			),
			"wraps": wraps,
			"log": SimpleNamespace(debug=lambda *_args, **_kwargs: None),
			"queueHandler": SimpleNamespace(queueFunction=queue, eventQueue=object()),
		}
		exec(compile(ast.fix_missing_locations(tree), str(path), "exec"), namespace)  # noqa: S102
		self.handler_class = namespace["Handler"]

	def handler(self):
		handler = self.handler_class()
		handler._brailleTerminated = False
		handler._queuedWriteLock = threading.Lock()
		handler._queuedWrite = [1, 2, 3, 4]
		handler.orca = True
		handler.hasFocus = True
		handler.invalidateCache = lambda: None
		handler._attributeValueProcessor = SimpleNamespace(getValue=lambda *_args, **_kwargs: handler.orca)
		for name in (
			"_handleExecuteGesture",
			"_handleDisplayDimensionChanges",
			"_handleBrailleHandlerEnabled",
		):
			setattr(handler, name, object())
		handler._handleDriverChanged = object()
		return handler

	def drain(self):
		while self.pending:
			callback, args, kwargs = self.pending.pop(0)
			callback(*args, **kwargs)

	def test_closed_peer_cannot_write_cells_or_change_settings(self):
		old, new = self.handler(), self.handler()
		for action in ("cells", "setting"):
			old._queueFunctionOnMainThread(self.effects.append, action, _immediate=True)
		old.terminate()
		new._queueFunctionOnMainThread(self.effects.append, "new peer")
		self.drain()
		self.assertEqual(["new peer"], self.effects)
		self.assertTrue(old.closed)
		self.assertIsNone(old._queuedWrite)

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

	def test_cached_cells_are_not_written_after_termination(self):
		handler = self.handler()
		handler._queueFunctionOnMainThread(handler._performLocalWriteCells)
		handler.terminate()
		self.drain()
		self.assertEqual([], self.effects)

	def test_live_windows_peer_consumes_cells(self):
		handler = self.handler()
		handler.orca = False
		handler._queueFunctionOnMainThread(handler._performLocalWriteCells)
		self.drain()
		self.assertEqual([[1, 2, 3, 4]], self.effects)
		self.assertIsNone(handler._queuedWrite)

	def test_live_orca_peer_retains_cells_for_focus_return(self):
		handler = self.handler()
		handler._queueFunctionOnMainThread(handler._performLocalWriteCells)
		self.drain()
		self.assertEqual([[1, 2, 3, 4]], self.effects)
		self.assertEqual([1, 2, 3, 4], handler._queuedWrite)

	def test_termination_during_focus_check_discards_cells(self):
		handler = self.handler()
		handler.invalidateCache = handler.terminate
		handler._queueFunctionOnMainThread(handler._performLocalWriteCells)
		self.drain()
		self.assertEqual([], self.effects)
		self.assertIsNone(handler._queuedWrite)

	def test_termination_after_cell_snapshot_prevents_write(self):
		handler = self.handler()

		class RetireAfterRelease:
			def __init__(self):
				self.lock = threading.Lock()
				self.retired = False

			def __enter__(self):
				self.lock.acquire()

			def __exit__(self, *_args):
				self.lock.release()
				if not self.retired:
					self.retired = True
					handler.terminate()

		handler._queuedWriteLock = RetireAfterRelease()
		handler._queueFunctionOnMainThread(handler._performLocalWriteCells)
		self.drain()
		self.assertTrue(handler._brailleTerminated)
		self.assertEqual([], self.effects)
