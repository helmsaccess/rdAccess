# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import itertools
import typing

import characterProcessing
import nvwave
import speech
import synthDriverHandler
import tones
import wx
from hwIo.ioThread import IoThread
from logHandler import log
from speech.commands import CharacterModeCommand, LangChangeCommand, PitchCommand
from speech.extensions import speechCanceled
from speech.priorities import Spri
from speech.types import SpeechSequence

from ._remoteHandler import RemoteHandler

if typing.TYPE_CHECKING:
	from ....lib import configuration, protocol
	from ....lib.protocol import orcaText
else:
	import addonHandler

	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	configuration = addon.loadModule("lib.configuration")
	orcaText = addon.loadModule("lib.protocol.orcaText")
	protocol = addon.loadModule("lib.protocol")


_connectionSerials = itertools.count(1)


class RemoteSpeechHandler(RemoteHandler[synthDriverHandler.SynthDriver]):
	driverType = protocol.DriverType.SPEECH

	def __init__(self, ioThread: IoThread, pipeName: str):
		self._orcaSerial = next(_connectionSerials)
		log.debug("ORCA_REMOTE init %s", self._orcaSerial)
		self._sessionReady = False
		self._speechTerminated = False
		self._utterances = protocol.utterances.SpeechUtterances()
		super().__init__(ioThread, pipeName)
		speechCanceled.register(self._notifyDoneSpeaking)
		synthDriverHandler.synthChanged.register(self._handleDriverChanged)
		# The inherited connection notifications are already queued with wx.CallAfter.
		# Then cross NVDA's FIFO event queue before accepting initial remote speech.
		wx.CallAfter(self._queueFunctionOnMainThread, self._markSessionReady)

	def _markSessionReady(self):
		log.debug("ORCA_REMOTE ready callback %s terminated=%s", self._orcaSerial, self._speechTerminated)
		if self._speechTerminated:
			return
		# Readiness is queried by the optional Linux peer on the I/O thread.
		# No unsolicited attribute is sent to ordinary Windows servers, and a
		# late false response cannot race a main-thread true notification.
		self._sessionReady = True

	@protocol.attributeSender("speechSessionReady")
	def _outgoing_speechSessionReady(self) -> bool:
		log.debug("ORCA_REMOTE readiness query %s value=%s", self._orcaSerial, self._sessionReady)
		return self._sessionReady

	def terminate(self):
		log.debug("ORCA_REMOTE terminate %s", self._orcaSerial)
		self._speechTerminated = True
		self._sessionReady = False
		synthDriverHandler.synthChanged.unregister(self._handleDriverChanged)
		speechCanceled.unregister(self._notifyDoneSpeaking)
		super().terminate()

	def _get__driver(self):
		synth = synthDriverHandler.getSynth()
		assert synth is not None
		return synth

	@protocol.attributeSender("speechUtteranceIds")
	def _outgoing_speechUtteranceIds(self) -> bool:
		"""Optional correlation for non-NVDA servers; ordinary peers remain unchanged."""
		return True

	@protocol.attributeSender(protocol.SpeechAttribute.SUPPORTED_COMMANDS)
	def _outgoing_supportedCommands(self, commands=None):
		if commands is None:
			commands = self._driver.supportedCommands
		return commands

	@protocol.attributeSender(protocol.SpeechAttribute.LANGUAGE)
	def _outgoing_language(self, language: str | None = None) -> str | None:
		if language is None:
			language = self._driver.language
		return language

	@protocol.attributeSender(protocol.SpeechAttribute.AVAILABLE_LANGUAGES)
	def _outgoing_availableLanguages(
		self,
		languages: list[str | None] | None = None,
	) -> list[str | None]:
		if languages is None:
			languages = self._getAvailableLanguages(self._driver)
		return languages

	@staticmethod
	def _getAvailableLanguages(synth: synthDriverHandler.SynthDriver) -> list[str | None]:
		try:
			languages = synth.availableLanguages
		except NotImplementedError:
			languages = {synth.language}
		return protocol.speech.encodeAvailableLanguages(languages)

	@protocol.attributeSender("orcaTextProcessing")
	def _outgoing_orcaTextProcessing(self) -> bool:
		return True

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _command_speak(
		self, sequence: SpeechSequence, utterance: int | None = None, orcaPunctuation: object = None
	):
		protocol.utterances.SpeechUtterances.validate(utterance)
		self._queueFunctionOnMainThread(
			self._speak, sequence, utterance, orcaText.punctuation(orcaPunctuation), _immediate=True
		)

	def _speak(self, sequence: SpeechSequence, utterance: int | None = None, punctuation: str | None = None):
		if punctuation is not None:
			level = getattr(characterProcessing.SymbolLevel, punctuation.upper())
			language = speech.getCurrentLanguage()
			characterMode = False
			processed: SpeechSequence = []
			for item in sequence:
				if isinstance(item, LangChangeCommand):
					language = item.lang or speech.getCurrentLanguage()
				elif isinstance(item, CharacterModeCommand):
					characterMode = item.state
				if isinstance(item, str) and not characterMode:
					item = speech.processText(language, item, level) + speech.speech.CHUNK_SEPARATOR
				processed.append(item)
			sequence = processed
		self._utterances.begin(utterance)
		pitchChange = configuration.getIncomingSpeechPitchChange(fromCache=True)
		if pitchChange != 0 and PitchCommand in self._driver.supportedCommands:
			sequence = [PitchCommand(offset=pitchChange), *sequence, PitchCommand()]
		sequence = protocol.speech.remapIndexesToCallbacks(sequence, self._utterances.bind(self._sendIndex))
		assert speech.speech._speechState is not None
		speech.speech._speechState.isPaused = False
		speech.speech._speechState.beenCanceled = False
		speech.speech._manager.speak(sequence, priority=Spri.NORMAL)

	def _sendIndex(self, index: int, utterance: int | None = None):
		if index == 0:
			self._utterances.finish(utterance)
		try:
			if utterance is None:
				self.sendMessage(protocol.RdMessageType.INDEX, index=index)
			else:
				self.sendMessage(protocol.RdMessageType.INDEX, index=index, utterance=utterance)
		except OSError:
			log.warning("Error sending index", exc_info=True)

	def _notifyDoneSpeaking(self):
		self._sendIndex(0, utterance=self._utterances.active)

	@protocol.commandHandler(protocol.RdMessageType.CANCEL)
	def _command_cancel(self, utterance: int | None = None):
		protocol.utterances.SpeechUtterances.validate(utterance)
		self._queueFunctionOnMainThread(self._cancel, utterance, _immediate=True)

	def _cancel(self, utterance: int | None = None):
		if not self._utterances.matches(utterance):
			self._sendIndex(0, utterance=utterance)
			return
		speech.speech._manager.cancel()
		assert speech.speech._speechState is not None
		speech.speech._speechState.beenCanceled = True
		speech.speech._speechState.isPaused = False
		if utterance is not None:
			self._sendIndex(0, utterance=utterance)

	@protocol.commandHandler(protocol.RdMessageType.PAUSE_SPEECH)
	def _command_pause(self, switch: bool):
		self._queueFunctionOnMainThread(self._pause, switch, _immediate=True)

	def _pause(self, switch: bool):
		speech.pauseSpeech(switch)

	@protocol.commandHandler(protocol.RdMessageType.TONE)
	def _command_beep(self, **kwargs):
		log.debug(f"Received TONE command: {kwargs}")
		# Tones are always asynchronous
		tones.beep(**kwargs)

	@protocol.commandHandler(protocol.RdMessageType.WAVE)
	def _command_playWaveFile(self, **kwargs):
		log.debug(f"Received WAVE command: {kwargs}")
		# Ensure the wave plays asynchronous.
		kwargs["asynchronous"] = True
		nvwave.playWaveFile(**kwargs)

	def _handleDriverChanged(self, synth: synthDriverHandler.SynthDriver):
		self._notifyDoneSpeaking()
		super()._handleDriverChanged(synth)
		self._attributeSenderStore(
			protocol.SpeechAttribute.SUPPORTED_COMMANDS,
			commands=synth.supportedCommands,
		)
		self._attributeSenderStore(protocol.SpeechAttribute.LANGUAGE, language=synth.language)
		self._attributeSenderStore(
			protocol.SpeechAttribute.AVAILABLE_LANGUAGES,
			languages=self._getAvailableLanguages(synth),
		)
