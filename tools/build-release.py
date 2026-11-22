#!/usr/bin/env python3
# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Use the official SCons build and publish verified local dist artifacts."""

from __future__ import annotations

import hashlib
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.dont_write_bytecode = True
import buildVars  # noqa: E402


def main() -> None:
	subprocess.run([sys.executable, "-m", "SCons"], cwd=ROOT, check=True, timeout=180)
	name = buildVars.addon_info["addon_name"]
	version = buildVars.addon_info["addon_version"]
	filename = f"{name}-{version}.nvda-addon"
	source = ROOT / filename
	with zipfile.ZipFile(source) as archive:
		if archive.testzip() is not None:
			raise ValueError("CRC verification failed for the distributable add-on")
		manifest = archive.read("manifest.ini").decode("utf-8-sig")
		if not re.search(rf"^version\s*=\s*{re.escape(version)}\s*$", manifest, re.MULTILINE):
			raise ValueError("SCons manifest version does not match buildVars.py")
		for architecture in ("x86", "x64", "arm64"):
			dll = f"dll/{architecture}/rd_pipe.dll"
			if archive.read(dll) != (ROOT / "addon" / dll).read_bytes():
				raise ValueError("Packaged DLL differs from the canonical upstream binary")
		for member in archive.namelist():
			if "__pycache__" in member or member.endswith((".pyc", ".pyo")):
				raise ValueError("Unexpected bytecode in the distributable add-on")
	output = ROOT / "dist"
	if output.is_symlink():
		raise ValueError("Refusing a symlinked distribution directory")
	output.mkdir(exist_ok=True)
	target = output / filename
	checksums = output / "SHA256SUMS"
	if target.is_symlink() or checksums.is_symlink():
		raise ValueError("Refusing a symlinked release output")
	shutil.copyfile(source, target)
	checksums.write_text(f"{hashlib.sha256(target.read_bytes()).hexdigest()}  {filename}\n")
	print(target)


if __name__ == "__main__":
	main()
