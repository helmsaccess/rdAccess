# RD Access Orca Mod

RD Access Orca Mod is a fork of [RDAccess (Remote Desktop Accessibility)][rdaccess] by [Leonard de Ruijter][leonard].
All of the remote desktop support in this add-on is his work: the client and server architecture, the remote speech and braille drivers, the protocol, Citrix support and the integration of RD Pipe, the library that connects NVDA to the remote desktop client.
Many thanks to Leonard for creating and maintaining RDAccess and for publishing it under the GPL, which makes this fork possible.

RDAccess is an original project and not itself a fork.
It builds on further work that deserves credit as well:

* [RD Pipe][rdpipe], also written by Leonard de Ruijter, provides the virtual channel in the remote desktop client.
* The add-on structure and build system come from the [NVDA add-on template][template] of the NVDA add-on community, maintained by NV Access.
* Protocol version 3 follows the message format of NVDA's Remote Access feature, which grew out of the [NVDA Remote][nvdaremote] add-on by Tyler Spivey and Christopher Toth.

This fork is maintained by Emanuel Helms (<emanuel@helmsaccess.de>).
It is not affiliated with or endorsed by the original author.
Please report problems with this fork [here][issues], not to the RDAccess project.

* Author of this fork: Emanuel Helms
* Original author: [Leonard de Ruijter][leonard]
* Linux counterpart: [Orca Remote][orcaremote]
* NVDA compatibility: 2026.1 and later
* License: GNU General Public License, version 2 or later

## What this fork adds

RDAccess lets NVDA on a remote desktop server speak and show braille through NVDA on the client.
This fork adds a second kind of server: a Linux desktop running the Orca screen reader, reached through xrdp.
On the Linux side, the [Orca Remote][orcaremote] extension sends Orca's speech and braille over the same virtual channel.
On Windows, NVDA with this add-on speaks it with your local synthesizer and shows it on your local braille display.

Both add-ons speak protocol version 3, which is specified in `docs/protokoll.md` of the Orca Remote project.
The client and the server check the exact version when a connection starts, so both sides must be installed in matching versions.

Speech from Orca:

* Every utterance has its own identifier.
  Progress marks, completion and cancellation are reported for the right utterance, so Orca knows exactly what has been spoken.
* The client reports when it is ready to speak, so the first announcements after connecting are not lost.
* Punctuation level, key names and single characters are processed by NVDA in the language of the text, the same way NVDA processes its own speech.
* Orca can select one of NVDA's voices or follow NVDA's current voice.
* Speech from several connected sessions is queued per connection.
  Cancelling or pausing one session does not affect speech from another session or from local NVDA.

Braille from Orca:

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

For a Linux server, install [Orca Remote][orcaremote] for the user who logs in through xrdp and choose Orca Remote as the speech synthesizer in Orca.

## Getting started with NVDA servers

1. Install the add-on on both a client and a server copy of NVDA.
1. The remote system should automatically start speaking using the local speech synthesizer.
   If not, in the NVDA instance on the server, select the remote speech synthesizer from NVDA's synthesizer selection dialog.
1. To use braille, enable automatic braille display detection using the braille display selection dialog.

## Configuration

After installation, the add-on can be configured using NVDA's settings dialog, accessible from the NVDA Menu by choosing Preferences > Settings...
Then, choose the Remote Desktop category.

This dialog contains the following settings:

### Enable Remote Desktop Accessibility for

This list of checkboxes controls the operating mode of the add-on.
Choose between:

* Incoming connections (Remote Desktop Server): Choose this option if the current instance of NVDA is running on a remote desktop server.
* Outgoing connections (Remote Desktop Client): Choose this option if the current instance of NVDA is running on a remote desktop client that connects to one or more servers.

To ensure a smooth start with the add-on, all options are enabled by default.
However, you are encouraged to disable server or client mode as appropriate.
For Linux servers with Orca, only client mode is needed on Windows.

### Automatically Switch to Remote Speech when Available

This option is only available in server mode.
It ensures that Remote Speech is activated as soon as a remote desktop client offers it, similar to braille display auto-detection, and that the connection is automatically re-established when it is lost.
While Remote Speech is active this way, your configured synthesizer is left untouched, and switching configuration profiles no longer falls back to it.

This option is enabled by default.
It is strongly encouraged to leave this option enabled if the Remote Desktop server has no audio output.

### Allow Remote System to Control Driver Settings

When enabled in the client, this option allows you to control driver settings (such as synthesizer voice and pitch) from the remote system.
Changes made on the remote system will automatically reflect locally.
Orca can choose from NVDA's voices only while this option is enabled; otherwise Orca speaks with NVDA's current voice.

### Persist Client Support When Exiting NVDA

This client option, available on installed copies of NVDA, ensures that the client portion of NVDA is loaded in your remote desktop client even when NVDA is not running.

To use the client portion of the add-on, changes need to be made in the Windows Registry.
The add-on ensures that these changes are made under the profile of the current user, requiring no administrative privileges.
Therefore, NVDA can automatically apply the necessary changes when loaded and undo these changes when exiting NVDA, ensuring compatibility with portable versions of NVDA.

This option is disabled by default.
However, if you are running an installed copy and you are the only user of the system, it is advised to enable this option for smooth operation when connecting to a remote system after NVDA starts.

### Enable Default Remote Desktop Support

This option, enabled by default, ensures that the client portion of the add-on is loaded in the Microsoft Remote Desktop client (mstsc) when starting NVDA.
This is also required for VMware Horizon, Parallels RAS, Azure Virtual Desktop, etc.
Changes made through this option will be automatically undone when exiting NVDA unless persistent client support is enabled.

### Enable Citrix Workspace Support

This option, enabled by default, ensures that the client portion of the add-on is loaded in the Citrix Workspace app when starting NVDA.
Changes made through this option will be automatically undone when exiting NVDA unless persistent client support is enabled.

This option is available only under the following conditions:

* Citrix Workspace is installed.
  Note that the Windows Store version of the app is not supported due to limitations in the app itself.
* It is possible to register the add-on under the current user context.
  After installing the app, you have to start a remote session once to enable this.

### Notify of connection changes with

This combo box allows you to control notifications received when a remote system opens or closes the remote speech or braille connection.
You can choose between:

* Off (No notifications)
* Messages (e.g. "Remote braille connected")
* Sounds
* Both messages and sounds

### Incoming Speech Pitch Change Percentage

This client option shifts the pitch of speech rendered locally when it originates from a remote system, making remote and local speech audibly distinguishable.

The value is a percentage between -100 and 100.
Positive values raise pitch, negative values lower it.
A value of 0 disables the shift.
The default is 10.

The shift is applied only when the local synthesizer supports pitch commands; synthesizers without pitch support are unaffected.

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

* NVDA servers and clients with RDAccess 2.0 or later, or with this add-on, work in both directions.
* Braille input to servers running RDAccess 1.x is not supported.
* The Linux extensions are tested with Orca 51.1, Speech Dispatcher 0.12.1 and xrdp 0.10.6.1 on openSUSE Tumbleweed, using the Windows Remote Desktop client (mstsc) with NVDA 2026.3.

## Building

The release build uses the official SCons build of the add-on template and checks the resulting package:

```sh
uv run python tools/build-release.py
```

It writes `dist/rdAccessOrcaMod-<version>.nvda-addon` and `dist/SHA256SUMS`.
The unit tests need an NVDA source tree next to this repository (`../nvda/source`):

```sh
uv run python -m unittest discover -s tests -t .
```

The behavior of this add-on for Linux servers is described in [docs/linux-interoperability.md](docs/linux-interoperability.md).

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
