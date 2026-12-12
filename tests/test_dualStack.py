# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Tests for the dual-stack send-path switch and protocol version handshake.

Two in-process handlers are wired write-to-receive to simulate a connection.
Dispatch is synchronous, so a "pump" that forwards captured writes drains the
conversation deterministically.
"""

from __future__ import annotations

import threading
import unittest

from lib import protocol
from lib.protocol import legacy
from lib.protocol.messages import CHANNEL_NAMES, PROTOCOL_VERSION, RdMessageType

from tests._fakes import FakeHandlerBase, buildMessage


def _versionPushFrame(version: int) -> bytes:
	"""Legacy-format protocolVersion attribute push, as a v2 peer sends it at connect."""
	command, payload = legacy.encodeCommandPayload(
		protocol.DriverType.SPEECH,
		RdMessageType.ATTRIBUTE_VALUE,
		{"attribute": protocol.GenericAttribute.PROTOCOL_VERSION, "value": version},
	)
	return buildMessage(protocol.DriverType.SPEECH, command, payload)


class ConversingHandler(FakeHandlerBase):
	"""Speaks both directions: records SPEAK dispatches and serves LANGUAGE."""

	language = "nl"

	def __init__(self):
		self.speak_sequences: list[list] = []
		super().__init__()

	@protocol.commandHandler(RdMessageType.SPEAK)
	def _command_speak(self, sequence: list):
		self.speak_sequences.append(sequence)

	@protocol.attributeSender(protocol.SpeechAttribute.LANGUAGE)
	def _outgoing_language(self) -> str:
		return self.language

	@protocol.attributeReceiver(protocol.SpeechAttribute.LANGUAGE, defaultValue="en")
	def _incoming_language(self, value: str) -> str:
		return value


class LegacyPinnedHandler(ConversingHandler):
	"""Simulates a protocol v1 peer: never pushes its version and never switches."""

	def _handlePeerProtocolVersionChange(self, version: int):
		pass

	def pushProtocolVersion(self):
		pass


def _pump(a: ConversingHandler, b: ConversingHandler, maxRounds: int = 10):
	"""Forward captured writes between both handlers until the conversation settles."""
	for _ in range(maxRounds):
		aOut = a._dev.writes[:]
		bOut = b._dev.writes[:]
		a._dev.writes.clear()
		b._dev.writes.clear()
		if not aOut and not bOut:
			return
		for data in aOut:
			b._onReceive(data)
		for data in bOut:
			a._onReceive(data)
	raise AssertionError("Conversation did not settle")


class TestSendPathSwitch(unittest.TestCase):
	def setUp(self):
		self.handler = ConversingHandler()
		self.addCleanup(self.handler.terminate)

	def test_initial_send_is_legacy(self):
		self.handler.sendMessage(RdMessageType.SPEAK, sequence=["hi"])
		self.assertEqual(self.handler._dev.writes[0][0], protocol.DriverType.SPEECH)

	def test_legacy_version_push_switches_to_json(self):
		self.handler._onReceive(_versionPushFrame(2))
		self.assertTrue(self.handler._sendJson)
		self.handler._dev.writes.clear()
		self.handler.sendMessage(RdMessageType.SPEAK, sequence=["hi"])
		self.assertEqual(self.handler._dev.writes[0][0:1], b"{")

	def test_switch_emits_one_shot_json_handshake(self):
		self.handler._onReceive(_versionPushFrame(2))
		jsonWrites = [w for w in self.handler._dev.writes if w.startswith(b"{")]
		self.assertEqual(len(jsonWrites), 1)
		obj = self.handler._serializer.deserialize(jsonWrites[0])
		self.assertEqual(obj["type"], RdMessageType.PROTOCOL_VERSION.value)
		self.assertEqual(obj["version"], PROTOCOL_VERSION)
		self.assertEqual(obj["channel"], CHANNEL_NAMES[protocol.DriverType.SPEECH])

	def test_handshake_not_repeated(self):
		self.handler._onReceive(_versionPushFrame(2))
		self.handler._dev.writes.clear()
		self.handler._onReceive(_versionPushFrame(2))
		self.assertEqual(self.handler._dev.writes, [])

	def test_incoming_json_line_switches_implicitly(self):
		line = self.handler._serializer.serialize(type=RdMessageType.SPEAK, sequence=["x"])
		self.handler._onReceive(line)
		self.assertTrue(self.handler._sendJson)

	def test_version_1_push_does_not_switch(self):
		self.handler._onReceive(_versionPushFrame(1))
		self.assertFalse(self.handler._sendJson)
		self.handler._dev.writes.clear()
		self.handler.sendMessage(RdMessageType.CANCEL)
		self.assertEqual(self.handler._dev.writes[0][0], protocol.DriverType.SPEECH)

	def test_push_protocol_version_uses_legacy_format(self):
		self.handler.pushProtocolVersion()
		written = self.handler._dev.writes[0]
		self.assertEqual(written[0], protocol.DriverType.SPEECH)
		self.assertEqual(written[1], protocol.GenericCommand.ATTRIBUTE)
		self.assertIn(b"`protocolVersion`", written)


class TestPeerInterop(unittest.TestCase):
	def _connect(self, a: ConversingHandler, b: ConversingHandler):
		a.pushProtocolVersion()
		b.pushProtocolVersion()
		_pump(a, b)

	def test_two_v2_peers_migrate_to_json(self):
		a = ConversingHandler()
		self.addCleanup(a.terminate)
		b = ConversingHandler()
		self.addCleanup(b.terminate)
		self._connect(a, b)
		self.assertTrue(a._sendJson)
		self.assertTrue(b._sendJson)

		a.sendMessage(RdMessageType.SPEAK, sequence=["json speech"])
		self.assertEqual(a._dev.writes[0][0:1], b"{")
		_pump(a, b)
		self.assertEqual(b.speak_sequences, [["json speech"]])

	def test_two_v2_peers_attribute_roundtrip_in_json_mode(self):
		a = ConversingHandler()
		self.addCleanup(a.terminate)
		b = ConversingHandler()
		self.addCleanup(b.terminate)
		b.language = "de"
		self._connect(a, b)

		a.requestRemoteAttribute(protocol.SpeechAttribute.LANGUAGE)
		_pump(a, b)
		value = a._attributeValueProcessor.getValue(
			protocol.SpeechAttribute.LANGUAGE,
			fallBackToDefault=False,
		)
		self.assertEqual(value, "de")

	def test_v2_peer_with_v1_peer_stays_legacy(self):
		new = ConversingHandler()
		self.addCleanup(new.terminate)
		old = LegacyPinnedHandler()
		self.addCleanup(old.terminate)
		self._connect(new, old)
		self.assertFalse(new._sendJson)
		self.assertFalse(old._sendJson)

		new.sendMessage(RdMessageType.SPEAK, sequence=["legacy speech"])
		self.assertEqual(new._dev.writes[0][0], protocol.DriverType.SPEECH)
		_pump(new, old)
		self.assertEqual(old.speak_sequences, [["legacy speech"]])

	def test_v1_peer_speech_reaches_v2_peer(self):
		new = ConversingHandler()
		self.addCleanup(new.terminate)
		old = LegacyPinnedHandler()
		self.addCleanup(old.terminate)
		self._connect(new, old)

		old.sendMessage(RdMessageType.SPEAK, sequence=["old to new"])
		_pump(new, old)
		self.assertEqual(new.speak_sequences, [["old to new"]])

	def test_attribute_roundtrip_with_v1_peer(self):
		new = ConversingHandler()
		self.addCleanup(new.terminate)
		old = LegacyPinnedHandler()
		self.addCleanup(old.terminate)
		old.language = "fr"
		self._connect(new, old)

		new.requestRemoteAttribute(protocol.SpeechAttribute.LANGUAGE)
		_pump(new, old)
		value = new._attributeValueProcessor.getValue(
			protocol.SpeechAttribute.LANGUAGE,
			fallBackToDefault=False,
		)
		self.assertEqual(value, "fr")


class JsonOnlyPeer(ConversingHandler):
	"""Simulates a JSON-only peer: sends JSON from the start and ignores legacy frames."""

	_sendJson = True

	def _handleLegacyFrame(self, command: int, payload: bytes):
		pass


class ValueCountingHandler(ConversingHandler):
	def __init__(self):
		self.languageValues: list[str] = []
		super().__init__()

	@protocol.attributeReceiver(protocol.SpeechAttribute.LANGUAGE, defaultValue="en")
	def _incoming_language(self, value: str) -> str:
		self.languageValues.append(value)
		return value


class TestLegacyRequestsAcrossSwitch(unittest.TestCase):
	"""Attribute requests sent in legacy framing must not stay pending forever after the switch."""

	LANGUAGE = protocol.SpeechAttribute.LANGUAGE

	def setUp(self):
		self.handler = ConversingHandler()
		self.addCleanup(self.handler.terminate)

	def _jsonRequests(self, handler: ConversingHandler | None = None) -> list[str]:
		handler = handler or self.handler
		objs = [handler._serializer.deserialize(w) for w in handler._dev.writes if w.startswith(b"{")]
		return [o["attribute"] for o in objs if o["type"] == RdMessageType.ATTRIBUTE_REQUEST.value]

	def test_pending_legacy_request_is_reissued_in_json_after_handshake(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.assertEqual(self.handler._dev.writes[0][0], protocol.DriverType.SPEECH)
		self.handler._onReceive(_versionPushFrame(2))
		jsonWrites = [self.handler._serializer.deserialize(w) for w in self.handler._dev.writes[1:]]
		self.assertEqual(
			[o["type"] for o in jsonWrites],
			[RdMessageType.PROTOCOL_VERSION.value, RdMessageType.ATTRIBUTE_REQUEST.value],
		)
		self.assertEqual(jsonWrites[1]["attribute"], self.LANGUAGE)
		self.assertTrue(self.handler._attributeValueProcessor.isAttributeRequestPending(self.LANGUAGE))

	def test_implicit_switch_by_json_line_reissues_too(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.handler._onReceive(self.handler._serializer.serialize(type=RdMessageType.PING))
		self.assertEqual(self._jsonRequests(), [self.LANGUAGE])

	def test_answered_legacy_request_is_not_reissued(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		command, payload = legacy.encodeCommandPayload(
			protocol.DriverType.SPEECH,
			RdMessageType.ATTRIBUTE_VALUE,
			{"attribute": self.LANGUAGE, "value": "fr"},
		)
		self.handler._onReceive(buildMessage(protocol.DriverType.SPEECH, command, payload))
		self.handler._onReceive(_versionPushFrame(2))
		self.assertEqual(self._jsonRequests(), [])

	def test_reissue_happens_once_and_json_requests_are_not_repeated(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.handler._onReceive(_versionPushFrame(2))
		self.handler.requestRemoteAttribute("afterSwitch")
		self.handler._onReceive(_versionPushFrame(2))
		self.handler._onReceive(self.handler._serializer.serialize(type=RdMessageType.PING))
		self.assertEqual(self._jsonRequests(), [self.LANGUAGE, "afterSwitch"])

	def test_request_dropped_at_termination_is_not_reissued(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.handler._attributeValueProcessor.clearCache()
		self.handler._onReceive(_versionPushFrame(2))
		self.assertEqual(self._jsonRequests(), [])

	def test_nothing_is_resent_to_a_v1_peer(self):
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.handler._onReceive(_versionPushFrame(1))
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		self.assertFalse(self.handler._sendJson)
		self.assertEqual(len(self.handler._dev.writes), 1)
		self.assertEqual(self.handler._dev.writes[0][0], protocol.DriverType.SPEECH)

	def test_json_only_peer_answers_request_made_before_its_version_arrived(self):
		peer = JsonOnlyPeer()
		self.addCleanup(peer.terminate)
		peer.language = "fr"
		self.handler.pushProtocolVersion()
		self.handler.requestRemoteAttribute(self.LANGUAGE)
		_pump(self.handler, peer)
		# The peer ignored the legacy request; without a re-request the flag would stay set forever.
		self.assertTrue(self.handler._attributeValueProcessor.isAttributeRequestPending(self.LANGUAGE))
		peer.sendMessage(
			RdMessageType.PROTOCOL_VERSION,
			version=PROTOCOL_VERSION,
			channel=CHANNEL_NAMES[protocol.DriverType.SPEECH],
		)
		_pump(self.handler, peer)
		self.assertFalse(self.handler._attributeValueProcessor.isAttributeRequestPending(self.LANGUAGE))
		value = self.handler._attributeValueProcessor.getValue(self.LANGUAGE, fallBackToDefault=False)
		self.assertEqual(value, "fr")

	def test_two_v2_peers_see_at_most_one_duplicate_answer(self):
		handler = ValueCountingHandler()
		self.addCleanup(handler.terminate)
		peer = ConversingHandler()
		self.addCleanup(peer.terminate)
		peer.language = "fr"
		handler.pushProtocolVersion()
		peer.pushProtocolVersion()
		handler.requestRemoteAttribute(self.LANGUAGE)
		_pump(handler, peer)
		self.assertTrue(handler._sendJson and peer._sendJson)
		self.assertIn(handler.languageValues, (["fr"], ["fr", "fr"]))
		self.assertFalse(handler._attributeValueProcessor.isAttributeRequestPending(self.LANGUAGE))

	def test_requests_racing_the_switch_are_all_sent_in_json(self):
		for _round in range(50):
			handler = ConversingHandler()
			self.addCleanup(handler.terminate)
			attributes = [f"racing{i}" for i in range(20)]
			start = threading.Barrier(2)

			def request(handler=handler, attributes=attributes, start=start):
				for index, attribute in enumerate(attributes):
					if index == 5:
						# The first requests certainly precede the switch; the rest race it.
						start.wait()
					handler.requestRemoteAttribute(attribute)

			thread = threading.Thread(target=request)
			thread.start()
			start.wait()
			handler._onReceive(_versionPushFrame(2))
			thread.join()
			self.assertEqual(set(self._jsonRequests(handler)), set(attributes))


if __name__ == "__main__":
	unittest.main()
