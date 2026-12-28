# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Unit tests for command handler registration and dispatch in RemoteProtocolHandler."""

from __future__ import annotations

import unittest

from lib import protocol
from lib.protocol.messages import RdMessageType

from tests._fakes import FakeHandlerBase, jsonLine, speakLine


class _SpeakRecorder(FakeHandlerBase):
	"""Records the texts delivered to the SPEAK command handler."""

	def __init__(self):
		super().__init__()
		self.speak_calls: list[list] = []

	@protocol.commandHandler(RdMessageType.SPEAK)
	def _command_speak(self, utterance: int, parts: list):
		self.speak_calls.append([part["text"] for part in parts])


class _MultiCommandRecorder(FakeHandlerBase):
	"""Records dispatches for SPEAK and CANCEL separately."""

	def __init__(self):
		super().__init__()
		self.speak_calls: list[list] = []
		self.cancel_calls: int = 0

	@protocol.commandHandler(RdMessageType.SPEAK)
	def _command_speak(self, utterance: int, parts: list):
		self.speak_calls.append([part["text"] for part in parts])

	@protocol.commandHandler(RdMessageType.CANCEL)
	def _command_cancel(self):
		self.cancel_calls += 1


class _BaseWithCancel(FakeHandlerBase):
	"""Base class that records 'base' when CANCEL is dispatched."""

	def __init__(self):
		super().__init__()
		self.log: list[str] = []

	@protocol.commandHandler(RdMessageType.CANCEL)
	def _command_cancel(self):
		self.log.append("base")


class _SubOverridesCancel(_BaseWithCancel):
	"""Subclass that re-decorates the same method name to record 'sub'."""

	@protocol.commandHandler(RdMessageType.CANCEL)
	def _command_cancel(self):
		self.log.append("sub")


class _Sub2PlainOverride(_BaseWithCancel):
	"""Subclass that shadows _command_cancel with a plain (undecorated) method."""

	def _command_cancel(self):  # plain — not a CommandHandler descriptor
		self.log.append("plain")


class TestCommandDispatchViaOnReceive(unittest.TestCase):
	"""Dispatch through _onReceive (the normal in-process receive path)."""

	def setUp(self):
		self.handler = _SpeakRecorder()
		self.addCleanup(self.handler.terminate)

	def test_speak_handler_called_once_with_correct_payload(self):
		"""_onReceive routes SPEAK to the decorated handler with the decoded parts."""
		self.handler._onReceive(speakLine("hello"))
		self.assertEqual(self.handler.speak_calls, [["hello"]])

	def test_speak_handler_called_once_not_multiple_times(self):
		"""Each message produces exactly one handler invocation."""
		self.handler._onReceive(speakLine("world"))
		self.assertEqual(len(self.handler.speak_calls), 1)


class TestCommandDispatchViaStore(unittest.TestCase):
	"""Direct dispatch through _commandHandlerStore bypasses _onReceive framing."""

	def setUp(self):
		self.handler = _SpeakRecorder()
		self.addCleanup(self.handler.terminate)

	def test_direct_store_call_invokes_handler(self):
		"""Calling the store directly with (messageType, **kwargs) invokes the registered handler."""
		self.handler._commandHandlerStore(RdMessageType.SPEAK, utterance=1, parts=[{"text": "x"}])
		self.assertEqual(self.handler.speak_calls, [["x"]])


class TestUnknownCommandRaisesNotImplementedError(unittest.TestCase):
	"""Dispatching an unregistered message type raises ProtocolError from the store."""

	def setUp(self):
		self.handler = _SpeakRecorder()
		self.addCleanup(self.handler.terminate)

	def test_unregistered_command_raises(self):
		"""TONE has no handler in _SpeakRecorder; the store must raise ProtocolError."""
		with self.assertRaises(protocol.ProtocolError):
			self.handler._commandHandlerStore(RdMessageType.TONE, hz=440.0)


class TestMultipleCommandsRouteCorrectly(unittest.TestCase):
	"""Multiple decorated handlers each receive only their own message type."""

	def setUp(self):
		self.handler = _MultiCommandRecorder()
		self.addCleanup(self.handler.terminate)

	def test_speak_routes_to_speak_handler(self):
		self.handler._commandHandlerStore(RdMessageType.SPEAK, utterance=1, parts=[{"text": "speak-payload"}])
		self.assertEqual(self.handler.speak_calls, [["speak-payload"]])
		self.assertEqual(self.handler.cancel_calls, 0)

	def test_cancel_routes_to_cancel_handler(self):
		self.handler._commandHandlerStore(RdMessageType.CANCEL)
		self.assertEqual(self.handler.cancel_calls, 1)
		self.assertEqual(self.handler.speak_calls, [])

	def test_both_handlers_independent(self):
		self.handler._commandHandlerStore(RdMessageType.SPEAK, utterance=1, parts=[{"text": "s"}])
		self.handler._commandHandlerStore(RdMessageType.CANCEL)
		self.assertEqual(self.handler.speak_calls, [["s"]])
		self.assertEqual(self.handler.cancel_calls, 1)


class TestSubclassDecoratorOverride(unittest.TestCase):
	"""A subclass that re-decorates the same method name wins; the base version is replaced."""

	def test_sub_handler_recorded_not_base(self):
		sub = _SubOverridesCancel()
		self.addCleanup(sub.terminate)
		sub._commandHandlerStore(RdMessageType.CANCEL)
		self.assertEqual(sub.log, ["sub"])

	def test_base_handler_still_records_base(self):
		base = _BaseWithCancel()
		self.addCleanup(base.terminate)
		base._commandHandlerStore(RdMessageType.CANCEL)
		self.assertEqual(base.log, ["base"])

	def test_sub_does_not_record_base(self):
		sub = _SubOverridesCancel()
		self.addCleanup(sub.terminate)
		sub._commandHandlerStore(RdMessageType.CANCEL)
		self.assertNotIn("base", sub.log)


class TestPlainOverrideUnregistersCommand(unittest.TestCase):
	"""A plain (undecorated) override of a decorated base method shadows the registration.

	This locks the current semantics: after a plain override the command has no handler.
	"""

	def test_plain_override_causes_not_implemented(self):
		handler = _Sub2PlainOverride()
		self.addCleanup(handler.terminate)
		with self.assertRaises(protocol.ProtocolError):
			handler._commandHandlerStore(RdMessageType.CANCEL)


class TestInstanceIsolation(unittest.TestCase):
	"""Two instances of the same class maintain independent recording state."""

	def setUp(self):
		self.a = _SpeakRecorder()
		self.addCleanup(self.a.terminate)
		self.b = _SpeakRecorder()
		self.addCleanup(self.b.terminate)

	def test_dispatch_to_a_does_not_affect_b(self):
		self.a._commandHandlerStore(RdMessageType.SPEAK, utterance=1, parts=[{"text": "for-a"}])
		self.assertEqual(self.a.speak_calls, [["for-a"]])
		self.assertEqual(self.b.speak_calls, [])

	def test_dispatch_to_b_does_not_affect_a(self):
		self.b._commandHandlerStore(RdMessageType.SPEAK, utterance=1, parts=[{"text": "for-b"}])
		self.assertEqual(self.b.speak_calls, [["for-b"]])
		self.assertEqual(self.a.speak_calls, [])


class _AttributeServer(FakeHandlerBase):
	@protocol.attributeSender("testAttribute")
	def _outgoing_testAttribute(self) -> str:
		return "reply"


class TestBuiltInAttributeHandler(unittest.TestCase):
	"""attribute_request messages reach the registered attribute sender."""

	def setUp(self):
		self.handler = _AttributeServer()
		self.addCleanup(self.handler.terminate)

	def test_request_writes_reply(self):
		self.handler._onReceive(jsonLine("attribute_request", attribute="testAttribute"))
		self.assertEqual(
			self.handler._dev.writes,
			[jsonLine("attribute_value", attribute="testAttribute", value="reply")],
		)
		self.assertEqual(self.handler.disconnects, 0)

	def test_request_for_unknown_attribute_is_a_protocol_error(self):
		self.handler._onReceive(jsonLine("attribute_request", attribute="nvdaVersion"))
		self.assertEqual(self.handler._dev.writes, [])
		self.assertEqual(self.handler.disconnects, 1)


if __name__ == "__main__":
	unittest.main()
