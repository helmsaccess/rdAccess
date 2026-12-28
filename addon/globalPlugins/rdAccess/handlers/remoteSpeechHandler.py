# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import os.path
import typing

import characterProcessing
import config
import globalVars
import keyLabels
import languageHandler
import nvwave
import speech
import synthDriverHandler
import tones
import wx
from hwIo.ioThread import IoThread
from logHandler import log
from speech.commands import EndUtteranceCommand
from speech.types import SpeechSequence

from ._remoteHandler import RemoteHandler

if typing.TYPE_CHECKING:
	from ....lib import configuration, protocol, speechAdapter
	from ....lib.protocol import speechClient, speechText
else:
	import addonHandler

	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	configuration = addon.loadModule("lib.configuration")
	speechText = addon.loadModule("lib.protocol.speechText")
	speechClient = addon.loadModule("lib.protocol.speechClient")
	protocol = addon.loadModule("lib.protocol")
	speechAdapter = addon.loadModule("lib.speechAdapter")

speechMessages = protocol.speechMessages


class RemoteSpeechHandler(RemoteHandler[synthDriverHandler.SynthDriver]):
	driverType = protocol.DriverType.SPEECH

	def __init__(self, ioThread: IoThread, pipeName: str):
		self._sessionReady = False
		self._speechTerminated = False
		self._output: speechMessages.Output | None = None
		self._utterances = speechClient.OpenUtterances(self._sendSpeechMessage)
		super().__init__(ioThread, pipeName)
		synthDriverHandler.synthChanged.register(self._handleDriverChanged)
		# The inherited connection notifications are already queued with wx.CallAfter.
		# Then cross NVDA's FIFO event queue before telling the server that it may speak.
		wx.CallAfter(self._queueFunctionOnMainThread, self._markSessionReady)

	def _queueFunctionOnMainThread(
		self,
		func: typing.Callable[..., object],
		*args: object,
		**kwargs: object,
	) -> None:
		def whileConnected(*callArgs: object, **callKwargs: object) -> None:
			# Closing a pipe does not remove callbacks already in NVDA's queue.
			# An old peer must not speak, cancel, pause or change the new peer's settings.
			if not self._speechTerminated:
				func(*callArgs, **callKwargs)

		super()._queueFunctionOnMainThread(whileConnected, *args, **kwargs)

	def _markSessionReady(self):
		self._sessionReady = True
		self._refreshOutput()

	def _refreshOutput(self, synth: synthDriverHandler.SynthDriver | None = None):
		"""Tell the server what this computer can speak, if that is new. Runs on the main thread."""
		if not self._sessionReady or self._speechTerminated:
			return
		output = speechClient.describeOutput(
			synth or self._driver,
			speech.getCurrentLanguage(),
			config.conf["speech"]["autoLanguageSwitching"],  # type: ignore
			# A voice of the server changes the driver for a moment, which needs the permission.
			configuration.getDriverSettingsManagement(),
		)
		if output != self._output:
			self._output = output
			self._sendSpeechMessage(output)

	def _sendSpeechMessage(self, message: speechMessages.ClientMessage):
		if self._speechTerminated:
			return
		messageType, fields = speechMessages.messageFields(message)
		try:
			self.sendMessage(messageType, **fields)
		except OSError:
			log.warning("Error sending speech message", exc_info=True)

	def terminate(self):
		self._speechTerminated = True
		self._sessionReady = False
		synthDriverHandler.synthChanged.unregister(self._handleDriverChanged)
		# Broken-pipe termination may originate on the I/O thread. Cleanup must
		# bypass the closed-handler queue guard and run on NVDA's main thread.
		wx.CallAfter(speechAdapter.retireSharedOwner, self)
		super().terminate()

	def _get__driver(self):
		synth = synthDriverHandler.getSynth()
		assert synth is not None
		return synth

	def _handleMessage(self, messageType: protocol.RdMessageType, kwargs: dict[str, typing.Any]):
		if messageType in protocol.ATTRIBUTE_MESSAGES and not protocol.isSpeechAttribute(
			kwargs.get("attribute"),
		):
			raise protocol.ProtocolError("Attribute that the speech channel does not have")
		super()._handleMessage(messageType, kwargs)

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _command_speak(self, **fields: object):
		message = speechMessages.parseHostMessage(protocol.RdMessageType.SPEAK, fields)
		assert isinstance(message, speechMessages.Speak)
		self._utterances.open(message.utterance)
		self._queueFunctionOnMainThread(self._speak, message, _immediate=True)

	def _speak(self, message: speechMessages.Speak):
		utterance = message.utterance
		if not self._utterances.isOpen(utterance):
			# Cancelled before its turn on the main thread came.
			return
		try:
			speechAdapter.getSharedAdapter().submit(
				self,
				lambda: self._prepare(message),
				lambda mark: self._utterances.progress(utterance, mark),
				lambda cancelled: self._utterances.done(utterance, cancelled),
			)
		except Exception:
			# The server waits for the end of every utterance, whatever kept it from being spoken.
			log.error("Remote utterance could not be handed to NVDA's speech", exc_info=True)
			self._utterances.done(utterance, True)

	def _prepare(self, message: speechMessages.Speak) -> tuple[SpeechSequence, str | None]:
		if self._speechTerminated:
			raise RuntimeError("Remote speech connection is closed")
		self._refreshOutput()
		output = self._output
		assert output is not None
		language = speech.getCurrentLanguage()
		local = speechClient.LocalSpeech(
			synth=self._driver,
			languages=output.languages,
			defaultLanguage=languageHandler.normalizeLanguage(language) or language,
			pitchRaise=configuration.getIncomingSpeechPitchChange(fromCache=True),
			processText=self._processText,
			spell=self._spell,
			keyName=self._keyName,
		)
		voice = speechClient.chooseVoice(message, output)
		if log.isEnabledFor(log.DEBUG):
			unused = ", voice of the server not used" if message.voice is not None and voice is None else ""
			log.debug(
				f"Remote utterance {message.utterance}: language {message.language}, "
				f"voice {voice or 'local'}{unused}, {message.by}",
			)
		return speechClient.buildSequence(message, local), voice

	@staticmethod
	def _processText(language: str, text: str, punctuation: str) -> str:
		level = getattr(characterProcessing.SymbolLevel, punctuation.upper())
		return speech.processText(language, text, level) + speech.speech.CHUNK_SEPARATOR

	def _spell(self, text: str, language: str, capitals: str | None) -> SpeechSequence:
		# The public function reads NVDA's own settings for capitals; here the server decides.
		sequence = speech.speech._getSpellingSpeechWithoutCharMode(
			text,
			language,
			useCharacterDescriptions=False,
			sayCapForCapitals=capitals == "spell",
			capPitchChange=0,
			beepForCapitals=capitals == "icon",
		)
		if config.conf["speech"][self._driver.name]["useSpellingFunctionality"]:  # type: ignore
			sequence = speech.speech._getSpellingSpeechAddCharMode(sequence)
		# NVDA ends an utterance after each character; here the characters are part of one.
		return [
			item + speech.speech.CHUNK_SEPARATOR if isinstance(item, str) else item
			for item in sequence
			if not isinstance(item, EndUtteranceCommand)
		]

	@staticmethod
	def _keyName(text: str, language: str) -> str:
		labels = []
		for part in speechText.keyParts(text):
			if len(part) == 1:
				labels.append(characterProcessing.processSpeechSymbol(language, part))
			else:
				labels.append(keyLabels.localizedKeyLabels.get(part, part))
		return " ".join(labels) + speech.speech.CHUNK_SEPARATOR

	@protocol.commandHandler(protocol.RdMessageType.CANCEL)
	def _command_cancel(self, **fields: object):
		speechMessages.parseHostMessage(protocol.RdMessageType.CANCEL, fields)
		# The answer does not wait for the main thread or the synthesizer.
		self._utterances.cancelAll()
		self._queueFunctionOnMainThread(speechAdapter.cancelShared, self, _immediate=True)

	@protocol.commandHandler(protocol.RdMessageType.PAUSE)
	def _command_pause(self, **fields: object):
		message = speechMessages.parseHostMessage(protocol.RdMessageType.PAUSE, fields)
		assert isinstance(message, speechMessages.Pause)
		self._queueFunctionOnMainThread(speechAdapter.pauseShared, self, message.on, _immediate=True)

	@protocol.commandHandler(protocol.RdMessageType.PING)
	def _command_ping(self, **fields: object):
		speechMessages.parseHostMessage(protocol.RdMessageType.PING, fields)
		self._sendSpeechMessage(speechMessages.Pong())
		# NVDA does not tell when the voice or the language switching changes.
		self._queueFunctionOnMainThread(self._refreshOutput)

	@protocol.commandHandler(protocol.RdMessageType.TONE)
	def _command_tone(self, **fields: object):
		tone = speechMessages.parseHostMessage(protocol.RdMessageType.TONE, fields)
		assert isinstance(tone, speechMessages.Tone)
		# Tones are always asynchronous
		tones.beep(tone.hertz, tone.milliseconds, tone.left, tone.right)

	@protocol.commandHandler(protocol.RdMessageType.SOUND)
	def _command_sound(self, **fields: object):
		sound = speechMessages.parseHostMessage(protocol.RdMessageType.SOUND, fields)
		assert isinstance(sound, speechMessages.Sound)
		# The name only selects one of NVDA's own files; it never becomes a path of the server.
		if sound.name in speechClient.SOUNDS:
			path = os.path.join(globalVars.appDir, "waves", f"{sound.name}.wav")
			nvwave.playWaveFile(path, asynchronous=True)

	def _handleDriverChanged(self, synth: synthDriverHandler.SynthDriver):
		# Permission changes arrive here too, for the same driver. Nothing is sent
		# unasked on this channel but the new output; the server asks for the settings again.
		# Ending the open utterances on a replaced synthesizer belongs to the shared adapter.
		self._output = None
		self._refreshOutput(synth)

	def _getDriverSetting(self, name: str) -> object:
		if name == "voice":
			return speechAdapter.localVoiceShared(self._driver)
		return super()._getDriverSetting(name)

	def _setDriverSetting(self, name: str, value: typing.Any):
		speechAdapter.restoreLocalVoiceShared()
		super()._setDriverSetting(name, value)

	@staticmethod
	def closeSharedAdapter() -> None:
		try:
			speechAdapter.closeSharedAdapter()
		except Exception:
			log.warning("Remote speech adapter cleanup failed")
