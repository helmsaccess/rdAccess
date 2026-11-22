# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Optional semantic input for Orca; ordinary NVDA peers keep raw gestures."""

from __future__ import annotations

from dataclasses import dataclass

MAX_CELLS = 512


@dataclass(frozen=True)
class BrailleAction:
	action: str
	argument: int = 0


def fromGesture(
	scriptName: str | None,
	routingIndex: int | None = None,
	dots: int = 0,
	space: bool = False,
) -> BrailleAction | None:
	"""Use the resolved user binding, never guess a hardware model's key names.

	None lets NVDA execute its ordinary local gesture, including keyboard emulation
	which mstsc forwards normally. No script name received from the server executes.
	"""
	if scriptName == "braille_routeTo":
		if type(routingIndex) is int and 0 <= routingIndex < MAX_CELLS:
			return BrailleAction("route", routingIndex)
		return None
	if scriptName == "braille_dots":
		if type(dots) is not int or not 0 <= dots <= 255 or type(space) is not bool:
			return None
		if (dots and not space) or (not dots and space):
			return BrailleAction("dots", dots)
		return None
	action = {
		"braille_scrollBack": "pan_left",
		"braille_scrollForward": "pan_right",
		"braille_previousLine": "line_up",
		"braille_nextLine": "line_down",
		"braille_toFocus": "focus",
	}.get(scriptName or "")
	if action is not None:
		return BrailleAction(action)
	key = {"braille_eraseLastCell": 3, "braille_enter": 1}.get(scriptName or "")
	return BrailleAction("key", key) if key is not None else None


def dimensions(columns: int, rows: int) -> list[int]:
	"""One coherent native display snapshot, independent of legacy attributes."""
	if type(columns) is not int or type(rows) is not int:
		raise ValueError("Invalid braille dimension types")
	if columns < 0 or rows < 0:
		raise ValueError("Invalid negative braille dimensions")
	if columns == 0 or rows == 0:
		return [0, 0]
	if columns < 0 or not 0 < rows <= 16 or columns * rows > MAX_CELLS:
		raise ValueError("Unsupported Orca braille dimensions")
	return [columns, rows]
