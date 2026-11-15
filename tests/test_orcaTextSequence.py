"""Run the actual speech callback with observable NVDA boundary doubles."""

from __future__ import annotations

import ast
import unittest
from pathlib import Path
from types import SimpleNamespace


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
		method = next(
			node for node in cls.body if isinstance(node, ast.FunctionDef) and node.name == "_speak"
		)
		self.processed = []
		self.output = []
		self.remapped = []
		self.begun = []

		def process(language, text, level):
			self.processed.append((language, text, level))
			return f"processed:{text}"

		def remap(sequence, callback):
			self.remapped.append((sequence, callback))
			return sequence

		namespace = {
			"SpeechSequence": list,
			"LangChangeCommand": Language,
			"CharacterModeCommand": CharacterMode,
			"characterProcessing": SimpleNamespace(SymbolLevel=SimpleNamespace(ALL=300, NONE=0)),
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
		exec(compile(ast.Module(body=[method], type_ignores=[]), str(path), "exec"), namespace)  # noqa: S102
		self.speak = namespace[method.name]
		self.remote = SimpleNamespace(
			_utterances=SimpleNamespace(begin=self.begun.append, bind=lambda cb: cb), _sendIndex=object()
		)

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
			["processed:eins;  ", mark, english, "processed:two;  ", on, ";", off, reset, "processed:drei;  "],
			self.output[0],
		)
		self.assertIs(mark, self.remapped[0][0][1])
		self.assertIs(self.remote._sendIndex, self.remapped[0][1])
		self.assertEqual("eins;", sequence[0])

	def test_none_is_processed_not_treated_as_opt_out(self):
		self.speak(self.remote, ["a;b"], 9, "none")
		self.assertEqual([("de", "a;b", 0)], self.processed)
