#!/bin/bash
set -eu
cd "$(dirname "$0")/../.."
export EMBER_SHELL="${EMBER_BUILD_ROOT:-$HOME/ember-build}/src/out/EmberShell/ember_shell"
export XDG_CONFIG_HOME="${XDG_CONFIG_HOME:-$HOME/.config}/ember-standalone"
[[ -x $EMBER_SHELL ]] || { echo 'Standalone shell has not finished building.' >&2; exit 1; }
exec bash preview.sh
