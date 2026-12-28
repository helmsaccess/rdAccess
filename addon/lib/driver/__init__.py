# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later
from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from typing import Any, ClassVar

import bdDetect
import driverHandler
import queueHandler
import winUser
from autoSettingsUtils.driverSetting import DriverSetting
from baseObject import AutoPropertyObject
from logHandler import log
from utils.security import isRunningOnSecureDesktop

from .. import inputTime, protocol, wtsVirtualChannel
from ..detection import bgScanRD
from .settingsAccessor import SettingsAccessorBase

_AUTO_PROPERTY_OBJECT_NAMES: frozenset[str] = frozenset(
	n for n in dir(AutoPropertyObject) if not n.startswith("_")
)

ERROR_INVALID_HANDLE = 0x6
ERROR_PIPE_NOT_CONNECTED = 0xE9
# Milliseconds after connecting during which time since input is reported as zero.
CONNECT_FOCUS_GRACE = 4000


class RemoteDriver(protocol.RemoteProtocolHandler, driverHandler.Driver):
	name = "remote"
	_settingsAccessor: SettingsAccessorBase | None = None
	_connectTick: int = 0
	_attributesToPreRequestOnInit: frozenset[protocol.AttributeT] = frozenset({
		protocol.GenericAttribute.SUPPORTED_SETTINGS,
	})

	@classmethod
	def check(cls) -> bool:
		return not isRunningOnSecureDesktop() and any(cls._getAutoPorts())

	@classmethod
	def _getAutoPorts(cls, usb=True, bluetooth=True) -> Iterable[bdDetect.DeviceMatch]:  # noqa: ARG003
		for driver, match in bgScanRD(cls.driverType, [cls.name]):
			assert driver == cls.name
			yield match

	@classmethod
	def _getTryPorts(cls, port: str | bdDetect.DeviceMatch) -> Iterator[bdDetect.DeviceMatch]:
		if isinstance(port, bdDetect.DeviceMatch):
			yield port
		else:
			yield from cls._getAutoPorts()

	_localSettings: ClassVar[list[DriverSetting]] = []

	def initSettings(self):
		self._initSpecificSettings(self, self._localSettings)

	def loadSettings(self, onlyChanged: bool = False):
		self._loadSpecificSettings(self, self._localSettings, onlyChanged)

	def saveSettings(self):
		self._saveSpecificSettings(self, self._localSettings)

	def __init__(self, port="auto"):
		super().__init__()
		self._connected = False
		self._knownSettings: set[str] = set()
		for _portType, _portId, port, _portInfo in self._getTryPorts(port):  # noqa: B020
			self._markPreRequestedAttributesPending()
			try:
				# The XON of the other side can arrive before the constructor returns.
				self._attachDevice(
					wtsVirtualChannel.WTSVirtualChannel(
						port,
						onReceive=self._onReceive,
						onReadError=self._onReadError,
					),
				)
			except OSError:
				log.debugWarning("", exc_info=True)
				continue
			# Wait for RdPipe at the other end to send a XON
			if self._safeWait(self._isReady, self.timeout * 3):
				break
		else:
			raise RuntimeError("No remote device found")

		self.invalidateCache()
		self._sessionDisconnectQueued = False

	# The user does not sit at this computer; the client announces a refusal.
	_announcesRefusal = False

	def _isReady(self) -> bool:
		"""Whether the connection that is being opened can be used."""
		return self._connected

	def __getattribute__(self, name: str) -> Any:
		getter = super().__getattribute__
		if (name.startswith("_") and not name.startswith("_get_")) or name in _AUTO_PROPERTY_OBJECT_NAMES:
			return getter(name)
		accessor = getter("_settingsAccessor")
		if accessor and name in accessor._publicNames:
			return getattr(accessor, name)
		return getter(name)

	def __setattr__(self, name: str, value: Any) -> None:
		getter = super().__getattribute__
		if not (
			(name.startswith("_") and not name.startswith("_get_")) or name in _AUTO_PROPERTY_OBJECT_NAMES
		):
			accessor = getter("_settingsAccessor")
			if accessor and getter("isSupported")(name):
				setattr(accessor, name, value)
		super().__setattr__(name, value)

	def _onReadError(self, error: int) -> bool:
		if error in (ERROR_PIPE_NOT_CONNECTED, ERROR_INVALID_HANDLE):
			self._handleRemoteDisconnect()
			return True
		return False

	@abstractmethod
	def _handleRemoteDisconnect(self):
		return

	def _disconnectOnProtocolError(self):
		self._handleRemoteDisconnect()

	def _markPreRequestedAttributesPending(self):
		# The client pushes these values right after this side's hello, so they are never requested.
		for attr in self._attributesToPreRequestOnInit:
			self._attributeValueProcessor.setAttributeRequestPending(attr)

	def _startConnection(self):
		"""Every XON announces a client that knows nothing of earlier connections."""
		self._resetConnectionState()
		self._knownSettings = set()
		self._markPreRequestedAttributesPending()

	def _onReceive(self, message: bytes):
		if len(message) == 1:
			command = message[0]
			if command == protocol.MSG_XON:
				self._startConnection()
				self._connected = True
				self._connectTick = inputTime.getTickCount()
				self.sendHello()
				return
			elif command == protocol.MSG_XOFF:
				log.debugWarning("MSG_XOFF message received, connection closed")
				self._handleRemoteDisconnect()
				return
		super()._onReceive(message)

	@protocol.attributeReceiver(protocol.GenericAttribute.SUPPORTED_SETTINGS, defaultValue=[])
	def _incomingSupportedSettings(self, value: object) -> list[DriverSetting]:
		settings = []
		for setting in protocol.settings.decodeSettings(value):
			if self._isOwnName(setting.id):
				log.debugWarning(f"Remote setting {setting.id!r} has a name of this driver and is left out")
			else:
				settings.append(setting)
		# A value on its way may still belong to a setting of an earlier offer.
		self._knownSettings.update(setting.id for setting in settings)
		return settings

	def _isOwnName(self, settingId: str) -> bool:
		"""Whether a setting of that name would replace something this driver needs itself.

		Settings of the other computer become attributes of this driver. NVDA's own
		settings such as ``voice`` or ``rate`` are meant to be replaced; the methods of a
		driver, what this add-on defines and the names of the accessor are not.
		"""
		cls = type(self)
		if hasattr(SettingsAccessorBase, settingId):
			return True
		if not hasattr(cls, settingId):
			return False
		return not hasattr(cls, f"_set_{settingId}") or any(
			settingId in vars(base) or f"_get_{settingId}" in vars(base)
			for base in cls.__mro__
			if issubclass(base, protocol.RemoteProtocolHandler)
		)

	@_incomingSupportedSettings.updateCallback
	def _updateCallback_supportedSettings(
		self,
		_attribute: protocol.AttributeT,
		settings: Sequence[DriverSetting],
	):
		log.debug(f"Initializing settings accessor for {len(settings)} settings")
		# What is still stored for a setting that is not offered any more must not come back with it.
		offered = {setting.id for setting in settings}
		for settingId in self._knownSettings - offered:
			self._attributeValueProcessor.clearValue(protocol.SETTING_ATTRIBUTE_PREFIX + settingId)
			self._attributeValueProcessor.clearValue(protocol.settings.availableValuesName(settingId))
		self._settingsAccessor = SettingsAccessorBase.createFromSettings(self, settings) if settings else None
		self._queueFunctionOnMainThread(self._handleRemoteDriverChange)

	def _handleRemoteDriverChange(self):
		log.debug("Handling remote driver change")
		self.invalidateCache()

	def _get_supportedSettings(self):
		settings = list(self._localSettings)
		settings.extend(
			self._getRemoteAttributeValueWithFallback(protocol.GenericAttribute.SUPPORTED_SETTINGS),
		)
		return settings

	def _offeredSetting(self, settingId: str) -> DriverSetting | None:
		settings = self._attributeValueProcessor.getValue(
			protocol.GenericAttribute.SUPPORTED_SETTINGS,
			fallBackToDefault=True,
		)
		return next((setting for setting in settings if setting.id == settingId), None)

	@protocol.attributeReceiver(protocol.SETTING_ATTRIBUTE_PREFIX + "*")
	def _incoming_setting(self, attribute: protocol.AttributeT, value: object) -> object:
		settingId = attribute[len(protocol.SETTING_ATTRIBUTE_PREFIX) :]
		if settingId not in self._knownSettings:
			raise ValueError("Value of a setting that was not offered")
		setting = self._offeredSetting(settingId)
		if setting is None:
			if type(value) not in (type(None), bool, int, str):
				raise ValueError("Value of a setting is not a plain value")
			# Asked for before the client withdrew the setting.
			return protocol.IGNORED_VALUE
		# None stands for a setting the client does not let this side read.
		if value is not None:
			protocol.settings.checkValue(setting, value)
		return value

	@protocol.attributeReceiver("available*s")
	def _incoming_availableSettingValues(
		self,
		attribute: protocol.AttributeT,
		value: object,
	) -> object:
		if not any(
			protocol.settings.availableValuesName(settingId) == attribute for settingId in self._knownSettings
		):
			raise ValueError("Values of a setting that was not offered")
		values = protocol.settings.decodeAvailableValues(value)
		offered = self._attributeValueProcessor.getValue(
			protocol.GenericAttribute.SUPPORTED_SETTINGS,
			fallBackToDefault=True,
		)
		if not any(protocol.settings.availableValuesName(setting.id) == attribute for setting in offered):
			return protocol.IGNORED_VALUE
		return values

	@protocol.attributeSender(protocol.GenericAttribute.TIME_SINCE_INPUT)
	def _outgoing_timeSinceInput(self) -> int:
		if inputTime.getTickCount() - self._connectTick < CONNECT_FOCUS_GRACE:
			return 0
		return inputTime.getTimeSinceInput()

	def _pushCapsLockToggle(self):
		try:
			self._attributeSenderStore(protocol.GenericAttribute.CAPS_LOCK_TOGGLE)
		except OSError:
			log.debugWarning("Error pushing caps lock toggle state", exc_info=True)

	@protocol.attributeSender(protocol.GenericAttribute.CAPS_LOCK_TOGGLE)
	def _outgoing_capsLockToggle(self) -> bool:
		return bool(winUser.getKeyState(winUser.VK_CAPITAL) & 1)

	def _handlePossibleSessionDisconnect(self):
		if self._sessionDisconnectQueued:
			return
		self._sessionDisconnectQueued = True
		queueHandler.queueFunction(queueHandler.eventQueue, self._handlePossibleSessionDisconnectDeferred)

	def _handlePossibleSessionDisconnectDeferred(self):
		self._sessionDisconnectQueued = False
		if not self.check():
			self._handleRemoteDisconnect()
