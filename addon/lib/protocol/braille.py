# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

from enum import StrEnum

from ..nvdaCompat import (
	BrailleDisplayGesture as _BrailleDisplayGesture,
	BrailleInputGesture as _BrailleInputGesture,
	applyRoutingIndex,
)


class BrailleAttribute(StrEnum):
	DISPLAY_DIMENSIONS = "displayDimensions"
	BRAILLE_INPUT_FORMS = "brailleInputForms"
	GESTURE_MAP = "gestureMap"
	OBJECT_GESTURE_MAP = "_gestureMap"


GESTURE_FIELDS = ("source", "id", "routingIndex", "model", "dots", "space")


class BrailleInputGesture(_BrailleDisplayGesture, _BrailleInputGesture):
	def __init__(
		self,
		source: str,
		id: str,
		routingIndex: int | None = None,
		model: str | None = None,
		dots: int = 0,
		space: bool = False,
		**kwargs,
	):
		super().__init__()
		self.source = source
		self.id = id
		applyRoutingIndex(self, routingIndex)
		self.model = model
		self.dots = dots
		self.space = space
		for attr, val in kwargs.items():
			setattr(self, attr, val)
