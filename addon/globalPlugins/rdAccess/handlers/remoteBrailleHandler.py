# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import threading
import typing

import braille
import inputCore
import scriptHandler
from brailleViewer import postBrailleViewerToolToggledAction
from hwIo import IoThread
from logHandler import log

from ._remoteHandler import RemoteHandler

if typing.TYPE_CHECKING:
	from ....lib import nvdaCompat, protocol
else:
	import addonHandler

	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	nvdaCompat = addon.loadModule("lib.nvdaCompat")
	protocol = addon.loadModule("lib.protocol")


class RemoteBrailleHandler(RemoteHandler[nvdaCompat.BrailleDisplayDriver]):
	driverType = protocol.DriverType.BRAILLE
	_queuedWrite: list[int] | None = None
	_queuedWriteLock: threading.Lock

	def __init__(self, ioThread: IoThread, pipeName: str):
		self._brailleTerminated = False
		self._queuedWriteLock = threading.Lock()
		super().__init__(ioThread, pipeName)
		nvdaCompat.braille_decide_enabled.register(self._handleBrailleHandlerEnabled)
		nvdaCompat.braille_displayChanged.register(self._handleDriverChanged)
		postBrailleViewerToolToggledAction.register(self._handleDisplayDimensionChanges)
		inputCore.decide_executeGesture.register(self._handleExecuteGesture)

	def _queueFunctionOnMainThread(
		self,
		func: typing.Callable[..., object],
		*args: object,
		**kwargs: object,
	) -> None:
		def whileConnected(*callArgs: object, **callKwargs: object) -> None:
			# Closing a pipe does not remove callbacks already in NVDA's queue.
			if not self._brailleTerminated:
				func(*callArgs, **callKwargs)

		super()._queueFunctionOnMainThread(whileConnected, *args, **kwargs)

	def terminate(self):
		self._brailleTerminated = True
		with self._queuedWriteLock:
			self._queuedWrite = None
		inputCore.decide_executeGesture.unregister(self._handleExecuteGesture)
		postBrailleViewerToolToggledAction.unregister(self._handleDisplayDimensionChanges)
		nvdaCompat.braille_displayChanged.unregister(self._handleDriverChanged)
		nvdaCompat.braille_decide_enabled.unregister(self._handleBrailleHandlerEnabled)
		super().terminate()

	def _get__driver(self):
		assert braille.handler is not None
		return braille.handler.display

	@protocol.attributeSender("orcaBrailleInput")
	def _outgoing_orcaBrailleInput(self) -> bool:
		return True

	@protocol.attributeReceiver("orcaBrailleInput", defaultValue=False)
	def _incoming_orcaBrailleInput(self, value: object) -> bool:
		if type(value) is not bool:
			raise ValueError("Invalid Orca braille capability")
		return value

	@protocol.attributeSender("orcaBrailleDimensions")
	def _outgoing_orcaBrailleDimensions(self) -> list[int]:
		assert braille.handler is not None
		dimensions = braille.handler.displayDimensions
		return protocol.brailleActions.dimensions(dimensions.numCols, dimensions.numRows)

	@protocol.attributeSender(protocol.BrailleAttribute.NUM_CELLS)
	def _outgoing_numCells(self, numCells=None) -> int:
		if numCells is None:
			# Use the display size of the local braille handler
			assert braille.handler is not None
			numCells = braille.handler.displaySize
		return numCells

	@protocol.attributeSender(protocol.BrailleAttribute.NUM_COLS)
	def _outgoing_numCols(self, numCols=None) -> int:
		if numCols is None:
			# Use the display dimensions of the local braille handler
			assert braille.handler is not None
			numCols = braille.handler.displayDimensions.numCols
		return numCols

	@protocol.attributeSender(protocol.BrailleAttribute.NUM_ROWS)
	def _outgoing_numRows(self, numRows=None) -> int:
		if numRows is None:
			# Use the display dimensions of the local braille handler
			assert braille.handler is not None
			numRows = braille.handler.displayDimensions.numRows
		return numRows

	@protocol.attributeSender(protocol.BrailleAttribute.GESTURE_MAP)
	def _outgoing_gestureMap(
		self,
		gestureMap: inputCore.GlobalGestureMap | None = None,
	) -> inputCore.GlobalGestureMap | None:
		if gestureMap is None:
			gestureMap = self._driver.gestureMap
		if gestureMap:
			export = gestureMap.export()
			gestureMap = inputCore.GlobalGestureMap(export)
			assert inputCore.manager is not None
			gestureMap.update(inputCore.manager.userGestureMap.export())
		return gestureMap

	@protocol.commandHandler(protocol.RdMessageType.DISPLAY)
	def _command_display(self, cells: list[int]):
		assert braille.handler is not None
		if self._attributeValueProcessor.getValue("orcaBrailleInput", fallBackToDefault=True) is True:
			if len(cells) > protocol.brailleActions.MAX_CELLS or any(
				type(cell) is not int or not 0 <= cell <= 255 for cell in cells
			):
				raise ValueError("Invalid Orca braille cells")
			if len(cells) != braille.handler.displaySize:
				# A bounded old frame may arrive while the display changes dimensions.
				return
		if braille.handler.displaySize > 0:
			with self._queuedWriteLock:
				self._queuedWrite = cells
			if not braille.handler.enabled and self.hasFocus:
				self._queueFunctionOnMainThread(self._performLocalWriteCells, _immediate=True)
			elif self._remoteSessionhasFocus is False:
				self.requestRemoteAttribute(protocol.GenericAttribute.TIME_SINCE_INPUT)

	def _performLocalWriteCells(self):
		orca = self._attributeValueProcessor.getValue("orcaBrailleInput", fallBackToDefault=True) is True
		assert braille.handler is not None
		if orca:
			# A timeSinceInput reply changes focus on the I/O thread, while this
			# main-thread property may still cache the pre-reply focus decision.
			self.invalidateCache()
		if orca and (not self.hasFocus or braille.handler.enabled):
			# Focus may have changed since this callback was queued.
			return
		with self._queuedWriteLock:
			data = self._queuedWrite
			if not orca:
				self._queuedWrite = None
			elif data is not None and len(data) != braille.handler.displaySize:
				self._queuedWrite = None
				return
		if data and not self._brailleTerminated:
			# Orca suppresses unchanged frames: retain its last display for focus return.
			braille.handler._writeCells(data)

	def _handleRemoteSessionGainFocus(self):
		super()._handleRemoteSessionGainFocus()
		# Let the current local focus event finish before restoring remote cells.
		self._queueFunctionOnMainThread(self._performLocalWriteCells)

	def _handleExecuteGesture(self, gesture):
		assert braille.handler is not None
		if (
			isinstance(gesture, nvdaCompat.BrailleDisplayGesture)
			and not braille.handler.enabled
			and self.hasFocus
		):
			if self._attributeValueProcessor.getValue("orcaBrailleInput", fallBackToDefault=True) is True:
				script = gesture.script
				scriptName = scriptHandler.getScriptName(script) if script is not None else None
				if scriptName in ("braille_dots", "braille_enter", "braille_eraseLastCell") and (
					nvdaCompat.brailleInputHasModifiers()
				):
					# Preserve NVDA's modifier-aware translation and editing buffer behavior.
					# Raw dots sent to Orca would silently lose those modifiers.
					return True
				command = protocol.brailleActions.fromGesture(
					scriptName,
					nvdaCompat.getRoutingIndex(gesture),
					gesture.dots if isinstance(gesture, nvdaCompat.BrailleInputGesture) else 0,
					gesture.space if isinstance(gesture, nvdaCompat.BrailleInputGesture) else False,
				)
				if command is None:
					return True
				try:
					self.sendMessage(
						protocol.RdMessageType.BRAILLE_INPUT,
						action=command.action,
						argument=command.argument,
					)
					return False
				except OSError:
					log.warning("Unable to send Orca braille action")
					return True
			kwargs: dict[str, typing.Any] = {
				"source": gesture.source,
				"id": gesture.id,
				"routingIndex": nvdaCompat.getRoutingIndex(gesture),
				"model": gesture.model,
			}
			if isinstance(gesture, nvdaCompat.BrailleInputGesture):
				kwargs["dots"] = gesture.dots
				kwargs["space"] = gesture.space
			try:
				self.sendMessage(protocol.RdMessageType.BRAILLE_INPUT, **kwargs)
				return False
			except OSError:
				log.warning("Error calling _handleExecuteGesture", exc_info=True)
		return True

	def _handleBrailleHandlerEnabled(self):
		return not self.hasFocus

	def _handleDriverChanged(self, display: nvdaCompat.BrailleDisplayDriver):
		self._handleDisplayDimensionChanges()
		super()._handleDriverChanged(display)
		self._attributeSenderStore(protocol.BrailleAttribute.GESTURE_MAP, gestureMap=display.gestureMap)
		if self._attributeValueProcessor.getValue("orcaBrailleInput", fallBackToDefault=True) is True:
			# A same-size replacement does not cause Orca to send unchanged cells again.
			# Restore after NVDA finishes initializing/clearing the new display.
			self._queueFunctionOnMainThread(self._performLocalWriteCells)

	def _handleDisplayDimensionChanges(self):
		if self._attributeValueProcessor.getValue("orcaBrailleInput", fallBackToDefault=True) is True:
			self._attributeSenderStore("orcaBrailleDimensions")
		self._attributeSenderStore(protocol.BrailleAttribute.NUM_CELLS)
		self._attributeSenderStore(protocol.BrailleAttribute.NUM_COLS)
		self._attributeSenderStore(protocol.BrailleAttribute.NUM_ROWS)

	def _handleNotifications(self, connected: bool):
		assert braille.handler is not None
		if not braille.handler.enabled:
			# There's no point in notifying of braille connections if the braille handler is disabled
			return
		super()._handleNotifications(connected)
