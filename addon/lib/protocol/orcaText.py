"""Primitive, optional text-processing metadata from a Linux speech server."""

from __future__ import annotations


def punctuation(value: object) -> str | None:
	if value is None:
		return None
	if type(value) is not str or value not in ("none", "some", "most", "all"):
		raise ValueError("Invalid Orca punctuation mode")
	return value
