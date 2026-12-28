# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""Both ends of the speech channel as the add-on implements them, without NVDA.

The methods of the speech handler (client) and of the remote synthesizer (server) are
taken from their files and run on a protocol handler with a fake device, so that every
message passes the real framing, dispatch and validation. The client speaks through the
real speech adapter into a speech manager that only records.
"""

from __future__ import annotations
import __future__

import ast
import importlib
import importlib.util
import json
import sys
from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

from extensionPoints import Action
from lib import protocol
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

from ._fakes import FakeHandlerBase, helloLine

_ADDON = Path(__file__).resolve().parents[1] / "addon"


def _classFromFile(path: Path, base: type, namespace: dict[str, Any], skip: frozenset[str] = frozenset()):
	"""The class of an add-on file that needs NVDA, with its methods on another base."""
	source = next(
		node for node in ast.parse(path.read_text(encoding="utf-8")).body if isinstance(node, ast.ClassDef)
	)
	methods = [node for node in source.body if isinstance(node, ast.FunctionDef) and node.name not in skip]
	tree = ast.Module(
		body=[
			ast.ClassDef(
				name=source.name,
				bases=[ast.Name(id="Base", ctx=ast.Load())],
				keywords=[],
				body=methods,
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


@dataclass
class Voice:
	displayName: str
	language: str


class Synthesizer:
	name = "test"
	rate = 50
	pitch = 50
	volume = 50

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
		self.state = SimpleNamespace(isPaused=False, beenCanceled=False)
		self.speechQueued = Action()
		self.speechCanceled = Action()
		self.synthChanged = Action()
		self.profileSwitch = Action()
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
		)
		wx = SimpleNamespace(CallAfter=lambda func, *args: self.mainThread.append(lambda: func(*args)))
		speech = SimpleNamespace(
			speech=SimpleNamespace(
				_manager=manager,
				_speechState=self.state,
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
			pre_configProfileSwitch=self.profileSwitch,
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

		class Base(_Peer):
			mainThread = self.mainThread

			def __init__(self, _ioThread, _pipeName):
				super().__init__(verified=False)

		self.handlerType = _classFromFile(
			_ADDON / "globalPlugins/rdAccess/handlers/remoteSpeechHandler.py",
			Base,
			{
				"os": importlib.import_module("os"),
				"typing": importlib.import_module("typing"),
				"characterProcessing": SimpleNamespace(
					SymbolLevel=levels,
					processSpeechSymbol=lambda _language, symbol: f"symbol {symbol}",
				),
				"config": self.config,
				"globalVars": SimpleNamespace(appDir="nvda"),
				"keyLabels": SimpleNamespace(localizedKeyLabels={"control": "ctrl"}),
				"languageHandler": SimpleNamespace(normalizeLanguage=lambda language: language),
				"nvwave": SimpleNamespace(
					playWaveFile=lambda path, **_kwargs: side.sounds.append(Path(path).as_posix()),
				),
				"speech": speech,
				"EndUtteranceCommand": EndUtteranceCommand,
				"synthDriverHandler": synthDriverHandler,
				"tones": SimpleNamespace(beep=lambda *args: side.tones.append(args)),
				"wx": wx,
				"log": log,
				"configuration": SimpleNamespace(
					getDriverSettingsManagement=lambda: self.settingsPermitted,
					getIncomingSpeechPitchChange=lambda **_kwargs: self.pitchRaise,
				),
				"protocol": protocol,
				"speechAdapter": self.adapterModule,
				"speechClient": speechClient,
				"speechText": speechText,
				"speechMessages": protocol.speechMessages,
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

	def connect(self):
		"""A handler after the hellos, and the ``output`` it began with."""
		handler = self.handlerType(None, "pipe")
		handler._onReceive(helloLine())
		self.settle()
		return handler, handler.sent()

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


class HostSide:
	"""The remote synthesizer with NVDA's notifications as a record."""

	def __init__(self):
		self.mainThread: list = []
		self.reports: list[str] = []
		self.localTones: list[tuple] = []
		indexReached = Action()
		doneSpeaking = Action()
		disconnected = Action()
		indexReached.register(self._onIndex)
		doneSpeaking.register(self._onDone)
		disconnected.register(self._onDisconnect)
		log = SimpleNamespace(
			warning=lambda *_args, **_kwargs: None,
			error=lambda *_args, **_kwargs: None,
			debugWarning=lambda *_args, **_kwargs: None,
		)

		class Base(_Peer):
			mainThread = self.mainThread
			synthRemoteDisconnected = disconnected

			def _startConnection(self):
				self._resetConnectionState()

			def _handleRemoteDriverChange(self):
				pass

		driverType = _classFromFile(
			_ADDON / "synthDrivers/remote.py",
			Base,
			{
				"os": importlib.import_module("os"),
				"time": importlib.import_module("time"),
				"typing": importlib.import_module("typing"),
				"globalVars": SimpleNamespace(appDir="/nvda"),
				"speech": SimpleNamespace(cancelSpeech=lambda: self.reports.append("stopped")),
				"synthDriverHandler": SimpleNamespace(
					synthIndexReached=indexReached,
					synthDoneSpeaking=doneSpeaking,
					changeVoice=lambda _synth, _voice: None,
				),
				"getLanguage": lambda: "en_US",
				"log": log,
				"protocol": protocol,
				"speechHost": speechHost,
				"speechMessages": protocol.speechMessages,
			},
			skip=frozenset(
				{"__init__", "initSettings", "terminate", "_watchClient", "_get_availableFallbacksynths"},
			),
		)
		self.driver = driverType(verified=False)
		self.driver._output = None
		self.driver._utterances = speechHost.SentUtterances()
		self.driver._clientWatch = speechHost.ClientWatch()
		self.driver._abandoning = False

	def _onIndex(self, synth, index):
		self.reports.append(f"mark {index}")

	def _onDone(self, synth):
		self.reports.append("end")

	def _onDisconnect(self, synth):
		self.reports.append("disconnected")

	def connect(self, features: tuple[str, ...] = ("tone", "sound"), languages: tuple[str, ...] = ("en-US",)):
		self.driver._startConnection()
		self.driver._onReceive(helloLine())
		self.receive(
			{"type": "output", "languages": list(languages), "voices": [], "features": list(features)},
		)
		self.driver.sent()

	def receive(self, message: dict[str, Any]):
		self.driver._onReceive(json.dumps(message).encode("utf-8") + b"\n")
		self.settle()

	def settle(self):
		while self.mainThread:
			self.mainThread.pop(0)()

	def reported(self) -> list[str]:
		"""What NVDA was told since the last call."""
		reports, self.reports[:] = list(self.reports), []
		return reports
