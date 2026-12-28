# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import os.path
import threading
import time
import typing
from collections import OrderedDict

import addonHandler
import globalVars
import nvwave
import speech
import synthDriverHandler
import tones
from autoSettingsUtils.driverSetting import DriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from extensionPoints import Action
from languageHandler import getLanguage
from logHandler import log

if typing.TYPE_CHECKING:
	from gettext import gettext as _

	from ..lib import driver, protocol
	from ..lib.nvdaCompat import BRAILLE_AUTOMATIC_PORT as AUTOMATIC_PORT
	from ..lib.protocol import speechHost
else:
	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	driver = addon.loadModule("lib.driver")
	protocol = addon.loadModule("lib.protocol")
	speechHost = addon.loadModule("lib.protocol.speechHost")
	nvdaCompat = addon.loadModule("lib.nvdaCompat")
	AUTOMATIC_PORT = nvdaCompat.BRAILLE_AUTOMATIC_PORT

addonHandler.initTranslation()
speechMessages = protocol.speechMessages


class remoteSynthDriver(driver.RemoteDriver, synthDriverHandler.SynthDriver):
	# Translators: Name for the remote speech synthesizer.
	description = _("Remote speech")
	supportedNotifications = {
		synthDriverHandler.synthIndexReached,
		synthDriverHandler.synthDoneSpeaking,
	}
	driverType = protocol.DriverType.SPEECH
	_availableVoices: typing.ClassVar[OrderedDict[str, synthDriverHandler.VoiceInfo]] = OrderedDict()
	synthRemoteDisconnected = Action()
	fallbackSynth: str = AUTOMATIC_PORT[0]
	_localSettings: typing.ClassVar = [
		DriverSetting(
			id="fallbackSynth",
			# Translators: The name of a remote synthesizer setting to select the fallback synthesizer.
			displayNameWithAccelerator=_("&Fallback synthesizer"),
			availableInSettingsRing=True,
			defaultVal=fallbackSynth,
		),
	]

	@classmethod
	def _get_availableFallbacksynths(cls):
		dct = OrderedDict()
		dct[AUTOMATIC_PORT[0]] = StringParameterInfo(*AUTOMATIC_PORT)
		dct.update(
			(n, StringParameterInfo(n, d)) for n, d in synthDriverHandler.getSynthList() if n != cls.name
		)
		return dct

	def __init__(self, port="auto"):
		self._output: speechMessages.Output | None = None
		self._utterances = speechHost.SentUtterances()
		self._clientWatch = speechHost.ClientWatch()
		self._abandoning = False
		self._watchStopped = threading.Event()
		super().__init__(port)
		nvwave.decide_playWaveFile.register(self.handle_decidePlayWaveFile)
		tones.decide_beep.register(self.handle_decideBeep)
		threading.Thread(target=self._watchClient, name="RDAccess speech client watch", daemon=True).start()

	def initSettings(self):
		super().initSettings()
		synthDriverHandler.changeVoice(self, None)

	def terminate(self):
		self._watchStopped.set()
		tones.decide_beep.unregister(self.handle_decideBeep)
		nvwave.decide_playWaveFile.unregister(self.handle_decidePlayWaveFile)
		super().terminate()

	def _isReady(self) -> bool:
		# The server may speak once the client has told what it can speak.
		return self._output is not None

	def _startConnection(self):
		super()._startConnection()
		self._output = None
		self._utterances = speechHost.SentUtterances()
		self._clientWatch.connected(time.monotonic())

	def _watchClient(self):
		while not self._watchStopped.wait(speechHost.PING_SECONDS):
			action = self._clientWatch.tick(time.monotonic())
			if action == speechHost.PING:
				try:
					self._sendSpeechMessage(speechMessages.Ping())
				except OSError:
					log.debugWarning("Error sending ping", exc_info=True)
			elif action == speechHost.LOST:
				log.warning("Remote speech client does not answer")
				self._handleRemoteDisconnect()

	def _hasFeature(self, feature: str) -> bool:
		output = self._output
		return output is not None and feature in output.features

	def _sendSpeechMessage(self, message: speechMessages.HostMessage):
		messageType, fields = speechMessages.messageFields(message)
		self.sendMessage(messageType, **fields)

	def sendMessage(self, messageType: protocol.RdMessageType, **payload: typing.Any):
		# Only a client that names the attributes has them on this channel.
		if messageType in protocol.ATTRIBUTE_MESSAGES and not self._hasFeature("attributes"):
			return
		super().sendMessage(messageType, **payload)

	def _handleMessage(self, messageType: protocol.RdMessageType, kwargs: dict[str, typing.Any]):
		self._clientWatch.heard()
		if messageType in protocol.ATTRIBUTE_MESSAGES and not (
			self._hasFeature("attributes") and protocol.isSpeechAttribute(kwargs.get("attribute"))
		):
			raise protocol.ProtocolError("Attribute that the speech channel does not have")
		super()._handleMessage(messageType, kwargs)

	def handle_decideBeep(self, hz: float, length: int, left: int = 50, right: int = 50, **_kwargs) -> bool:
		if not self._hasFeature("tone"):
			return True
		try:
			self._sendSpeechMessage(speechHost.toneMessage(hz, length, left, right))
		except OSError:
			log.warning("Error calling handle_decideBeep", exc_info=True)
			return True
		return False

	def handle_decidePlayWaveFile(self, fileName: str, **_kwargs) -> bool:
		# Only NVDA's own sounds have a name at the client; any other file plays here.
		name = speechHost.soundName(fileName, os.path.join(globalVars.appDir, "waves"))
		if name is None or not self._hasFeature("sound"):
			return True
		try:
			self._sendSpeechMessage(speechMessages.Sound(name))
		except OSError:
			log.warning("Error calling handle_decidePlayWaveFile", exc_info=True)
			return True
		return False

	def _handleRemoteDisconnect(self):
		# Nothing is reported for utterances of a connection that ended.
		self._utterances.clear()
		self._clientWatch.disconnected()
		self.synthRemoteDisconnected.notify(synth=self)

	def _abandonSpeech(self):
		"""Let NVDA give up what it still waits for: no mark of it will be reported."""
		# Nothing that was sent counts from now on, whatever the client still reports for it.
		self._utterances.clear()
		if not self._abandoning:
			self._abandoning = True
			self._queueFunctionOnMainThread(self._cancelAbandonedSpeech)

	def _cancelAbandonedSpeech(self):
		self._abandoning = False
		speech.cancelSpeech()

	def speak(self, speechSequence):
		if self._output is None:
			self._abandonSpeech()
			return
		try:
			utterances = speechHost.describeSequence(speechSequence)
		except ValueError:
			log.warning("Speech sequence is too long to be sent")
			self._abandonSpeech()
			return
		if not utterances:
			synthDriverHandler.synthDoneSpeaking.notify(synth=self)
			return
		try:
			for parts, indexes in utterances:
				# NVDA's sequence is done with the last of its utterances.
				utterance = self._utterances.begin(indexes, final=parts is utterances[-1][0])
				self._sendSpeechMessage(speechMessages.Speak(utterance, parts))
		except OSError:
			log.error("Error speaking", exc_info=True)
			self._handleRemoteDisconnect()

	def cancel(self):
		# For this side the utterances end here; later messages about them are passed over.
		self._utterances.clear()
		try:
			self._sendSpeechMessage(speechMessages.Cancel())
		except OSError:
			log.warning("Error cancelling speech", exc_info=True)

	def pause(self, switch):
		try:
			self._sendSpeechMessage(speechMessages.Pause(bool(switch)))
		except OSError:
			log.warning("Error pausing speech", exc_info=True)

	@protocol.commandHandler(protocol.RdMessageType.OUTPUT)
	def _command_output(self, **fields: object):
		output = speechMessages.parseClientMessage(protocol.RdMessageType.OUTPUT, fields)
		assert isinstance(output, speechMessages.Output)
		self._output = output
		self._clientWatch.heard(output=True)
		if "attributes" in output.features:
			# The settings may have changed with the output; the client sends nothing unasked here.
			attribute = protocol.GenericAttribute.SUPPORTED_SETTINGS
			self._attributeValueProcessor.setAttributeRequestPending(attribute, False)
			self.requestRemoteAttribute(attribute)
		self._queueFunctionOnMainThread(self._handleRemoteDriverChange)

	@protocol.commandHandler(protocol.RdMessageType.PROGRESS)
	def _command_progress(self, **fields: object):
		message = speechMessages.parseClientMessage(protocol.RdMessageType.PROGRESS, fields)
		assert isinstance(message, speechMessages.Progress)
		for index in self._utterances.progress(message.utterance, message.mark):
			synthDriverHandler.synthIndexReached.notify(synth=self, index=index)

	@protocol.commandHandler(protocol.RdMessageType.DONE)
	def _command_done(self, **fields: object):
		message = speechMessages.parseClientMessage(protocol.RdMessageType.DONE, fields)
		assert isinstance(message, speechMessages.Done)
		ended = self._utterances.done(message.utterance)
		if ended is None:
			# Crossed with a cancel.
			return
		if message.cancelled:
			# Without a cancel of this side: NVDA would wait for the missing marks.
			self._abandonSpeech()
			return
		indexes, final = ended
		for index in indexes:
			synthDriverHandler.synthIndexReached.notify(synth=self, index=index)
		if final:
			synthDriverHandler.synthDoneSpeaking.notify(synth=self)

	@protocol.commandHandler(protocol.RdMessageType.PONG)
	def _command_pong(self, **fields: object):
		speechMessages.parseClientMessage(protocol.RdMessageType.PONG, fields)

	def _get_supportedCommands(self):
		return speechHost.supportedCommands(self._output)

	def _get_language(self) -> str:
		output = self._output
		if output is None or not output.languages:
			return getLanguage()
		return output.languages[0].replace("-", "_")

	def _get_availableLanguages(self) -> set[str | None]:
		output = self._output
		if output is None or not output.languages:
			return {self.language}
		return {language.replace("-", "_") for language in output.languages}

	def _handleRemoteDriverChange(self):
		super()._handleRemoteDriverChange()
		synthDriverHandler.changeVoice(self, None)


SynthDriver = remoteSynthDriver
