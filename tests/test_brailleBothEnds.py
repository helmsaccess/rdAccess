# RD Access Orca Mod, a fork of RDAccess by Leonard de Ruijter
# Copyright 2026 Emanuel Helms <emanuel@helmsaccess.de>
# License: GNU General Public License version 2.0 or later

"""An NVDA as server shows its braille on the display of an NVDA as client."""

from __future__ import annotations

import unittest

from lib import nvdaCompat

from ._braillePeers import BrailleEnds


class Key(nvdaCompat.BrailleDisplayGesture):
	"""A key of the display at the client."""

	source = "test"
	model = None
	script = None

	def __init__(self, identifier: str, routingIndex: int | None = None):
		self.id = identifier
		nvdaCompat.applyRoutingIndex(self, routingIndex)


class BothEndsTestCase(unittest.TestCase):
	settingsPermitted = False

	def setUp(self):
		self.ends = BrailleEnds(self.settingsPermitted)
		self.driver = self.ends.driver
		self.start = self.ends.sent()

	def assertConnected(self):
		self.assertEqual(
			(self.ends.handler.disconnects, self.driver.disconnects, self.ends.unavailable), (0, 0, 0)
		)


class BrailleBothEndsTests(BothEndsTestCase):
	def test_start(self):
		self.assertEqual(
			[(end, message["type"], message.get("attribute")) for end, message in self.start],
			[
				("client", "protocol_version", None),
				("client", "attribute_value", "displayDimensions"),
				("client", "attribute_value", "supportedSettings"),
				("client", "attribute_value", "gestureMap"),
				("client", "attribute_request", "brailleInputForms"),
				# Whether the keyboard is used in the session tells who has the display.
				("client", "attribute_request", "timeSinceInput"),
				("server", "protocol_version", None),
				("server", "attribute_value", "brailleInputForms"),
				("server", "attribute_value", "timeSinceInput"),
			],
		)
		self.assertEqual((self.driver.numCols, self.driver.numRows, self.driver.numCells), (40, 1, 40))
		self.assertEqual(self.ends.initialDisplays, 1)
		self.assertEqual(
			self.driver.gestureMap.export(),
			{"globalCommands.GlobalCommands": {"braille_scrollForward": ["br(test):advance"]}},
		)
		self.assertConnected()

	def test_cells_of_the_server_reach_the_display_while_the_session_has_the_focus(self):
		cells = [1] * 40
		self.driver.display(cells)
		self.ends.run()
		self.assertEqual(self.ends.written, [cells])
		self.assertConnected()

	def test_cells_wait_while_the_user_works_elsewhere(self):
		self.ends.focusProcess = 0
		self.driver.display([1] * 40)
		self.ends.run()
		self.assertEqual(self.ends.written, [])
		self.assertConnected()

	def test_key_of_the_display_is_executed_at_the_server(self):
		self.driver.display([1] * 40)
		self.ends.run()
		self.assertFalse(self.ends.decideGesture.decide(gesture=Key("routing", 7)))
		self.ends.run()
		(gesture,) = self.ends.executed
		self.assertEqual(
			(gesture.source, gesture.id, nvdaCompat.getRoutingIndex(gesture)), ("test", "routing", 7)
		)
		self.assertConnected()

	def test_without_permission_no_setting_of_the_display_is_offered(self):
		self.assertEqual(self.driver.supportedSettings, [])


class BrailleSettingsTests(BothEndsTestCase):
	settingsPermitted = True

	def test_setting_of_the_display_is_read_and_changed_at_the_server(self):
		self.assertEqual([setting.id for setting in self.driver.supportedSettings], ["sounds"])
		self.assertIs(self.driver.sounds, True)
		self.driver.sounds = False
		self.ends.run()
		self.assertIs(self.ends.localDisplay.sounds, False)
		self.assertConnected()


if __name__ == "__main__":
	unittest.main()
