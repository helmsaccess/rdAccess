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
	def _command_speak(self, utterance: int, parts: list):
		self.speaks.append([part["text"] for part in parts])


class ProtocolVersionTestCase(unittest.TestCase):
	def setUp(self):
		self.handler = Recorder()
		self.addCleanup(self.handler.terminate)
		ui.messages.clear()
		queueHandler.queuedFunctions.clear()
		protocol.forgetRefusals()

	def shownMessages(self) -> list[str]:
		queueHandler.pumpAll()
		return list(ui.messages)


class TestHello(ProtocolVersionTestCase):
	def test_exact_version_is_accepted(self):
		self.handler._onReceive(helloLine(software="orca-remote 0.4.0"))
		self.assertEqual(self.handler.disconnects, 0)
		self.assertEqual(self.handler.peerSoftware, "orca-remote 0.4.0")
		self.handler._onReceive(speakLine("hello"))
		self.assertEqual(self.handler.speaks, [["hello"]])

	def test_protocol_version_is_four(self):
		self.assertEqual(protocol.PROTOCOL_VERSION, 4)

	def test_second_hello_on_a_connection_is_a_protocol_error(self):
		self.handler._onReceive(helloLine(software="a"))
		self.handler._onReceive(helloLine(software="b"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler.peerSoftware, "a")
		self.assertEqual(self.shownMessages(), [])

	def test_older_peer_version_asks_to_update_the_remote_computer(self):
		self.handler._onReceive(helloLine(version=2, software="rdAccess 2.0.5-orca.23"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(
			self.shownMessages(),
			[
				"Remote session refused: rdAccess 2.0.5-orca.23 on the remote computer and "
				"RD Access Orca Mod 0.0-test on this computer do not work together. "
				"Update the add-on on the remote computer.",
			],
		)

	def test_a_refused_channel_is_not_detected_until_forgotten(self):
		driverType = self.handler.driverType
		self.assertFalse(protocol.isRefused(driverType))
		self.handler._onReceive(helloLine(version=5, software="Orca Remote 9.0"))
		self.assertTrue(protocol.isRefused(driverType))
		self.assertFalse(protocol.isRefused(next(t for t in protocol.DriverType if t != driverType)))
		protocol.forgetRefusals()
		self.assertFalse(protocol.isRefused(driverType))

	def test_newer_peer_version_asks_to_update_this_computer(self):
		self.handler._onReceive(helloLine(version=5, software="Orca Remote 9.0"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(
			self.shownMessages(),
			[
				"Remote session refused: Orca Remote 9.0 on the remote computer and "
				"RD Access Orca Mod 0.0-test on this computer do not work together. "
				"Update the add-on on this computer.",
			],
		)

	def test_log_names_both_versions_and_programs(self):
		from logHandler import log

		log.records.clear()
		self.handler._onReceive(helloLine(version=2, software="rdAccess 2.0.5-orca.23"))
		(line,) = [m for level, m in log.records if level == "error" and "Incompatible peer" in m]
		for part in ("version 2", "rdAccess 2.0.5-orca.23", "expected 4", "RD Access Orca Mod 0.0-test"):
			self.assertIn(part, line)

	def test_nothing_is_handled_after_a_rejected_hello(self):
		self.handler._onReceive(helloLine(version=2) + speakLine("late"))
		self.assertEqual(self.handler.speaks, [])

	def test_channel_mismatch_is_a_plain_protocol_error(self):
		self.handler._onReceive(helloLine(channel="NVDA-BRAILLE"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.shownMessages(), [])

	def test_peer_of_an_earlier_protocol_is_reported_as_an_older_add_on(self):
		# Earlier peers start with a binary frame or send a hello without software.
		for first in (
			b"S@\x01\x00x\n",
			jsonLine("protocol_version", version=2, channel="NVDA-SPEECH"),
		):
			with self.subTest(first=first[:20]):
				ui.messages.clear()
				protocol.forgetRefusals()
				handler = Recorder()
				self.addCleanup(handler.terminate)
				handler._onReceive(first)
				self.assertEqual(handler.disconnects, 1)
				self.assertEqual(
					self.shownMessages(),
					[
						"Remote session refused: an older add-on on the remote computer and "
						"RD Access Orca Mod 0.0-test on this computer do not work together. "
						"Update the add-on on the remote computer.",
					],
				)

	def test_newer_hello_without_valid_software_is_a_plain_protocol_error(self):
		self.handler._onReceive(jsonLine("protocol_version", version=5, channel="NVDA-SPEECH"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.shownMessages(), [])

	def test_defect_after_the_hello_is_not_reported_as_version_mismatch(self):
		self.handler._onReceive(helloLine() + b"{not json\n")
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.shownMessages(), [])

	def test_invalid_software_is_a_plain_protocol_error(self):
		for software in (None, 5, "", "a\x07b", "x" * 129):
			with self.subTest(software=software):
				ui.messages.clear()
				protocol.forgetRefusals()
				handler = Recorder()
				self.addCleanup(handler.terminate)
				handler._onReceive(
					jsonLine("protocol_version", version=4, channel="NVDA-SPEECH", software=software)
				)
				self.assertEqual(handler.disconnects, 1)
				self.assertEqual(self.shownMessages(), [])

	def test_software_of_128_characters_is_accepted(self):
		self.handler._onReceive(helloLine(software="x" * 128))
		self.assertEqual(self.handler.disconnects, 0)

	def test_hello_without_software_or_channel_is_a_protocol_error(self):
		self.handler._onReceive(jsonLine("protocol_version", version=4))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.shownMessages(), [])

	def test_message_before_hello_is_rejected(self):
		self.handler._onReceive(speakLine("too early"))
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler.speaks, [])

	def test_attribute_before_hello_is_rejected(self):
		self.handler._onReceive(jsonLine("attribute_value", attribute="setting_voice", value="de"))
		self.assertEqual(self.handler.disconnects, 1)

	def test_unknown_type_after_hello_is_rejected(self):
		self.handler._onReceive(helloLine() + b'{"type": "no_such_type"}\n')
		self.assertEqual(self.handler.disconnects, 1)

	def test_error_is_logged_without_payload(self):
		from logHandler import log

		log.records.clear()
		self.handler._onReceive(speakLine("secret text"))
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
				"version": 4,
				"channel": "NVDA-BRAILLE",
				"software": "RD Access Orca Mod 0.0-test",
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


class TestSendingBeforeTheDeviceIsOpen(unittest.TestCase):
	def test_hello_sent_before_the_device_exists_goes_out_first(self):
		from tests._fakes import FakeIo

		handler = Recorder()
		self.addCleanup(handler.terminate)
		del handler._dev
		# A XON can be handled while the device is still being opened.
		handler.sendHello()
		handler.requestRemoteAttribute("setting_voice")
		dev = FakeIo()
		handler._attachDevice(dev)
		handler.sendMessage(protocol.RdMessageType.CANCEL)
		types = [json.loads(line)["type"] for line in dev.writes]
		self.assertEqual(["protocol_version", "attribute_request", "cancel"], types)
