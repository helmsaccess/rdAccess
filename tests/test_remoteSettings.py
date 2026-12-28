# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""The settings of the client's driver as the remote driver on the server takes them."""

from __future__ import annotations

import unittest
from collections import OrderedDict
from types import SimpleNamespace

from autoSettingsUtils.driverSetting import DriverSetting, NumericDriverSetting
from lib import protocol

from tests._fakes import FakeHandlerBase, _classWithMethods, jsonLine


class Accessor:
	"""Stands for the accessor that turns the settings into attributes of the driver."""

	driver = None

	@classmethod
	def createFromSettings(cls, _driver, _settings):
		return None


class NvdaDriver:
	"""What NVDA's own driver class has: methods, and settings that a driver replaces."""

	voice = ""
	language = None

	def speak(self, sequence):
		pass

	def _set_voice(self, value):
		pass

	def _set_language(self, value):
		pass


class DriverBase(FakeHandlerBase, NvdaDriver):
	"""What the remote driver of this add-on defines itself."""

	def _get_language(self):
		return "en"

	def _queueFunctionOnMainThread(self, func, *args, **kwargs):
		pass

	def _handleRemoteDriverChange(self):
		pass


def setting(identifier: str) -> list:
	return [
		"DriverSetting",
		{
			"id": identifier,
			"displayNameWithAccelerator": identifier,
			"displayName": identifier,
			"availableInSettingsRing": True,
			"defaultVal": None,
		},
	]


RATE = [
	"NumericDriverSetting",
	{
		"id": "rate",
		"displayNameWithAccelerator": "&Rate",
		"displayName": "Rate",
		"availableInSettingsRing": True,
		"defaultVal": 50,
		"minVal": 0,
		"maxVal": 100,
		"minStep": 1,
		"normalStep": 5,
		"largeStep": 10,
	},
]


class OfferedSettingsTests(unittest.TestCase):
	def test_setting_the_other_side_would_refuse_is_not_offered(self):
		usual = NumericDriverSetting("rate", "&Rate", defaultVal=50)
		odd = NumericDriverSetting("gain", "&Gain", defaultVal=150)
		encoded = protocol.settings.encodeSettings([usual, odd])
		self.assertEqual([fields["id"] for _name, fields in encoded], ["rate"])
		self.assertEqual([item.id for item in protocol.settings.decodeSettings(encoded)], ["rate"])


class RemoteSettingsTests(unittest.TestCase):
	def setUp(self):
		tree, path = _classWithMethods(
			"addon/lib/driver/__init__.py",
			(
				"_incomingSupportedSettings",
				"_isOwnName",
				"_updateCallback_supportedSettings",
				"_offeredSetting",
				"_incoming_setting",
				"_incoming_availableSettingValues",
			),
		)
		namespace = {
			"Base": DriverBase,
			"protocol": protocol,
			"log": SimpleNamespace(debug=lambda *_args: None, debugWarning=lambda *_args: None),
			"SettingsAccessorBase": Accessor,
			"DriverSetting": DriverSetting,
			"OrderedDict": OrderedDict,
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.driver = namespace["Extracted"]()
		self.driver._knownSettings = set()
		self.addCleanup(self.driver.terminate)

	def receive(self, attribute: str, value: object):
		self.driver._onReceive(jsonLine("attribute_value", attribute=attribute, value=value))

	def stored(self, attribute: str) -> object:
		return self.driver._attributeValueProcessor._values.get(attribute)

	def offered(self) -> list[str]:
		return [item.id for item in self.stored("supportedSettings")]

	def test_settings_become_settings_of_nvda(self):
		self.receive("supportedSettings", [RATE, setting("voice")])
		rate, voice = self.stored("supportedSettings")
		self.assertIsInstance(rate, NumericDriverSetting)
		self.assertEqual((rate.id, rate.minVal, rate.maxVal, rate.useConfig), ("rate", 0, 100, False))
		self.assertEqual(voice.id, "voice")

	def test_setting_with_a_name_of_the_driver_is_left_out(self):
		# A method of NVDA's driver, a property this driver defines itself, and a name of the accessor.
		self.receive("supportedSettings", [setting("speak"), setting("language"), setting("driver"), RATE])
		self.assertEqual(self.driver.disconnects, 0)
		self.assertEqual(self.offered(), ["rate"])
		self.receive("setting_language", "de")
		self.assertEqual(self.driver.disconnects, 1)

	def test_value_must_fit_the_offered_setting(self):
		self.receive("supportedSettings", [RATE])
		self.receive("setting_rate", 70)
		self.assertEqual(self.stored("setting_rate"), 70)
		self.receive("setting_rate", 101)
		self.assertEqual(self.driver.disconnects, 1)

	def test_value_of_a_withdrawn_setting_is_dropped(self):
		self.receive("supportedSettings", [RATE, setting("voice")])
		self.receive("setting_voice", "anna")
		self.receive(
			"availableVoices",
			{"anna": ["VoiceInfo", {"id": "anna", "displayName": "Anna", "language": "de"}]},
		)
		self.receive("supportedSettings", [RATE])
		self.assertIsNone(self.stored("setting_voice"))
		self.assertIsNone(self.stored("availableVoices"))
		# An answer that was on its way is no protocol error, but it is not kept either.
		self.receive("setting_voice", "anna")
		self.receive("availableVoices", {})
		self.assertEqual(self.driver.disconnects, 0)
		self.assertIsNone(self.stored("setting_voice"))
		self.assertIsNone(self.stored("availableVoices"))

	def test_nothing_is_built_from_a_value_with_an_error(self):
		built = []
		original = NumericDriverSetting.__init__

		def record(instance, *args, **kwargs):
			built.append(args[0])
			original(instance, *args, **kwargs)

		NumericDriverSetting.__init__ = record
		self.addCleanup(setattr, NumericDriverSetting, "__init__", original)
		self.receive("supportedSettings", [RATE, RATE])
		self.assertEqual(self.driver.disconnects, 1)
		self.assertEqual(built, [])
