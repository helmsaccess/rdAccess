# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""The server of the speech channel: what NVDA's speech becomes on the wire."""

from __future__ import annotations

import unittest

from lib.protocol import speechHost
from speech.commands import (
	BreakCommand,
	CharacterModeCommand,
	IndexCommand,
	LangChangeCommand,
	PhonemeCommand,
	PitchCommand,
	RateCommand,
	VolumeCommand,
)

from ._speechPeers import HostSide


class HostRoleTestCase(unittest.TestCase):
	def setUp(self):
		self.side = HostSide()
		self.driver = self.side.driver

	def speak(self, sequence: list) -> dict:
		self.driver.speak(sequence)
		(message,) = self.driver.sent()
		return message


class TestSpeak(HostRoleTestCase):
	def test_commands_become_fields_of_each_text(self):
		self.side.connect()
		message = self.speak(
			[
				LangChangeCommand("de_DE"),
				"eins",
				IndexCommand(41),
				RateCommand(offset=10),
				PitchCommand(multiplier=1.5),
				CharacterModeCommand(True),
				"B",
				CharacterModeCommand(False),
				VolumeCommand(),
				RateCommand(),
				PitchCommand(),
				BreakCommand(250),
				LangChangeCommand(None),
				"zwei\x07",
				PhonemeCommand("təˈmɑːtoʊ", text="tomato"),
			],
		)
		self.assertEqual(
			message,
			{
				"type": "speak",
				"utterance": 1,
				"parts": [
					{"text": "eins", "lang": "de-DE"},
					{"mark": 1},
					{"text": "B", "lang": "de-DE", "by": {"rate": 10, "pitch": 25}, "characters": True},
					{"break": 250},
					{"text": "zwei "},
					{"phonemes": "təˈmɑːtoʊ", "text": "tomato"},
				],
			},
		)

	def test_nothing_to_say_is_done_at_once(self):
		self.side.connect()
		self.driver.speak([LangChangeCommand("de_DE"), ""])
		self.assertEqual(self.driver.sent(), [])
		self.assertEqual(self.side.reported(), ["end"])

	def test_before_the_output_of_the_client_nothing_is_sent(self):
		self.driver._startConnection()
		self.driver.speak(["early"])
		self.side.settle()
		self.assertEqual(self.driver.sent(), [])
		self.assertEqual(self.side.reported(), ["stopped"])

	def test_long_sequence_continues_in_further_utterances(self):
		self.side.connect()
		word = "wörter "
		self.driver.speak(
			[
				LangChangeCommand("de_DE"),
				IndexCommand(7),
				word * 20000,
				IndexCommand(8),
				"ende",
				IndexCommand(9),
			],
		)
		first, second, third = self.driver.sent()
		self.assertEqual([message["utterance"] for message in (first, second, third)], [1, 2, 3])
		texts = [
			part["text"] for message in (first, second, third) for part in message["parts"] if "text" in part
		]
		self.assertEqual("".join(texts), word * 20000 + "ende")
		self.assertTrue(all(len(text.encode("utf-8")) <= 65536 for text in texts))
		self.assertTrue(all(part["lang"] == "de-DE" for part in second["parts"] if "text" in part))
		# Marks are numbered within their utterance.
		self.assertEqual(first["parts"][0], {"mark": 1})
		self.assertEqual(third["parts"][-3::2], [{"mark": 1}, {"mark": 2}])
		self.side.receive({"type": "done", "utterance": 1, "reason": "end"})
		self.side.receive({"type": "done", "utterance": 2, "reason": "end"})
		self.assertEqual(self.side.reported(), ["mark 7"])
		self.side.receive({"type": "progress", "utterance": 3, "mark": 1})
		self.side.receive({"type": "done", "utterance": 3, "reason": "end"})
		self.assertEqual(self.side.reported(), ["mark 8", "mark 9", "end"])

	def test_cancelled_by_the_client_ends_every_utterance_at_once(self):
		self.side.connect()
		self.driver.speak(["x" * 70000, IndexCommand(5)])
		self.driver.sent()
		self.driver._onReceive(b'{"type":"done","utterance":1,"reason":"cancelled"}\n')
		# Before NVDA's main thread has cancelled its speech, the rest must not count any more.
		self.driver._onReceive(b'{"type":"done","utterance":2,"reason":"cancelled"}\n')
		self.driver._onReceive(b'{"type":"done","utterance":2,"reason":"end"}\n')
		self.assertEqual(self.side.reported(), [])
		self.side.settle()
		self.assertEqual(self.side.reported(), ["stopped"])

	def test_pause(self):
		self.side.connect()
		self.driver.pause(True)
		self.driver.pause(False)
		self.assertEqual(self.driver.sent(), [{"type": "pause", "on": True}, {"type": "pause", "on": False}])


class TestOutputOfTheClient(HostRoleTestCase):
	def test_commands_and_languages_follow_the_output(self):
		self.side.connect(features=("rate", "break"), languages=("de-DE", "en-US"))
		self.assertEqual(
			self.driver._get_supportedCommands(),
			{IndexCommand, LangChangeCommand, RateCommand, BreakCommand},
		)
		self.assertEqual(self.driver._get_language(), "de_DE")
		self.assertEqual(self.driver._get_availableLanguages(), {"de_DE", "en_US"})

	def test_settings_are_asked_for_after_every_output_that_names_attributes(self):
		self.side.connect(features=("attributes",))
		request = {"type": "attribute_request", "attribute": "supportedSettings"}
		self.side.receive({"type": "output", "languages": [], "voices": [], "features": ["attributes"]})
		self.assertEqual(self.driver.sent(), [request])
		self.side.receive({"type": "output", "languages": [], "voices": [], "features": []})
		self.assertEqual(self.driver.sent(), [])


class TestSounds(HostRoleTestCase):
	def test_tone_is_sent_within_the_limits(self):
		self.side.connect()
		self.assertFalse(self.driver.handle_decideBeep(hz=30000.4, length=5000, left=120, right=-1))
		self.assertEqual(
			self.driver.sent(),
			[{"type": "tone", "hz": 20000, "ms": 2000, "left": 100, "right": 0}],
		)

	def test_own_sound_is_sent_by_name_and_any_other_file_plays_here(self):
		self.side.connect()
		self.assertFalse(self.driver.handle_decidePlayWaveFile(fileName="/nvda/waves/error.wav"))
		self.assertEqual(self.driver.sent(), [{"type": "sound", "name": "error"}])
		self.assertTrue(self.driver.handle_decidePlayWaveFile(fileName="/elsewhere/error.wav"))
		self.assertTrue(self.driver.handle_decidePlayWaveFile(fileName="/nvda/waves/not a name.wav"))
		self.assertEqual(self.driver.sent(), [])

	def test_client_without_tones_and_sounds_leaves_them_here(self):
		self.side.connect(features=())
		self.assertTrue(self.driver.handle_decideBeep(hz=440, length=100))
		self.assertTrue(self.driver.handle_decidePlayWaveFile(fileName="/nvda/waves/error.wav"))
		self.assertEqual(self.driver.sent(), [])


class TestClientWatch(unittest.TestCase):
	def setUp(self):
		self.watch = speechHost.ClientWatch()
		self.watch.connected(0.0)

	def test_no_ping_before_the_output_and_lost_without_it(self):
		self.assertIsNone(self.watch.tick(1.0))
		self.assertIsNone(self.watch.tick(14.5))
		self.assertEqual(self.watch.tick(15.0), speechHost.LOST)
		self.assertIsNone(self.watch.tick(15.5))

	def test_answered_pings_go_on(self):
		self.watch.heard(output=True)
		for second in range(1, 20):
			self.assertEqual(self.watch.tick(float(second)), speechHost.PING)
			self.watch.heard()

	def test_silent_client_is_lost_once(self):
		self.watch.heard(output=True)
		self.assertEqual(self.watch.tick(1.0), speechHost.PING)
		self.assertEqual(self.watch.tick(5.5), speechHost.PING)
		self.assertEqual(self.watch.tick(6.0), speechHost.LOST)
		self.assertIsNone(self.watch.tick(6.5))
