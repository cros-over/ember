#!/bin/bash
set -eu
here=$(cd "$(dirname "$0")" && pwd)
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
export PATH="$root/depot_tools:$PATH"
cd "$root/src"
python3 "$here/../sources.py"
gn gen out/EmberShell --root-target=//ember:ember_shell --fail-on-unused-args \
    --args="$(cat "$here/../args.gn") ember_standalone=true ember_native_accessibility_only=true"
