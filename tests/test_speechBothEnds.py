# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""An NVDA as server speaks through an NVDA as client.

The remote synthesizer and the speech handler of this add-on are the two ends of one
connection. NVDA's own speech manager gives the server its utterances and waits for
their marks, as it does for any synthesizer.
"""

from __future__ import annotations

import importlib
import unittest

import synthDriverHandler
from speech.commands import (
	BreakCommand,
	CallbackCommand,
	CharacterModeCommand,
	EndUtteranceCommand,
	LangChangeCommand,
	PitchCommand,
	RateCommand,
)
from speech.priorities import Spri

from ._speechPeers import BothEnds

speechManager = importlib.import_module("speech.manager")


class BothEndsTestCase(unittest.TestCase):
	settingsPermitted = False

	def setUp(self):
		self.ends = BothEnds(self.settingsPermitted)
		self.addCleanup(self.ends.close)
		self.client = self.ends.client
		self.driver = self.ends.driver
		synthDriverHandler._currentSynth = self.driver
		self.addCleanup(setattr, synthDriverHandler, "_currentSynth", None)
		self.manager = speechManager.SpeechManager()
		self.start = self.ends.sent()
		self.hear()
		self.client.orders.clear()
		self.called: list[str] = []

	def hear(self):
		"""The synthesizer of the client speaks what it was given to its end."""
		while self.client.current is not None:
			order = self.client.current
			for item in order:
				if hasattr(item, "run") and self.client.current is order:
					self.client.reach(item.index)
			if self.client.current is order:
				# What NVDA says itself has no marks of this add-on.
				self.client.current = None
				self.client.settle()
			self.ends.run()

	def say(self, *sequence):
		self.manager.speak(list(sequence), Spri.NORMAL)
		self.ends.run()

	def texts(self) -> list[str]:
		orders, self.client.orders[:] = list(self.client.orders), []
		return [self.client.text(order) for order in orders]

	def types(self, wire) -> list[str]:
		return [f"{end} {message['type']}" for end, message in wire]

	def assertConnected(self):
		self.assertEqual((self.ends.handler.disconnects, self.driver.disconnects), (0, 0))
		self.assertNotIn("disconnected", self.ends.host.reports)


class TestStart(BothEndsTestCase):
	def test_hello_then_output_then_the_settings(self):
		self.assertEqual(
			self.types(self.start),
			[
				"client protocol_version",
				"client output",
				"server protocol_version",
				"server attribute_request",
				"client attribute_value",
			],
		)
		self.assertEqual(
			self.start[-1][1], {"type": "attribute_value", "attribute": "supportedSettings", "value": []}
		)
		self.assertConnected()

	def test_the_client_announces_the_connection_itself(self):
		ends = BothEnds()
		self.addCleanup(ends.close)
		self.assertEqual(
			[ends.client.text(order) for order in ends.client.orders], ["Remote speech connected"]
		)

	def test_the_server_uses_what_the_client_can_speak(self):
		self.assertLessEqual(
			{CharacterModeCommand, PitchCommand, RateCommand, BreakCommand},
			self.driver.supportedCommands,
		)
		self.assertEqual(self.driver.language, "en_US")
		self.assertEqual([setting.id for setting in self.driver.supportedSettings], ["fallbackSynth"])

	def test_sign_of_life(self):
		self.ends.host.watch()
		self.ends.run()
		self.assertEqual(self.types(self.ends.sent()), ["server ping", "client pong"])
		self.assertConnected()


class TestSpeech(BothEndsTestCase):
	def test_text_is_heard_and_its_callbacks_run_in_order(self):
		self.say(
			"first line",
			CallbackCommand(lambda: self.called.append("first")),
			LangChangeCommand("de_DE"),
			"zweite Zeile",
			CallbackCommand(lambda: self.called.append("second")),
		)
		self.assertEqual(self.texts(), ["first linezweite Zeile"])
		self.assertEqual(self.called, [])
		self.hear()
		self.assertEqual(self.called, ["first", "second"])
		self.assertConnected()

	def test_next_utterance_follows_the_end_of_the_first(self):
		self.say("one", EndUtteranceCommand(), "two", CallbackCommand(lambda: self.called.append("end")))
		self.assertEqual(self.texts(), ["one"])
		self.hear()
		self.assertEqual(self.texts(), ["two"])
		self.assertEqual(self.called, ["end"])

	def test_spelling_capitals_and_prosody(self):
		self.say(
			CharacterModeCommand(True),
			"a",
			CharacterModeCommand(False),
			PitchCommand(offset=30),
			"B",
			PitchCommand(),
			BreakCommand(100),
			RateCommand(multiplier=1.5),
			"fast",
			RateCommand(),
		)
		(order,) = self.client.orders
		self.assertEqual(self.client.text(order), "aBfast")
		self.assertEqual(
			[type(item).__name__ for item in order if not isinstance(item, str) and not hasattr(item, "run")],
			[
				"CharacterModeCommand",
				"CharacterModeCommand",
				"PitchCommand",
				"BreakCommand",
				"RateCommand",
				# The pitch returns with the next text.
				"PitchCommand",
				"RateCommand",
			],
		)
		self.hear()
		self.assertConnected()

	def test_cancel_silences_the_client_and_speech_goes_on(self):
		self.say("long text", CallbackCommand(lambda: self.called.append("end")))
		self.ends.sent()
		self.manager.cancel()
		self.ends.run()
		self.assertEqual(
			self.types(self.ends.sent()),
			["server cancel", "client done"],
		)
		self.assertIsNone(self.client.current)
		self.say("again", CallbackCommand(lambda: self.called.append("again")))
		self.hear()
		self.assertEqual(self.texts(), ["long text", "again"])
		self.assertEqual(self.called, ["again"])
		self.assertConnected()

	def test_speech_of_the_client_itself_ends_the_utterance_of_the_server(self):
		self.say("remote text", CallbackCommand(lambda: self.called.append("end")))
		self.client.speechQueued.notify(speechSequence=["local"], priority=0)
		self.ends.run()
		self.assertEqual(self.ends.host.reported(), ["stopped"])
		self.assertConnected()

	def test_beep_and_sound_of_nvda_play_at_the_client(self):
		self.assertFalse(self.driver.handle_decideBeep(hz=440.0, length=50, left=50, right=50))
		self.assertFalse(self.driver.handle_decidePlayWaveFile(fileName="/nvda/waves/start.wav"))
		self.ends.run()
		self.assertEqual(self.client.tones, [(440, 50, 50, 50)])
		self.assertEqual(self.client.sounds, ["nvda/waves/start.wav"])


class TestSettings(BothEndsTestCase):
	settingsPermitted = True

	def test_the_settings_of_the_client_are_those_of_the_remote_synthesizer(self):
		self.assertEqual(
			[setting.id for setting in self.driver.supportedSettings],
			["fallbackSynth", "voice", "rate", "rateBoost", "pitch", "volume"],
		)
		self.assertEqual(self.driver.voice, "tom")
		self.assertEqual(list(self.driver.availableVoices), ["anna", "tom"])
		self.assertEqual((self.driver.rate, self.driver.rateBoost), (50, False))
		# NVDA found the name of the voice for its dictionary and the values for the settings ring.
		self.assertEqual(self.ends.host.voiceNames[-1], "Tom")
		self.assertEqual(self.ends.host.ringValues, ["auto", "tom", 50, 50, 50])
		self.assertConnected()

	def test_a_setting_changed_at_the_server_changes_the_synthesizer_of_the_client(self):
		self.driver.rate = 70
		self.driver.voice = "anna"
		self.ends.run()
		self.assertEqual((self.client.synth.rate, self.client.synth.voice), (70, "anna"))
		self.assertEqual((self.driver.rate, self.driver.voice), (70, "anna"))
		self.assertConnected()

	def test_speech_with_the_settings(self):
		self.say("text", CallbackCommand(lambda: self.called.append("end")))
		self.hear()
		self.assertEqual(self.texts(), ["text"])
		self.assertEqual(self.called, ["end"])
		self.assertConnected()


if __name__ == "__main__":
	unittest.main()
