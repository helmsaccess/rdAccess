# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Every module with translatable strings uses the catalogue of the add-on."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path

ADDON = Path(__file__).resolve().parents[1] / "addon"
TRANSLATION_CALLS = {"_", "pgettext", "ngettext", "npgettext"}


def _callsTranslation(tree: ast.Module) -> bool:
	return any(
		isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in TRANSLATION_CALLS
		for node in ast.walk(tree)
	)


def _initialisesTranslation(tree: ast.Module) -> bool:
	# NVDA's global _ only knows NVDA's own catalogue; initTranslation binds the add-on's.
	return any(
		isinstance(node, ast.Expr)
		and isinstance(node.value, ast.Call)
		and isinstance(node.value.func, ast.Attribute)
		and node.value.func.attr == "initTranslation"
		for node in tree.body
	)


class TestTranslationSetup(unittest.TestCase):
	def test_modules_with_strings_initialise_the_add_on_translation(self):
		missing = [
			str(path.relative_to(ADDON))
			for path in sorted(ADDON.rglob("*.py"))
			if _callsTranslation(tree := ast.parse(path.read_text(encoding="utf-8")))
			and not _initialisesTranslation(tree)
		]
		self.assertEqual([], missing)
