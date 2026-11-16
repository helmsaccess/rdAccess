# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import itertools
import typing

import characterProcessing
import keyLabels
import languageHandler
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
	from ....lib.protocol import orcaText, orcaVoice
else:
	import addonHandler

	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	configuration = addon.loadModule("lib.configuration")
	orcaText = addon.loadModule("lib.protocol.orcaText")
	orcaVoice = addon.loadModule("lib.protocol.orcaVoice")
	protocol = addon.loadModule("lib.protocol")


_connectionSerials = itertools.count(1)


class RemoteSpeechHandler(RemoteHandler[synthDriverHandler.SynthDriver]):
	driverType = protocol.DriverType.SPEECH

	def __init__(self, ioThread: IoThread, pipeName: str):
		self._orcaSerial = next(_connectionSerials)
		self._orcaVoices = orcaVoice.VoiceSelection()
		self._lastSpeechDriver: synthDriverHandler.SynthDriver | None = None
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

	@protocol.attributeSender("orcaVoiceDefaults")
	def _outgoing_orcaVoiceDefaults(self) -> bool:
		return True

	@protocol.attributeSender("orcaVoiceSelection")
	def _outgoing_orcaVoiceSelection(self) -> bool:
		return True

	@protocol.attributeSender("orcaCharacterProcessing")
	def _outgoing_orcaCharacterProcessing(self) -> bool:
		return True

	@protocol.attributeSender("orcaKeyProcessing")
	def _outgoing_orcaKeyProcessing(self) -> bool:
		return True

	@protocol.attributeSender("orcaTextProcessing")
	def _outgoing_orcaTextProcessing(self) -> bool:
		return True

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _command_speak(
		self,
		sequence: SpeechSequence,
		utterance: int | None = None,
		orcaPunctuation: object = None,
		orcaKey: bool = False,
		orcaCharacter: bool = False,
		orcaVoice: str | None = None,
		orcaVoiceDefault: bool = False,
	):
		if type(orcaVoiceDefault) is not bool or (orcaVoiceDefault and orcaVoice is not None):
			raise ValueError("Invalid Orca default voice flag")
		if orcaVoice is not None and (not isinstance(orcaVoice, str) or not 0 < len(orcaVoice) <= 512):
			raise ValueError("Invalid Orca voice identifier")
		if type(orcaCharacter) is not bool or (orcaCharacter and orcaKey):
			raise ValueError("Invalid Orca character flag")
		if type(orcaKey) is not bool:
			raise ValueError("Invalid Orca key flag")
		protocol.utterances.SpeechUtterances.validate(utterance)
		if orcaKey:
			# Reject malformed labels on the protocol thread, before scheduling speech.
			for item in sequence:
				if isinstance(item, str):
					orcaText.keyParts(item)
		self._queueFunctionOnMainThread(
			self._speak,
			sequence,
			utterance,
			orcaText.punctuation(orcaPunctuation),
			orcaKey,
			orcaCharacter,
			orcaVoice,
			orcaVoiceDefault,
			_immediate=True,
		)

	def _speak(
		self,
		sequence: SpeechSequence,
		utterance: int | None = None,
		punctuation: str | None = None,
		key: bool = False,
		character: bool = False,
		voice: str | None = None,
		voiceDefault: bool = False,
	):
		try:
			self._speakSequence(sequence, utterance, punctuation, key, character, voice, voiceDefault)
		except Exception:
			if punctuation is None and not (key or character or voice is not None or voiceDefault):
				raise
			# Orca waits for a correlated completion. Explicitly reject failed local
			# synthesis rather than leaving its dispatcher blocked until timeout.
			log.warning("Orca speech processing failed; rejecting remote utterance")
			try:
				if utterance is not None and self._utterances.active == utterance:
					# The manager may have queued indexes before synth.speak raised.
					speech.speech._manager.cancel()
			finally:
				self._sendIndex(0, utterance)

	def _speakSequence(
		self,
		sequence: SpeechSequence,
		utterance: int | None = None,
		punctuation: str | None = None,
		key: bool = False,
		character: bool = False,
		voice: str | None = None,
		voiceDefault: bool = False,
	):
		if (voice is not None or voiceDefault) and not self._selectOrcaVoice(voice):
			self._sendIndex(0, utterance)
			return
		if punctuation is not None or key or character:
			level = getattr(characterProcessing.SymbolLevel, (punctuation or "none").upper())
			defaultLanguage = (
				languageHandler.normalizeLanguage(speech.getCurrentLanguage()) or speech.getCurrentLanguage()
			)
			language = defaultLanguage
			characterMode = False
			processed: SpeechSequence = []
			for item in sequence:
				if isinstance(item, LangChangeCommand):
					language = (
						languageHandler.normalizeLanguage(item.lang) if item.lang else None
					) or defaultLanguage
					# Native NVDA speech resolves language resets before reaching a synth.
					# OneCore requires a real locale; it cannot consume LangChangeCommand(None).
					if item.lang != language:
						item = LangChangeCommand(language)
				elif isinstance(item, CharacterModeCommand):
					characterMode = item.state
				if isinstance(item, str) and character:
					# Let NVDA select native spelling or its synth-independent fallback.
					processed.extend(speech.getSpellingSpeech(item, locale=language, endsUtterance=False))
					continue
				if isinstance(item, str) and key:
					labels = []
					for part in orcaText.keyParts(item):
						if len(part) == 1:
							labels.append(characterProcessing.processSpeechSymbol(language, part))
						else:
							labels.append(keyLabels.localizedKeyLabels.get(part, part))
					processed.extend([CharacterModeCommand(False)] if characterMode else [])
					processed.append(" ".join(labels) + speech.speech.CHUNK_SEPARATOR)
					processed.extend([CharacterModeCommand(True)] if characterMode else [])
					continue
				if isinstance(item, str) and characterMode and len(item) == 1:
					# NVDA spelling names symbols before enabling synth character mode.
					# A named symbol must be spoken as a word, never spelled letter by letter.
					name = characterProcessing.processSpeechSymbol(language, item)
					if name != item:
						processed.extend([
							CharacterModeCommand(False),
							name + speech.speech.CHUNK_SEPARATOR,
							CharacterModeCommand(True),
						])
						continue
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

	def _selectOrcaVoice(self, voice: str | None) -> bool:
		try:
			return self._orcaVoices.select(self._driver, voice, configuration.getDriverSettingsManagement())
		except Exception:
			log.warning("Orca voice selection failed")
			return False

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
		# Permission changes also refresh these attributes on the same driver.
		# They do not stop speech and must not finish its correlated request.
		if synth is not self._lastSpeechDriver:
			self._lastSpeechDriver = synth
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
