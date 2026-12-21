"""Braille messages of protocol version 3 on the client and the server side."""

from __future__ import annotations

import sys
import unittest
from types import ModuleType, SimpleNamespace
from unittest import mock

from lib import protocol

from tests._fakes import FakeHandlerBase, jsonLine
from tests.test_speechProtocol import ROOT, _classWithMethods  # noqa: F401

HANDLER = "addon/globalPlugins/rdAccess/handlers/remoteBrailleHandler.py"
DRIVER = "addon/brailleDisplayDrivers/remote.py"


class BrailleBase(FakeHandlerBase):
	driverType = protocol.DriverType.BRAILLE

	def _onConnected(self, connected: bool = True):
		pass


class BrailleClientTests(unittest.TestCase):
	def setUp(self):
		tree, path = _classWithMethods(
			HANDLER,
			(
				"_onConnected",
				"_incoming_brailleInputForms",
				"_outgoing_displayDimensions",
				"_handleDisplayDimensionChanges",
				"_command_display",
			),
		)
		self.display = SimpleNamespace(
			displaySize=4,
			enabled=True,
			displayDimensions=SimpleNamespace(numCols=2, numRows=2),
		)
		namespace = {
			"Base": BrailleBase,
			"protocol": protocol,
			"braille": SimpleNamespace(handler=self.display),
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.handler = namespace["Extracted"]()
		self.handler._peerVerified = True
		self.handler._queuedWriteLock = __import__("threading").Lock()
		self.handler._queuedWrite = None
		self.handler._remoteSessionhasFocus = True
		self.handler.hasFocus = False
		self.addCleanup(self.handler.terminate)

	def written(self) -> list[dict]:
		import json

		return [json.loads(line) for line in self.handler._dev.writes]

	def test_dimensions_are_sent_as_one_attribute(self):
		self.handler._handleDisplayDimensionChanges()
		self.assertEqual(
			self.written(),
			[{"type": "attribute_value", "attribute": "displayDimensions", "value": [2, 2]}],
		)

	def test_no_display_is_zero_by_zero(self):
		self.display.displayDimensions = SimpleNamespace(numCols=0, numRows=1)
		self.handler._handleDisplayDimensionChanges()
		self.assertEqual(self.written()[0]["value"], [0, 0])

	def test_old_size_attributes_are_not_served(self):
		for attribute in ("numCells", "numCols", "numRows", "orcaBrailleDimensions", "orcaBrailleInput"):
			with self.subTest(attribute=attribute):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(jsonLine("attribute_request", attribute=attribute))
				self.assertEqual(self.handler.disconnects, 1)
		self.assertEqual(self.handler._dev.writes, [])

	def test_input_forms_are_requested_at_connect(self):
		self.handler._onConnected(True)
		self.assertEqual(self.written(), [{"type": "attribute_request", "attribute": "brailleInputForms"}])

	def test_input_forms_are_stored(self):
		self.handler._onReceive(jsonLine("attribute_value", attribute="brailleInputForms", value=["action"]))
		forms = self.handler._attributeValueProcessor.getValue("brailleInputForms")
		self.assertEqual(forms, ["action"])

	def test_invalid_input_forms_are_a_protocol_error(self):
		self.handler._onReceive(jsonLine("attribute_value", attribute="brailleInputForms", value="gesture"))
		self.assertEqual(self.handler.disconnects, 1)

	def test_frames_of_another_size_are_dropped(self):
		self.handler._onReceive(jsonLine("display", cells=[1, 2, 3]))
		self.assertIsNone(self.handler._queuedWrite)
		self.handler._onReceive(jsonLine("display", cells=[1, 2, 3, 4]))
		self.assertEqual(self.handler._queuedWrite, [1, 2, 3, 4])
		self.assertEqual(self.handler.disconnects, 0)

	def test_invalid_cells_are_a_protocol_error(self):
		for cells in ([1, 2, 3, 256], [1, 2, 3, "4"], [True, 1, 2, 3], "1234", [0] * 513):
			with self.subTest(cells=cells):
				self.handler._protocolFailed = False
				self.handler.disconnects = 0
				self.handler._onReceive(jsonLine("display", cells=cells))
				self.assertEqual(self.handler.disconnects, 1)


class BrailleServerTests(unittest.TestCase):
	def setUp(self):
		tree, path = _classWithMethods(
			DRIVER,
			(
				"_incoming_displayDimensions",
				"_getDisplayDimensions",
				"_get_numCells",
				"_get_numRows",
				"_get_numCols",
				"_outgoing_brailleInputForms",
				"_command_brailleInput",
				"_executeGesture",
				"_executeAction",
				"_runScript",
			),
		)
		self.executed = []
		self.queued = []
		self.scripts = []
		commands = ModuleType("globalCommands")
		commands.commands = SimpleNamespace(**{
			f"script_{name}": (lambda gesture, name=name: self.scripts.append((name, gesture)))
			for name in (
				"braille_scrollBack",
				"braille_scrollForward",
				"braille_previousLine",
				"braille_nextLine",
				"braille_routeTo",
				"braille_toFocus",
				"braille_dots",
				"braille_enter",
				"braille_eraseLastCell",
			)
		})
		patcher = mock.patch.dict(sys.modules, {"globalCommands": commands})
		patcher.start()
		self.addCleanup(patcher.stop)

		class NoAction(Exception):
			pass

		namespace = {
			"Base": BrailleBase,
			"protocol": protocol,
			"log": SimpleNamespace(error=lambda *_a, **_k: None),
			"inputCore": SimpleNamespace(
				manager=SimpleNamespace(executeGesture=self.executed.append),
				NoInputGestureAction=NoAction,
			),
		}
		exec(compile(tree, path, "exec"), namespace)  # noqa: S102
		self.driver = namespace["Extracted"]()
		self.driver._peerVerified = True
		self.driver._queueFunctionOnMainThread = lambda func, *a, **_k: self.queued.append((func, a))
		self.addCleanup(self.driver.terminate)
		self.push([40, 1])

	def push(self, value):
		self.driver._onReceive(jsonLine("attribute_value", attribute="displayDimensions", value=value))

	def receive(self, **fields):
		self.driver._onReceive(jsonLine("braille_input", **fields))
		for func, args in self.queued:
			func(*args)
		self.queued.clear()

	def test_dimensions_replace_the_size_attributes(self):
		self.assertEqual((self.driver.numCols, self.driver.numRows, self.driver.numCells), (40, 1, 40))
		self.driver._attributeValueProcessor.clearCache()
		self.driver.invalidateCache()
		self.push([20, 2])
		self.assertEqual((self.driver.numCols, self.driver.numRows, self.driver.numCells), (20, 2, 40))
		self.driver.invalidateCache()
		self.push([0, 0])
		self.assertEqual((self.driver.numCols, self.driver.numRows, self.driver.numCells), (0, 1, 0))

	def test_old_size_attributes_are_rejected(self):
		for attribute in ("numCells", "numCols", "numRows"):
			with self.subTest(attribute=attribute):
				self.driver._protocolFailed = False
				self.driver.disconnects = 0
				self.driver._onReceive(jsonLine("attribute_value", attribute=attribute, value=40))
				self.assertEqual(self.driver.disconnects, 1)

	def test_invalid_dimensions_are_a_protocol_error(self):
		for value in ([513, 1], [40, 17], [-1, 1], [40], "40x1", [True, 1], [40.0, 1]):
			with self.subTest(value=value):
				self.driver._protocolFailed = False
				self.driver.disconnects = 0
				self.push(value)
				self.assertEqual(self.driver.disconnects, 1)

	def test_input_forms_answer(self):
		self.driver._onReceive(jsonLine("attribute_request", attribute="brailleInputForms"))
		self.assertEqual(
			self.driver._dev.writes,
			[jsonLine("attribute_value", attribute="brailleInputForms", value=["action", "gesture"])],
		)

	def test_each_action_runs_its_script(self):
		cases = (
			(("pan_left", 0), "braille_scrollBack"),
			(("pan_right", 0), "braille_scrollForward"),
			(("line_up", 0), "braille_previousLine"),
			(("line_down", 0), "braille_nextLine"),
			(("route", 12), "braille_routeTo"),
			(("focus", 0), "braille_toFocus"),
			(("dots", 0b101), "braille_dots"),
			(("key", 1), "braille_enter"),
			(("key", 3), "braille_eraseLastCell"),
		)
		for (action, argument), script in cases:
			with self.subTest(action=action):
				self.scripts.clear()
				self.receive(action=action, argument=argument)
				self.assertEqual([name for name, _ in self.scripts], [script])
		self.assertEqual(self.driver.disconnects, 0)

	def test_routing_and_dots_reach_the_gesture(self):
		self.receive(action="route", argument=12)
		self.receive(action="dots", argument=0b101)
		(_, route), (_, dots) = self.scripts
		self.assertEqual(protocol.braille.BrailleInputGesture.__mro__[0], type(route))
		self.assertEqual(route.cellIndexes, [12])
		self.assertEqual(dots.dots, 0b101)
		self.assertFalse(dots.space)

	def test_dots_zero_is_the_space_key(self):
		self.receive(action="dots", argument=0)
		((name, space),) = self.scripts
		self.assertEqual("braille_dots", name)
		self.assertEqual((0, True), (space.dots, space.space))

	def test_invalid_actions_are_protocol_errors(self):
		cases = (
			{"action": "route", "argument": 40},
			{"action": "route", "argument": -1},
			{"action": "dots", "argument": 256},
			{"action": "key", "argument": 2},
			{"action": "pan_left", "argument": 1},
			{"action": "unknown", "argument": 0},
			{"action": "route", "argument": "3"},
			{"action": "route"},
			{"argument": 1},
			{"action": 5, "argument": 1},
			{"action": "dots", "argument": True},
		)
		for fields in cases:
			with self.subTest(fields=fields):
				self.driver._protocolFailed = False
				self.driver.disconnects = 0
				self.receive(**fields)
				self.assertEqual(self.driver.disconnects, 1)
		self.assertEqual(self.scripts, [])

	def test_gesture_form_is_executed(self):
		fields = {
			"source": "freedomScientific",
			"id": "brailleKey",
			"routingIndex": 3,
			"model": None,
			"dots": 5,
			"space": False,
		}
		self.receive(gesture=fields)
		self.assertEqual(self.driver.disconnects, 0)
		(gesture,) = self.executed
		self.assertEqual((gesture.source, gesture.id, gesture.dots), ("freedomScientific", "brailleKey", 5))

	def test_invalid_gestures_and_mixed_forms_are_protocol_errors(self):
		good = {"source": "s", "id": "i", "routingIndex": None, "model": None, "dots": 0, "space": False}
		cases = (
			{"gesture": {**good, "extra": 1}},
			{"gesture": {k: v for k, v in good.items() if k != "id"}},
			{"gesture": {**good, "dots": 256}},
			{"gesture": {**good, "space": 1}},
			{"gesture": "x"},
			{"gesture": good, "action": "focus", "argument": 0},
		)
		for fields in cases:
			with self.subTest(fields=fields):
				self.driver._protocolFailed = False
				self.driver.disconnects = 0
				self.receive(**fields)
				self.assertEqual(self.driver.disconnects, 1)
		self.assertEqual(self.executed, [])
