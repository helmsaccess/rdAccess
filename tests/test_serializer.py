# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2026 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

"""Tests for the JSON serializer and the plain forms of driver settings and gestures."""

from __future__ import annotations

import unittest
from collections import OrderedDict

import inputCore
from autoSettingsUtils.driverSetting import BooleanDriverSetting, DriverSetting, NumericDriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from lib.protocol import settings
from lib.protocol.messages import ProtocolError, RdMessageType
from lib.protocol.serializer import RdJSONSerializer
from synthDriverHandler import VoiceInfo


class SerializerTestCase(unittest.TestCase):
	def setUp(self):
		self.serializer = RdJSONSerializer()

	def roundTrip(self, msgType: RdMessageType, **payload) -> dict:
		data = self.serializer.serialize(type=msgType, **payload)
		self.assertTrue(data.endswith(b"\n"))
		self.assertEqual(data[0:1], b"{")
		return self.serializer.deserialize(data)

	def roundTripAttribute(self, attribute: str, value):
		obj = self.roundTrip(RdMessageType.ATTRIBUTE_VALUE, attribute=attribute, value=value)
		self.assertEqual(obj["attribute"], attribute)
		return obj["value"]


class ScalarAttributeTests(SerializerTestCase):
	def test_settingValuesPassThrough(self):
		for value in ("espeak", 50, 1.5, True, None):
			with self.subTest(value=value):
				self.assertEqual(self.roundTripAttribute("setting_rate", value), value)

	def test_genericAttributesPassThrough(self):
		self.assertEqual(self.roundTripAttribute("timeSinceInput", 1234), 1234)

	def test_capsLockTogglePassThrough(self):
		for value in (True, False):
			with self.subTest(value=value):
				self.assertIs(self.roundTripAttribute("capsLockToggle", value), value)


class PlainMessageTests(SerializerTestCase):
	def test_typeIsStringValue(self):
		data = self.serializer.serialize(type=RdMessageType.CANCEL)
		obj = self.serializer.deserialize(data)
		self.assertEqual(obj["type"], "cancel")

	def test_toneAndDisplay(self):
		obj = self.roundTrip(RdMessageType.TONE, hz=440, ms=100, left=50, right=50)
		self.assertEqual(obj["hz"], 440)
		obj = self.roundTrip(RdMessageType.DISPLAY, cells=[0, 1, 255])
		self.assertEqual(obj["cells"], [0, 1, 255])

	def test_invalidLineIsAProtocolError(self):
		with self.assertRaises(ProtocolError):
			self.serializer.deserialize(b"{broken")


class SettingsTests(SerializerTestCase):
	def test_supportedSettingsRoundTrip(self):
		offered = [
			DriverSetting("voice", "&Voice", availableInSettingsRing=True),
			NumericDriverSetting("rate", "&Rate", defaultVal=50),
			BooleanDriverSetting("rateBoost", "Rate boos&t", defaultVal=False),
		]
		wire = self.roundTripAttribute("supportedSettings", settings.encodeSettings(offered))
		decoded = settings.decodeSettings(wire)
		self.assertEqual([type(s) for s in decoded], [type(s) for s in offered])
		self.assertEqual([s.id for s in decoded], ["voice", "rate", "rateBoost"])
		self.assertEqual(decoded[1].defaultVal, 50)

	def test_availableValuesRoundTripPreservesOrderAndTypes(self):
		voices = OrderedDict((
			("zoe", VoiceInfo("zoe", "Zoe", language="en_US")),
			("anna", VoiceInfo("anna", "Anna", language="nl_NL")),
			("plain", StringParameterInfo("plain", "Plain")),
		))
		wire = self.roundTripAttribute("availableVoices", settings.encodeAvailableValues(voices))
		decoded = settings.decodeAvailableValues(wire)
		self.assertEqual(list(decoded), list(voices))
		self.assertEqual(list(decoded.values()), list(voices.values()))
		self.assertEqual(decoded["anna"].language, "nl_NL")

	def test_gestureMapRoundTrip(self):
		gestureMap = inputCore.GlobalGestureMap(
			{"globalCommands.GlobalCommands": {"kb:a": "nextHeading", "kb:b": ["one", "two"]}},
		)
		wire = self.roundTripAttribute("gestureMap", settings.encodeGestureMap(gestureMap))
		self.assertEqual(settings.decodeGestureMap(wire).export(), gestureMap.export())
		self.assertIsNone(settings.decodeGestureMap(settings.encodeGestureMap(None)))

	def test_unknownClassIsRejected(self):
		for decode, value in (
			(settings.decodeSettings, [["Evil", {"id": "x"}]]),
			(settings.decodeAvailableValues, {"x": ["Evil", {"id": "x"}]}),
			(settings.decodeGestureMap, ["Evil", {}]),
		):
			with self.subTest(decode=decode.__name__), self.assertRaises(ValueError):
				decode(value)
