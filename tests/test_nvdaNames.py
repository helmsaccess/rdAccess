# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""What the add-on takes from NVDA's modules exists in the oldest NVDA it supports.

The other tests run on the NVDA source next to this repository, which is usually newer
than every release, and on stand-ins. A name that only a later NVDA has passes there
and fails in the released NVDA. This test reads the source of the oldest supported
release, ``../nvda-minimum/source`` or ``NVDA_MINIMUM_SOURCE``, without running it.
"""

from __future__ import annotations

import ast
import os
import re
import unittest
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_ADDON = _ROOT / "addon"
_SOURCE = Path(os.environ.get("NVDA_MINIMUM_SOURCE", _ROOT.parent / "nvda-minimum" / "source"))
# This module chooses between the names of different NVDA versions.
_VERSION_DEPENDENT = _ADDON / "lib" / "nvdaCompat.py"


def _minimumVersion() -> str:
	text = (_ROOT / "buildVars.py").read_text(encoding="utf-8")
	match = re.search(r'addon_minimumNVDAVersion="(\d+)\.(\d+)', text)
	assert match is not None
	return f"{match[1]}.{match[2]}"


def _moduleFile(name: str) -> Path | None:
	base = _SOURCE.joinpath(*name.split("."))
	for path in (base / "__init__.py", base.with_suffix(".py")):
		if path.is_file():
			return path
	return None


def _bound(body: list[ast.stmt]) -> set[str]:
	"""The names a module binds at its top level, also within conditions."""
	names: set[str] = set()
	for node in body:
		if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
			names.add(node.name)
		elif isinstance(node, (ast.Assign, ast.AnnAssign, ast.AugAssign)):
			targets = node.targets if isinstance(node, ast.Assign) else [node.target]
			names.update(
				name.id for target in targets for name in ast.walk(target) if isinstance(name, ast.Name)
			)
		elif isinstance(node, ast.Import):
			names.update((alias.asname or alias.name).split(".")[0] for alias in node.names)
		elif isinstance(node, ast.ImportFrom):
			names.update(alias.asname or alias.name for alias in node.names)
		else:
			for field in ("body", "orelse", "finalbody"):
				names.update(_bound(getattr(node, field, [])))
			for handler in getattr(node, "handlers", []):
				names.update(_bound(handler.body))
	return names


class NvdaSource:
	def __init__(self) -> None:
		self._names: dict[str, set[str] | None] = {}

	def names(self, module: str) -> set[str] | None:
		"""The names of a module of NVDA, None for a module NVDA's source does not have."""
		if module not in self._names:
			path = _moduleFile(module)
			if path is None:
				self._names[module] = None
			else:
				names = _bound(ast.parse(path.read_text(encoding="utf-8")).body)
				if path.name == "__init__.py":
					names.update(child.stem for child in path.parent.iterdir())
				self._names[module] = names
		return self._names[module]

	def _imports(self, tree: ast.Module) -> tuple[dict[str, str], list[str]]:
		"""The modules a file imports by the names it gives them, and the names NVDA does not have."""
		imported: dict[str, str] = {}
		missing: list[str] = []
		for node in ast.walk(tree):
			if isinstance(node, ast.Import):
				for alias in node.names:
					package = alias.name.split(".")[0]
					imported[alias.asname or package] = alias.name if alias.asname else package
			elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
				names = self.names(node.module)
				if names is None:
					continue
				for alias in node.names:
					if _moduleFile(f"{node.module}.{alias.name}") is not None:
						imported[alias.asname or alias.name] = f"{node.module}.{alias.name}"
					elif alias.name not in names:
						missing.append(f"line {node.lineno}: from {node.module} import {alias.name}")
		return imported, missing

	def missing(self, path: Path) -> list[str]:
		"""The names of NVDA a file of the add-on uses that NVDA does not have."""
		tree = ast.parse(path.read_text(encoding="utf-8"))
		imported, missing = self._imports(tree)
		for node in ast.walk(tree):
			if not isinstance(node, ast.Attribute):
				continue
			chain = []
			value: ast.expr = node
			while isinstance(value, ast.Attribute):
				chain.append(value.attr)
				value = value.value
			if not isinstance(value, ast.Name) or value.id not in imported:
				continue
			module = imported[value.id]
			for attribute in reversed(chain):
				names = self.names(module)
				if names is None:
					break
				if attribute not in names:
					missing.append(f"line {node.lineno}: {module}.{attribute}")
					break
				module = f"{module}.{attribute}"
		return sorted(set(missing))


@unittest.skipUnless(
	(_SOURCE / "buildVersion.py").is_file(),
	f"The source of the oldest supported NVDA is not at {_SOURCE}",
)
class OldestSupportedNvdaTests(unittest.TestCase):
	def test_source_is_the_oldest_supported_release(self):
		text = (_SOURCE / "buildVersion.py").read_text(encoding="utf-8")
		year = re.search(r"^version_year = (\d+)", text, re.MULTILINE)
		major = re.search(r"^version_major = (\d+)", text, re.MULTILINE)
		assert year is not None and major is not None
		self.assertEqual(f"{year[1]}.{major[1]}", _minimumVersion())

	def test_names_of_nvda_exist(self):
		source = NvdaSource()
		for path in sorted(_ADDON.rglob("*.py")):
			if path == _VERSION_DEPENDENT:
				continue
			with self.subTest(path.relative_to(_ADDON).as_posix()):
				self.assertEqual(source.missing(path), [])


if __name__ == "__main__":
	unittest.main()
