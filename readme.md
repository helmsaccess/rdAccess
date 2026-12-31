# RD Access Orca Mod

> **This project has moved to [SilkThread](https://github.com/helmsaccess/SilkThread).**
> Orca Remote and RD Access Orca Mod were merged into SilkThread, which continues their
> development for NVDA on Windows and Orca on Linux in one repository.
> RD Access Orca Mod is no longer developed.
> SilkThread does not connect to Orca Remote or RD Access Orca Mod: both computers need SilkThread.
> SilkThread has no release yet; its first release will be 0.8.0. Until then the releases here stay available.

RD Access Orca Mod is a fork of [RDAccess (Remote Desktop Accessibility)][rdaccess] by [Leonard de Ruijter][leonard].
All of the remote desktop support in this add-on is his work: the client and server architecture, the remote speech and braille drivers, the protocol, Citrix support and the integration of RD Pipe, the library that connects NVDA to the remote desktop client.
Many thanks to Leonard for creating and maintaining RDAccess and for publishing it under the GPL, which makes this fork possible.

RDAccess is an original project and not itself a fork.
It builds on further work that deserves credit as well:

* [RD Pipe][rdpipe], also written by Leonard de Ruijter, provides the virtual channel in the remote desktop client.
* The add-on structure and build system come from the [NVDA add-on template][template] of the NVDA add-on community, maintained by NV Access.
* The protocol follows the message format of NVDA's Remote Access feature, which grew out of the [NVDA Remote][nvdaremote] add-on by Tyler Spivey and Christopher Toth.

This fork is maintained by Emanuel Helms (<emanuel@helmsaccess.de>).
It is not affiliated with or endorsed by the original author.
Please report problems with this fork [here][issues], not to the RDAccess project.

* Author of this fork: Emanuel Helms
* Original author: [Leonard de Ruijter][leonard]
* Linux counterpart: [Orca Remote][orcaremote]
* NVDA compatibility: 2026.1 and later
* License: GNU General Public License, version 2 or later

## What this fork adds

RDAccess lets NVDA in a remote session speak and show braille through NVDA on the computer you connect from.
This fork lets Orca take the place of NVDA on the other computer, in both directions:

* NVDA on this computer connects through the Microsoft Remote Desktop client (or Citrix Workspace and similar clients) to a Linux desktop, for example one served by xrdp, where Orca runs.
  Install the [Orca Remote][orcaremote] extension in Orca on that Linux computer.
  NVDA speaks Orca's speech with your local synthesizer and shows Orca's braille on your local braille display.
* Orca on a Linux computer connects with FreeRDP to a Windows computer where NVDA with this add-on runs in the remote session.
  Install the [Orca Remote][orcaremote] extension and its FreeRDP add-in on the Linux computer.
  Orca speaks and shows braille for what NVDA in the session sends.

Both add-ons speak protocol version 4, which is specified in `docs/protokoll.md` of the Orca Remote project.
Both sides check the exact version when a connection starts, so the add-ons must be installed in matching current versions.
If they do not match, the remote session is refused and NVDA announces which add-on needs an update.

Speech from Orca on the remote computer:

* Every utterance has its own identifier.
  Progress marks, completion and cancellation are reported for the right utterance, so Orca knows exactly what has been spoken.
* The client reports when it is ready to speak, so the first announcements after connecting are not lost.
* Punctuation level, key names and single characters are processed by NVDA in the language of the text, the same way NVDA processes its own speech.
* Speech uses the rate, pitch and volume of your synthesizer.
  Orca sends only how far its values differ from the global voice set saved on the remote computer; NVDA adds that difference to your values.
  This needs no permission and does not change your settings.
* Orca can select one of NVDA's voices if you allow it in the settings, or follow NVDA's current voice.
* Speech from several connected sessions is queued per connection.
  Cancelling or pausing one session does not affect speech from another session or from local NVDA.

Braille from Orca on the remote computer:

* Orca sends ready-made braille cells; NVDA displays them unchanged.
* Panning, line navigation, cursor routing, braille dots and basic editing keys from your display are sent to Orca as named actions.
* The display size is sent as one value (`displayDimensions`), so Orca never formats for a size that does not exist.
* When you leave the remote session and come back, the last braille content is restored without waiting for Orca.

Robustness:

* Work queued for a connection that has closed is discarded, so an old session cannot speak, cancel or change settings in a new one.
* Changing the permission to control driver settings does not end speech that is still running.

## Installation

RD Access Orca Mod uses its own add-on identifier.
It replaces RDAccess and must not be installed next to it, because both register the same remote desktop channel and drivers.

1. If RDAccess is installed, remove it in the NVDA add-on store and restart NVDA.
1. Install the `.nvda-addon` file of RD Access Orca Mod and restart NVDA.
1. Your RDAccess settings are kept; both add-ons use the same configuration section.

The add-on is not available in the NVDA add-on store.
Updates are installed the same way from a newer `.nvda-addon` file.

For a Linux desktop with Orca as the remote computer, install [Orca Remote][orcaremote] for the user who logs in there and choose Orca Remote as the speech synthesizer in Orca.
For Orca on a Linux computer that connects to Windows, install Orca Remote and its FreeRDP add-in there.

## Getting started

1. Install the add-on on this computer and on the remote computer if it runs NVDA, or install Orca Remote on the remote computer if it runs Orca. Orca Remote on a Linux computer that connects to Windows also needs its FreeRDP add-in.
1. The remote session should automatically start speaking using the speech synthesizer of the computer you connect from.
   If not, in the NVDA instance in the remote session, select the remote speech synthesizer from NVDA's synthesizer selection dialog.
1. To use braille, enable automatic braille display detection using the braille display selection dialog.

## When Orca on Linux connects to this computer

Orca starts the connection itself; the Microsoft Remote Desktop client is not involved.

1. Orca+Control+R opens Orca's list of remote connections; add the computer there once and choose Connect.
1. Orca says the name of the session and the keys that leave and end it. NVDA in the session speaks and shows braille through Orca.
1. Keys go to NVDA in the session. Shift+Alt+Page Down leaves the session, Shift+Alt+Backspace ends it, Shift+Alt+Enter toggles full screen, Shift+Alt+S reports the state of the session.
   Pressing the right Control key alone releases the keyboard, after which Alt+Tab switches windows on the Linux computer.

In the NVDA of the session, set the braille display to automatic detection so that Orca's braille display is used.
If the connection breaks and Orca connects to the session again, NVDA finds remote speech and braille again by itself.

## Configuration

After installation, the add-on can be configured using NVDA's settings dialog, accessible from the NVDA Menu by choosing Preferences > Settings...
Then, choose the Remote Desktop Accessibility category.

This dialog contains the following settings:

### Enable the add-on for

This list of checkboxes controls the operating mode of the add-on.
Choose between:

* Incoming remote sessions (this computer is the remote computer): Choose this option if NVDA on this computer runs in a remote session that another computer connects to.
  The other computer can run NVDA with this add-on or Orca with Orca Remote and its FreeRDP add-in.
* Outgoing remote sessions (this computer connects to a remote computer): Choose this option if this computer connects to one or more remote computers.
  A remote computer can run NVDA with this add-on or Orca with Orca Remote.

To ensure a smooth start with the add-on, all options are enabled by default.
However, you are encouraged to disable incoming or outgoing sessions as appropriate.
For a Linux desktop with Orca as the remote computer, only outgoing remote sessions are needed on Windows.

### Synchronize the caps lock key with the remote computer

The caps lock state of this computer and of the remote computer is kept equal.
It works with a remote computer that runs NVDA; Orca does not report its caps lock state.

### Switch to remote speech automatically when available

This option belongs to incoming remote sessions.
It ensures that remote speech is activated as soon as the computer you connect from offers it, similar to braille display auto-detection, and that the connection is automatically re-established when it is lost.
While remote speech is active this way, your configured synthesizer is left untouched, and switching configuration profiles no longer falls back to it.

This option is enabled by default.
It is strongly encouraged to leave this option enabled if the remote computer has no audio output.

### Allow the remote computer to change speech and braille settings, including the voice

This option belongs to outgoing remote sessions.
When enabled, the remote computer can read and change settings of the speech synthesizer and braille display of this computer, such as voice and pitch.
Changes that NVDA on the remote computer makes are applied here.
Orca can choose from the voices of this computer only while this option is enabled; otherwise Orca speaks with the current voice.
A voice chosen by Orca is used for its own speech only, and your voice is restored afterwards.
Differences in rate, pitch and volume that Orca sends work without this option.

### Keep support for outgoing remote sessions after NVDA exits

This option for outgoing remote sessions, available on installed copies of NVDA, ensures that the part of the add-on that connects to the remote desktop client stays loaded there even when NVDA is not running.

To use the client portion of the add-on, changes need to be made in the Windows Registry.
The add-on ensures that these changes are made under the profile of the current user, requiring no administrative privileges.
Therefore, NVDA can automatically apply the necessary changes when loaded and undo these changes when exiting NVDA, ensuring compatibility with portable versions of NVDA.

This option is disabled by default.
However, if you are running an installed copy and you are the only user of the system, it is advised to enable this option for smooth operation when connecting to a remote system after NVDA starts.

### Enable Microsoft Remote Desktop support

This option, enabled by default, ensures that the part of the add-on that connects to the remote desktop client is loaded in the Microsoft Remote Desktop client (mstsc) when starting NVDA.
This is also required for VMware Horizon, Parallels RAS, Azure Virtual Desktop, etc.
Changes made through this option will be automatically undone when exiting NVDA unless support for outgoing remote sessions is kept.

### Enable Citrix Workspace support

This option, enabled by default, ensures that the part of the add-on that connects to the remote desktop client is loaded in the Citrix Workspace app when starting NVDA.
Changes made through this option will be automatically undone when exiting NVDA unless support for outgoing remote sessions is kept.

This option is available only under the following conditions:

* Citrix Workspace is installed.
  Note that the Windows Store version of the app is not supported due to limitations in the app itself.
* It is possible to register the add-on under the current user context.
  After installing the app, you have to start a remote session once to enable this.

### Notify of connection changes with

This combo box allows you to control notifications received when a remote computer opens or closes the remote speech or braille connection.
You can choose between:

* Off (No notifications)
* Messages (e.g. "Remote braille connected")
* Sounds
* Both messages and sounds

### Pitch change for speech from the remote computer (percent)

This option for outgoing remote sessions shifts the pitch of speech rendered locally when it originates from a remote computer, making remote and local speech audibly distinguishable.

The value is a percentage between -100 and 100.
Positive values raise pitch, negative values lower it.
A value of 0 disables the shift.
The default is 10.

The shift is applied only when the local synthesizer supports pitch commands; synthesizers without pitch support are unaffected.

### Connection component log level and log

The log level and the button to open the log belong to the component that connects NVDA to the remote desktop client.
The log level is available for outgoing remote sessions on installed copies of NVDA; the button is available once the log exists.
When [filing an issue][issues], the log can help to find the cause.

### Open diagnostics report

This button opens a browsable message with JSON output containing several diagnostics that can possibly aid in debugging.
When [filing an issue][issues], you might be asked to provide this report.

## Citrix Specific Instructions

### Client-Side Requirements

1. The Windows Store variant of the app is *not* supported.
1. After installing Citrix Workspace, you need to start a remote session once to let the add-on register itself.
   This occurs because the application copies system settings to user settings during the initial session setup.
   Following this, the add-on can register itself under the current user context.

### Server-Side Requirement

In Citrix Virtual Apps and Desktops 2109, Citrix enabled the so-called virtual channel allow list, restricting third-party virtual channels, including the RdPipe channel required by the add-on, by default.
For more information, [see this Citrix blog post](https://www.citrix.com/blogs/2021/10/14/virtual-channel-allow-list-now-enabled-by-default/).
Explicitly allowing the RdPipe channel has not been tested; disabling the allow list is known to work.

## Compatibility

* The add-on on this computer and the counterpart on the remote computer, NVDA with this add-on or Orca with Orca Remote, must be at matching current versions: this release works with Orca Remote 0.5.0.
  Update both sides together. RDAccess releases and earlier versions of this add-on are not compatible.
* A refused remote side is announced once; the same refusal is announced again after five minutes at the earliest.
  As the remote computer, NVDA does not try a refused channel again during that time unless a client connects to the session again.
* The requirements and tested versions on Linux are listed in the [Orca Remote][orcaremote] project.

## Building

The release build uses the official SCons build of the add-on template and checks the resulting package:

```sh
uv run python tools/build-release.py
```

It writes `dist/rdAccessOrcaMod-<version>.nvda-addon` and `dist/SHA256SUMS`.
The unit tests need an NVDA source tree next to this repository (`../nvda/source`).
One test compares the names the add-on takes from NVDA with the oldest supported NVDA release; it needs that release's source in `../nvda-minimum/source` (or `NVDA_MINIMUM_SOURCE`) and is skipped without it:

```sh
uv run python -m unittest discover -s tests -t .
```

The behavior of this add-on with Orca on Linux is described in [docs/linux-interoperability.md](docs/linux-interoperability.md).

## External Components

This add-on relies on [RD Pipe][rdpipe], a library written in Rust by Leonard de Ruijter backing the remote desktop client support.
RD Pipe is redistributed as part of this add-on under the terms of [version 3 of the GNU Affero General Public License][rdpipelicense].

[rdaccess]: https://github.com/leonardder/rdAccess
[leonard]: https://github.com/leonardder/
[rdpipe]: https://github.com/leonardder/rd_pipe-rs
[rdpipelicense]: https://github.com/leonardder/rd_pipe-rs/blob/master/LICENSE
[template]: https://github.com/nvdaaddons/AddonTemplate
[nvdaremote]: https://github.com/NVDARemote/NVDARemote
[orcaremote]: https://github.com/helmsaccess/orca-remote
[issues]: https://github.com/helmsaccess/rdAccess/issues
