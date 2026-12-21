# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Semantic braille input actions, the action form of the braille_input message."""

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
		# Dots alone or the space key alone (dots 0); chords with space stay local.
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
	"""Validate a display size and encode it as the displayDimensions value [columns, rows]."""
	if type(columns) is not int or type(rows) is not int:
		raise ValueError("Invalid braille dimension types")
	if columns < 0 or rows < 0:
		raise ValueError("Invalid negative braille dimensions")
	if columns == 0 or rows == 0:
		return [0, 0]
	if columns < 0 or not 0 < rows <= 16 or columns * rows > MAX_CELLS:
		raise ValueError("Unsupported braille dimensions")
	return [columns, rows]


# Script of the local NVDA that implements an action without an argument.
ACTION_SCRIPTS = {
	"pan_left": "braille_scrollBack",
	"pan_right": "braille_scrollForward",
	"line_up": "braille_previousLine",
	"line_down": "braille_nextLine",
	"focus": "braille_toFocus",
}
KEY_SCRIPTS = {1: "braille_enter", 3: "braille_eraseLastCell"}


def toScript(action: object, argument: object, numCells: int) -> str:
	"""Return the NVDA script name implementing a received action.

	Raises ValueError when the action or its argument is invalid.
	"""
	if type(action) is not str or type(argument) is not int:
		raise ValueError("Invalid braille action")
	if action in ACTION_SCRIPTS:
		if argument != 0:
			raise ValueError("Unexpected argument for braille action")
		return ACTION_SCRIPTS[action]
	if action == "route":
		if not 0 <= argument < min(numCells, MAX_CELLS):
			raise ValueError("Routing cell out of range")
		return "braille_routeTo"
	if action == "dots":
		if not 0 <= argument <= 255:
			raise ValueError("Braille dots out of range")
		return "braille_dots"
	if action == "key" and argument in KEY_SCRIPTS:
		return KEY_SCRIPTS[argument]
	raise ValueError("Unknown braille action")
