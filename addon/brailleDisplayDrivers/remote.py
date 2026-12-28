# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import typing

import addonHandler
import braille
import inputCore
from logHandler import log

if typing.TYPE_CHECKING:
	from gettext import gettext as _

	from ..lib import detection, driver, nvdaCompat, protocol
else:
	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	detection = addon.loadModule("lib.detection")
	driver = addon.loadModule("lib.driver")
	nvdaCompat = addon.loadModule("lib.nvdaCompat")
	protocol = addon.loadModule("lib.protocol")

addonHandler.initTranslation()


class RemoteBrailleDisplayDriver(driver.RemoteDriver, nvdaCompat.BrailleDisplayDriver):
	# Translators: Name for a remote braille display.
	description = _("Remote Braille")
	isThreadSafe = True
	supportsAutomaticDetection = True
	driverType = protocol.DriverType.BRAILLE
	_attributesToPreRequestOnInit = frozenset(
		driver.RemoteDriver._attributesToPreRequestOnInit.union({
			protocol.BrailleAttribute.DISPLAY_DIMENSIONS,
		}),
	)

	@classmethod
	def registerAutomaticDetection(cls, driverRegistrar):
		driverRegistrar.addDeviceScanner(detection.bgScanRD, moveToStart=True)

	def _getModifierGestures(self, model: str | None = None):
		"""Hacky override that throws an instance at the underlying class method.
		If we don't do this, the method can't acces the gesture map at the instance level.
		"""
		# Deliberately calls the underlying classmethod function with an instance instead of
		# the class; ty can't model this reflection hack.
		modifierGesturesFunc = typing.cast(classmethod, super()._getModifierGestures).__func__
		return modifierGesturesFunc(self, model)  # ty: ignore[invalid-argument-type]

	def _handleRemoteDisconnect(self):
		# Raise an exception because handleDisplayUnavailable expects one
		try:
			raise RuntimeError("remote client disconnected")
		except RuntimeError:
			assert braille.handler is not None
			braille.handler.handleDisplayUnavailable()

	@protocol.attributeReceiver(protocol.BrailleAttribute.DISPLAY_DIMENSIONS, defaultValue=[0, 0])
	def _incoming_displayDimensions(self, value: object) -> list[int]:
		if not isinstance(value, list) or len(value) != 2:
			raise ValueError("Invalid display dimensions")
		return protocol.brailleActions.dimensions(*value)

	def _getDisplayDimensions(self) -> list[int]:
		return self._getRemoteAttributeValueWithFallback(protocol.BrailleAttribute.DISPLAY_DIMENSIONS)

	def _get_numCells(self) -> int:
		numCols, numRows = self._getDisplayDimensions()
		return numCols * numRows

	def _get_numRows(self) -> int:
		return self._getDisplayDimensions()[1] or 1

	def _get_numCols(self) -> int:
		return self._getDisplayDimensions()[0]

	@_incoming_displayDimensions.updateCallback
	def _updateCallback_displayDimensions(self, _attribute: protocol.AttributeT, _value: list[int]):
		self._queueFunctionOnMainThread(self._handleDisplayDimensionsChanged)

	def _handleDisplayDimensionsChanged(self):
		assert braille.handler is not None
		if braille.handler.display is not self:
			return
		self.invalidateCache()
		braille.handler.invalidateCache()
		braille.handler.initialDisplay()

	@protocol.attributeSender(protocol.BrailleAttribute.BRAILLE_INPUT_FORMS)
	def _outgoing_brailleInputForms(self) -> list[str]:
		return ["action", "gesture"]

	@protocol.attributeReceiver(protocol.BrailleAttribute.GESTURE_MAP)
	def _incoming_gestureMapUpdate(self, value: object) -> inputCore.GlobalGestureMap | None:
		return protocol.settings.decodeGestureMap(value)

	@_incoming_gestureMapUpdate.defaultValueGetter
	def _default_gestureMap(self, _attribute: protocol.AttributeT):
		return inputCore.GlobalGestureMap()

	def _get_gestureMap(self) -> inputCore.GlobalGestureMap:
		return self._getRemoteAttributeValueWithFallback(protocol.BrailleAttribute.GESTURE_MAP)

	@protocol.commandHandler(protocol.RdMessageType.BRAILLE_INPUT)
	def _command_brailleInput(
		self,
		gesture: dict | None = None,
		action: str | None = None,
		argument: int | None = None,
	):
		if gesture is not None and action is None and argument is None:
			self._executeGesture(gesture)
		elif gesture is None and action is not None and argument is not None:
			self._executeAction(action, argument)
		else:
			raise protocol.ProtocolError("braille_input needs either a gesture or an action")

	def _executeGesture(self, fields: dict):
		if not isinstance(fields, dict) or set(fields) != set(protocol.braille.GESTURE_FIELDS):
			raise protocol.ProtocolError("Invalid braille gesture fields")
		if not (
			isinstance(fields["source"], str)
			and isinstance(fields["id"], str)
			and (
				fields["routingIndex"] is None
				or (type(fields["routingIndex"]) is int and 0 <= fields["routingIndex"] < self.numCells)
			)
			and (fields["model"] is None or isinstance(fields["model"], str))
			and type(fields["dots"]) is int
			and 0 <= fields["dots"] <= 255
			and type(fields["space"]) is bool
		):
			raise protocol.ProtocolError("Invalid braille gesture fields")
		gesture = protocol.braille.BrailleInputGesture(**fields)
		assert inputCore.manager is not None
		try:
			inputCore.manager.executeGesture(gesture)
		except inputCore.NoInputGestureAction:
			log.error("Unexpected NoInputGestureAction", exc_info=True)

	def _executeAction(self, action: str, argument: int):
		try:
			scriptName = protocol.brailleActions.toScript(action, argument, self.numCells)
		except ValueError as e:
			raise protocol.ProtocolError("Invalid braille action") from e
		self._queueFunctionOnMainThread(self._runScript, scriptName, argument)

	def _runScript(self, scriptName: str, argument: int):
		import globalCommands

		script = getattr(globalCommands.commands, f"script_{scriptName}")
		gesture = protocol.braille.BrailleInputGesture(
			"remote",
			scriptName,
			routingIndex=argument if scriptName == "braille_routeTo" else None,
			dots=argument if scriptName == "braille_dots" else 0,
			# dots 0 is the space key alone.
			space=scriptName == "braille_dots" and argument == 0,
		)
		script(gesture)

	def display(self, cells: list[int]):
		# cells will already be padded up to numCells.
		assert len(cells) == self.numCells
		if len(cells) == 0:
			return
		self.sendMessage(protocol.RdMessageType.DISPLAY, cells=cells)


BrailleDisplayDriver = RemoteBrailleDisplayDriver
