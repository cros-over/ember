#!/bin/bash
set -eu
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
export PATH="$root/depot_tools:$PATH"
cd "$root/src"
exec nice -n 10 autoninja -C out/EmberShell -j "${EMBER_SHELL_JOBS:-2}" "${1:-ember_shell}"
