# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""JSON Lines framing of protocol version 4.

One UTF-8 encoded JSON object per line with a mandatory ``type`` field. Reading a
line yields plain values only; the handlers validate a message completely before
they build anything from it.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any

from .messages import MAX_LINE_BYTES, ProtocolError

JSONDict = dict[str, Any]


def _objectFromPairs(pairs: list[tuple[str, Any]]) -> JSONDict:
	dct: JSONDict = {}
	for key, value in pairs:
		if key in dct:
			raise ValueError("Duplicate key in JSON object")
		dct[key] = value
	return dct


def _rejectConstant(name: str) -> Any:
	raise ValueError(f"Invalid JSON constant {name}")


_encoder = json.JSONEncoder(ensure_ascii=False, allow_nan=False)
_decoder = json.JSONDecoder(object_pairs_hook=_objectFromPairs, parse_constant=_rejectConstant)


class RdJSONSerializer:
	SEP: bytes = b"\n"

	def serialize(self, type: str | None = None, **obj: Any) -> bytes:
		obj["type"] = type
		return _encoder.encode(obj).encode("UTF-8") + self.SEP

	def deserialize(self, data: bytes) -> JSONDict:
		"""The object of one line without its line end."""
		try:
			obj = _decoder.decode(data.decode("UTF-8"))
		except (ValueError, RecursionError) as e:
			raise ProtocolError("Incoming line is not valid JSON") from e
		if not isinstance(obj, dict):
			raise ProtocolError("Incoming line is not a JSON object")
		return obj


class LineReader:
	"""Splits the byte stream of a connection into the objects of its lines."""

	def __init__(self, serializer: RdJSONSerializer):
		self._serializer = serializer
		self._buffer = b""

	def feed(self, data: bytes) -> Iterator[JSONDict]:
		lines = (self._buffer + data).split(self._serializer.SEP)
		self._buffer = lines.pop()
		for line in lines:
			if len(line) >= MAX_LINE_BYTES:
				raise ProtocolError("Message line is too long")
			yield self._serializer.deserialize(line)
		if len(self._buffer) >= MAX_LINE_BYTES:
			self._buffer = b""
			raise ProtocolError("Message line is too long")
