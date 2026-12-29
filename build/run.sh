#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
mkdir -p "$root"
exec 9>"$root/pipeline.lock"
flock -n 9 || { echo "Another build is running" >&2; exit 1; }
exec >>"$root/pipeline.log" 2>&1
trap 'echo "$(date -Is) failed at $phase" > "$root/status"' ERR
phase=sync
echo "$(date -Is) $phase" > "$root/status"
if [[ ${1:-} == --after-sync ]]; then
    tail --pid="${2:?Missing sync PID}" -f /dev/null
fi
if [[ ${1:-} != --after-sync || ! -f $root/.gclient_entries ||
      ! -x $root/src/buildtools/linux64/gn ||
      ! -x $root/src/third_party/llvm-build/Release+Asserts/bin/clang ]]; then
    bash sync.sh
fi
phase=build-and-test
echo "$(date -Is) $phase" > "$root/status"
nice -n 10 bash build.sh
echo "$(date -Is) passed" > "$root/status"
