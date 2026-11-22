# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Primitive, optional text-processing metadata from a Linux speech server."""

from __future__ import annotations


def punctuation(value: object) -> str | None:
	if value is None:
		return None
	if type(value) is not str or value not in ("none", "some", "most", "all"):
		raise ValueError("Invalid Orca punctuation mode")
	return value


# Speech Dispatcher 0.12 SSIP appendix: key names are case-sensitive.
_KEY_ALIASES = {
	"underscore": "_",
	"double-quote": '"',
	"return": "enter",
	"left": "leftarrow",
	"right": "rightarrow",
	"up": "uparrow",
	"down": "downarrow",
	"prior": "pageup",
	"next": "pagedown",
	"control": "control",
	"super": "windows",
	"window": "windows",
	"num-lock": "numlock",
	"scroll-lock": "scrolllock",
	"print": "printscreen",
	"menu": "applications",
	"kp-enter": "numpadenter",
	"kp-*": "numpadmultiply",
	"kp-+": "numpadplus",
	"kp--": "numpadminus",
	"kp-.": "numpaddecimal",
	"kp-/": "numpaddivide",
	**{f"kp-{digit}": f"numlocknumpad{digit}" for digit in range(10)},
}
_MODIFIERS = frozenset(("alt", "control", "hyper", "meta", "shift", "super"))


def keyParts(value: object) -> tuple[str, ...]:
	"""Map only explicit SSIP key tokens; never interpret names as gestures/code."""
	if not isinstance(value, str) or not value or len(value) > 128:
		raise ValueError("Invalid Orca key name")
	if any(ord(char) < 32 or 127 <= ord(char) <= 159 for char in value):
		raise ValueError("Control character in Orca key name")
	parts = value.split("_")
	if len(parts) > 7 or any(part not in _MODIFIERS for part in parts[:-1]) or not parts[-1]:
		# Unknown application-specific names remain a single literal label.
		return (value,)
	return tuple(_KEY_ALIASES.get(part, part) for part in parts)
