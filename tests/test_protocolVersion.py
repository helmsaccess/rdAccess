# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Unit tests for the protocol_version exchange and the checks that depend on it."""

from __future__ import annotations

import json
import unittest

import queueHandler
import ui
from lib import protocol

from tests._fakes import FakeHandlerBase, helloLine, jsonLine, speakLine


class Recorder(FakeHandlerBase):
	def __init__(self, verified: bool = False):
		self.speaks: list[list] = []
		super().__init__(verified=verified)

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _command_speak(self, sequence: list, utterance: int):
		self.speaks.append(sequence)


class ProtocolVersionTestCase(unittest.TestCase):
	def setUp(self):
		self.handler = Recorder()
		self.addCleanup(self.handler.terminate)
		ui.messages.clear()
		queueHandler.queuedFunctions.clear()

	def shownMessages(self) -> list[str]:
		queueHandler.pumpAll()
		return list(ui.messages)


class TestHello(ProtocolVersionTestCase):
	def test_exact_version_is_accepted(self):
		self.handler._onReceive(helloLine(software="orca-remote 0.4.0"))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(self.handler.peerSoftware, "orca-remote 0.4.0")
		self.handler._onReceive(speakLine(["hello"]))
		self.assertEqual(self.handler.speaks, [["hello"]])

	def test_protocol_version_is_three(self):
		self.assertEqual(protocol.PROTOCOL_VERSION, 3)

	def test_hello_can_follow_a_connection_again(self):
		self.handler._onReceive(helloLine(software="a"))
		self.handler._onReceive(helloLine(software="b"))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(self.handler.peerSoftware, "b")

	def test_other_version_disconnects_and_names_both_sides(self):
		self.handler._onReceive(helloLine(version=2, software="rdAccess 2.0.5-orca.23"))
		self.assertEqual(self.handler.disconnects, 1)
		(message,) = self.shownMessages()
		self.assertIn("rdAccess 2.0.5-orca.23", message)
		self.assertIn("protocol 2", message)
		self.assertIn("protocol 3", message)
		self.assertIn("rdAccess 0.0-test / NVDA 2026.1.0-test", message)

	def test_newer_version_is_rejected_too(self):
		self.handler._onReceive(helloLine(version=4))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(len(self.shownMessages()), 1)

	def test_nothing_is_handled_after_a_rejected_hello(self):
		self.handler._onReceive(helloLine(version=2) + speakLine(["late"]))
		self.assertEqual(self.handler.speaks, [])

	def test_channel_mismatch_disconnects(self):
		self.handler._onReceive(helloLine(channel="NVDA-BRAILLE"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(len(self.shownMessages()), 1)

	def test_peer_of_an_earlier_protocol_is_named(self):
		# Earlier peers start with a binary frame or send a hello without software.
		for first in (
			b"S@\x01\x00x\n",
			jsonLine("protocol_version", version=2, channel="NVDA-SPEECH"),
		):
			with self.subTest(first=first[:20]):
				ui.messages.clear()
				handler = Recorder()
				self.addCleanup(handler.terminate)
				handler._onReceive(first)
				self.assertEqual(handler.disconnects, 1)
				(message,) = self.shownMessages()
				self.assertIn("protocol 3", message)
				self.assertIn("rdAccess 0.0-test", message)
		self.assertIn("protocol 2", message)

	def test_defect_after_the_hello_is_not_reported_as_version_mismatch(self):
		self.handler._onReceive(helloLine() + b"{not json\n")
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.shownMessages(), [])

	def test_invalid_software_disconnects(self):
		for software in (None, 5, "", "a\x07b", "x" * 129):
			with self.subTest(software=software):
				handler = Recorder()
				self.addCleanup(handler.terminate)
				handler._onReceive(
					jsonLine("protocol_version", version=3, channel="NVDA-SPEECH", software=software)
				)
				self.assertEqual(handler.disconnects, 1)

	def test_software_of_128_characters_is_accepted(self):
		self.handler._onReceive(helloLine(software="x" * 128))
		self.assertEqual(self.handler.disconnects, 0)

	def test_hello_without_software_or_channel_is_a_protocol_error(self):
		self.handler._onReceive(jsonLine("protocol_version", version=3))
		self.assertEqual(self.handler.disconnects, 1)

	def test_message_before_hello_is_rejected(self):
		self.handler._onReceive(speakLine(["too early"]))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler.speaks, [])

	def test_attribute_before_hello_is_rejected(self):
		self.handler._onReceive(jsonLine("attribute_value", attribute="language", value="de"))
		self.assertEqual(self.handler.disconnects, 1)

	def test_unknown_type_after_hello_is_rejected(self):
		self.handler._onReceive(helloLine() + b'{"type": "ping"}\n')
		self.assertEqual(self.handler.disconnects, 1)

	def test_error_is_logged_without_payload(self):
		from logHandler import log

		log.records.clear()
		self.handler._onReceive(speakLine(["secret text"]))
		self.assertTrue(any(level == "error" for level, _ in log.records))
		self.assertFalse(any("secret text" in message for _, message in log.records))


class TestSendHello(unittest.TestCase):
	def test_hello_is_one_json_line_with_the_channel(self):
		handler = FakeHandlerBase()
		handler.driverType = protocol.DriverType.BRAILLE
		self.addCleanup(handler.terminate)
		handler.sendHello()
		(written,) = handler._dev.writes
		self.assertTrue(written.endswith(b"\n"))
		self.assertEqual(
			json.loads(written),
			{
				"type": "protocol_version",
				"version": 3,
				"channel": "NVDA-BRAILLE",
				"software": "rdAccess 0.0-test / NVDA 2026.1.0-test",
			},
		)

	def test_retired_negotiation_is_gone(self):
		for name in (
			"pushProtocolVersion",
			"_sendJson",
			"_notePeerProtocolVersion",
			"_peerProtocolVersion",
			"nvdaVersion",
			"rdAccessVersion",
		):
			with self.subTest(name=name):
				self.assertFalse(hasattr(protocol.RemoteProtocolHandler, name))
		self.assertFalse(hasattr(protocol, "legacy"))
		self.assertNotIn("PING", protocol.RdMessageType.__members__)
