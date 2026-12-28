"""Voice rollback must not overwrite a new local selection or new synthesizer."""

from __future__ import annotations

import unittest

from lib.protocol.voiceSelection import HostVoice


class Driver:
	def __init__(self):
		self.voice = "de"
		self.availableVoices = {"de": object(), "en": object(), "fr": object()}

	def saveSettings(self):
		pass


class HostVoiceTests(unittest.TestCase):
	def test_multiple_remote_choices_restore_original(self):
		state, driver = HostVoice(lambda: None), Driver()
		self.assertTrue(state.apply(driver, "en"))
		self.assertTrue(state.apply(driver, "fr"))
		state.restore()
		self.assertEqual("de", driver.voice)

	def test_local_change_supersedes_remote_baseline(self):
		state, driver = HostVoice(lambda: None), Driver()
		state.apply(driver, "en")
		driver.voice = "fr"
		state.restore()
		self.assertEqual("fr", driver.voice)
		state.apply(driver, "en")
		state.restore()
		self.assertEqual("fr", driver.voice)

	def test_new_synthesizer_is_not_restored_to_old_voice(self):
		state, old, new = HostVoice(lambda: None), Driver(), Driver()
		state.apply(old, "en")
		new.voice = "fr"
		state.restore()
		self.assertEqual("fr", new.voice)

	def test_removed_original_voice_does_not_break_speech(self):
		state, driver = HostVoice(lambda: None), Driver()
		state.apply(driver, "en")
		del driver.availableVoices["de"]
		state.restore()
		self.assertEqual("en", driver.voice)
		self.assertFalse(state.applied)
