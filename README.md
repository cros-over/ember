# Ember Desktop Environment
Ember is a port of the ChromeOS desktop (Ash) to Linux. It is primarily developed for use with [CrOS-Over Linux](https://www.crosover.org) but it is easy to get running on other distributions as well.

## What's changed?
- Linux handles sign-in with your local account and Google accounts are not required.
- Ember uses your standard Linux desktop apps so you don't miss out on software.
- Exo, Ash’s built-in Wayland server, displays Linux app windows on the desktop.
- Ember uses Chromium to run Ash and the original ChromeOS Terminal and Settings apps. You can still use your own browser for the web.

## Downloads
Ember comes with batteries included for Debian, RHEL, and Arch distros (which includes Ubuntu, Fedora, Manjaro, and all of your most popular distros). You can pick up a pre-built copy from the [releases](https://github.com/cros-over/ember/releases/latest) page.

## Compile
Install dependencies (Debian host):
```bash
sudo apt update
sudo apt install -y \
    git curl ca-certificates zip unzip xz-utils \
    python3 python3-venv build-essential pkg-config \
    util-linux procps lsb-release python3-gi python3-pil \
    gir1.2-gtk-3.0 gir1.2-vte-2.91 dbus-daemon x11-utils xbindkeys \
    x11-xserver-utils xinput xkb-data xdotool xauth xvfb xserver-xephyr wayland-utils galculator fontconfig bindfs xdg-user-dirs \
    i3lock xss-lock pulseaudio-utils network-manager brightnessctl
```

From the repository root, run:

```bash
bash fetch.sh && bash build/sync.sh
python3 ~/ember-build/src/build/install-build-deps.py --no-arm
bash build/build.sh
```

For subsequent builds, you can simply do:
```bash
bash build/build.sh
```

To build installable packages from it:
```bash
python3 build/package.py --version 0.1.0
```

Fair warning, Ember is a large repository, so your initial build usually takes several hours.
