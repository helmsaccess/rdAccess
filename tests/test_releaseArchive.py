"""Reject damaged payloads before replacing the distributable add-on."""

from __future__ import annotations

import importlib.util
import tempfile
import unittest
import zipfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch


class ReleaseArchiveTests(unittest.TestCase):
	def test_corrupt_python_payload_preserves_previous_distribution(self):
		path = Path(__file__).resolve().parents[1] / "tools/build-release.py"
		spec = importlib.util.spec_from_file_location("rdaccess_release", path)
		builder = importlib.util.module_from_spec(spec)
		metadata = SimpleNamespace(addon_info={"addon_name": "rdAccess", "addon_version": "test"})
		with patch.dict("sys.modules", {"buildVars": metadata}):
			spec.loader.exec_module(builder)
		with tempfile.TemporaryDirectory() as directory:
			root = Path(directory)
			version = builder.buildVars.addon_info["addon_version"]
			filename = f'{builder.buildVars.addon_info["addon_name"]}-{version}.nvda-addon'
			source = root / filename
			with zipfile.ZipFile(source, "w", compression=zipfile.ZIP_STORED) as archive:
				archive.writestr("manifest.ini", f"version = {version}\n")
				for architecture in ("x86", "x64", "arm64"):
					name = f"dll/{architecture}/rd_pipe.dll"
					canonical = root / "addon" / name
					canonical.parent.mkdir(parents=True)
					canonical.write_bytes(b"test dll")
					archive.writestr(name, canonical.read_bytes())
				archive.writestr("globalPlugins/example.py", b"UNIQUE_INTACT_PAYLOAD")
			data = source.read_bytes()
			self.assertEqual(1, data.count(b"UNIQUE_INTACT_PAYLOAD"))
			source.write_bytes(data.replace(b"UNIQUE_INTACT_PAYLOAD", b"UNIQUE_BROKEN_PAYLOAD"))
			output = root / "dist"
			output.mkdir()
			(output / filename).write_bytes(b"previous addon")
			(output / "SHA256SUMS").write_bytes(b"previous checksums")
			with (
				patch.object(builder, "ROOT", root),
				patch.object(builder.subprocess, "run"),
				self.assertRaisesRegex(ValueError, "CRC"),
			):
				builder.main()
			self.assertEqual(b"previous addon", (output / filename).read_bytes())
			self.assertEqual(b"previous checksums", (output / "SHA256SUMS").read_bytes())
