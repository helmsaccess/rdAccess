# RDAccess: Remote Desktop Accessibility for NVDA
# Copyright 2023 Leonard de Ruijter <alderuijter@gmail.com>
# License: GNU General Public License version 2.0 or later

import functools
import operator
import typing

import addonHandler
import config
import wx
from extensionPoints import Action
from gui import guiHelper, mainFrame, messageBox, nvdaControls
from gui.settingsDialogs import SettingsPanel

from .diagnostics import showDiagnosticsReport
from .rdPipeLogViewer import RdPipeLogViewer

if typing.TYPE_CHECKING:
	from gettext import gettext as _

	from ...lib import configuration, rdPipe
	from ...lib.protocol import messages
else:
	addon: addonHandler.Addon = addonHandler.getCodeAddon()
	configuration = addon.loadModule("lib.configuration")
	rdPipe = addon.loadModule("lib.rdPipe")
	messages = addon.loadModule("lib.protocol.messages")

addonHandler.initTranslation()


class RemoteDesktopSettingsPanel(SettingsPanel):
	# Translators: The label for the NVDA Remote Desktop settings panel.
	title = _("Remote Desktop Accessibility")
	post_onSave = Action()

	def makeSettings(self, sizer: wx.BoxSizer):
		# NVDA's BoxSizerHelper types its parent as wx.Dialog, but a SettingsPanel (a wx.Panel)
		# is a valid parent - NVDA's own SettingsPanel.makeSettings passes self the same way.
		sizer_helper = guiHelper.BoxSizerHelper(self, sizer=sizer)  # ty: ignore[invalid-argument-type]
		# Translators: Shown at the top of the settings panel.
		# {orcaRemote} is the version of the Orca extension that works with this add-on.
		counterpartText = _(
			"The other computer needs NVDA with this add-on in the same version, "
			"or Orca on Linux with the Orca Remote extension {orcaRemote}. "
			"Update both sides together.",
		).format(orcaRemote=messages.ORCA_REMOTE_VERSION)
		counterpart = wx.StaticText(self, label=counterpartText)
		counterpart.Wrap(self.scaleSize(550))
		sizer_helper.addItem(counterpart)
		# Translators: The label for a list of check boxes in the settings panel
		# to choose for which kind of remote sessions the add-on is active.
		operatingModeText = _("&Enable the add-on for")
		operatingModeChoices = [i.displayString for i in configuration.OperatingMode]
		self.operatingModes = list(configuration.OperatingMode)
		self.operatingModeList = sizer_helper.addLabeledControl(
			operatingModeText,
			nvdaControls.CustomCheckListBox,
			choices=operatingModeChoices,
		)
		self.operatingModeList.CheckedItems = [
			n for n, e in enumerate(configuration.OperatingMode) if configuration.getOperatingMode() & e
		]
		self.operatingModeList.Select(0)
		self.operatingModeList.Bind(wx.EVT_CHECKLISTBOX, self.onoperatingModeChange)

		# Translators: The label for a setting in the settings panel to keep the caps lock key
		# of this computer and of the remote computer in sync.
		synchronizeCapsLockText = _("S&ynchronize the caps lock key with the remote computer")
		self.synchronizeCapsLockCheckbox = sizer_helper.addItem(
			wx.CheckBox(self, label=synchronizeCapsLockText),
		)
		self.synchronizeCapsLockCheckbox.Value = configuration.getSynchronizeCapsLock()

		# Translators: This is the label for a group of options in the settings panel
		# that apply when another computer connects to this computer.
		serverGroupText = _("Incoming remote sessions")
		serverGroupSizer = wx.StaticBoxSizer(wx.VERTICAL, self, label=serverGroupText)
		serverGroupBox = serverGroupSizer.GetStaticBox()
		serverGroup = guiHelper.BoxSizerHelper(self, sizer=serverGroupSizer)  # ty: ignore[invalid-argument-type]
		sizer_helper.addItem(serverGroup)

		# Translators: The label for a setting in the settings panel to let NVDA
		# switch to the speech of the connecting computer whenever it offers it.
		recoverRemoteSpeechText = _("Switch to &remote speech automatically when available")
		self.recoverRemoteSpeechCheckbox = serverGroup.addItem(
			wx.CheckBox(serverGroupBox, label=recoverRemoteSpeechText),
		)
		self.recoverRemoteSpeechCheckbox.Value = configuration.getRecoverRemoteSpeech()

		# Translators: This is the label for a group of options in the settings panel
		# that apply when this computer connects to a remote computer.
		clientGroupText = _("Outgoing remote sessions")
		clientGroupSizer = wx.StaticBoxSizer(wx.VERTICAL, self, label=clientGroupText)
		clientGroupBox = clientGroupSizer.GetStaticBox()
		clientGroup = guiHelper.BoxSizerHelper(self, sizer=clientGroupSizer)  # ty: ignore[invalid-argument-type]
		sizer_helper.addItem(clientGroup)

		# Translators: The label for a setting in the settings panel that allows the remote computer
		# to read and change the speech and braille settings of this computer, and to choose its voice.
		driverSettingsManagementText = _(
			"&Allow the remote computer to change speech and braille settings, including the voice",
		)
		self.driverSettingsManagementCheckbox = clientGroup.addItem(
			wx.CheckBox(clientGroupBox, label=driverSettingsManagementText),
		)
		self.driverSettingsManagementCheckbox.Value = configuration.getDriverSettingsManagement()

		# Translators: The label for a setting in the settings panel to keep the support for
		# outgoing remote sessions registered in Windows after NVDA has exited.
		persistentRegistrationText = _("&Keep support for outgoing remote sessions after NVDA exits")
		self.persistentRegistrationCheckbox = clientGroup.addItem(
			wx.CheckBox(clientGroupBox, label=persistentRegistrationText),
		)
		self.persistentRegistrationCheckbox.Value = configuration.getPersistentRegistration()

		# Translators: The label for a setting in the settings panel to enable
		# outgoing remote sessions through the Microsoft Remote Desktop client.
		remoteDesktopSupportText = _("Enable &Microsoft Remote Desktop support")
		self.remoteDesktopSupportCheckbox = clientGroup.addItem(
			wx.CheckBox(clientGroupBox, label=remoteDesktopSupportText),
		)
		self.remoteDesktopSupportCheckbox.Value = configuration.getRemoteDesktopSupport()

		# Translators: The label for a setting in the settings panel to enable
		# outgoing remote sessions through Citrix Workspace.
		citrixSupportText = _("Enable &Citrix Workspace support")
		self.citrixSupportCheckbox = clientGroup.addItem(wx.CheckBox(clientGroupBox, label=citrixSupportText))
		self.citrixSupportCheckbox.Value = configuration.getCitrixSupport()

		# Translators: The label for a combobox in the settings panel to control connection notifications.
		connectionNotificationsLabelText = _("&Notify of connection changes with")
		connectionNotificationsChoices = [
			mode.displayString for mode in configuration.ConnectionNotifications
		]
		self.connectionNotificationsList = clientGroup.addLabeledControl(
			connectionNotificationsLabelText,
			wx.Choice,
			choices=connectionNotificationsChoices,
		)
		self.connectionNotificationsList.Selection = configuration.getConnectionNotifications()

		# Translators: The label for a spin control in the settings panel to set the
		# pitch change in percent applied to speech from the remote computer.
		incomingSpeechPitchChangeLabelText = _("&Pitch change for speech from the remote computer (percent)")
		self.incomingSpeechPitchChangeSpinCtrl = clientGroup.addLabeledControl(
			incomingSpeechPitchChangeLabelText,
			nvdaControls.SelectOnFocusSpinCtrl,
			min=-100,
			max=100,
			initial=configuration.getIncomingSpeechPitchChange(),
		)

		# Translators: The label for a combobox in the settings panel to control the log level
		# of the component that connects NVDA to the remote desktop client.
		rdPipeLogLevelLabelText = _("Connection component &log level")
		rdPipeLogLevelChoices = [level.displayString for level in rdPipe.RdPipeLogLevel]
		self.rdPipeLogLevelList = clientGroup.addLabeledControl(
			rdPipeLogLevelLabelText,
			wx.Choice,
			choices=rdPipeLogLevelChoices,
		)
		self.rdPipeLogLevelList.Selection = rdPipe.getRdPipeLogLevel()

		# Translators: The label for a button in the settings panel to open the log
		# of the component that connects NVDA to the remote desktop client.
		label = _("Open connection component log...")
		self.openRdPipeLogButton = clientGroup.addItem(wx.Button(self, label=label))
		self.openRdPipeLogButton.Bind(wx.EVT_BUTTON, self.showRdPipeLogViewer)

		# Translators: The label for a button in the settings panel to open a diagnostics report.
		label = _("Open diagnostics report...")
		self.openDiagnosticsButton = sizer_helper.addItem(wx.Button(self, label=label))
		self.openDiagnosticsButton.Bind(wx.EVT_BUTTON, showDiagnosticsReport)

		self.onoperatingModeChange()

	def onoperatingModeChange(self, evt: wx.CommandEvent | None = None):
		if evt:
			evt.Skip()
		isClient = self.operatingModeList.IsChecked(
			self.operatingModes.index(configuration.OperatingMode.CLIENT),
		)
		self.driverSettingsManagementCheckbox.Enable(isClient)
		self.persistentRegistrationCheckbox.Enable(isClient and config.isInstalledCopy())
		self.remoteDesktopSupportCheckbox.Enable(isClient)
		self.citrixSupportCheckbox.Enable(isClient and rdPipe.isCitrixSupported())
		self.connectionNotificationsList.Enable(isClient)
		self.incomingSpeechPitchChangeSpinCtrl.Enable(isClient)
		self.rdPipeLogLevelList.Enable(self.persistentRegistrationCheckbox.IsEnabled())
		self.openRdPipeLogButton.Enable(isClient and rdPipe.logFileExists())
		self.recoverRemoteSpeechCheckbox.Enable(
			self.operatingModeList.IsChecked(self.operatingModes.index(configuration.OperatingMode.SERVER)),
		)

	def isValid(self):
		if not self.operatingModeList.CheckedItems:
			messageBox(
				# Translators: Message to report wrong configuration of operating mode.
				_("You need to enable the add-on for at least incoming or outgoing remote sessions."),
				# Translators: The title of the message box
				_("Error"),
				wx.OK | wx.ICON_ERROR,
				self,
			)
			return False
		return super().isValid()

	def onSave(self):
		assert config.conf is not None
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.OPERATING_MODE_SETTING_NAME] = int(
			functools.reduce(
				operator.or_,
				(self.operatingModes[i] for i in self.operatingModeList.CheckedItems),
			),
		)
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.RECOVER_REMOTE_SPEECH_SETTING_NAME] = (
			self.recoverRemoteSpeechCheckbox.IsChecked()
		)
		isClient = self.operatingModeList.IsChecked(
			self.operatingModes.index(configuration.OperatingMode.CLIENT),
		)
		config.conf[configuration.CONFIG_SECTION_NAME][
			configuration.DRIVER_SETTINGS_MANAGEMENT_SETTING_NAME
		] = self.driverSettingsManagementCheckbox.IsChecked()
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.PERSISTENT_REGISTRATION_SETTING_NAME] = (
			self.persistentRegistrationCheckbox.IsChecked() and isClient
		)
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.REMOTE_DESKTOP_SETTING_NAME] = (
			self.remoteDesktopSupportCheckbox.IsChecked()
		)
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.CITRIX_SETTING_NAME] = (
			self.citrixSupportCheckbox.IsChecked() and rdPipe.isCitrixSupported()
		)
		config.conf[configuration.CONFIG_SECTION_NAME][
			configuration.CONNECTION_NOTIFICATIONS_SETTING_NAME
		] = self.connectionNotificationsList.Selection
		config.conf[configuration.CONFIG_SECTION_NAME][
			configuration.INCOMING_SPEECH_PITCH_CHANGE_SETTING_NAME
		] = self.incomingSpeechPitchChangeSpinCtrl.GetValue()
		config.conf[configuration.CONFIG_SECTION_NAME][configuration.SYNCHRONIZE_CAPS_LOCK_SETTING_NAME] = (
			self.synchronizeCapsLockCheckbox.IsChecked()
		)
		self.post_onSave.notify()
		if self.rdPipeLogLevelList.IsEnabled():
			rdPipe.setRdPipeLogLevel(rdPipe.RdPipeLogLevel(self.rdPipeLogLevelList.Selection))

	def showRdPipeLogViewer(self, evt: wx.CommandEvent | None = None):
		if evt:
			evt.Skip()
		logViewer = RdPipeLogViewer(mainFrame)
		logViewer.Raise()
		logViewer.Maximize()
		logViewer.Show()
