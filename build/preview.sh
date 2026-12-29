#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
export EMBER_CHROME="${EMBER_BUILD_ROOT:-$HOME/ember-build}/src/out/Ember/chrome"
export EMBER_NATIVE_APPS=1
export EMBER_TERMINAL_ASSETS="${EMBER_BUILD_ROOT:-$HOME/ember-build}/terminal"
export EMBER_HOST_CONFIG="${XDG_CONFIG_HOME:-$HOME/.config}"
export XDG_CONFIG_HOME="$EMBER_HOST_CONFIG/ember-source"
[[ -x $EMBER_CHROME ]] || { echo 'Build Chromium with build/build.sh first.' >&2; exit 1; }
exec bash preview.sh
