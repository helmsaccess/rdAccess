# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Unit tests for outgoing message construction in RemoteProtocolHandler."""

from __future__ import annotations

import json
import unittest

from lib import protocol

import tests  # noqa: F401 — bootstrap sys.path + stubs
from tests._fakes import FakeHandlerBase, jsonLine, speakLine

# Any attribute name serves: the test handler declares the receiver itself.
LANGUAGE = "setting_language"


class _HandlerWithLanguageReceiver(FakeHandlerBase):
	"""Adds a LANGUAGE attributeReceiver so attribute receipt can be tested."""

	@protocol.attributeReceiver(LANGUAGE, defaultValue="en")
	def _incoming_language(self, value: str) -> str:
		return value


class _HandlerWithRecordingCommandHandler(FakeHandlerBase):
	"""Adds a SPEAK commandHandler that records the texts it receives."""

	def __init__(self):
		super().__init__()
		self.receivedTexts: list[list] = []

	@protocol.commandHandler(protocol.RdMessageType.SPEAK)
	def _handle_speak(self, utterance: int, parts: list):
		self.receivedTexts.append([part["text"] for part in parts])


class TestSendWireFormat(unittest.TestCase):
	"""sendMessage writes one JSON object per line."""

	def setUp(self):
		self.handler = FakeHandlerBase()
		self.addCleanup(self.handler.terminate)

	def test_send_message_speak_line(self):
		self.handler.sendMessage(protocol.RdMessageType.SPEAK, utterance=4, parts=[{"text": "abc"}])

		self.assertEqual(self.handler._dev.writes, [speakLine("abc", 4)])
		written = self.handler._dev.writes[0]
		self.assertTrue(written.endswith(b"\n"))
		self.assertEqual(json.loads(written), {"type": "speak", "utterance": 4, "parts": [{"text": "abc"}]})

	def test_send_message_empty_payload(self):
		self.handler.sendMessage(protocol.RdMessageType.CANCEL)

		self.assertEqual(self.handler._dev.writes, [b'{"type": "cancel"}\n'])

	def test_hello_carries_version_channel_and_software(self):
		self.handler.sendHello()

		message = json.loads(self.handler._dev.writes[0])
		self.assertEqual(message["type"], "protocol_version")
		self.assertEqual(message["version"], 4)
		self.assertEqual(message["channel"], "NVDA-SPEECH")
		self.assertEqual(message["software"], "RD Access Orca Mod 0.0-test")
		self.assertLessEqual(len(message["software"]), 128)


class TestLargePayloadRoundtrip(unittest.TestCase):
	"""Large payloads encode/decode correctly through _onReceive."""

	def setUp(self):
		self.sender = FakeHandlerBase()
		self.receiver = _HandlerWithRecordingCommandHandler()
		self.addCleanup(self.sender.terminate)
		self.addCleanup(self.receiver.terminate)

	def test_line_over_the_limit_disconnects(self):
		text = "x" * 300_000
		self.sender.sendMessage(protocol.RdMessageType.SPEAK, utterance=1, parts=[{"text": text}])
		self.receiver._onReceive(self.sender._dev.writes[0][:1000])
		self.receiver._onReceive(self.sender._dev.writes[0][1000:])

		self.assertEqual(self.receiver.receivedTexts, [])
		self.assertEqual(self.receiver.disconnects, 1)

	def test_line_up_to_the_limit_roundtrips(self):
		text = "x" * 1000
		self.sender.sendMessage(protocol.RdMessageType.SPEAK, utterance=1, parts=[{"text": text}])
		self.receiver._onReceive(self.sender._dev.writes[0])

		self.assertEqual(self.receiver.receivedTexts, [[text]])


class TestSetRemoteAttribute(unittest.TestCase):
	def setUp(self):
		self.handler = FakeHandlerBase()
		self.addCleanup(self.handler.terminate)

	def test_set_remote_attribute_payload_format(self):
		self.handler.setRemoteAttribute(LANGUAGE, "nl")

		self.assertEqual(
			self.handler._dev.writes,
			[jsonLine("attribute_value", attribute=LANGUAGE, value="nl")],
		)


class TestRequestRemoteAttribute(unittest.TestCase):
	"""requestRemoteAttribute wire format and duplicate suppression."""

	def setUp(self):
		self.handler = FakeHandlerBase()
		self.addCleanup(self.handler.terminate)

	def test_request_remote_attribute_payload_format(self):
		self.handler.requestRemoteAttribute(LANGUAGE)

		self.assertEqual(self.handler._dev.writes, [jsonLine("attribute_request", attribute=LANGUAGE)])

	def test_request_remote_attribute_sets_pending(self):
		"""requestRemoteAttribute marks the attribute request as pending."""
		self.handler.requestRemoteAttribute(LANGUAGE)

		self.assertTrue(
			self.handler._attributeValueProcessor.isAttributeRequestPending(LANGUAGE),
		)

	def test_duplicate_request_suppressed(self):
		"""Second requestRemoteAttribute for the same pending attribute does not write again."""
		self.handler.requestRemoteAttribute(LANGUAGE)
		writes_after_first = len(self.handler._dev.writes)

		self.handler.requestRemoteAttribute(LANGUAGE)
		writes_after_second = len(self.handler._dev.writes)

		self.assertEqual(writes_after_first, writes_after_second)


class TestPendingClearedOnReceipt(unittest.TestCase):
	"""Pending flag clears and value is stored when the attribute value arrives."""

	def setUp(self):
		self.handler = _HandlerWithLanguageReceiver()
		self.addCleanup(self.handler.terminate)

	def test_pending_cleared_after_value_received(self):
		"""isAttributeRequestPending returns False after the attribute value is processed."""
		attr = LANGUAGE
		self.handler.requestRemoteAttribute(attr)
		self.assertTrue(self.handler._attributeValueProcessor.isAttributeRequestPending(attr))

		self.handler._attributeValueProcessor(attr, "nl")

		self.assertFalse(self.handler._attributeValueProcessor.isAttributeRequestPending(attr))

	def test_value_stored_after_receipt(self):
		"""getValue returns the parsed value after the attribute has been pushed."""
		attr = LANGUAGE
		self.handler.requestRemoteAttribute(attr)

		self.handler._attributeValueProcessor(attr, "nl")

		value = self.handler._attributeValueProcessor.getValue(attr, fallBackToDefault=False)
		self.assertEqual(value, "nl")

	def test_pending_cleared_and_value_stored_without_prior_request(self):
		"""Attribute receipt without a prior request still stores the value and leaves pending=False."""
		attr = LANGUAGE
		# No requestRemoteAttribute call — just a push from the remote side
		self.handler._attributeValueProcessor(attr, "en-GB")

		self.assertFalse(self.handler._attributeValueProcessor.isAttributeRequestPending(attr))
		value = self.handler._attributeValueProcessor.getValue(attr, fallBackToDefault=False)
		self.assertEqual(value, "en-GB")


if __name__ == "__main__":
	unittest.main()
