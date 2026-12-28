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

	def _onConnected(self, connected: bool = True):
		super()._onConnected(connected)
		if connected:
			self.requestRemoteAttribute(protocol.BrailleAttribute.BRAILLE_INPUT_FORMS)

	@protocol.attributeReceiver(protocol.BrailleAttribute.BRAILLE_INPUT_FORMS, defaultValue=[])
	def _incoming_brailleInputForms(self, value: object) -> list[str]:
		if not isinstance(value, list) or not all(isinstance(form, str) for form in value):
			raise ValueError("Invalid braille input forms")
		return value

	@protocol.attributeSender(protocol.BrailleAttribute.DISPLAY_DIMENSIONS)
	def _outgoing_displayDimensions(self) -> list[int]:
		assert braille.handler is not None
		dimensions = braille.handler.displayDimensions
		return protocol.brailleActions.dimensions(dimensions.numCols, dimensions.numRows)

	@protocol.attributeSender(protocol.BrailleAttribute.GESTURE_MAP)
	def _outgoing_gestureMap(
		self,
		gestureMap: inputCore.GlobalGestureMap | None = None,
	) -> list | None:
		if gestureMap is None:
			gestureMap = self._driver.gestureMap
		if gestureMap:
			export = gestureMap.export()
			gestureMap = inputCore.GlobalGestureMap(export)
			assert inputCore.manager is not None
			gestureMap.update(inputCore.manager.userGestureMap.export())
		return protocol.settings.encodeGestureMap(gestureMap)

	@protocol.commandHandler(protocol.RdMessageType.DISPLAY)
	def _command_display(self, cells: list[int]):
		assert braille.handler is not None
		if (
			not isinstance(cells, list)
			or len(cells) > protocol.brailleActions.MAX_CELLS
			or any(type(cell) is not int or not 0 <= cell <= 255 for cell in cells)
		):
			raise protocol.ProtocolError("Invalid braille cells")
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
		assert braille.handler is not None
		# A timeSinceInput reply changes focus on the I/O thread, while this
		# main-thread property may still cache the pre-reply focus decision.
		self.invalidateCache()
		if not self.hasFocus or braille.handler.enabled:
			# Focus may have changed since this callback was queued.
			return
		with self._queuedWriteLock:
			data = self._queuedWrite
			if data is not None and len(data) != braille.handler.displaySize:
				self._queuedWrite = None
				return
		if data and not self._brailleTerminated:
			# The server suppresses unchanged frames: retain its last display for focus return.
			braille.handler._writeCells(data)

	def _handleRemoteSessionGainFocus(self):
		super()._handleRemoteSessionGainFocus()
		# Let the current local focus event finish before restoring remote cells.
		self._queueFunctionOnMainThread(self._performLocalWriteCells)

	def _handleExecuteGesture(self, gesture):
		assert braille.handler is not None
		if not (
			isinstance(gesture, nvdaCompat.BrailleDisplayGesture)
			and not braille.handler.enabled
			and self.hasFocus
		):
			return True
		forms = self._attributeValueProcessor.getValue(
			protocol.BrailleAttribute.BRAILLE_INPUT_FORMS,
			fallBackToDefault=True,
		)
		if "gesture" in forms:
			return self._sendGestureForm(gesture)
		return self._sendActionForm(gesture)

	def _sendGestureForm(self, gesture) -> bool:
		fields: dict[str, typing.Any] = {
			"source": gesture.source,
			"id": gesture.id,
			"routingIndex": nvdaCompat.getRoutingIndex(gesture),
			"model": gesture.model,
			"dots": 0,
			"space": False,
		}
		if isinstance(gesture, nvdaCompat.BrailleInputGesture):
			fields["dots"] = gesture.dots
			fields["space"] = gesture.space
		try:
			self.sendMessage(protocol.RdMessageType.BRAILLE_INPUT, gesture=fields)
			return False
		except OSError:
			log.warning("Error calling _handleExecuteGesture", exc_info=True)
			return True

	def _sendActionForm(self, gesture) -> bool:
		script = gesture.script
		scriptName = scriptHandler.getScriptName(script) if script is not None else None
		if scriptName in ("braille_dots", "braille_enter", "braille_eraseLastCell") and (
			nvdaCompat.brailleInputHasModifiers()
		):
			# Preserve NVDA's modifier-aware translation and editing buffer behavior.
			# Raw dots sent to the server would silently lose those modifiers.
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
			log.warning("Unable to send braille action")
			return True

	def _handleBrailleHandlerEnabled(self):
		return not self.hasFocus

	def _handleDriverChanged(self, display: nvdaCompat.BrailleDisplayDriver):
		self._handleDisplayDimensionChanges()
		super()._handleDriverChanged(display)
		self._attributeSenderStore(protocol.BrailleAttribute.GESTURE_MAP, gestureMap=display.gestureMap)
		# A same-size replacement does not cause the server to send unchanged cells again.
		# Restore after NVDA finishes initializing/clearing the new display.
		self._queueFunctionOnMainThread(self._performLocalWriteCells)

	def _handleDisplayDimensionChanges(self):
		self._attributeSenderStore(protocol.BrailleAttribute.DISPLAY_DIMENSIONS)

	def _handleNotifications(self, connected: bool):
		assert braille.handler is not None
		if not braille.handler.enabled:
			# There's no point in notifying of braille connections if the braille handler is disabled
			return
		super()._handleNotifications(connected)
