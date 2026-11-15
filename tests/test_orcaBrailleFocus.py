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
