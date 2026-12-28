# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""The client of the speech channel: what NVDA is given to speak for an utterance."""

from __future__ import annotations

import json
import unittest

from speech.commands import (
	BreakCommand,
	CharacterModeCommand,
	LangChangeCommand,
	PhonemeCommand,
	PitchCommand,
	RateCommand,
	VolumeCommand,
)

from ._speechPeers import ClientSide


class ClientRoleTestCase(unittest.TestCase):
	def setUp(self):
		self.side = ClientSide()
		self.addCleanup(self.side.close)
		self.handler, (self.output,) = self.side.connect()
		self.utterance = 0

	def receive(self, messageType: str, /, **fields):
		self.handler._onReceive(json.dumps({"type": messageType, **fields}).encode("utf-8") + b"\n")
		self.side.settle()

	def speak(self, *parts, **fields) -> list:
		"""The order NVDA's speech manager gets for an utterance, without the marks."""
		self.utterance += 1
		self.receive("speak", utterance=self.utterance, parts=list(parts), **fields)
		self.assertEqual(self.handler.disconnects, 0)
		order = [item for item in self.side.orders[-1] if not hasattr(item, "run")]
		self.side.reach(0)
		return order


class TestOutput(ClientRoleTestCase):
	def test_languages_voices_and_features_of_the_synthesizer(self):
		self.assertEqual(self.output["languages"], ["en-US", "de-DE"])
		self.assertEqual(
			self.output["voices"],
			[{"id": "anna", "name": "Anna", "lang": "de-DE"}, {"id": "tom", "name": "Tom", "lang": "en-US"}],
		)
		self.assertEqual(
			sorted(self.output["features"]),
			["attributes", "break", "capitals", "characters", "pitch", "rate", "sound", "tone", "volume"],
		)

	def test_without_language_switching_only_the_current_language(self):
		self.side.config.conf["speech"]["autoLanguageSwitching"] = False
		self.receive("ping")
		_pong, output = self.handler.sent()
		self.assertEqual(output["languages"], ["en-US"])
		self.assertEqual(output["voices"], [{"id": "tom", "name": "Tom", "lang": "en-US"}])

	def test_without_permission_no_voice_is_offered(self):
		self.side.settingsPermitted = False
		self.receive("ping")
		_pong, output = self.handler.sent()
		self.assertEqual(output["voices"], [])

	def test_unchanged_output_is_not_sent_again(self):
		self.receive("ping")
		self.assertEqual(self.handler.sent(), [{"type": "pong"}])

	def test_new_synthesizer_is_told_at_once(self):
		self.side.synth.supportedCommands.discard(BreakCommand)
		self.side.synthChanged.notify(synth=self.side.synth)
		(output,) = self.handler.sent()
		self.assertNotIn("break", output["features"])


class TestSequence(ClientRoleTestCase):
	def test_prepared_text_is_spoken_unchanged(self):
		self.assertEqual(self.speak({"text": "a.b"}), ["a.b"])

	def test_punctuation_is_applied_by_nvda(self):
		self.assertEqual(self.speak({"text": "a.b"}, punctuation="most"), ["a.b<most>"])

	def test_language_of_a_part(self):
		german, one, english, two = self.speak({"text": "ein"}, {"text": "two", "lang": "en"}, lang="de")
		self.assertEqual((one, two), ("ein", "two"))
		self.assertIsInstance(german, LangChangeCommand)
		self.assertEqual((german.lang, english.lang), ("de_DE", "en_US"))

	def test_language_the_synthesizer_does_not_have_is_spoken_in_the_local_one(self):
		self.assertEqual(self.speak({"text": "un"}, lang="fr"), ["un"])

	def test_offsets_become_factors_of_the_local_values(self):
		self.side.synth.rate = 40
		order = self.speak({"text": "a"}, {"text": "b", "by": {"rate": 10, "volume": -25}}, by={"rate": 20})
		first, _a, second, volume, _b, *back = order
		self.assertIsInstance(first, RateCommand)
		self.assertAlmostEqual(first._multiplier, 60 / 40)
		self.assertAlmostEqual(second._multiplier, 70 / 40)
		self.assertIsInstance(volume, VolumeCommand)
		self.assertAlmostEqual(volume._multiplier, 25 / 50)
		self.assertEqual([type(command) for command in back], [RateCommand, VolumeCommand])
		self.assertTrue(all(command.isDefault for command in back))

	def test_heard_value_is_clipped_once(self):
		self.side.synth.rate = 90
		self.assertEqual(self.speak({"text": "a", "by": {"rate": -30}}, by={"rate": 30}), ["a"])

	def test_own_pitch_raise_for_remote_speech_is_added(self):
		self.side.pitchRaise = 10
		order = self.speak({"text": "a"})
		self.assertIsInstance(order[0], PitchCommand)
		self.assertAlmostEqual(order[0]._multiplier, 60 / 50)

	def test_commands_the_synthesizer_lacks_are_left_out(self):
		self.side.synth.supportedCommands.difference_update({RateCommand, BreakCommand})
		self.assertEqual(
			self.speak({"text": "a"}, {"break": 200}, {"text": "b"}, by={"rate": 20}), ["a", "b"]
		)

	def test_spelling_with_capitals(self):
		order = self.speak({"text": "aB"}, kind="character", capitals="spell")
		self.assertIsInstance(order[0], CharacterModeCommand)
		self.assertEqual(order[1:-1], ["a", "cap B"])
		order = self.speak({"text": "aB", "characters": True}, capitals="icon")
		self.assertEqual(order[1:-1], ["a", "<beep>", "B"])
		self.assertEqual(self.speak({"text": "aB", "characters": True})[1:-1], ["a", "B"])

	def test_key_name(self):
		self.assertEqual(self.speak({"text": "control_x"}, kind="key"), ["ctrl symbol x"])

	def test_phonemes_are_spoken_in_the_language_and_with_the_offsets_of_the_utterance(self):
		self.side.synth.supportedCommands.add(PhonemeCommand)
		language, rate, phonemes, _rateBack = self.speak(
			{"phonemes": "təˈmɑːtoʊ", "text": "tomato"},
			lang="de",
			by={"rate": 10},
		)
		self.assertEqual(language.lang, "de_DE")
		self.assertAlmostEqual(rate._multiplier, 60 / 50)
		self.assertEqual((phonemes.ipa, phonemes.text), ("təˈmɑːtoʊ", "tomato"))

	def test_without_phonemes_the_replacement_is_spoken(self):
		self.assertEqual(self.speak({"phonemes": "təˈmɑːtoʊ", "text": "tomato"}), ["tomato"])

	def test_break(self):
		order = self.speak({"text": "a"}, {"break": 300}, {"text": "b"})
		self.assertEqual(order[1].time, 300)


class TestVoiceOfTheServer(ClientRoleTestCase):
	def begin(self, **fields):
		self.utterance += 1
		self.receive("speak", utterance=self.utterance, parts=[{"text": "eins"}], **fields)

	def test_offered_voice_speaks_one_utterance(self):
		self.begin(lang="de", voice="anna")
		self.assertEqual(self.side.voices, ["anna"])
		self.side.reach(0)
		self.assertEqual(self.side.synth.voice, "tom")
		self.begin(lang="de")
		self.assertEqual(self.side.voices, ["anna", "tom"])

	def test_voice_for_an_utterance_of_phonemes(self):
		self.utterance += 1
		self.receive(
			"speak",
			utterance=self.utterance,
			parts=[{"phonemes": "aɪns", "text": "eins"}],
			lang="de",
			voice="anna",
		)
		self.assertEqual(self.side.voices, ["anna"])

	def test_voice_of_another_language_or_unknown_voice_is_not_used(self):
		self.begin(lang="de", voice="tom")
		self.side.reach(0)
		self.begin(lang="de", voice="nobody")
		self.assertEqual(self.side.voices, ["tom", "tom"])

	def test_without_permission_the_voice_is_not_used(self):
		self.side.settingsPermitted = False
		self.begin(lang="de", voice="anna")
		self.assertEqual(self.side.voices, ["tom"])

	def test_cancel_restores_the_local_voice(self):
		self.begin(lang="de", voice="anna")
		self.receive("cancel")
		self.assertEqual(self.side.synth.voice, "tom")

	def test_saving_the_configuration_stores_the_local_voice(self):
		self.begin(lang="de", voice="anna")
		self.handler.sent()
		self.side.synth.saveSettings()
		self.side.settle()
		self.assertEqual(self.side.synth.saved, ["tom"])
		self.assertEqual(self.handler.sent(), [{"type": "done", "utterance": 1, "reason": "cancelled"}])

	def test_nvda_saving_its_configuration_finds_the_local_voice(self):
		self.begin(lang="de", voice="anna")
		self.side.configSave.notify()
		self.assertEqual(self.side.synth.voice, "tom")

	def test_local_speech_restores_the_local_voice(self):
		self.begin(lang="de", voice="anna")
		self.side.speechQueued.notify(speechSequence=["local"], priority=0)
		self.assertEqual(self.side.synth.voice, "tom")

	def test_voice_chosen_by_the_user_meanwhile_is_kept(self):
		self.begin(lang="de", voice="anna")
		self.side.synth.voice = "other"
		self.side.reach(0)
		self.assertEqual(self.side.synth.voice, "other")


class TestSpeechOfNvdaFails(ClientRoleTestCase):
	def test_utterance_nvda_cannot_take_ends_as_cancelled(self):
		def fail():
			raise AttributeError("NVDA has no such name")

		self.side.adapterModule.getSharedAdapter = fail
		self.handler.sent()
		self.receive("speak", utterance=1, parts=[{"text": "text"}])
		self.assertEqual(self.handler.sent(), [{"type": "done", "utterance": 1, "reason": "cancelled"}])
		self.assertEqual(self.handler.disconnects, 0)


class TestSounds(ClientRoleTestCase):
	def test_tone(self):
		self.receive("tone", hz=440, ms=100, left=30, right=70)
		self.assertEqual(self.side.tones, [(440, 100, 30, 70)])

	def test_sound_is_one_of_nvdas_own_files(self):
		self.receive("sound", name="error")
		self.assertEqual(self.side.sounds, ["nvda/waves/error.wav"])

	def test_a_path_is_not_a_sound(self):
		self.receive("sound", name="\\\\server\\share\\x")
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.side.sounds, [])
