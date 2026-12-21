# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Unit tests for RemoteProtocolHandler wire framing (_onReceive)."""

from __future__ import annotations

import unittest

from lib import protocol
from lib.protocol.messages import RdMessageType

from tests._fakes import FakeHandlerBase, jsonLine, speakLine


class SpeakCapture(FakeHandlerBase):
	"""Records sequences delivered to the SPEAK command handler."""

	def __init__(self):
		self.speak_sequences: list[list] = []
		self.cancel_calls: int = 0
		super().__init__()

	@protocol.commandHandler(RdMessageType.SPEAK)
	def _on_speak(self, sequence: list, utterance: int) -> None:
		self.speak_sequences.append(sequence)

	@protocol.commandHandler(RdMessageType.CANCEL)
	def _on_cancel(self) -> None:
		self.cancel_calls += 1


class FramingTestCase(unittest.TestCase):
	def setUp(self):
		self.handler = SpeakCapture()
		self.addCleanup(self.handler.terminate)


class TestCompleteMessage(FramingTestCase):
	def test_single_complete_message_dispatches_once(self):
		self.handler._onReceive(speakLine(["hello world"]))
		self.assertEqual(self.handler.speak_sequences, [["hello world"]])

	def test_control_characters_survive(self):
		sequence = ["\x00\x01\n\x03", "second item"]
		self.handler._onReceive(speakLine(sequence))
		self.assertEqual(self.handler.speak_sequences, [sequence])


class TestPartialDelivery(FramingTestCase):
	def test_split_in_the_middle(self):
		line = speakLine(["split json line"])
		split = len(line) // 2
		self.handler._onReceive(line[:split])
		self.assertEqual(self.handler.speak_sequences, [])
		self.handler._onReceive(line[split:])
		self.assertEqual(self.handler.speak_sequences, [["split json line"]])

	def test_split_one_byte_before_the_terminator(self):
		line = speakLine(["x"])
		self.handler._onReceive(line[:-1])
		self.assertEqual(self.handler.speak_sequences, [])
		self.handler._onReceive(line[-1:])
		self.assertEqual(self.handler.speak_sequences, [["x"]])

	def test_byte_by_byte(self):
		for byte in speakLine(["slow"]):
			self.handler._onReceive(bytes([byte]))
		self.assertEqual(self.handler.speak_sequences, [["slow"]])
		self.assertEqual(self.handler.disconnects, 0)


class TestCoalescedMessages(FramingTestCase):
	def test_messages_dispatch_in_order(self):
		self.handler._onReceive(speakLine(["a"], 1) + speakLine(["b"], 2) + speakLine(["c"], 3))
		self.assertEqual(self.handler.speak_sequences, [["a"], ["b"], ["c"]])

	def test_complete_plus_partial_then_remainder(self):
		second = speakLine(["second"], 2)
		self.handler._onReceive(speakLine(["first"]) + second[:5])
		self.assertEqual(self.handler.speak_sequences, [["first"]])
		self.handler._onReceive(second[5:])
		self.assertEqual(self.handler.speak_sequences, [["first"], ["second"]])


class TestFirstByte(FramingTestCase):
	def test_binary_first_byte_is_dropped_without_buffering(self):
		self.handler._onReceive(b"S" + b"\x00" * 1000)
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler._receiveBuffer, b"")
		self.handler._onReceive(b"\x00" * (protocol.MAX_LINE_BYTES * 2))
		self.assertEqual(self.handler._receiveBuffer, b"")
		self.assertEqual(self.handler.disconnects, 1)

	def test_binary_first_byte_is_reported_as_incompatible_peer(self):
		import queueHandler
		import ui

		ui.messages.clear()
		queueHandler.queuedFunctions.clear()
		protocol._announcedRefusals.clear()
		self.handler._onReceive(b"S\x53\x00\x00\n")
		queueHandler.pumpAll()
		(message,) = ui.messages
		self.assertIn("Update the add-on on the remote computer.", message)

	def test_a_repeated_refusal_is_announced_once(self):
		import queueHandler
		import ui

		ui.messages.clear()
		queueHandler.queuedFunctions.clear()
		protocol._announcedRefusals.clear()
		for _ in range(3):
			handler = SpeakCapture()
			self.addCleanup(handler.terminate)
			handler._onReceive(b"S\x53\x00\x00\n")
		queueHandler.pumpAll()
		self.assertEqual(1, len(ui.messages))

	def test_only_the_first_byte_of_a_connection_is_checked(self):
		self.handler._onReceive(b"{")
		self.handler._onReceive(b'"type": "speak", "sequence": ["x"], "utterance": 1}\n')
		self.assertEqual(self.handler.speak_sequences, [["x"]])
		self.assertEqual(self.handler.disconnects, 0)


class TestInvalidInput(FramingTestCase):
	def assertDisconnected(self, data: bytes):
		self.handler._onReceive(data)
		self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler.speak_sequences, [])

	def test_malformed_json_is_a_protocol_error(self):
		self.assertDisconnected(b"{not valid json}\n")

	def test_non_object_is_a_protocol_error(self):
		self.assertDisconnected(b'["speak"]\n')

	def test_empty_line_is_a_protocol_error(self):
		self.assertDisconnected(b"\n")

	def test_unknown_type_is_a_protocol_error(self):
		self.assertDisconnected(b'{"type": "no_such_type"}\n')

	def test_missing_type_is_a_protocol_error(self):
		self.assertDisconnected(b'{"sequence": []}\n')

	def test_removed_ping_is_a_protocol_error(self):
		self.assertDisconnected(jsonLine("ping"))

	def test_legacy_frame_is_a_protocol_error(self):
		self.assertDisconnected(b"S\x53\x00\x00\n")

	def test_duplicate_keys_are_a_protocol_error(self):
		self.assertDisconnected(b'{"type": "speak", "sequence": [], "utterance": 1, "utterance": 2}\n')

	def test_nan_is_a_protocol_error(self):
		self.assertDisconnected(b'{"type": "attribute_value", "attribute": "x", "value": NaN}\n')

	def test_unexpected_field_is_a_protocol_error(self):
		self.assertDisconnected(speakLine(["x"], bogus=1))

	def test_missing_required_field_is_a_protocol_error(self):
		self.assertDisconnected(jsonLine("speak", sequence=["x"]))

	def test_nothing_is_handled_after_the_disconnect(self):
		self.handler._onReceive(b"{broken\n" + speakLine(["after"]))
		self.assertEqual(self.handler.speak_sequences, [])
		self.handler._onReceive(speakLine(["later"]))
		self.assertEqual(self.handler.speak_sequences, [])
		self.assertEqual(self.handler.disconnects, 1)

	def test_error_log_does_not_contain_the_payload(self):
		from logHandler import log

		log.records.clear()
		self.handler._onReceive(b'{"type": "bogus_secret_payload"}\n')
		self.assertTrue(any(level == "error" for level, _msg in log.records))
		self.assertFalse(any("bogus_secret_payload" in msg for _level, msg in log.records))


if __name__ == "__main__":
	unittest.main()
