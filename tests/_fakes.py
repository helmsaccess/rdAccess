# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Test doubles for exercising ``lib.protocol`` without NVDA or a real pipe."""

from __future__ import annotations

import ast
from pathlib import Path
from typing import Any

from hwIo.base import IoBase
from lib import protocol
from lib.protocol.serializer import RdJSONSerializer

ROOT = Path(__file__).resolve().parents[1]


class FakeIo(IoBase):
	"""Captures written messages and serves scripted waitForRead results."""

	def __init__(self):
		self.writes: list[bytes] = []
		self.waitForReadResults: list[bool] = []
		self.closed = False

	def write(self, data: bytes):
		self.writes.append(data)

	def waitForRead(self, timeout: float) -> bool:
		if self.waitForReadResults:
			return self.waitForReadResults.pop(0)
		return False

	def close(self):
		self.closed = True


class FakeHandlerBase(protocol.RemoteProtocolHandler):
	"""Concrete RemoteProtocolHandler attached to a FakeIo device.

	``verified=False`` leaves the peer's protocol_version outstanding.
	"""

	driverType = protocol.DriverType.SPEECH

	def __init__(self, verified: bool = True):
		super().__init__()
		self._dev = FakeIo()
		self._peerVerified = verified
		self.disconnects = 0

	def _onReadError(self, error: int) -> bool:
		return False

	def _disconnectOnProtocolError(self):
		self.disconnects += 1

	def _incoming_setting(self, attribute: protocol.AttributeT, value: Any):
		raise NotImplementedError


def jsonLine(messageType: str, **fields: Any) -> bytes:
	"""A message as the peer would put it on the wire."""
	return RdJSONSerializer().serialize(type=messageType, **fields)


def helloLine(
	version: int = protocol.PROTOCOL_VERSION,
	channel: str = "NVDA-SPEECH",
	software: str = "peer 1.0",
) -> bytes:
	return jsonLine("protocol_version", version=version, channel=channel, software=software)


def speakLine(text: str, utterance: int = 1, **fields: Any) -> bytes:
	return jsonLine("speak", utterance=utterance, parts=[{"text": text}], **fields)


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
