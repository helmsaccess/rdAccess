"""Run the actual speech callback with observable NVDA boundary doubles."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import MethodType, SimpleNamespace


class Language:
	def __init__(self, lang):
		self.lang = lang


class CharacterMode:
	def __init__(self, state):
		self.state = state


class OrcaTextSequenceTests(unittest.TestCase):
	def setUp(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		)
		tree = ast.parse(path.read_text())
		cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
		methods = [
			node
			for node in cls.body
			if isinstance(node, ast.FunctionDef) and node.name in ("_speak", "_speakSequence")
		]
		self.processed = []
		self.output = []
		self.remapped = []
		self.begun = []
		self.warnings = []

		def process(language, text, level):
			self.processed.append((language, text, level))
			return f"processed:{text}"

		def remap(sequence, callback):
			self.remapped.append((sequence, callback))
			return sequence

		namespace = {
			"log": SimpleNamespace(warning=self.warnings.append),
			"languageHandler": SimpleNamespace(
				normalizeLanguage=lambda lang: {"en-us": "en_US", "de-de": "de_DE", "x-western": None}.get(
					lang, lang
				)
			),
			"keyLabels": SimpleNamespace(localizedKeyLabels={"control": "Steuerung", "delete": "Entfernen"}),
			"orcaText": SimpleNamespace(keyParts=lambda value: tuple(value.split("_"))),
			"SpeechSequence": list,
			"LangChangeCommand": Language,
			"CharacterModeCommand": CharacterMode,
			"characterProcessing": SimpleNamespace(
				SymbolLevel=SimpleNamespace(ALL=300, NONE=0), processSpeechSymbol=lambda _language, text: text
			),
			"configuration": SimpleNamespace(getIncomingSpeechPitchChange=lambda **_kwargs: 0),
			"speech": SimpleNamespace(
				getCurrentLanguage=lambda: "de",
				processText=process,
				speech=SimpleNamespace(
					_speechState=SimpleNamespace(),
					CHUNK_SEPARATOR="  ",
					_manager=SimpleNamespace(speak=lambda sequence, **_kwargs: self.output.append(sequence)),
				),
			),
			"protocol": SimpleNamespace(speech=SimpleNamespace(remapIndexesToCallbacks=remap)),
			"Spri": SimpleNamespace(NORMAL=0),
		}
		exec(compile(ast.Module(body=methods, type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		self.speechApi = namespace["speech"]
		self.symbols = namespace["characterProcessing"]
		self.speak = namespace["_speak"]
		utterances = SimpleNamespace(active=None, bind=lambda cb: cb)

		def begin(utterance):
			self.begun.append(utterance)
			utterances.active = utterance

		utterances.begin = begin
		self.remote = SimpleNamespace(_utterances=utterances, _sendIndex=object())

		self.remote._speakSequence = MethodType(namespace["_speakSequence"], self.remote)

	def test_windows_sequence_unchanged_without_opt_in(self):
		sequence = ["already processed", object()]
		self.speak(self.remote, sequence, 7)
		self.assertIs(sequence, self.output[0])
		self.assertEqual([], self.processed)
		self.assertEqual([7], self.begun)

	def test_language_character_mode_and_marks_preserved(self):
		mark = object()
		english = Language("en")
		reset = Language(None)
		on, off = CharacterMode(True), CharacterMode(False)
		sequence = ["eins;", mark, english, "two;", on, ";", off, reset, "drei;"]
		self.speak(self.remote, sequence, 8, "all")
		self.assertEqual([("de", "eins;", 300), ("en", "two;", 300), ("de", "drei;", 300)], self.processed)
		self.assertEqual(
			[
				"processed:eins;  ",
				mark,
				english,
				"processed:two;  ",
				on,
				";",
				off,
				self.output[0][7],
				"processed:drei;  ",
			],
			self.output[0],
		)
		self.assertEqual("de", self.output[0][7].lang)
		self.assertIsNone(reset.lang)
		self.assertIs(mark, self.remapped[0][0][1])
		self.assertIs(self.remote._sendIndex, self.remapped[0][1])
		self.assertEqual("eins;", sequence[0])

	def test_orca_languages_normalize_and_reset_without_mutating_wire_commands(self):
		commands = [Language("en-us"), Language(None), Language("x-western")]
		self.speak(self.remote, commands, 9, "none")
		self.assertEqual(["en_US", "de", "de"], [item.lang for item in self.output[0]])
		self.assertEqual(["en-us", None, "x-western"], [item.lang for item in commands])

	def test_character_symbol_name_is_spoken_outside_character_mode(self):
		self.symbols.processSpeechSymbol = lambda _language, text: {" ": "Leerzeichen", ";": "Semikolon"}.get(
			text, text
		)
		for symbol, expected in ((" ", "Leerzeichen"), (";", "Semikolon")):
			with self.subTest(symbol=symbol):
				mark = object()
				self.speak(self.remote, [CharacterMode(True), symbol, mark], 10, "none")
				result = self.output[-1]
				self.assertFalse(result[1].state)
				self.assertEqual(expected + "  ", result[2])
				self.assertTrue(result[3].state)
				self.assertIs(mark, result[4])

	def test_key_labels_are_localized_without_normal_symbol_filter(self):
		mark = object()
		self.speak(self.remote, ["control_delete", mark], 11, None, True)
		self.assertEqual(["Steuerung Entfernen  ", mark], self.output[-1])
		self.assertEqual([], self.processed)

	def test_explicit_character_uses_nvda_spelling_and_keeps_marks(self):
		calls = []
		spelling = [object(), "Leerzeichen", object()]

		def spell(text, **kwargs):
			calls.append((text, kwargs))
			return iter(spelling)

		self.speechApi.getSpellingSpeech = spell
		mark = object()
		self.speak(self.remote, [" ", mark], 12, None, False, True)
		self.assertEqual([(" ", {"locale": "de", "endsUtterance": False})], calls)
		self.assertEqual([*spelling, mark], self.output[-1])
		self.assertEqual([], self.processed)

	def test_default_voice_flag_restores_before_speaking(self):
		selected = []
		self.remote._selectOrcaVoice = lambda voice: selected.append(voice) or True
		self.speak(self.remote, ["local default"], 13, voiceDefault=True)
		self.assertEqual([None], selected)
		self.assertEqual([["local default"]], self.output)

	def test_none_is_processed_not_treated_as_opt_out(self):
		self.speak(self.remote, ["a;b"], 9, "none")
		self.assertEqual([("de", "a;b", 0)], self.processed)

	def test_orca_synth_failure_rejects_current_utterance_without_text_logging(self):
		indices = []
		self.remote._sendIndex = lambda *args: indices.append(args)

		def fail(*_args, **_kwargs):
			raise RuntimeError("private synthesizer text")

		cancelled = []
		self.speechApi.speech._manager.cancel = lambda: cancelled.append(True)
		self.speechApi.speech._manager.speak = fail
		self.speak(self.remote, ["fixed probe"], 31, "none")
		self.assertEqual([True], cancelled)
		self.assertEqual([(0, 31)], indices)
		self.assertEqual(1, len(self.warnings))
		self.assertNotIn("private", self.warnings[0])
		self.speechApi.speech._manager.speak = lambda seq, **_kw: self.output.append(seq)
		self.speak(self.remote, ["next probe"], 32, "none")
		self.assertEqual(1, len(self.output))

	def test_windows_synth_failure_keeps_existing_exception_path(self):
		def fail(*_args, **_kwargs):
			raise RuntimeError("synthetic failure")

		self.speechApi.speech._manager.speak = fail
		with self.assertRaises(RuntimeError):
			self.speak(self.remote, ["fixed probe"], 33)
		self.assertEqual([], self.warnings)

	def test_preparation_failure_does_not_cancel_another_utterance(self):
		indices = []
		self.remote._utterances.active = 40
		self.remote._sendIndex = lambda *args: indices.append(args)
		self.speechApi.speech._manager.cancel = lambda: self.fail("unrelated utterance cancelled")

		def fail(*_args, **_kwargs):
			raise ValueError("synthetic preparation failure")

		self.speechApi.processText = fail
		self.speak(self.remote, ["fixed probe"], 41, "none")
		self.assertEqual([(0, 41)], indices)
		self.assertEqual(40, self.remote._utterances.active)

	def test_failed_local_cancel_still_rejects_remote_utterance(self):
		indices = []
		self.remote._sendIndex = lambda *args: indices.append(args)

		def fail(*_args, **_kwargs):
			raise RuntimeError("synthetic driver failure")

		self.speechApi.speech._manager.speak = fail
		self.speechApi.speech._manager.cancel = fail
		with self.assertRaises(RuntimeError):
			self.speak(self.remote, ["fixed probe"], 42, "none")
		self.assertEqual([(0, 42)], indices)


class OrcaCommandValidationTests(unittest.TestCase):
	def test_invalid_key_never_enters_main_thread_queue(self):
		from lib.protocol import orcaText

		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		)
		tree = ast.parse(path.read_text())
		cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
		method = next(
			node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "_command_speak"
		)
		method.decorator_list = []
		namespace = {
			"SpeechSequence": list,
			"orcaText": orcaText,
			"protocol": SimpleNamespace(
				utterances=SimpleNamespace(SpeechUtterances=SimpleNamespace(validate=lambda _value: None))
			),
		}
		exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		queued = []
		remote = SimpleNamespace(
			_speak=object(), _queueFunctionOnMainThread=lambda *args, **_kwargs: queued.append(args)
		)
		command = namespace[method.name]
		for value in ("", "a\n", "x" * 129):
			with self.subTest(value=value), self.assertRaises(ValueError):
				command(remote, [value], 12, orcaKey=True)
		self.assertEqual([], queued)
		command(remote, ["control_delete"], 13, orcaKey=True)
		self.assertEqual(1, len(queued))
		# Ordinary Windows speech is not constrained by the SSIP key label limit.
		command(remote, ["x" * 200], 14)
		self.assertEqual(2, len(queued))


class OrcaVoiceSelectionTests(unittest.TestCase):
	def test_permission_and_current_catalog_gate_voice_change(self):
		path = (
			Path(__file__).resolve().parents[1]
			/ "addon/globalPlugins/rdAccess/handlers/remoteSpeechHandler.py"
		)
		tree = ast.parse(path.read_text())
		cls = next(node for node in tree.body if isinstance(node, ast.ClassDef))
		method = next(
			node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "_selectOrcaVoice"
		)
		allowed = [False]
		namespace = {
			"configuration": SimpleNamespace(getDriverSettingsManagement=lambda: allowed[0]),
			"log": SimpleNamespace(warning=lambda _message: None),
		}
		exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		driver = SimpleNamespace(voice="old", availableVoices={"new": object()})
		from lib.protocol.orcaVoice import VoiceSelection

		remote = SimpleNamespace(_driver=driver, _orcaVoices=VoiceSelection())
		select = namespace[method.name]
		self.assertFalse(select(remote, "new"))
		self.assertEqual("old", driver.voice)
		allowed[0] = True
		self.assertFalse(select(remote, "stale"))
		self.assertEqual("old", driver.voice)
		self.assertTrue(select(remote, "new"))
		self.assertEqual("new", driver.voice)
