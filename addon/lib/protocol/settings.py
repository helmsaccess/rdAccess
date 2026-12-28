# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later
"""Attribute values that describe driver settings and gestures.

The lines carry them as ``[className, fields]`` pairs. Decoding checks every
field of the plain value and then builds the object with its constructor;
a value that does not fit raises ``ValueError``.
"""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Iterable, Mapping
from typing import Any

import inputCore
from autoSettingsUtils.driverSetting import BooleanDriverSetting, DriverSetting, NumericDriverSetting
from autoSettingsUtils.utils import StringParameterInfo
from logHandler import log
from synthDriverHandler import VoiceInfo

MAX_SETTINGS = 64
MAX_NAME = 512
_NUMBERS = ("defaultVal", "minVal", "maxVal", "minStep", "normalStep", "largeStep")


def availableValuesName(settingId: str) -> str:
	"""The driver attribute and protocol attribute with the values a list setting can take."""
	return f"available{settingId.capitalize()}s"


def isListSetting(setting: DriverSetting) -> bool:
	return not isinstance(setting, (BooleanDriverSetting, NumericDriverSetting))


def _isText(value: object, limit: int = MAX_NAME, empty: bool = False) -> bool:
	return isinstance(value, str) and (empty or bool(value)) and len(value) <= limit


def encodeSettings(settings: Iterable[DriverSetting]) -> list:
	encoded = []
	for setting in settings:
		fields: dict[str, Any] = {
			"id": setting.id,
			"displayNameWithAccelerator": setting.displayNameWithAccelerator,
			"displayName": setting.displayName,
			"availableInSettingsRing": setting.availableInSettingsRing,
			"defaultVal": setting.defaultVal,
		}
		if isinstance(setting, NumericDriverSetting):
			fields.update((name, getattr(setting, name)) for name in _NUMBERS[1:])
		elif isListSetting(setting) and not isinstance(setting.defaultVal, str):
			fields["defaultVal"] = None
		entry = [type(setting).__name__, fields]
		try:
			_checkSetting(entry)
		except ValueError:
			# The other side would end the connection for it.
			log.debugWarning(f"Setting {setting.id!r} has no form the protocol allows and is not offered")
			continue
		encoded.append(entry)
	return encoded


def _checkSetting(item: object) -> tuple[type[DriverSetting], str, str, dict[str, Any]]:
	"""Class, id, name and further arguments of a setting, from plain values that were all checked."""
	if not isinstance(item, list) or len(item) != 2 or not isinstance(item[1], dict):
		raise ValueError("Expected a pair of class name and fields")
	name, fields = item
	common = {"id", "displayNameWithAccelerator", "displayName", "availableInSettingsRing", "defaultVal"}
	numeric = name == NumericDriverSetting.__name__
	if set(fields) != (common | set(_NUMBERS) if numeric else common):
		raise ValueError("Missing or unknown field of a setting")
	identifier = fields["id"]
	if (
		not _isText(identifier, 64)
		or not identifier.isidentifier()
		or identifier.startswith("_")
		or not _isText(fields["displayNameWithAccelerator"])
		or not _isText(fields["displayName"])
		or type(fields["availableInSettingsRing"]) is not bool
	):
		raise ValueError("Invalid field of a setting")
	kwargs = {
		"availableInSettingsRing": fields["availableInSettingsRing"],
		"displayName": fields["displayName"],
		"defaultVal": fields["defaultVal"],
		# The values live on the other computer, not in the configuration of this one.
		"useConfig": False,
	}
	if numeric:
		if any(type(fields[number]) is not int for number in _NUMBERS):
			raise ValueError("Invalid number of a setting")
		if not fields["minVal"] <= fields["defaultVal"] <= fields["maxVal"]:
			raise ValueError("Invalid range of a setting")
		kwargs.update((number, fields[number]) for number in _NUMBERS[1:])
		cls: type[DriverSetting] = NumericDriverSetting
	elif name == BooleanDriverSetting.__name__:
		if type(fields["defaultVal"]) is not bool:
			raise ValueError("Invalid default of a setting")
		cls = BooleanDriverSetting
	elif name == DriverSetting.__name__:
		if fields["defaultVal"] is not None and not _isText(fields["defaultVal"], empty=True):
			raise ValueError("Invalid default of a setting")
		cls = DriverSetting
	else:
		raise ValueError("Unknown class of a setting")
	return cls, identifier, fields["displayNameWithAccelerator"], kwargs


def decodeSettings(value: object) -> list[DriverSetting]:
	if not isinstance(value, list) or len(value) > MAX_SETTINGS:
		raise ValueError("Expected a list of settings")
	checked = [_checkSetting(item) for item in value]
	if len({identifier for _cls, identifier, _name, _kwargs in checked}) != len(checked):
		raise ValueError("Ambiguous setting")
	# Nothing of NVDA is built before the whole value has been checked.
	return [cls(identifier, name, **kwargs) for cls, identifier, name, kwargs in checked]


def encodeAvailableValues(values: Mapping[str, StringParameterInfo]) -> dict:
	encoded = {}
	for key, info in values.items():
		fields = {"id": info.id, "displayName": info.displayName}
		if isinstance(info, VoiceInfo):
			fields["language"] = info.language or None
		entry = [type(info).__name__, fields]
		try:
			_checkAvailableValue(key, entry)
		except ValueError:
			# The other side would end the connection for it.
			log.debugWarning("A value of a setting has no form the protocol allows and is not offered")
			continue
		encoded[key] = entry
	return encoded


def _checkAvailableValue(key: object, item: object) -> tuple[type[StringParameterInfo], tuple]:
	"""Class and arguments of a possible value of a setting, from plain values that were all checked."""
	if not isinstance(item, list) or len(item) != 2 or not isinstance(item[1], dict):
		raise ValueError("Expected a pair of class name and fields")
	name, fields = item
	voice = name == VoiceInfo.__name__
	if not voice and name != StringParameterInfo.__name__:
		raise ValueError("Unknown class of a value")
	if set(fields) != ({"id", "displayName", "language"} if voice else {"id", "displayName"}):
		raise ValueError("Missing or unknown field of a value")
	if not _isText(key) or fields["id"] != key or not _isText(fields["displayName"]):
		raise ValueError("Invalid field of a value")
	if not voice:
		return StringParameterInfo, (key, fields["displayName"])
	language = fields["language"]
	if language is not None and not _isText(language, 64):
		raise ValueError("Invalid language of a voice")
	return VoiceInfo, (key, fields["displayName"], language)


def decodeAvailableValues(value: object) -> OrderedDict[str, StringParameterInfo]:
	if not isinstance(value, dict):
		raise ValueError("Expected a mapping of values")
	checked = [_checkAvailableValue(key, item) for key, item in value.items()]
	# Nothing of NVDA is built before the whole value has been checked.
	return OrderedDict((arguments[0], cls(*arguments)) for cls, arguments in checked)


def checkValue(setting: DriverSetting, value: object) -> None:
	"""Refuse a value whose type or range does not fit the setting."""
	if isinstance(setting, NumericDriverSetting):
		valid = type(value) is int and setting.minVal <= value <= setting.maxVal
	elif isinstance(setting, BooleanDriverSetting):
		valid = type(value) is bool
	else:
		valid = _isText(value)
	if not valid:
		raise ValueError("Value does not fit the setting")


def encodeGestureMap(gestureMap: inputCore.GlobalGestureMap | None) -> list | None:
	if gestureMap is None:
		return None
	return [type(gestureMap).__name__, gestureMap.export()]


def decodeGestureMap(value: object) -> inputCore.GlobalGestureMap | None:
	if value is None:
		return None
	if (
		not isinstance(value, list)
		or len(value) != 2
		or value[0] != inputCore.GlobalGestureMap.__name__
		or not isinstance(value[1], dict)
	):
		raise ValueError("Expected a gesture map")
	for scripts in value[1].values():
		if not isinstance(scripts, dict):
			raise ValueError("Expected the scripts of a class")
		for gestures in scripts.values():
			if not isinstance(gestures, (str, list)) or (
				isinstance(gestures, list) and not all(isinstance(gesture, str) for gesture in gestures)
			):
				raise ValueError("Expected gesture identifiers")
	gestureMap = inputCore.GlobalGestureMap()
	gestureMap.update(value[1])
	return gestureMap
