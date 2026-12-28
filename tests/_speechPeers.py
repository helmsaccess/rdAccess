# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""Both ends of the speech channel as the add-on implements them, without NVDA.

The classes of the speech handler (client) and of the remote synthesizer (server), and
the classes they build on for every channel, are taken from their files and run on a
fake device, so that every message passes the real framing, dispatch and validation.
The client speaks through the real speech adapter into a speech manager that only
records. What stands for a module of NVDA offers only names that the oldest supported
NVDA release has.
"""

from __future__ import annotations
import __future__

import ast
import importlib
import importlib.util
import json
import sys
import threading
from abc import abstractmethod
from collections import OrderedDict
from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import queueHandler as nvdaQueueHandler
import synthDriverHandler as nvdaSynthDriverHandler
from autoSettingsUtils.driverSetting import BooleanDriverSetting, DriverSetting, NumericDriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from baseObject import AutoPropertyObject
from extensionPoints import AccumulatingDecider, Action
from lib import configuration, protocol
from lib.protocol import speechClient, speechHost, speechText
from speech.commands import (
	BreakCommand,
	CharacterModeCommand,
	EndUtteranceCommand,
	IndexCommand,
	LangChangeCommand,
	PitchCommand,
	RateCommand,
	VolumeCommand,
)
from synthDriverHandler import VoiceInfo

from ._fakes import FakeHandlerBase, FakeIo, helloLine, jsonLine

_ADDON = Path(__file__).resolve().parents[1] / "addon"


def _classFromFile(
	path: Path,
	base: type,
	namespace: dict[str, Any],
	skip: frozenset[str] = frozenset(),
	name: str | None = None,
):
	"""A class of an add-on file that needs NVDA, on another base.

	The methods and values of the class are taken, and the values the file sets before it.

	:param name: The class to take; the first one of the file by default.
	"""
	module = ast.parse(path.read_text(encoding="utf-8"))
	source = next(
		node for node in module.body if isinstance(node, ast.ClassDef) and name in (None, node.name)
	)

	def isValue(node: ast.stmt) -> bool:
		if isinstance(node, ast.Assign):
			return not any(getattr(target, "id", None) in skip for target in node.targets)
		return isinstance(node, ast.AnnAssign) and node.value is not None and node.target.id not in skip

	constants = [node for node in module.body if node.lineno < source.lineno and isValue(node)]
	body = [
		node
		for node in source.body
		if (isinstance(node, ast.FunctionDef) and node.name not in skip) or isValue(node)
	]
	tree = ast.Module(
		body=[
			*constants,
			ast.ClassDef(
				name=source.name,
				bases=[ast.Name(id="Base", ctx=ast.Load())],
				keywords=[],
				body=body,
				decorator_list=[],
			),
		],
		type_ignores=[],
	)
	namespace = {**namespace, "Base": base}
	# The files evaluate their annotations in NVDA; here they name what is not there.
	flags = __future__.annotations.compiler_flag
	exec(compile(ast.fix_missing_locations(tree), str(path), "exec", flags=flags), namespace)  # noqa: S102
	return namespace[source.name]


class _Peer(FakeHandlerBase):
	"""A protocol handler whose work for the main thread waits in ``mainThread``."""

	mainThread: list

	def _queueFunctionOnMainThread(self, func, *args, _immediate=False, **kwargs):
		self.mainThread.append(lambda: func(*args, **kwargs))

	def sent(self) -> list[dict[str, Any]]:
		"""The messages written since the last call."""
		lines, self._dev.writes[:] = list(self._dev.writes), []
		return [json.loads(line) for line in lines]


def remoteHandlerType(mainThread: list, namespace: dict[str, Any]) -> type:
	"""The handler class both channels of a client build on, with a fake pipe.

	:param mainThread: Receives what the handler queues for NVDA's main thread.
	:param namespace: What the file takes from NVDA: ``api``, ``configuration``, ``globalVars``,
		``log``, ``nvwave``, ``speech``, ``ui`` and ``wx``.
	"""

	class Base(_Peer):
		def __init__(self):
			super().__init__(verified=False)
			self._dev.pipeProcessId = self._dev.pipeParentProcessId = 1
			self.decide_remoteDisconnect.register(self._disconnected)

		def _disconnected(self, handler, error):
			# The add-on ends the handler of a pipe that broke.
			self.disconnects += 1
			return True

		def initIo(self, _ioThread, _pipeName):
			pass

	Base.mainThread = mainThread
	return _classFromFile(
		_ADDON / "globalPlugins/rdAccess/handlers/_remoteHandler.py",
		Base,
		{
			"os": importlib.import_module("os"),
			"typing": importlib.import_module("typing"),
			"abstractmethod": abstractmethod,
			"AccumulatingDecider": AccumulatingDecider,
			"Driver": object,
			"_": str,
			"pgettext": lambda _context, text: text,
			"nvdaCompat": SimpleNamespace(CAPS_LOCK_SYNC_SUPPORTED=True),
			"protocol": protocol,
			**namespace,
		},
		skip=frozenset({"initIo"}),
	)


def remoteDriverType(side: Any, nvdaDriver: type, log: Any) -> type:
	"""The driver class both channels of a server build on, with a fake virtual channel.

	:param side: Gets the channel as ``channel`` and what feeds the driver as ``receiveBytes``;
		its ``waitForClient`` is called while the driver waits, ``mainThread`` receives what
		the driver queues for NVDA's main thread, ``sinceInput`` is the time since the last input.
	:param nvdaDriver: What the driver inherits from NVDA.
	"""

	class Channel(FakeIo):
		"""The virtual channel: the XON comes while it is opened."""

		def __init__(self, _port, onReceive, onReadError):
			super().__init__()
			side.channel = self
			side.receiveBytes = onReceive
			onReceive(bytes([protocol.MSG_XON]))

		def waitForRead(self, timeout: float) -> bool:
			return side.waitForClient()

	class Base(_Peer, nvdaDriver):
		mainThread = side.mainThread

		def __init__(self):
			protocol.RemoteProtocolHandler.__init__(self)
			self.disconnects = 0

		def _getTryPorts(self, port):
			yield None, None, port, None

	accessor: dict[str, Any] = {"__name__": "lib.driver.settingsAccessor", "__package__": "lib.driver"}
	path = _ADDON / "lib/driver/settingsAccessor.py"
	exec(compile(path.read_text(encoding="utf-8"), str(path), "exec"), accessor)  # noqa: S102
	return _classFromFile(
		_ADDON / "lib/driver/__init__.py",
		Base,
		{
			"log": log,
			"protocol": protocol,
			"DriverSetting": DriverSetting,
			"abstractmethod": abstractmethod,
			"AutoPropertyObject": AutoPropertyObject,
			"SettingsAccessorBase": accessor["SettingsAccessorBase"],
			# Past the time after connecting in which the session counts as just used.
			"inputTime": SimpleNamespace(
				getTickCount=lambda: 10000, getTimeSinceInput=lambda: side.sinceInput
			),
			"winUser": SimpleNamespace(VK_CAPITAL=20, getKeyState=lambda _key: 0),
			"wtsVirtualChannel": SimpleNamespace(WTSVirtualChannel=Channel),
		},
		skip=frozenset({"check", "_getAutoPorts", "_getTryPorts"}),
		name="RemoteDriver",
	)


def Voice(displayName: str, language: str) -> VoiceInfo:
	"""A voice as a synthesizer of NVDA lists it."""
	return VoiceInfo(displayName.lower(), displayName, language)


class Synthesizer:
	name = "test"
	rate = 50
	pitch = 50
	volume = 50
	rateBoost = False

	def __init__(self):
		self.supportedCommands = {
			IndexCommand,
			LangChangeCommand,
			CharacterModeCommand,
			BreakCommand,
			RateCommand,
			PitchCommand,
			VolumeCommand,
		}
		self.supportedSettings = [
			DriverSetting("voice", "&Voice", availableInSettingsRing=True, displayName="Voice"),
			NumericDriverSetting("rate", "&Rate", availableInSettingsRing=True, displayName="Rate"),
			BooleanDriverSetting("rateBoost", "Rate boos&t", defaultVal=False, displayName="Rate boost"),
			NumericDriverSetting("pitch", "&Pitch", availableInSettingsRing=True, displayName="Pitch"),
			NumericDriverSetting("volume", "V&olume", availableInSettingsRing=True, displayName="Volume"),
		]
		self.availableVoices = OrderedDict(anna=Voice("Anna", "de_DE"), tom=Voice("Tom", "en_US"))
		self.voice = "tom"
		self.saved: list[str] = []

	def saveSettings(self):
		self.saved.append(self.voice)


class ClientSide:
	"""The speech handler with NVDA's speech as a record of what was handed to the synthesizer."""

	def __init__(self):
		self.mainThread: list = []
		self.timers: list = []
		self.orders: list[list] = []
		self.voices: list[str] = []
		self.current: list | None = None
		self.silenced = 0
		self.tones: list[tuple] = []
		self.sounds: list[str] = []
		self.synth = Synthesizer()
		self.language = "en_US"
		self.settingsPermitted = True
		self.pitchRaise = 0
		# The process NVDA's focus is in; 1 is the remote desktop client.
		self.focusProcess = 0
		self.state = SimpleNamespace(isPaused=False, beenCanceled=False)
		self.speechQueued = Action()
		self.speechCanceled = Action()
		self.synthChanged = Action()
		self.configSave = Action()

		def speak(sequence, priority):
			self.speechQueued.notify(speechSequence=sequence, priority=priority)
			self.orders.append(sequence)
			self.voices.append(self.synth.voice)
			self.current = sequence

		def cancel():
			self.silenced += 1
			self.current = None

		def pause(switch):
			if switch:
				self.silenced += 1
			self.state.isPaused = switch

		def queueFunction(_queue, func, *args, _immediate=False, **kwargs):
			self.mainThread.append(lambda: func(*args, **kwargs))

		def callLater(_delay, callback):
			timer = SimpleNamespace(callback=callback, stopped=False)
			timer.Stop = lambda: setattr(timer, "stopped", True)
			self.timers.append(timer)
			return timer

		manager = SimpleNamespace(
			_hasNoMoreSpeech=lambda: self.current is None,
			_synthStillSpeaking=lambda: self.current is not None,
			speak=speak,
			cancel=cancel,
		)
		log = SimpleNamespace(
			DEBUG=10,
			isEnabledFor=lambda _level: False,
			debug=lambda *_args, **_kwargs: None,
			warning=lambda *_args, **_kwargs: None,
			error=lambda *_args, **_kwargs: None,
		)
		wx = SimpleNamespace(CallAfter=lambda func, *args: self.mainThread.append(lambda: func(*args)))
		speech = SimpleNamespace(
			speech=SimpleNamespace(
				_manager=manager,
				_speechState=self.state,
				Spri=SimpleNamespace(NEXT=1),
				CHUNK_SEPARATOR="",
				_getSpellingSpeechWithoutCharMode=self._spell,
				_getSpellingSpeechAddCharMode=lambda sequence: [
					CharacterModeCommand(True),
					*sequence,
					CharacterModeCommand(False),
				],
			),
			pauseSpeech=pause,
			getCurrentLanguage=lambda: self.language,
			processText=lambda _language, text, level: f"{text}<{level.name.lower()}>",
		)
		synthDriverHandler = SimpleNamespace(
			getSynth=lambda: self.synth,
			synthChanged=self.synthChanged,
			synthIndexReached=Action(),
			synthDoneSpeaking=Action(),
		)
		self.config = SimpleNamespace(
			conf={"speech": {"autoLanguageSwitching": True, "test": {"useSpellingFunctionality": True}}},
			pre_configSave=self.configSave,
		)
		modules = {
			"config": self.config,
			"core": SimpleNamespace(callLater=callLater, requestPump=lambda **_kwargs: None),
			"queueHandler": SimpleNamespace(eventQueue=self.mainThread, queueFunction=queueFunction),
			"speech": speech,
			"speech.extensions": SimpleNamespace(
				pre_speechQueued=self.speechQueued,
				speechCanceled=self.speechCanceled,
			),
			"speech.priorities": SimpleNamespace(Spri=SimpleNamespace(NORMAL=0)),
			"speech.types": SimpleNamespace(SpeechSequence=list),
			"synthDriverHandler": synthDriverHandler,
			"wx": wx,
			"logHandler": SimpleNamespace(log=log),
		}
		spec = importlib.util.spec_from_file_location(
			"lib._speechAdapterOfPeer",
			_ADDON / "lib/speechAdapter.py",
		)
		assert spec is not None and spec.loader is not None
		self.adapterModule = importlib.util.module_from_spec(spec)
		# Load the real protocol modules before the adapter sees the stand-ins.
		importlib.import_module("lib.protocol.speech")
		with patch.dict(sys.modules, modules):
			spec.loader.exec_module(self.adapterModule)
		levels = SimpleNamespace(
			**{name: SimpleNamespace(name=name) for name in ("NONE", "SOME", "MOST", "ALL")},
		)
		side = self
		self.notifications = configuration.ConnectionNotifications.OFF

		def message(text, **_kwargs):
			# What NVDA says itself takes the same way to the synthesizer.
			manager.speak([text], 0)

		settings = SimpleNamespace(
			ConnectionNotifications=configuration.ConnectionNotifications,
			getConnectionNotifications=lambda: self.notifications,
			getDriverSettingsManagement=lambda: self.settingsPermitted,
			getIncomingSpeechPitchChange=lambda **_kwargs: self.pitchRaise,
			getSynchronizeCapsLock=lambda: False,
		)
		common = {
			"os": importlib.import_module("os"),
			"typing": importlib.import_module("typing"),
			"config": self.config,
			"globalVars": SimpleNamespace(appDir="nvda"),
			"nvwave": SimpleNamespace(
				playWaveFile=lambda path, **_kwargs: side.sounds.append(Path(path).as_posix()),
			),
			"speech": speech,
			"wx": wx,
			"log": log,
			"configuration": settings,
			"protocol": protocol,
		}
		remoteHandler = remoteHandlerType(
			self.mainThread,
			{
				**common,
				"api": SimpleNamespace(getFocusObject=lambda: SimpleNamespace(processID=self.focusProcess)),
				"ui": SimpleNamespace(message=message),
			},
		)
		self.handlerType = _classFromFile(
			_ADDON / "globalPlugins/rdAccess/handlers/remoteSpeechHandler.py",
			remoteHandler,
			{
				**common,
				"characterProcessing": SimpleNamespace(
					SymbolLevel=levels,
					processSpeechSymbol=lambda _language, symbol: f"symbol {symbol}",
				),
				"keyLabels": SimpleNamespace(localizedKeyLabels={"control": "ctrl"}),
				"languageHandler": SimpleNamespace(normalizeLanguage=lambda language: language),
				"EndUtteranceCommand": EndUtteranceCommand,
				"synthDriverHandler": synthDriverHandler,
				"tones": SimpleNamespace(beep=lambda *args: side.tones.append(args)),
				"speechAdapter": self.adapterModule,
				"speechClient": speechClient,
				"speechText": speechText,
			},
		)

	@staticmethod
	def _spell(text, _language, **settings):
		for char in text:
			if settings["beepForCapitals"] and char.isupper():
				yield "<beep>"
			yield ("cap " if settings["sayCapForCapitals"] and char.isupper() else "") + char
			# As NVDA before 2026.2 always does.
			yield EndUtteranceCommand()

	def open(self):
		"""A handler as the add-on makes it for a pipe that appeared."""
		handler = self.handlerType(None, "pipe")
		handler.event_gainFocus(None)
		return handler

	def connect(self):
		"""A handler after the hellos, and the ``output`` it began with."""
		handler = self.open()
		handler._onReceive(helloLine())
		self.settle()
		hello, *sent = handler.sent()
		assert hello["type"] == "protocol_version"
		return handler, sent

	def settle(self):
		"""Everything the main thread still has to do, and one turn of the retry timer."""
		for _turn in range(2):
			while self.mainThread:
				self.mainThread.pop(0)()
			timers, self.timers[:] = list(self.timers), []
			for timer in timers:
				if not timer.stopped:
					timer.callback()
		while self.mainThread:
			self.mainThread.pop(0)()

	def close(self):
		self.adapterModule.closeSharedAdapter()

	@staticmethod
	def text(order: list) -> str:
		return "".join(item for item in order if isinstance(item, str))

	def reach(self, mark: int):
		"""NVDA's speech manager reaches a mark of the current order; 0 is its end."""
		assert self.current is not None
		order = self.current
		if mark == 0:
			self.current = None
		next(item for item in order if getattr(item, "index", None) == mark and hasattr(item, "run")).run()
		self.settle()

	def cancelledLocally(self):
		"""The user or NVDA itself silences the speech."""
		self.current = None
		self.speechCanceled.notify()
		self.settle()


class NvdaSynthDriver:
	"""What the remote synthesizer inherits from NVDA's own driver classes, as far as it is used."""

	name = "remote"
	supportedCommands: frozenset = frozenset()

	def isSupported(self, settingId: str) -> bool:
		return any(setting.id == settingId for setting in self.supportedSettings)

	def _initSpecificSettings(self, instance, settings):
		for setting in settings:
			if not hasattr(instance, setting.id):
				setattr(instance, setting.id, setting.defaultVal)

	def _get_availableVoices(self):
		return self._availableVoices

	def _get_voice(self):
		raise NotImplementedError

	def _set_voice(self, value):
		pass

	def _set_language(self, language):
		raise NotImplementedError

	def _get_rate(self):
		return 0

	def _set_rate(self, value):
		pass

	def _get_pitch(self):
		return 0

	def _set_pitch(self, value):
		pass

	def _get_volume(self):
		return 0

	def _set_volume(self, value):
		pass

	def speak(self, speechSequence):
		raise NotImplementedError

	def cancel(self):
		pass

	def pause(self, switch):
		pass


class HostSide:
	"""The remote synthesizer with NVDA's notifications as a record.

	:param client: Called while the driver waits for its client: brings what the client
		sends and tells whether anything came. Without it a client that says hello and
		names an output with nothing but text.
	"""

	def __init__(self, client: Callable[[HostSide], bool] | None = None):
		self.mainThread: list = []
		self.reports: list[str] = []
		self.localTones: list[tuple] = []
		# What NVDA read from the driver when its voice changed.
		self.voiceNames: list[str] = []
		self.ringValues: list = []
		self.driver: Any = None
		# NVDA's speech manager listens to these.
		indexReached = nvdaSynthDriverHandler.synthIndexReached
		doneSpeaking = nvdaSynthDriverHandler.synthDoneSpeaking
		indexReached.register(self._onIndex)
		doneSpeaking.register(self._onDone)
		log = SimpleNamespace(
			debug=lambda *_args, **_kwargs: None,
			warning=lambda *_args, **_kwargs: None,
			error=lambda *_args, **_kwargs: None,
			debugWarning=lambda *_args, **_kwargs: None,
		)

		def changeVoice(synth, _voice):
			# NVDA loads the dictionary of the voice and fills the settings ring.
			if synth.isSupported("voice"):
				self.voiceNames.append(synth.availableVoices[synth.voice].displayName)
			self.ringValues = [
				getattr(synth, setting.id)
				for setting in synth.supportedSettings
				if setting.availableInSettingsRing
			]

		synthDriverHandler = SimpleNamespace(
			synthIndexReached=indexReached,
			synthDoneSpeaking=doneSpeaking,
			changeVoice=changeVoice,
			getSynthList=list,
			VoiceInfo=VoiceInfo,
		)
		common = {
			"log": log,
			"protocol": protocol,
			"DriverSetting": DriverSetting,
		}
		self.sinceInput = 0
		remoteDriver = remoteDriverType(self, NvdaSynthDriver, log)
		driverType = _classFromFile(
			_ADDON / "synthDrivers/remote.py",
			remoteDriver,
			{
				**common,
				"os": importlib.import_module("os"),
				"time": importlib.import_module("time"),
				"typing": importlib.import_module("typing"),
				"threading": SimpleNamespace(
					Event=threading.Event,
					# The watch is run by the test, one turn at a time.
					Thread=lambda **_kwargs: SimpleNamespace(start=lambda: None),
				),
				"OrderedDict": OrderedDict,
				"Action": Action,
				"StringParameterInfo": StringParameterInfo,
				"AUTOMATIC_PORT": ("auto", "Automatic"),
				"_": str,
				"globalVars": SimpleNamespace(appDir="/nvda"),
				"nvwave": SimpleNamespace(decide_playWaveFile=Action()),
				"tones": SimpleNamespace(decide_beep=Action()),
				"speech": SimpleNamespace(cancelSpeech=lambda: self.reports.append("stopped")),
				"synthDriverHandler": synthDriverHandler,
				"getLanguage": lambda: "en_US",
				"speechHost": speechHost,
			},
		)

		class Driver(driverType):
			def _disconnectOnProtocolError(self):
				self.disconnects += 1
				super()._disconnectOnProtocolError()

		Driver.synthRemoteDisconnected.register(self._onDisconnect)
		self._client = client or self._plainClient
		self.driver = Driver()
		self.driver.initSettings()
		self.driver.sent()

	def _plainClient(self, _side: HostSide) -> bool:
		self.receiveBytes(helloLine())
		self.receiveBytes(jsonLine("output", languages=["en-US"], voices=[], features=[]))
		return True

	def waitForClient(self) -> bool:
		return self._client(self)

	def _onIndex(self, synth, index):
		if synth is self.driver:
			self.reports.append(f"mark {index}")

	def _onDone(self, synth):
		if synth is self.driver:
			self.reports.append("end")

	def _onDisconnect(self, synth):
		if synth is self.driver:
			self.reports.append("disconnected")

	def connect(self, features: tuple[str, ...] = ("tone", "sound"), languages: tuple[str, ...] = ("en-US",)):
		"""Another client on the channel, which names this output."""
		self.driver._onReceive(bytes([protocol.MSG_XON]))
		self.driver._onReceive(helloLine())
		self.receive(
			{"type": "output", "languages": list(languages), "voices": [], "features": list(features)},
		)
		self.driver.sent()
		self.reported()

	def receive(self, message: dict[str, Any]):
		self.driver._onReceive(json.dumps(message).encode("utf-8") + b"\n")
		self.settle()

	def watch(self):
		"""One turn of the thread that asks the client for a sign of life."""
		turns = iter((False, True))
		self.driver._watchStopped = SimpleNamespace(wait=lambda _seconds: next(turns), set=lambda: None)
		self.driver._watchClient()

	def settle(self):
		while self.mainThread:
			self.mainThread.pop(0)()

	def reported(self) -> list[str]:
		"""What NVDA was told since the last call."""
		reports, self.reports[:] = list(self.reports), []
		return reports


class BothEnds:
	"""An NVDA as client and an NVDA as server of one speech connection.

	The lines one end writes are the lines the other end reads. ``wire`` lists them
	with ``client`` or ``server`` for the end that wrote them.
	"""

	def __init__(self, settingsPermitted: bool = False):
		self.wire: list[tuple[str, dict[str, Any]]] = []
		self.client = ClientSide()
		self.client.settingsPermitted = settingsPermitted
		self.client.notifications = configuration.ConnectionNotifications.MESSAGES
		# The pipe appears and the add-on of the client makes its handler,
		# then the driver of the server is loaded and waits for the client.
		self.handler = self.client.open()
		self.host = HostSide(client=self._exchange)
		self.driver = self.host.driver
		self.run()

	def _exchange(self, host: HostSide) -> bool:
		"""What each end wrote reaches the other; whether there was anything."""
		self.client.settle()
		moved = False
		for name, writes, receive in (
			("client", self.handler._dev.writes, host.receiveBytes),
			("server", host.channel.writes, self.handler._onReceive),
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
			self.host.settle()
			nvdaQueueHandler.pumpAll()
			if (
				not self._exchange(self.host)
				and not self.host.mainThread
				and not nvdaQueueHandler.queuedFunctions
			):
				return

	def sent(self) -> list[tuple[str, dict[str, Any]]]:
		"""The lines since the last call."""
		wire, self.wire[:] = list(self.wire), []
		return wire

	def close(self):
		self.client.close()
