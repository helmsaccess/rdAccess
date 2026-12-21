# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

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
from speech.types import SpeechSequence

from ._remoteHandler import RemoteHandler

if typing.TYPE_CHECKING:
	from ....lib import configuration, protocol, speechAdapter
	from ....lib.protocol import speechText, voiceSelection
else:
	import addonHandler

	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	configuration = addon.loadModule("lib.configuration")
	speechText = addon.loadModule("lib.protocol.speechText")
	voiceSelection = addon.loadModule("lib.protocol.voiceSelection")
	protocol = addon.loadModule("lib.protocol")
	speechAdapter = addon.loadModule("lib.speechAdapter")


class RemoteSpeechHandler(RemoteHandler[synthDriverHandler.SynthDriver]):
	driverType = protocol.DriverType.SPEECH

	def __init__(self, ioThread: IoThread, pipeName: str):
		self._voiceSelection = voiceSelection.VoiceSelection()
		self._sessionReady = False
		self._speechTerminated = False
		self._utterances = protocol.utterances.SpeechUtterances()
		super().__init__(ioThread, pipeName)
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
		if self._speechTerminated:
			return
		# The server queries readiness on the I/O thread. Nothing is sent unsolicited,
		# so a late false response cannot race a main-thread true notification.
		self._sessionReady = True

	@protocol.attributeSender("speechSessionReady")
	def _outgoing_speechSessionReady(self) -> bool:
		return self._sessionReady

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

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _command_speak(
		self,
		sequence: SpeechSequence,
		utterance: int,
		punctuation: object = None,
		kind: str | None = None,
		voice: str | None = None,
		voiceDefault: bool = False,
	):
		if type(voiceDefault) is not bool or (voiceDefault and voice is not None):
			raise protocol.ProtocolError("Invalid default voice flag")
		if voice is not None and (not isinstance(voice, str) or not 0 < len(voice) <= 512):
			raise protocol.ProtocolError("Invalid voice identifier")
		if kind not in (None, "key", "character"):
			raise protocol.ProtocolError("Invalid speech kind")
		if type(utterance) is not int:
			raise protocol.ProtocolError("Invalid speech utterance identifier")
		try:
			protocol.utterances.SpeechUtterances.validate(utterance)
			punctuationLevel = speechText.punctuation(punctuation)
			if kind == "key":
				# Reject malformed labels on the protocol thread, before scheduling speech.
				for item in sequence:
					if isinstance(item, str):
						speechText.keyParts(item)
		except ValueError as e:
			raise protocol.ProtocolError("Invalid speech field") from e
		self._queueFunctionOnMainThread(
			self._speak,
			sequence,
			utterance,
			punctuationLevel,
			kind == "key",
			kind == "character",
			voice,
			voiceDefault,
			_immediate=True,
		)

	def _speak(
		self,
		sequence: SpeechSequence,
		utterance: int,
		punctuation: str | None = None,
		key: bool = False,
		character: bool = False,
		voice: str | None = None,
		voiceDefault: bool = False,
	):
		def prepare() -> SpeechSequence:
			if self._speechTerminated:
				raise RuntimeError("Remote speech connection is closed")
			return self._prepareSpeechSequence(
				sequence,
				utterance,
				punctuation,
				key,
				character,
				voice,
				voiceDefault,
			)

		try:
			speechAdapter.getSharedAdapter().submit(
				self,
				utterance,
				prepare,
				lambda index: self._sendIndex(index, utterance),
			)
		except (BufferError, RuntimeError):
			log.warning("Remote speech queue rejected request")
			self._sendIndex(0, utterance)

	def _prepareSpeechSequence(
		self,
		sequence: SpeechSequence,
		utterance: int,
		punctuation: str | None = None,
		key: bool = False,
		character: bool = False,
		voice: str | None = None,
		voiceDefault: bool = False,
	) -> SpeechSequence:
		if (voice is not None or voiceDefault) and not self._selectVoice(voice):
			raise ValueError("Requested voice is unavailable")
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
					for part in speechText.keyParts(item):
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
		return sequence

	def _selectVoice(self, voice: str | None) -> bool:
		try:
			return self._voiceSelection.select(
				self._driver, voice, configuration.getDriverSettingsManagement()
			)
		except Exception:
			log.warning("Voice selection failed")
			return False

	def _sendIndex(self, index: int, utterance: int):
		if index == 0:
			self._utterances.finish(utterance)
		if self._speechTerminated:
			return
		try:
			self.sendMessage(protocol.RdMessageType.INDEX, index=index, utterance=utterance)
		except OSError:
			log.warning("Error sending index", exc_info=True)

	@protocol.commandHandler(protocol.RdMessageType.CANCEL)
	def _command_cancel(self, utterance: int | None = None):
		if utterance is not None:
			try:
				protocol.utterances.SpeechUtterances.validate(utterance)
			except ValueError as e:
				raise protocol.ProtocolError("Invalid speech utterance identifier") from e
		self._queueFunctionOnMainThread(self._cancel, utterance, _immediate=True)

	def _cancel(self, utterance: int | None = None):
		if not speechAdapter.cancelShared(self, utterance) and utterance is not None:
			# A late cancel still needs an acknowledgment, but cannot cancel another
			# connection or native speech merely because its own request has ended.
			self._sendIndex(0, utterance)

	@protocol.commandHandler(protocol.RdMessageType.PAUSE_SPEECH)
	def _command_pause(self, switch: bool):
		if type(switch) is not bool:
			raise protocol.ProtocolError("Invalid pause switch")
		self._queueFunctionOnMainThread(self._pause, switch, _immediate=True)

	def _pause(self, switch: bool):
		speechAdapter.pauseShared(self, switch)

	@protocol.commandHandler(protocol.RdMessageType.TONE)
	def _command_beep(self, hz: float, length: int, left: int = 50, right: int = 50):
		if (
			type(hz) not in (int, float)
			or type(length) is not int
			or type(left) is not int
			or type(right) is not int
		):
			raise protocol.ProtocolError("Invalid tone fields")
		# Tones are always asynchronous
		tones.beep(hz, length, left, right)

	@protocol.commandHandler(protocol.RdMessageType.WAVE)
	def _command_playWaveFile(
		self,
		fileName: str,
		asynchronous: bool = True,
		isSpeechWaveFileCommand: bool = False,
	):
		if (
			not isinstance(fileName, str)
			or not fileName
			or type(asynchronous) is not bool
			or type(isSpeechWaveFileCommand) is not bool
		):
			raise protocol.ProtocolError("Invalid wave fields")
		# Ensure the wave plays asynchronous.
		nvwave.playWaveFile(fileName, asynchronous=True, isSpeechWaveFileCommand=isSpeechWaveFileCommand)

	def _handleDriverChanged(self, synth: synthDriverHandler.SynthDriver):
		# Permission changes also refresh these attributes on the same driver.
		# They do not stop speech and must not finish its correlated request.
		# Active-request completion on synthesizer replacement belongs to the
		# shared adapter, which rejects pending work too, exactly once.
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

	@staticmethod
	def closeSharedAdapter() -> None:
		try:
			speechAdapter.closeSharedAdapter()
		except Exception:
			log.warning("Remote speech adapter cleanup failed")
