# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""Both ends of the braille channel as the add-on implements them, without NVDA.

The braille handler (client) and the remote braille display (server) are taken from
their files as in :mod:`tests._speechPeers` and read each other's lines.
"""

from __future__ import annotations

import importlib
import json
from types import SimpleNamespace
from typing import Any

import inputCore
from autoSettingsUtils.driverSetting import BooleanDriverSetting
from extensionPoints import Action, Decider
from lib import configuration, nvdaCompat, protocol

from ._speechPeers import _ADDON, _classFromFile, remoteDriverType, remoteHandlerType

_LOG = SimpleNamespace(
	debug=lambda *_args, **_kwargs: None,
	warning=lambda *_args, **_kwargs: None,
	error=lambda *_args, **_kwargs: None,
	debugWarning=lambda *_args, **_kwargs: None,
)


class LocalDisplay:
	"""The braille display at the client, as NVDA's braille handler has it."""

	name = "test"

	def __init__(self):
		self.gestureMap = inputCore.GlobalGestureMap({
			"globalCommands.GlobalCommands": {"braille_scrollForward": ("br(test):advance",)},
		})
		self.supportedSettings = [
			BooleanDriverSetting("sounds", "&Sounds", defaultVal=True, displayName="Sounds")
		]
		self.sounds = True


class NvdaBrailleDriver:
	"""What the remote braille display inherits from NVDA's own driver classes, as far as it is used."""

	name = "remote"

	def isSupported(self, settingId: str) -> bool:
		return any(setting.id == settingId for setting in self.supportedSettings)

	def _initSpecificSettings(self, instance, settings):
		for setting in settings:
			if not hasattr(instance, setting.id):
				setattr(instance, setting.id, setting.defaultVal)


class BrailleEnds:
	"""An NVDA as client and an NVDA as server of one braille connection.

	``wire`` lists the lines with ``client`` or ``server`` for the end that wrote them.
	"""

	def __init__(self, settingsPermitted: bool = False):
		self.wire: list[tuple[str, dict[str, Any]]] = []
		self.clientThread: list = []
		self.mainThread: list = []
		self.settingsPermitted = settingsPermitted
		# The process NVDA's focus is in at the client; 1 is the remote desktop client.
		self.focusProcess = 1
		self.sinceInput = 0
		self.written: list[list[int]] = []
		self.executed: list = []
		self.unavailable = 0
		self.initialDisplays = 0
		decideEnabled = Decider()
		decideGesture = Decider()
		self.decideGesture = decideGesture
		self.localDisplay = LocalDisplay()

		class LocalHandler:
			"""NVDA's braille handler at the client."""

			display = self.localDisplay
			displayDimensions = SimpleNamespace(numCols=40, numRows=1)
			displaySize = 40
			_writeCells = staticmethod(self.written.append)

			@property
			def enabled(self) -> bool:
				return decideEnabled.decide()

		clientBraille = SimpleNamespace(handler=LocalHandler())
		wx = SimpleNamespace(CallAfter=lambda func, *args: self.clientThread.append(lambda: func(*args)))
		remoteHandler = remoteHandlerType(
			self.clientThread,
			{
				"api": SimpleNamespace(getFocusObject=lambda: SimpleNamespace(processID=self.focusProcess)),
				"configuration": SimpleNamespace(
					ConnectionNotifications=configuration.ConnectionNotifications,
					getConnectionNotifications=lambda: configuration.ConnectionNotifications.OFF,
					getDriverSettingsManagement=lambda: self.settingsPermitted,
					getSynchronizeCapsLock=lambda: False,
				),
				"log": _LOG,
				"wx": wx,
			},
		)
		handlerType = _classFromFile(
			_ADDON / "globalPlugins/rdAccess/handlers/remoteBrailleHandler.py",
			remoteHandler,
			{
				"threading": importlib.import_module("threading"),
				"typing": importlib.import_module("typing"),
				"braille": clientBraille,
				"inputCore": SimpleNamespace(
					GlobalGestureMap=inputCore.GlobalGestureMap,
					decide_executeGesture=decideGesture,
					manager=SimpleNamespace(userGestureMap=inputCore.GlobalGestureMap()),
				),
				"scriptHandler": SimpleNamespace(getScriptName=lambda script: script.__name__),
				"postBrailleViewerToolToggledAction": Action(),
				"log": _LOG,
				"nvdaCompat": SimpleNamespace(
					braille_decide_enabled=decideEnabled,
					braille_displayChanged=Action(),
					BrailleDisplayGesture=nvdaCompat.BrailleDisplayGesture,
					BrailleInputGesture=nvdaCompat.BrailleInputGesture,
					getRoutingIndex=nvdaCompat.getRoutingIndex,
					brailleInputHasModifiers=lambda: False,
				),
				"protocol": protocol,
			},
		)

		class NoAction(Exception):
			pass

		serverBraille = SimpleNamespace(
			handler=SimpleNamespace(
				display=None,
				handleDisplayUnavailable=self._unavailable,
				invalidateCache=lambda: None,
				initialDisplay=self._initialDisplay,
			),
		)
		remoteDriver = remoteDriverType(self, NvdaBrailleDriver, _LOG)
		driverType = _classFromFile(
			_ADDON / "brailleDisplayDrivers/remote.py",
			remoteDriver,
			{
				"typing": importlib.import_module("typing"),
				"braille": serverBraille,
				"inputCore": SimpleNamespace(
					GlobalGestureMap=inputCore.GlobalGestureMap,
					NoInputGestureAction=NoAction,
					manager=SimpleNamespace(executeGesture=self.executed.append),
				),
				"log": _LOG,
				"driver": SimpleNamespace(RemoteDriver=remoteDriver),
				"protocol": protocol,
				"_": str,
			},
			skip=frozenset({"registerAutomaticDetection", "_getModifierGestures"}),
		)

		class Driver(driverType):
			def _disconnectOnProtocolError(self):
				self.disconnects += 1
				super()._disconnectOnProtocolError()

		# The pipe appears and the add-on of the client makes its handler,
		# then NVDA at the server loads the display.
		self.handler = handlerType(None, "pipe")
		self.handler.event_gainFocus(None)
		self.driver = Driver()
		self.driver.initSettings()
		serverBraille.handler.display = self.driver
		self.run()

	def _unavailable(self):
		self.unavailable += 1

	def _initialDisplay(self):
		self.initialDisplays += 1

	def waitForClient(self) -> bool:
		return self._exchange()

	def _exchange(self) -> bool:
		"""What each end wrote reaches the other; whether there was anything."""
		while self.clientThread:
			self.clientThread.pop(0)()
		moved = False
		for name, writes, receive in (
			("client", self.handler._dev.writes, self.receiveBytes),
			("server", self.channel.writes, self.handler._onReceive),
		):
			lines, writes[:] = list(writes), []
			for line in lines:
				moved = True
				self.wire.append((name, json.loads(line)))
				receive(line)
		return moved

	def run(self):
		"""Until neither end has anything left to do."""
		while True:
			while self.mainThread:
				self.mainThread.pop(0)()
			if not self._exchange() and not self.mainThread and not self.clientThread:
				return

	def sent(self) -> list[tuple[str, dict[str, Any]]]:
		"""The lines since the last call."""
		wire, self.wire[:] = list(self.wire), []
		return wire
