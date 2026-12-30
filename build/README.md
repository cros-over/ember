# Building Ember from Chromium

Use x86-64 Debian with the runtime packages in the main README and a Linux
filesystem for the checkout. Keep at least 100 GB free on the physical host.
The full checkout, other dependencies and build output stay outside this repository under
`~/ember-build`. Set `EMBER_BUILD_ROOT` to an absolute Linux path to relocate it.

The [Linux build guide](https://chromium.googlesource.com/chromium/src/+/main/docs/linux/build_instructions.md)
lists host prerequisites. Chromium's `build/install-build-deps.py` is available
under the checked-out `src` directory for machines missing build dependencies.
The [linux-chromeos configuration](https://chromium.googlesource.com/chromium/src/+/main/docs/chromeos_build_instructions.md)
requires ChromeOS dependencies in both gclient and GN.

Run these from the Ember repository in Debian. The first command prepares the
account pictures and fallback snapshot. The pipeline syncs dependencies, copies
Ember's sources, builds Chromium and runs an isolated launcher test.

```sh
bash fetch.sh
bash build/run.sh
cat ~/ember-build/status
tail -n 30 ~/ember-build/pipeline.log
bash build/preview.sh
```

The build uses four jobs at lower CPU priority. Override with `EMBER_JOBS`.
Keep WSL running. After an interruption, rerun `bash build/run.sh`. A file
lock prevents a second pipeline from running concurrently. For incremental
builds after a successful sync, run `bash build/build.sh`. The source preview
uses a separate configuration directory. The installed desktop is unchanged.

Run `python3 build/monitor.py` to watch a running build, or
`python3 build/monitor.py start [--release]` to start `build.sh` and watch it. Closing
the monitor leaves the build running.

If `ccache` is installed (`sudo apt install ccache`), new output folders use it, so
compiling the same code again is much faster. The cache is in `~/ember-build/ccache` and
holds up to 50 GB, or `EMBER_CCACHE_SIZE`. Existing output folders keep working without
it, because switching recompiles everything. Set `EMBER_CCACHE=1` once to switch one.

## Terminal and Settings

Run `bash fetch.sh` and `bash build/snapshot.sh` to try the original system
apps before the source build finishes. This needs a graphical display, Git,
Python 3.11 or newer, zip, unzip and the runtime packages. Search for
**Terminal** or **Settings** in the Ash launcher. Ctrl+Alt+Shift+Q exits.

The snapshot uses a temporary browser home for Terminal's development assets.
The source build loads them directly from `~/ember-build/terminal`.
[terminal.sh](terminal.sh) builds a pinned ChromiumOS libapps checkout and
installs [Ember's launch logic](../src/terminal/terminal_info.js). Terminal
opens the signed-in user's shell in their home directory through Chromium's
process proxy. F12 opens the VTE fallback. The standalone prototype remains
available under [shell](shell/README.md).

## Linux folders in Files

The Chromium-backed source build needs `bindfs`, access to `/dev/fuse`, and
`xdg-user-dirs`. **Home** opens the signed-in user's home directory. Edits
and deletions affect the real files. **Root (/)** opens a read-only view of
the Linux filesystem with the same user's access rights.

At login Ember reads the host's `$XDG_CONFIG_HOME/user-dirs.dirs` (normally
`~/.config/user-dirs.dirs`). If missing, `xdg-user-dirs-update` initializes it.
Folders outside Home or nested below another folder appear directly under
Home as well. Log out and back in to pick up changes to the configuration.
Ember unmounts these views on logout. Launcher indexing stays separate.
The stock snapshot and standalone shell do not include this integration.

## Distribution identity

The Chromium-backed source build reads `/etc/os-release` at login, falling
back to `/usr/lib/os-release`. Settings uses `NAME` for the About menu and
`PRETTY_NAME` for the release, with `VERSION_ID` as a fallback. For example,
`NAME="CrOS-Over Linux"` produces **About CrOS-Over Linux**. The page also
shows the running kernel, CPU architecture and Chromium runtime version.
Restart the session after changing the release file. The prebuilt snapshot
does not include this change.

## Battery status

The source build reads `/sys/class/power_supply` at startup and every ten
seconds. The shelf and Quick Settings hide the battery when Linux reports
no usable system battery. Peripheral batteries are ignored. For multiple
packs, Ember weights charge percentages by full energy capacity when all
packs report it, otherwise it averages them. A time estimate appears only
for a single pack that reports one.

To test without hardware, set `EMBER_POWER_SUPPLY` to an absolute path
containing a mock sysfs tree. For example, create `BAT0/type` containing
`Battery`, `BAT0/capacity` containing `37`, and `BAT0/status` containing
`Discharging`. Change the status to `Charging` or set `BAT0/present` to
`0` with Quick Settings open to verify live updates.

## Desktop controls

Quick Settings in the source build controls the Linux host:

| Control | Linux tool | Opens |
|---|---|---|
| Network | NetworkManager | **Network** in Settings |
| Bluetooth | BlueZ | **Bluetooth** in Settings |
| Volume and microphone | `pactl` (PulseAudio or PipeWire) | **Device** in Settings |
| Brightness | `brightnessctl` | **Device** in Settings |
| Account | Ember profile | **Accounts** in Settings |
| Shut down, restart, suspend | `systemctl` | Confirmation, or `i3lock` first |
| Lock | `i3lock` | |

A control shows **Unavailable**, or a disabled slider, when its tool or hardware
is missing. Clicking a tile's icon toggles it. The shelf shows the host's
network and Wi-Fi strength. Volume, microphone, brightness and Super+L keys
use the same path, as do F6 to F10, which follow the Chromebook top row.

`src/ember_controls.py` runs for the length of the session. It publishes the host's
state to a private `status` file and accepts a fixed set of commands on a Unix
datagram socket. [ember_controls.h](../src/ash/system/unified/ember_controls.h)
is the Ash side.

Shutdown, restart, suspend and lock need `EMBER_LOGIN_SESSION=1`, which
`src/ember.desktop` sets. A nested preview refuses them, so a test click cannot
affect the host. Suspend stops if the screen cannot be locked. If `xss-lock` is
installed, closing the lid and `loginctl lock-session` lock the screen too.

**Accounts** in Settings edits the display name and picture, and can set the picture
for the Linux login screen through AccountsService.

**Network** and **Bluetooth** in Settings show the host's real state.
`src/ember_connections.py` talks to NetworkManager and BlueZ over D-Bus, and only
while Settings is open. It scans while the matching page is showing, handles
Bluetooth pairing codes, and removes a new network again if joining it fails.
**Advanced connections** opens `nmtui` for VPNs, static addresses and enterprise
Wi-Fi. `tests/test_connections.py` runs it against `python3-dbusmock`.

**Device** in Settings changes the host's sound (`pactl`), displays (`xrandr`),
brightness, mouse and touchpad (`xinput` with the libinput driver) and keyboard
layout and repeat (`setxkbmap`, `xset`) through `src/ember_devices.py`. Choices are
saved in `~/.config/ember/devices.json` and applied before Ash starts at the next
login. A display change reverts after 15 seconds unless it is kept. Display size
and Night Light are Ash's own and are saved in the same file.

Several monitors form one wide desktop or show the same picture. Ember has no
per-monitor shelf. Printing, scanning, pen, drawing tablet and input method settings
are hidden, because they need ChromeOS services. `tests/test_devices.py` runs the helper in
`Xephyr` when it is installed and `DISPLAY` is set.

## Text editor

**Text** is Ember's own editor, a system web app at `chrome://text-editor`. The page is in
`src/ash/webui/text_editor_ui/resources` and uses the CodeMirror copy that ships with
Chromium. It opens text files from Files.

## Wallpaper

Until the user picks a wallpaper, the desktop shows Ember's coast. Set `EMBER_WALLPAPER`
to the path of another picture to change the default.

## Low-memory PCs

With less than about 3.5 GB of memory, Ember runs web pages, networking and the camera
service in fewer processes. This saves memory, but one crash can take more down with it.
Set `EMBER_LOW_MEMORY=0` or `1` in `/etc/environment` to choose for the desktop and the
login screen.

## Login screen

`ember-greeter` shows the ChromeOS login screen as a LightDM greeter. The packages install
it but do not switch it on. To use it, set this in `/etc/lightdm/lightdm.conf`:

```ini
[Seat:*]
greeter-session=ember-greeter
```

`src/ember_greeter.py` lists the PC's accounts, starts Ash with `--login-manager` and
passes each typed password to LightDM over a private socket. Ash never decides a sign-in.
It is cut off from ChromeOS's simulated one and aborts if anything tries to open a session
inside it. After a correct password the helper starts the account's last session, or
LightDM's default one, and Ash exits.

The helper exits with status 1 if Ash stops, or shows no login screen within 60 seconds,
and if LightDM hides the account list or has no accounts. Another greeter can then take
over. It keeps its data in `~/.cache/ember-greeter` of LightDM's own account. The wallpaper
is `/usr/share/backgrounds/cros-over.png` if it exists, or the one given with `--wallpaper`.
There is no session menu, and accounts that need more than a password cannot sign in here.

## Packages

```sh
bash fetch.sh
python3 build/package.py --version 0.1.0
```

This packages the finished source build as `.deb`, `.rpm` and `.pkg.tar.zst`
files in `~/ember-build/dist`. It needs `dpkg-deb`, `rpmbuild` and `zstd`. Files
install under `/usr/lib/ember` with an **Ember** entry on the login screen.
Pass `--out` to package another Chromium output directory.

`build/args.gn` makes a component build with debug checks, which links quickly but
installs at about 880 MB. For a release, run `bash build/build.sh --release` and then
`python3 build/package.py --out ~/ember-build/src/out/Release`. It uses
`build/release.gn` and a separate output directory, so the first run is a full rebuild.
`--level 3` packages faster for a test, at the cost of larger files.
On Arch, `bindfs` comes from the AUR. Without it, Files keeps its own folder
instead of opening Home. `install.sh` still installs the prebuilt snapshot, which
has none of the Linux controls.

## Source layout

Edit the source files directly under [src](../src). Both builds use the same files.

- [ash](../src/ash) contains the complete Ash tree at the [pinned revision](revision)
  with Ember's build changes. See the [Chromium license](../src/LICENSE.chromium).
- [ember](../src/ember) contains the standalone shell and shared launcher header.
- [Remote Apps](../src/chrome/browser/ash/remote_apps) contains the modified browser
  launcher files. The build also copies the shared header here in the checkout.
- [Aura](../src/ui/aura/test) and [accessibility](../src/ui/accessibility/platform)
  contain the modified input helper and accessibility build file.
- The [shared memory wrapper](../src/gpu/command_buffer/service/shared_memory_region_wrapper.cc)
  validates offsets for single-plane Wayland buffers in a shared pool.

Run `python3 build/sources.py --check` from the repository root in Debian
to compare these files with the external checkout. Both build scripts run the
sync automatically. It copies changed files, preserves the camera utility symlink
in Linux and leaves unrelated files alone. Deletions are not propagated.

## Launcher behavior

`src/ember_apps.py` enumerates the visible graphical desktop entries at login. It records up to 512 display names, including Ember
Terminal, and optional 64×64 RGBA icons in a private runtime directory.
Restart the session after installing or removing applications.

The browser build adapts Ash's existing Remote Apps publisher for guest profiles
started with `--ember-apps`. Despite the upstream component name, the data stays
local. Ash reads the catalog on a worker thread and publishes the entries to
the app grid and search. Activation sends only a numeric index through a local
Unix datagram socket. The helper resolves it against the in-memory GIO catalog
and launches the selected entry on Exo. The helper never evaluates shell input
from the socket. Apps requiring newer Wayland protocols may still fail to start.

## Verification

Run `bash tests/desktop.sh` to click through Quick Settings against simulated Linux
tools. It covers the hardware keys, lock, suspend and shutdown without touching the
host. Set `EMBER_SHOTS` to a directory to keep screenshots. To test a package,
extract it and set `EMBER_SESSION` to its `usr/bin/ember-session`.

Run `bash tests/greeter.sh` to sign in through a real LightDM with test accounts, inside
its own namespace. Set `EMBER_LIGHTDM` to a folder with LightDM's unpacked packages if it
is not installed, and `EMBER_GREETER` to test a package's `usr/bin/ember-greeter`.

Run `EMBER_NATIVE_APPS=1 bash tests/smoke.sh` with the snapshot to exercise the
C++ transport, helper, icons and Wayland environment without compiling Chromium.
This requires g++. The source build additionally sets `EMBER_TEST_ASH_LAUNCHER=1`
and drives the actual Ash search UI. Only that test verifies the modified publisher.
The source is pinned by `build/revision`. The sync script refuses mismatched
revisions and conflicting edits.
