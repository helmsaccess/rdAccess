# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023-2025 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later
from __future__ import annotations

import inspect
import threading
import time
import weakref
from abc import abstractmethod
from collections import defaultdict
from collections.abc import Callable
from fnmatch import fnmatch
from functools import partial, update_wrapper, wraps
from typing import Any

import addonHandler
import queueHandler
import ui
from baseObject import AutoPropertyObject
from hwIo.base import IoBase
from logHandler import log

from . import brailleActions, settings, speechMessages
from .braille import BrailleAttribute
from .messages import (
	CHANNEL_NAMES,
	MSG_XOFF,
	MSG_XON,
	PROTOCOL_VERSION,
	DriverType,
	GenericAttribute,
	ProtocolError,
	RdMessageType,
)
from .serializer import LineReader, RdJSONSerializer

__all__ = [
	"ATTRIBUTE_MESSAGES",
	"IGNORED_VALUE",
	"MSG_XOFF",
	"MSG_XON",
	"PROTOCOL_VERSION",
	"SETTING_ATTRIBUTE_PREFIX",
	"AttributeReceiver",
	"AttributeT",
	"BrailleAttribute",
	"DriverType",
	"GenericAttribute",
	"PendingValueStore",
	"IncompatiblePeerError",
	"ProtocolError",
	"RdMessageType",
	"RemoteProtocolHandler",
	"attributeReceiver",
	"attributeSender",
	"brailleActions",
	"commandHandler",
	"isSpeechAttribute",
	"settings",
	"speechMessages",
]

addonHandler.initTranslation()
addon: addonHandler.Addon = addonHandler.getCodeAddon()
SETTING_ATTRIBUTE_PREFIX = "setting_"

AttributeT = str
ATTRIBUTE_MESSAGES = (RdMessageType.ATTRIBUTE_REQUEST, RdMessageType.ATTRIBUTE_VALUE)
MAX_SOFTWARE_LENGTH = 128
# A refused channel is not detected again for this many seconds, unless a client
# connects to the session again; the same refusal is not announced again earlier.
REFUSAL_SECONDS = 300.0
_refusedChannels: dict[DriverType, float] = {}
_announcedRefusals: dict[str, float] = {}
_refusalsLock = threading.Lock()


def _isRecent(record: dict, key: object, now: float) -> bool:
	last = record.get(key)
	return last is not None and now - last < REFUSAL_SECONDS


def isRefused(driverType: DriverType) -> bool:
	"""Whether the remote side of this channel was refused as incompatible a short time ago."""
	with _refusalsLock:
		return _isRecent(_refusedChannels, driverType, time.monotonic())


def forgetRefusals():
	"""Detect and announce again, for instance after a client connected to the session."""
	with _refusalsLock:
		_refusedChannels.clear()
		_announcedRefusals.clear()


JSON_OBJECT_START = b"{"


def isSpeechAttribute(attribute: object) -> bool:
	"""Whether the speech channel has this attribute.

	There the attributes only let NVDA on the server operate the settings of the
	client's synthesizer and follow caps lock.
	"""
	return isinstance(attribute, str) and (
		attribute in (GenericAttribute.SUPPORTED_SETTINGS, GenericAttribute.CAPS_LOCK_TOGGLE)
		or attribute.startswith(SETTING_ATTRIBUTE_PREFIX)
		or fnmatch(attribute, "available*s")
	)


class IncompatiblePeerError(ProtocolError):
	"""The peer runs another protocol version; the user is told which add-on to update.

	``peerVersion`` and ``peerSoftware`` are None when the peer did not announce
	them in a form this side understands, for example a peer sending a binary frame.
	"""

	def __init__(self, reason: str, peerVersion: int | None = None, peerSoftware: str | None = None):
		super().__init__(reason)
		self.peerVersion = peerVersion
		self.peerSoftware = peerSoftware


# Handler functions are stored unbound; the first parameter is the RemoteProtocolHandler instance.
# It is typed as Any because typing it precisely would make subclass methods (whose self is the
# subclass) unassignable due to parameter contravariance.
CommandHandlerFuncT = Callable[..., None]
# Attribute handler functions vary in arity: catch-all handlers receive the concrete attribute as an
# extra argument and senders may take additional (keyword) arguments.
AttributeFetcherT = Callable[..., Any]
AttributeReceiverFuncT = Callable[..., Any]
DefaultValueGetterT = Callable[[Any, AttributeT], Any]
AttributeValueUpdateCallbackT = Callable[[Any, AttributeT, Any], None]


class HandlerDecoratorBase[HandlerFuncT: Callable]:
	"""Decorator that marks a method as a protocol handler.

	Instances live on the class and hold the decorated function unbound;
	RemoteProtocolHandler.__new__ registers them on the per-instance handler stores,
	which pass the owning instance explicitly on dispatch.
	"""

	_func: HandlerFuncT

	def __init__(self, func: HandlerFuncT):
		self._func = func
		update_wrapper(self, func, assigned=("__module__", "__name__", "__qualname__", "__doc__"))

	def __set_name__(self, owner, name):
		log.debug(f"Decorated {name!r} on {owner!r} with {self!r}")

	def __call__(self, *args, **kwargs):
		# Concrete subclasses implement the actual dispatch; declaring it here lets the type
		# checker treat instances as callable (used by update_wrapper).
		raise NotImplementedError


class CommandHandler(HandlerDecoratorBase[CommandHandlerFuncT]):
	_messageType: RdMessageType

	def __init__(self, messageType: RdMessageType, func: CommandHandlerFuncT):
		super().__init__(func)
		self._messageType = messageType
		self._signature = inspect.signature(func)

	def __call__(self, protocolHandler: RemoteProtocolHandler, /, **kwargs):
		log.debug(f"Calling {self!r} for message type {self._messageType!r}")
		try:
			self._signature.bind(protocolHandler, **kwargs)
		except TypeError as e:
			raise ProtocolError(f"Invalid fields in {self._messageType.value} message") from e
		return self._func(protocolHandler, **kwargs)


def commandHandler(messageType: RdMessageType):
	return partial(CommandHandler, messageType)


class AttributeHandler[AttributeHandlerFuncT: Callable](HandlerDecoratorBase[AttributeHandlerFuncT]):
	_attribute: AttributeT = ""

	@property
	def _isCatchAll(self) -> bool:
		return "*" in self._attribute

	def __init__(self, attribute: AttributeT, func: AttributeHandlerFuncT):
		super().__init__(func)
		self._attribute = attribute

	def __call__(
		self,
		protocolHandler: RemoteProtocolHandler,
		attribute: AttributeT,
		*args,
		**kwargs,
	):
		log.debug(f"Calling {self!r} for attribute {attribute!r}")
		if self._isCatchAll:
			return self._func(protocolHandler, attribute, *args, **kwargs)
		return self._func(protocolHandler, *args, **kwargs)


class AttributeSender(AttributeHandler[AttributeFetcherT]):
	def __call__(
		self,
		protocolHandler: RemoteProtocolHandler,
		attribute: AttributeT,
		*args,
		**kwargs,
	):
		value = super().__call__(protocolHandler, attribute, *args, **kwargs)
		protocolHandler.setRemoteAttribute(attribute=attribute, value=value)


def attributeSender(attribute: AttributeT):
	return partial(AttributeSender, attribute)


def _identityReceiver(_protocolHandler: Any, *args: Any) -> Any:
	return args[-1]


def _constantDefaultValueGetter(defaultValue: Any) -> DefaultValueGetterT:
	def _defaultValueGetter(_self: RemoteProtocolHandler, _attribute: AttributeT):
		return defaultValue

	return _defaultValueGetter


class AttributeReceiver(AttributeHandler[AttributeReceiverFuncT]):
	"""Receiver for a remote attribute value.

	Usable as a bare class attribute when the decoded value needs no transformation,
	or applied to a method (via the :func:`attributeReceiver` decorator) that
	normalizes the value before it is stored.
	"""

	_defaultValueGetter: DefaultValueGetterT
	_updateCallback: AttributeValueUpdateCallbackT | None

	def __init__(
		self,
		attribute: AttributeT,
		func: AttributeReceiverFuncT | None = None,
		defaultValue: Any = None,
		defaultValueGetter: DefaultValueGetterT | None = None,
		updateCallback: AttributeValueUpdateCallbackT | None = None,
	):
		if defaultValue is not None and defaultValueGetter is not None:
			raise ValueError("Either defaultValue or defaultValueGetter is required, but not both")
		super().__init__(attribute, func if func is not None else _identityReceiver)
		self._defaultValueGetter = defaultValueGetter or _constantDefaultValueGetter(defaultValue)
		self._updateCallback = updateCallback

	def defaultValueGetter(self, func: DefaultValueGetterT):
		self._defaultValueGetter = func
		return func

	def updateCallback(self, func: AttributeValueUpdateCallbackT):
		self._updateCallback = func
		return func


def attributeReceiver(
	attribute: AttributeT,
	defaultValue: Any = None,
	defaultValueGetter: DefaultValueGetterT | None = None,
	updateCallback: AttributeValueUpdateCallbackT | None = None,
):
	if defaultValue is not None and defaultValueGetter is not None:
		raise ValueError("Either defaultValue or defaultValueGetter is required, but not both")
	return partial(
		AttributeReceiver,
		attribute,
		defaultValue=defaultValue,
		defaultValueGetter=defaultValueGetter,
		updateCallback=updateCallback,
	)


class HandlerStoreBase:
	"""Base for the per-instance handler registries on a RemoteProtocolHandler.

	A store holds the class-level handler descriptors and a weak reference to its owning
	protocol handler, which is passed to the descriptors explicitly on dispatch.
	The reference is weak so a registry never keeps its owner alive.
	"""

	_owner: weakref.ref[RemoteProtocolHandler]

	def __init__(self, owner: RemoteProtocolHandler):
		self._owner = weakref.ref(owner)

	def _getOwner(self) -> RemoteProtocolHandler:
		owner = self._owner()
		if owner is None:
			raise NotImplementedError("The protocol handler that owns this store no longer exists")
		return owner


class CommandHandlerStore(HandlerStoreBase):
	_commandIndex: dict[RdMessageType, CommandHandler]

	def __init__(self, owner: RemoteProtocolHandler):
		super().__init__(owner)
		self._commandIndex = {}

	def register(self, handler: CommandHandler):
		self._commandIndex[handler._messageType] = handler

	def __call__(self, messageType: RdMessageType, /, **kwargs):
		log.debug(f"Getting handler on {self!r} to process message type {messageType!r}")
		handler = self._commandIndex.get(messageType)
		if handler is None:
			raise ProtocolError(f"No handler for message type {messageType.value}")
		handler(self._getOwner(), **kwargs)


class AttributeHandlerStore[AttributeHandlerT: AttributeHandler](HandlerStoreBase):
	_exactIndex: dict[AttributeT, AttributeHandlerT]
	_wildcardHandlers: list[AttributeHandlerT]

	def __init__(self, owner: RemoteProtocolHandler):
		super().__init__(owner)
		self._exactIndex = {}
		self._wildcardHandlers = []

	def register(self, handler: AttributeHandlerT):
		if handler._isCatchAll:
			self._wildcardHandlers.append(handler)
		else:
			self._exactIndex[handler._attribute] = handler

	def _getRawHandler(self, attribute: AttributeT) -> AttributeHandlerT:
		# Exact match takes priority over wildcard patterns (e.g. a specific attribute beats setting_*)
		handler = self._exactIndex.get(attribute)
		if handler is not None:
			return handler
		handler = next((h for h in self._wildcardHandlers if fnmatch(attribute, h._attribute)), None)
		if handler is None:
			raise NotImplementedError(f"No attribute sender for attribute {attribute}")
		return handler

	def isAttributeSupported(self, attribute: AttributeT):
		try:
			self._getRawHandler(attribute)
			return True
		except NotImplementedError:
			return False


class AttributeSenderStore(AttributeHandlerStore[AttributeSender]):
	def __call__(self, attribute: AttributeT, *args, **kwargs):
		log.debug(f"Getting handler on {self!r} to process attribute {attribute!r}")
		handler = self._getRawHandler(attribute)
		handler(self._getOwner(), attribute, *args, **kwargs)


# Returned by a receiver for a valid value that came too late to be kept.
IGNORED_VALUE = object()


class AttributeValueProcessor(AttributeHandlerStore[AttributeReceiver]):
	_valueTimes: defaultdict[AttributeT, float]
	_values: dict[AttributeT, Any]
	_pendingAttributeRequests: defaultdict[AttributeT, bool]

	def __init__(self, owner: RemoteProtocolHandler):
		super().__init__(owner)
		self._values = {}
		self._valueTimes = defaultdict(float)
		self._pendingAttributeRequests = defaultdict(bool)

	def clearCache(self):
		self._values.clear()
		self._valueTimes.clear()
		self._pendingAttributeRequests.clear()

	def setAttributeRequestPending(self, attribute: AttributeT, state: bool = True):
		log.debug(f"Request pending for attribute {attribute!r} set to {state!r}")
		self._pendingAttributeRequests[attribute] = state

	def isAttributeRequestPending(self, attribute: AttributeT) -> bool:
		return self._pendingAttributeRequests[attribute] is True

	def hasNewValueSince(self, attribute: AttributeT, t: float) -> bool:
		return t <= self._valueTimes[attribute]

	def _getDefaultAttributeValue(self, attribute: AttributeT) -> Any:
		handler = self._getRawHandler(attribute)
		log.debug(
			f"Getting default value for attribute {attribute!r} on {self!r} "
			f"using {handler._defaultValueGetter!r}",
		)
		return handler._defaultValueGetter(self._getOwner(), attribute)

	def _invokeAttributeUpdateCallback(self, attribute: AttributeT, value: Any):
		handler = self._getRawHandler(attribute)
		if handler._updateCallback is not None:
			log.debug(f"Calling update callback {handler._updateCallback!r} for attribute {attribute!r}")
			handler._updateCallback(self._getOwner(), attribute, value)

	def getValue(self, attribute: AttributeT, fallBackToDefault: bool = False):
		if fallBackToDefault and attribute not in self._values:
			log.debug(f"No value for attribute {attribute!r} on {self!r}, falling back to default")
			self._values[attribute] = self._getDefaultAttributeValue(attribute)
		return self._values[attribute]

	def clearValue(self, attribute):
		self._values.pop(attribute, None)

	def setValue(self, attribute: AttributeT, value):
		self._values[attribute] = value
		self._valueTimes[attribute] = time.perf_counter()
		self._invokeAttributeUpdateCallback(attribute, value)

	def __call__(self, attribute: AttributeT, value: Any):
		log.debug(f"Getting handler on {self!r} to process attribute {attribute!r}")
		handler = self._getRawHandler(attribute)
		value = handler(self._getOwner(), attribute, value)
		log.debug(f"Handler on {self!r} returned value {value!r} for attribute {attribute!r}")
		self.setAttributeRequestPending(attribute, False)
		if value is IGNORED_VALUE:
			return
		self.setValue(attribute, value)


_UNSET = object()


class PendingValueStore[KeyT, ValueT]:
	"""Thread-safe per-key store for values awaiting application on another thread.

	push stores the newest value for a key and returns True when the store was
	empty, i.e. when the caller should schedule a drain. A value stays visible to
	get until it has been applied, so readers observe the most recent value even
	while application is queued or in progress.
	"""

	_lock: threading.Lock
	_values: dict[KeyT, ValueT]

	def __init__(self):
		self._lock = threading.Lock()
		self._values = {}

	def push(self, key: KeyT, value: ValueT) -> bool:
		with self._lock:
			wasEmpty = not self._values
			self._values[key] = value
			return wasEmpty

	def get(self, key: KeyT, default: Any = None) -> Any:
		with self._lock:
			return self._values.get(key, default)

	def drain(self, apply: Callable[[KeyT, ValueT], None]):
		"""Apply every pending value, including ones pushed while draining.

		Application errors are logged and the value is skipped, so the drain
		always terminates with the store empty of applied (or failed) values.
		"""
		while True:
			with self._lock:
				if not self._values:
					return
				key, value = next(iter(self._values.items()))
			try:
				apply(key, value)
			except Exception:
				log.error(f"Error applying pending value for {key!r}", exc_info=True)
			finally:
				with self._lock:
					if self._values.get(key, _UNSET) == value:
						del self._values[key]


class RemoteProtocolHandler[IoTypeT: IoBase](AutoPropertyObject):
	_dev: IoTypeT
	driverType: DriverType
	_lineReader: LineReader
	_commandHandlerStore: CommandHandlerStore
	_attributeSenderStore: AttributeSenderStore
	_attributeValueProcessor: AttributeValueProcessor
	timeout: float = 1.0
	# The user sits at the client: its announcement names the two computers from that seat.
	# A server only logs the refusal.
	_announcesRefusal: bool = True
	cachePropertiesByDefault = True
	# Stateless, so shared by all handlers.
	_serializer: RdJSONSerializer = RdJSONSerializer()
	_peerVerified: bool = False
	_peerSoftwareText: str | None = None
	_protocolFailed: bool = False
	_firstByteChecked: bool = False
	# Messages sent before the device exists, such as the hello in answer to a XON
	# that arrives while the device is still being opened.
	_pendingWrites: list[bytes] | None = None

	def __new__(cls, *args, **kwargs):
		self = super().__new__(cls, *args, **kwargs)
		self._commandHandlerStore = CommandHandlerStore(self)
		self._attributeSenderStore = AttributeSenderStore(self)
		self._attributeValueProcessor = AttributeValueProcessor(self)
		handlers = inspect.getmembers(cls, predicate=lambda o: isinstance(o, HandlerDecoratorBase))
		for _name, handler in handlers:
			if isinstance(handler, CommandHandler):
				self._commandHandlerStore.register(handler)
			elif isinstance(handler, AttributeSender):
				self._attributeSenderStore.register(handler)
			elif isinstance(handler, AttributeReceiver):
				self._attributeValueProcessor.register(handler)
		return self

	def terminateIo(self):
		# Make sure the device gets closed.
		self._dev.close()

	def __init__(self):
		super().__init__()
		self._lineReader = LineReader(self._serializer)
		self._sendLock = threading.Lock()

	def _resetConnectionState(self):
		"""Forget everything learned from the previous connection on this channel."""
		self._lineReader = LineReader(self._serializer)
		self._peerVerified = False
		self._peerSoftwareText = None
		self._protocolFailed = False
		self._firstByteChecked = False
		self._attributeValueProcessor.clearCache()

	def terminate(self):
		try:
			superTerminate = getattr(super(), "terminate", None)
			if superTerminate:
				superTerminate()
				# We must sleep before closing the  connection as not doing this
				# can leave a remote handler in a bad state where it can not be re-initialized.
				time.sleep(self.timeout / 10)
		finally:
			self.terminateIo()
			self._attributeValueProcessor.clearCache()

	@property
	def peerSoftware(self) -> str | None:
		"""Program and version the peer announced in its protocol_version message."""
		return self._peerSoftwareText

	@staticmethod
	def _ownSoftware() -> str:
		return f"RD Access Orca Mod {addon.version}"[:MAX_SOFTWARE_LENGTH]

	@abstractmethod
	def _disconnectOnProtocolError(self):
		"""Drop this connection the way the concrete handler or driver does on fatal errors."""
		raise NotImplementedError

	def _failProtocol(self, reason: str, incompatible: IncompatiblePeerError | None = None):
		if self._protocolFailed:
			return
		self._protocolFailed = True
		# Never log the payload of an invalid message.
		log.error(f"Protocol error on {self!r}: {reason}")
		if incompatible is not None:
			with _refusalsLock:
				_refusedChannels[self.driverType] = time.monotonic()
			self._reportIncompatiblePeer(incompatible.peerVersion, incompatible.peerSoftware)
		self._disconnectOnProtocolError()

	def _onReceive(self, message: bytes):
		if self._protocolFailed or not message:
			return
		if not self._firstByteChecked:
			self._firstByteChecked = True
			if message[:1] != JSON_OBJECT_START:
				# An earlier protocol starts with a binary frame; do not buffer it.
				self._failProtocol(
					"Connection does not start with a JSON message",
					IncompatiblePeerError("Peer speaks an earlier protocol"),
				)
				return
		objects = self._lineReader.feed(message)
		while not self._protocolFailed:
			try:
				obj = next(objects, None)
			except ProtocolError as e:
				if self._peerVerified:
					self._failProtocol(str(e))
				else:
					# A peer that frames its first message differently speaks an earlier protocol.
					self._failProtocol(str(e), IncompatiblePeerError("Peer speaks an earlier protocol"))
				return
			if obj is None:
				return
			try:
				self._handleObject(obj)
			except IncompatiblePeerError as e:
				self._failProtocol(str(e), e)
			except ProtocolError as e:
				self._failProtocol(str(e))
			except Exception:
				log.error("Error handling incoming message", exc_info=True)

	def _handleObject(self, obj: dict[str, Any]):
		typeValue = obj.pop("type", None)
		if not self._peerVerified and typeValue != RdMessageType.PROTOCOL_VERSION:
			raise IncompatiblePeerError("First message is not protocol_version")
		try:
			messageType = RdMessageType(typeValue)
		except ValueError as e:
			raise ProtocolError("Unknown message type") from e
		self._handleMessage(messageType, obj)

	def _handleMessage(self, messageType: RdMessageType, kwargs: dict[str, Any]):
		log.debug(f"Handling message of type {messageType!r} on {self!r}")
		self._commandHandlerStore(messageType, **kwargs)

	@commandHandler(RdMessageType.ATTRIBUTE_REQUEST)
	def _command_attributeRequest(self, attribute: AttributeT):
		if not isinstance(attribute, str) or not self._attributeSenderStore.isAttributeSupported(attribute):
			raise ProtocolError("Request for an unknown attribute")
		self._attributeSenderStore(attribute)

	@commandHandler(RdMessageType.ATTRIBUTE_VALUE)
	def _command_attributeValue(self, attribute: AttributeT, value: Any):
		if not isinstance(attribute, str) or not self._attributeValueProcessor.isAttributeSupported(
			attribute,
		):
			raise ProtocolError("Value for an unknown attribute")
		try:
			self._attributeValueProcessor(attribute, value)
		except ValueError as e:
			raise ProtocolError("Invalid attribute value") from e

	@commandHandler(RdMessageType.PROTOCOL_VERSION)
	def _command_protocolVersion(
		self,
		version: Any = None,
		channel: Any = None,
		software: Any = None,
		**unknown: Any,
	):
		if self._peerVerified:
			raise ProtocolError("A connection has one protocol_version")
		peerVersion = version if type(version) is int else None
		peerSoftware = software if self._isValidSoftware(software) else None
		if peerVersion != PROTOCOL_VERSION:
			if peerVersion is not None and peerVersion > PROTOCOL_VERSION and peerSoftware is None:
				raise ProtocolError("Hello of a newer protocol version without valid software")
			raise IncompatiblePeerError("Peer speaks another protocol version", peerVersion, peerSoftware)
		# The version comes first: a later one may have fields this one does not know.
		if unknown:
			raise ProtocolError("Hello with an unknown field")
		if channel != CHANNEL_NAMES[self.driverType]:
			raise ProtocolError("Hello names another channel")
		if peerSoftware is None:
			raise ProtocolError("Hello without valid software")
		self._peerSoftwareText = peerSoftware
		self._peerVerified = True

	@staticmethod
	def _isValidSoftware(software: Any) -> bool:
		return (
			isinstance(software, str) and 0 < len(software) <= MAX_SOFTWARE_LENGTH and software.isprintable()
		)

	def _reportIncompatiblePeer(self, peerVersion: int | None, peerSoftware: str | None):
		newer = peerVersion is not None and peerVersion > PROTOCOL_VERSION
		# Translators: Reported when the add-on on the remote computer and the add-on on this computer
		# cannot work together and the add-on on this computer is the older one.
		# {peer} is the name and version of the add-on on the remote computer,
		# {own} is the name and version of the add-on on this computer.
		updateThisComputer = _(
			"Remote session refused: {peer} on the remote computer and {own} on this computer "
			"do not work together. Update the add-on on this computer.",
		)
		# Translators: Reported when the add-on on the remote computer and the add-on on this computer
		# cannot work together and the add-on on the remote computer is the older one.
		# {peer} is the name and version of the add-on on the remote computer,
		# {own} is the name and version of the add-on on this computer.
		updateRemoteComputer = _(
			"Remote session refused: {peer} on the remote computer and {own} on this computer "
			"do not work together. Update the add-on on the remote computer.",
		)
		# Translators: Name used for the add-on on the remote computer
		# when it does not announce its name and version.
		unknownPeer = _("an older add-on")
		own = self._ownSoftware()
		peer = peerSoftware if peerSoftware is not None else unknownPeer
		log.error(
			f"Incompatible peer: protocol version {peerVersion if peerVersion is not None else 'unknown'} "
			f"({peerSoftware or 'unknown software'}), expected {PROTOCOL_VERSION} ({own})",
		)
		if not self._announcesRefusal:
			return
		template = updateThisComputer if newer else updateRemoteComputer
		message = template.format(peer=peer, own=own)
		now = time.monotonic()
		with _refusalsLock:
			if _isRecent(_announcedRefusals, message, now):
				return
			_announcedRefusals[message] = now
		queueHandler.queueFunction(queueHandler.eventQueue, ui.message, message)

	def sendHello(self):
		"""Send the protocol_version message; the first message of every connection."""
		self.sendMessage(
			RdMessageType.PROTOCOL_VERSION,
			version=PROTOCOL_VERSION,
			channel=CHANNEL_NAMES[self.driverType],
			software=self._ownSoftware(),
		)

	@abstractmethod
	def _incoming_setting(self, attribute: AttributeT, value: Any):
		raise NotImplementedError

	def sendMessage(self, messageType: RdMessageType, **payload: Any):
		data = self._serializer.serialize(type=messageType, **payload)
		# IoBase.write reuses a single OVERLAPPED structure per device and byte-mode
		# channels give no message atomicity, so writes from concurrent threads
		# (main thread, IO thread, braille background thread) must be serialized.
		with self._sendLock:
			dev = getattr(self, "_dev", None)
			if dev is None:
				if self._pendingWrites is None:
					self._pendingWrites = []
				self._pendingWrites.append(data)
				return
			dev.write(data)

	def _attachDevice(self, dev: IoTypeT):
		"""Use ``dev`` from now on and send what was sent before it was opened, in order."""
		with self._sendLock:
			self._dev = dev
			pending, self._pendingWrites = self._pendingWrites or [], None
			for data in pending:
				dev.write(data)

	def setRemoteAttribute(self, attribute: AttributeT, value: Any):
		log.debug(f"Setting remote attribute {attribute!r} to value {value!r}")
		self.sendMessage(RdMessageType.ATTRIBUTE_VALUE, attribute=attribute, value=value)

	def requestRemoteAttribute(self, attribute: AttributeT):
		if self._attributeValueProcessor.isAttributeRequestPending(attribute):
			log.debugWarning(f"Not requesting remote attribute {attribute!r}, request already pending")
			return
		log.debug(f"Requesting remote attribute {attribute!r}")
		self._attributeValueProcessor.setAttributeRequestPending(attribute)
		self.sendMessage(RdMessageType.ATTRIBUTE_REQUEST, attribute=attribute)

	def _safeWait(self, predicate: Callable[[], bool], timeout: float | None = None):
		ioThreadRef = getattr(self._dev, "_ioThreadRef", None)
		ioThread = ioThreadRef() if ioThreadRef is not None else None
		if ioThread is not None and threading.current_thread() is ioThread:
			raise RuntimeError("_safeWait may not be called on the device's IO thread")
		if timeout is None:
			timeout = self.timeout
		log.debug(f"Waiting for {predicate!r} during {timeout} seconds")
		while timeout > 0.0:
			if predicate():
				log.debug(f"Waiting for {predicate!r} succeeded, {timeout} seconds remaining")
				return True
			curTime = time.perf_counter()
			res: bool = self._dev.waitForRead(timeout=timeout)
			if res is False:
				log.debug(f"Waiting for read for {predicate!r} failed. Predicate may still be True")
				break
			timeout -= time.perf_counter() - curTime
		return predicate()

	def _getRemoteAttributeValueWithFallback(self, attribute: AttributeT):
		try:
			return self._attributeValueProcessor.getValue(attribute, fallBackToDefault=False)
		except KeyError:
			value = self._attributeValueProcessor._getDefaultAttributeValue(attribute)
			self.requestRemoteAttribute(attribute)
			return value

	def getRemoteAttribute(
		self,
		attribute: AttributeT,
		timeout: float | None = None,
	):
		initialTime = time.perf_counter()
		self.requestRemoteAttribute(attribute=attribute)
		if self._waitForAttributeUpdate(attribute, initialTime, timeout):
			newValue = self._attributeValueProcessor.getValue(attribute, fallBackToDefault=False)
			log.debug(f"Received new value {newValue!r} for remote attribute {attribute!r}")
			return newValue
		raise TimeoutError(f"Wait for remote attribute {attribute} timed out")

	def _waitForAttributeUpdate(
		self,
		attribute: AttributeT,
		initialTime: float | None = None,
		timeout: float | None = None,
	):
		if initialTime is None:
			initialTime = 0.0
		log.debug(f"Waiting for attribute {attribute!r}")
		result = self._safeWait(
			lambda: self._attributeValueProcessor.hasNewValueSince(attribute, initialTime),
			timeout=timeout,
		)
		if result:
			log.debug(f"Waiting for attribute {attribute} succeeded")
		else:
			log.debug(f"Waiting for attribute {attribute} failed")
		return result

	def _queueFunctionOnMainThread(self, func, *args, **kwargs):
		@wraps(func)
		def wrapper(*args, **kwargs):
			log.debug(f"Executing {func!r}({args!r}, {kwargs!r}) on main thread")
			try:
				func(*args, **kwargs)
			except Exception:
				log.debug(
					f"Error executing {func!r}({args!r}, {kwargs!r}) on main thread",
					exc_info=True,
				)

		queueHandler.queueFunction(queueHandler.eventQueue, wrapper, *args, **kwargs)

	@abstractmethod
	def _onReadError(self, error: int) -> bool:
		return False
