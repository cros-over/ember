#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
export PATH="$root/depot_tools:$PATH"
bash "$here/terminal.sh"
python3 "$here/sources.py"
cd "$root/src"
gn gen out/Ember --fail-on-unused-args --args="$(cat "$here/args.gn")"
autoninja -C out/Ember -j "${EMBER_JOBS:-4}" chrome
export EMBER_CHROME="$PWD/out/Ember/chrome" EMBER_NATIVE_APPS=1
export EMBER_TERMINAL_ASSETS="$root/terminal"
EMBER_TEST_ASH_LAUNCHER=1 bash "$here/../tests/smoke.sh"
