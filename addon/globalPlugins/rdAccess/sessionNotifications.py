# RD Access Orca Mod
# License: GNU General Public License version 2.0 or later

"""Notification when a remote desktop client connects to this Windows session again."""

import ctypes
from collections.abc import Callable

import windowUtils
from logHandler import log
from winAPI.messageWindow import WindowMessage
from winAPI.sessionTracking import WindowsTrackedSession

NOTIFY_FOR_THIS_SESSION = 0


class SessionNotificationWindow(windowUtils.CustomWindow):
	"""Receives WM_WTSSESSION_CHANGE for this session and reports remote connects.

	After a disconnected session is resumed, the remote client opens new virtual
	channels; the remote drivers have to be detected again.
	"""

	className = "rdAccessOrcaModSessionNotifications"

	def __init__(self, onRemoteConnect: Callable[[], None]):
		super().__init__("RD Access Orca Mod session notifications")
		self._onRemoteConnect = onRemoteConnect
		if not ctypes.windll.wtsapi32.WTSRegisterSessionNotification(self.handle, NOTIFY_FOR_THIS_SESSION):
			error = ctypes.WinError()
			super().destroy()
			raise error

	def windowProc(self, hwnd: int, msg: int, wParam: int, lParam: int):  # noqa: ARG002
		if msg == WindowMessage.WTS_SESSION_CHANGE and wParam == WindowsTrackedSession.REMOTE_CONNECT:
			log.debug("Remote client connected to this session")
			self._onRemoteConnect()
		return None

	def destroy(self):
		ctypes.windll.wtsapi32.WTSUnRegisterSessionNotification(self.handle)
		super().destroy()
