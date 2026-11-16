"""Exercise the actual handler callback without requiring a Windows GUI runtime."""

from __future__ import annotations

import ast
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace


class OrcaBrailleFocusTests(unittest.TestCase):
	def setUp(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
		)
		tree = ast.parse(path.read_text())
		cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
		method = next(
			node
			for node in cls.body
			if isinstance(node, ast.FunctionDef) and node.name == "_performLocalWriteCells"
		)
		self.writes = []
		self.display = SimpleNamespace(enabled=False, displaySize=4, _writeCells=self.writes.append)
		namespace = {"braille": SimpleNamespace(handler=self.display)}
		exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		self.perform = namespace[method.name]
		self.remote = SimpleNamespace(
			_brailleTerminated=False,
			invalidateCache=lambda: None,
			_attributeValueProcessor=SimpleNamespace(getValue=lambda *_args, **_kwargs: True),
			_queuedWriteLock=threading.Lock(),
			_queuedWrite=[1, 2, 3, 4],
			hasFocus=True,
		)

	def test_reply_invalidates_stale_main_thread_focus_cache(self):
		self.remote.hasFocus = False

		def invalidate():
			self.remote.hasFocus = True

		self.remote.invalidateCache = invalidate
		self.perform(self.remote)
		self.assertEqual([[1, 2, 3, 4]], self.writes)

	def test_static_display_restored_after_focus_return(self):
		self.perform(self.remote)
		self.remote.hasFocus = False
		self.perform(self.remote)
		self.assertEqual([[1, 2, 3, 4]], self.writes)
		self.remote.hasFocus = True
		self.perform(self.remote)
		self.assertEqual([[1, 2, 3, 4]] * 2, self.writes)

	def test_delayed_callback_does_not_overwrite_local_display(self):
		self.display.enabled = True
		self.perform(self.remote)
		self.assertEqual([], self.writes)
		self.assertEqual([1, 2, 3, 4], self.remote._queuedWrite)

	def test_old_geometry_is_discarded(self):
		self.display.displaySize = 8
		self.perform(self.remote)
		self.assertEqual([], self.writes)
		self.assertIsNone(self.remote._queuedWrite)

	def test_windows_peer_keeps_consuming_queue(self):
		self.remote._attributeValueProcessor.getValue = lambda *_args, **_kwargs: False
		self.perform(self.remote)
		self.perform(self.remote)
		self.assertEqual([[1, 2, 3, 4]], self.writes)
		self.assertIsNone(self.remote._queuedWrite)


class OrcaDisplayReplacementTests(unittest.TestCase):
	def test_only_orca_replays_cached_cells_after_driver_replacement(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
		)
		cls = next(node for node in ast.parse(path.read_text()).body if isinstance(node, ast.ClassDef))
		method = next(
			node
			for node in cls.body
			if isinstance(node, ast.FunctionDef) and node.name == "_handleDriverChanged"
		)
		base = type("Base", (), {"_handleDriverChanged": lambda _self, _display: None})
		stub = ast.ClassDef(
			name="Handler",
			bases=[ast.Name(id="Base", ctx=ast.Load())],
			keywords=[],
			body=[method],
			decorator_list=[],
		)
		namespace = {
			"Base": base,
			"nvdaCompat": SimpleNamespace(BrailleDisplayDriver=object),
			"protocol": SimpleNamespace(BrailleAttribute=SimpleNamespace(GESTURE_MAP="gestureMap")),
		}
		tree = ast.fix_missing_locations(ast.Module(body=[stub], type_ignores=[]))
		exec(compile(tree, str(path), "exec"), namespace)  # noqa: S102
		for orca in (False, True):
			queued = []
			remote = namespace["Handler"]()
			remote._handleDisplayDimensionChanges = lambda: None
			remote._attributeSenderStore = lambda *_args, **_kwargs: None
			remote._attributeValueProcessor = SimpleNamespace(
				getValue=lambda *_args, flag=orca, **_kwargs: flag
			)
			remote._performLocalWriteCells = object()
			remote._queueFunctionOnMainThread = lambda *args, target=queued, **kwargs: target.append((
				args,
				kwargs,
			))
			remote._handleDriverChanged(SimpleNamespace(gestureMap=object()))
			self.assertEqual([((remote._performLocalWriteCells,), {})] if orca else [], queued)
