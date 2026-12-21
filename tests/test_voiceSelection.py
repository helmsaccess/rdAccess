"""Voice rollback must not overwrite a new local selection or new synthesizer."""

from __future__ import annotations

import unittest
from types import SimpleNamespace

from lib.protocol.voiceSelection import VoiceSelection


class VoiceSelectionTests(unittest.TestCase):
	def driver(self):
		return SimpleNamespace(voice="de", availableVoices={"de": object(), "en": object(), "fr": object()})

	def test_multiple_remote_choices_restore_original(self):
		state, driver = VoiceSelection(), self.driver()
		self.assertTrue(state.select(driver, "en", True))
		self.assertTrue(state.select(driver, "fr", True))
		self.assertTrue(state.select(driver, None, True))
		self.assertEqual("de", driver.voice)

	def test_local_change_supersedes_remote_baseline(self):
		state, driver = VoiceSelection(), self.driver()
		state.select(driver, "en", True)
		driver.voice = "fr"
		state.select(driver, None, True)
		self.assertEqual("fr", driver.voice)
		state.select(driver, "en", True)
		state.select(driver, None, True)
		self.assertEqual("fr", driver.voice)

	def test_new_synthesizer_is_not_restored_to_old_voice(self):
		state, old, new = VoiceSelection(), self.driver(), self.driver()
		state.select(old, "en", True)
		new.voice = "fr"
		state.select(new, None, True)
		self.assertEqual("fr", new.voice)

	def test_permission_revocation_allows_cleanup_only(self):
		state, driver = VoiceSelection(), self.driver()
		state.select(driver, "en", True)
		self.assertFalse(state.select(driver, "fr", False))
		self.assertEqual("en", driver.voice)
		self.assertTrue(state.select(driver, None, False))
		self.assertEqual("de", driver.voice)

	def test_removed_original_voice_does_not_break_speech(self):
		state, driver = VoiceSelection(), self.driver()
		state.select(driver, "en", True)
		del driver.availableVoices["de"]
		self.assertTrue(state.select(driver, None, True))
		self.assertEqual("en", driver.voice)

	def test_default_speech_does_not_require_optional_voice_setting(self):
		state = VoiceSelection()
		no_voice = SimpleNamespace()
		self.assertTrue(state.select(no_voice, None, False))
		old = self.driver()
		self.assertTrue(state.select(old, "en", True))
		self.assertTrue(state.select(no_voice, None, False))
