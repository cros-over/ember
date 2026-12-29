#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
export PATH="$root/depot_tools:$PATH"
cd "$root/src"
exec 9>"$root/shell.lock"
flock -n 9 || { echo 'Standalone build already running' >&2; exit 1; }
exec >>"$root/shell.log" 2>&1
phase=configure
trap 'echo "$(date -Is) failed at $phase" > "$root/shell.status"' ERR
echo "$(date -Is) $phase" > "$root/shell.status"
bash "$here/configure.sh"
gn check out/EmberShell //ember:ember_shell --root-target=//ember:ember_shell
python3 "$here/check_graph.py"
phase=compile
echo "$(date -Is) $phase" > "$root/shell.status"
bash "$here/compile.sh"
phase=smoke
echo "$(date -Is) $phase" > "$root/shell.status"
export EMBER_SHELL="$root/src/out/EmberShell/ember_shell"
export EMBER_NATIVE_APPS=1 EMBER_TEST_ASH_LAUNCHER=1
bash "$here/../../tests/smoke.sh"
echo "$(date -Is) passed" > "$root/shell.status"
