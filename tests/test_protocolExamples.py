# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""The example files of the protocol, run against both ends of the speech channel.

``tests/protocol`` is the unchanged copy of the files every implementation shares.
Not run here, because the add-on has no counterpart:

* ``calculation.json``: ``percent``, ``ssip`` and ``host_offsets`` convert the values of
  Speech Dispatcher, ``voice_choice`` chooses among the voice sets of the Linux server.
* ``lifecycle.json``: client traces marked ``several_orders``. NVDA gets every utterance
  as one order.

How the traces of ``lifecycle.json`` are read for NVDA is described at the tests.
"""

from __future__ import annotations

import unittest

import queueHandler
import ui
from lib import protocol
from lib.protocol import speechMessages
from lib.protocol.serializer import LineReader, RdJSONSerializer
from speech.commands import IndexCommand

from ._fakes import FakeHandlerBase
from ._speechPeers import ClientSide, HostSide, Voice
from .protocol import examples

MESSAGES = examples.load("messages")


class HelloExamples(unittest.TestCase):
	def test_first_line_of_the_peer(self):
		for example in MESSAGES["hello"]:
			with self.subTest(example["name"]):
				ui.messages.clear()
				queueHandler.queuedFunctions.clear()
				protocol.forgetRefusals()
				handler = FakeHandlerBase(verified=False)
				handler._onReceive(examples.line(example))
				queueHandler.pumpAll()
				announced = " ".join(ui.messages)
				result = example["result"]
				self.assertEqual(handler._peerVerified, result == "accepted")
				self.assertEqual(handler.disconnects, 0 if result == "accepted" else 1)
				self.assertEqual("on the remote computer." in announced, result == "peer is older")
				self.assertEqual("on this computer." in announced, result == "peer is newer")
		protocol.forgetRefusals()


class MessageExamples(unittest.TestCase):
	def disconnectsOfClient(self, example) -> int:
		side = ClientSide()
		self.addCleanup(side.close)
		handler, _output = side.connect()
		handler._onReceive(examples.line(example))
		side.settle()
		return handler.disconnects

	def disconnectsOfHost(self, example) -> int:
		side = HostSide()
		side.connect()
		side.driver._onReceive(examples.line(example))
		side.settle()
		return side.driver.disconnects

	def test_messages_of_the_server_at_the_client(self):
		for example in MESSAGES["host"]["valid"]:
			with self.subTest(example["name"]):
				self.assertEqual(self.disconnectsOfClient(example), 0)
		for example in MESSAGES["host"]["invalid"]:
			with self.subTest(example["name"]):
				self.assertEqual(self.disconnectsOfClient(example), 1)

	def test_messages_of_the_client_at_the_server(self):
		for example in MESSAGES["client"]["valid"]:
			with self.subTest(example["name"]):
				self.assertEqual(self.disconnectsOfHost(example), 0)
		for example in MESSAGES["client"]["invalid"]:
			with self.subTest(example["name"]):
				self.assertEqual(self.disconnectsOfHost(example), 1)

	def test_messages_are_written_without_superfluous_fields(self):
		for parse, group in (
			(speechMessages.parseHostMessage, MESSAGES["host"]["valid"]),
			(speechMessages.parseClientMessage, MESSAGES["client"]["valid"]),
		):
			for example in group:
				with self.subTest(example["name"]):
					fields = dict(example["message"])
					kind = protocol.RdMessageType(fields.pop("type"))
					written, writtenFields = speechMessages.messageFields(parse(kind, fields))
					expected = example.get("canonical", example["message"])
					self.assertEqual({"type": written.value, **writtenFields}, expected)

	def test_attributes_need_a_client_that_names_them(self):
		for example in MESSAGES["host"]["invalid_without_attributes"]:
			with self.subTest(example["name"]):
				side = HostSide()
				side.connect(features=())
				side.driver.sendMessage(
					protocol.RdMessageType(example["message"]["type"]),
					**{name: value for name, value in example["message"].items() if name != "type"},
				)
				self.assertEqual(side.driver.sent(), [])
				# Nor does the server take one from such a client.
				side.receive({"type": "attribute_value", "attribute": "supportedSettings", "value": []})
				self.assertEqual(side.driver.disconnects, 1)


class FramingExamples(unittest.TestCase):
	def test_streams(self):
		for example in examples.load("framing"):
			with self.subTest(example["name"]):
				if "hex" in example:
					stream = bytes.fromhex(example["hex"])
				else:
					stream = "".join(example["pieces"]).encode("utf-8")
				block = example.get("block", len(stream))
				reader = LineReader(RdJSONSerializer())

				def read(stream=stream, block=block, reader=reader):
					return [
						obj.get("type")
						for start in range(0, len(stream), block)
						for obj in reader.feed(stream[start : start + block])
					]

				expected = example["types"]
				if expected == "protocol error":
					self.assertRaises(protocol.ProtocolError, read)
				elif isinstance(expected, int):
					self.assertEqual(len(read()), expected)
				else:
					self.assertEqual(read(), expected)


class CalculationExamples(unittest.TestCase):
	def setUp(self):
		self.examples = examples.load("calculation")

	def test_heard_value(self):
		for example in self.examples["heard"]:
			with self.subTest(example):
				self.assertEqual(
					speechMessages.heard(example["local"], *example["offsets"]), example["result"]
				)

	def test_language_to_speak_with(self):
		for example in self.examples["languages"]:
			with self.subTest(example):
				self.assertEqual(
					speechMessages.findLanguage(example["wanted"], example["known"]),
					example["used"],
				)


class ClientLifecycleExamples(unittest.TestCase):
	"""The traces of a client, with NVDA's speech manager in the place of the synthesizer.

	* An utterance is one order to the speech manager, and only one remote order is with the
	manager at a time. A text of ``speaks`` is therefore handed over when the utterances
	before it have ended: never earlier than the trace says, in its order, and at once when
	the speech manager is free. An utterance cancelled while it waits is never handed over.
	* ``synthesizer`` is what the speech manager tells the add-on: a mark is the callback of
	that mark, ``end`` the callback at the end of the order, ``stopped`` NVDA's notification
	that speech was cancelled. NVDA has no later ``stopped`` for an order that is not
	speaking any more.
	* After a pause NVDA continues at the same place (no ``speaks_again``); events that name
	the remaining text belong to the order that is still speaking.
	* ``silenced`` is checked for events of the server and the end of the connection, and
	only while an order of this connection is with the speech manager: the add-on does not
	silence speech that is not its own.
	* ``output`` is noticed with the next ``ping``, which is how NVDA's changes of voice
	reach the server. Only languages and voices are compared; the features are NVDA's.
	"""

	def test_traces(self):
		for trace in examples.load("lifecycle")["client"]:
			if trace.get("several_orders"):
				continue
			with self.subTest(trace["name"]):
				self.run_trace(trace)

	def run_trace(self, trace):
		side = ClientSide()
		self.addCleanup(side.close)
		handler, (self.firstOutput,) = side.connect()
		# The texts NVDA has to be given, in their order.
		expected: list[str] = []
		continues = False
		ended = False
		for repeated in trace["steps"]:
			for number in range(1, repeated.get("repeat", 1) + 1):
				step = examples.numbered(repeated, number)
				speaking = side.current is not None
				silenced = side.silenced
				if step.get("host", {}).get("type") == "cancel":
					# An utterance cancelled while it waits is never handed over.
					del expected[len(side.orders) :]
				sent = self.event(side, handler, step, continues)
				continues = continues or "speaks_again" in step
				expected += step.get("speaks", [])
				ended = ended or "closed" in step or bool(step.get("protocol_error"))
				self.assertEqual(sent, step.get("client", []), step)
				self.assertEqual(handler.disconnects, 1 if step.get("protocol_error") else 0, step)
				if "synthesizer" not in step and speaking and step.get("silenced"):
					self.assertGreater(side.silenced, silenced, step)
				spoken = [side.text(order) for order in side.orders]
				# Never earlier than the trace says, and in its order.
				self.assertEqual(spoken, expected[: len(spoken)], step)
				if not ended and side.current is None:
					# Nothing waits while NVDA is free to speak.
					self.assertEqual(spoken, expected, step)

	def event(self, side: ClientSide, handler, step, continues: bool) -> list[dict]:
		if "host" in step:
			handler._onReceive(examples.line({"message": step["host"]}))
			side.settle()
		elif "closed" in step:
			handler.terminate()
			side.settle()
		elif "output" in step:
			side.synth.availableVoices.clear()
			side.synth.availableVoices["voice"] = Voice("Voice", step["output"]["languages"][0])
			side.language = step["output"]["languages"][0]
			side.settingsPermitted = False
			handler._onReceive(b'{"type":"ping"}\n')
			side.settle()
			sent = handler.sent()
			self.assertEqual(sent.pop(0), {"type": "pong"})
			# The features are those of NVDA's synthesizer, as in the first output.
			self.assertEqual([message.pop("features") for message in sent], [self.firstOutput["features"]])
			return [{**message, "features": step["output"]["features"]} for message in sent]
		else:
			event = step["synthesizer"]
			current = side.current is not None and (side.text(side.current) == event["text"] or continues)
			if "mark" in event:
				if current:
					side.reach(event["mark"])
			elif event["event"] == "end":
				self.assertTrue(current, step)
				side.reach(0)
			elif current:
				side.cancelledLocally()
		return handler.sent()


class HostLifecycleExamples(unittest.TestCase):
	"""The traces of a server, with NVDA as the program that speaks.

	``mark <name>`` is NVDA's index reached, ``end`` its done speaking. ``stopped`` is NVDA
	giving up its speech after a ``done`` it did not ask for, or the notification that the
	client is gone. NVDA has no ``begin``, and it needs no report for its own cancel.
	"""

	def test_traces(self):
		for trace in examples.load("lifecycle")["host"]:
			with self.subTest(trace["name"]):
				self.run_trace(trace)

	def run_trace(self, trace):
		side = HostSide()
		side.connect()
		numbers: dict[str, int] = {}
		indexes: dict[str, int] = {}
		for step in trace["steps"]:
			expected = [report for report in step.get("reports", []) if report != "begin"]
			if "speak" in step:
				sequence: list = ["text"]
				for position, name in enumerate(step["speak"]["marks"], 1):
					numbers[name] = position
					# NVDA's own indexes are not the numbers of the marks.
					indexes[name] = 100 * step["speak"]["utterance"] + position
					sequence += [IndexCommand(indexes[name]), "text"]
				side.driver.speak(sequence)
				(message,) = side.driver.sent()
				self.assertEqual(message["utterance"], step["speak"]["utterance"])
			elif "cancel" in step:
				side.driver.cancel()
				self.assertEqual(side.driver.sent(), [{"type": "cancel"}])
				expected = []
			elif "closed" in step:
				side.driver._handleRemoteDisconnect()
				expected = ["disconnected"]
			else:
				message = dict(step["client"])
				if isinstance(message.get("mark"), str):
					message["mark"] = numbers[message["mark"]]
				side.receive(message)
				if step.get("protocol_error"):
					# The driver tells NVDA that its client is gone.
					expected = [*expected, "disconnected"]
			expected = [
				f"mark {indexes[report[5:]]}" if report.startswith("mark ") else report for report in expected
			]
			self.assertEqual(side.reported(), expected, step)
			self.assertEqual(side.driver.disconnects, 1 if step.get("protocol_error") else 0, step)
