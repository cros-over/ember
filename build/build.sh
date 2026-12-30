#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
export PATH="$root/depot_tools:$PATH"
case ${1:-} in
    '') out=out/Ember args=args.gn ;;
    --release) out=out/Release args=release.gn ;;
    *) echo "Usage: $0 [--release]" >&2; exit 2 ;;
esac
mkdir -p "$root"
lock=$root/pipeline.lock held=
# monitor.py takes the lock itself and passes it on as an open file.
for fd in /proc/$$/fd/*; do
    [[ ! $fd -ef $lock ]] || held=1
done
if [[ -z $held ]]; then
    exec 9>>"$lock"
    flock -n 9 || { echo "Another build is running. Watch it with: python3 $here/monitor.py" >&2; exit 1; }
fi
bash "$here/terminal.sh"
python3 "$here/sources.py"
cd "$root/src"
settings=$(cat "$here/$args")
if PATH="$PATH:$root/ccache-tool/bin" command -v ccache >/dev/null; then
    # ccache changes every compile command, so an existing output folder only switches to it
    # when a new Chromium revision or EMBER_CCACHE=1 rebuilds everything anyway.
    if [[ ! -e $out/args.gn || ${EMBER_CCACHE:-} == 1 ]] || grep -q '^cc_wrapper' "$out/args.gn" ||
            { [[ -e $out/ember-revision ]] && ! cmp -s "$here/revision" "$out/ember-revision"; }; then
        export PATH="$PATH:$root/ccache-tool/bin" CCACHE_DIR="$root/ccache"
        bash "$here/ccache.sh"
        settings+=$'\ncc_wrapper = "ccache"'
    fi
fi
gn gen "$out" --fail-on-unused-args --args="$settings"
cp "$here/revision" "$out/ember-revision"
autoninja -C "$out" -j "${EMBER_JOBS:-4}" chrome chrome_sandbox
export EMBER_CHROME="$PWD/$out/chrome" EMBER_NATIVE_APPS=1
export EMBER_TERMINAL_ASSETS="$root/terminal"
EMBER_TEST_ASH_LAUNCHER=1 bash "$here/../tests/smoke.sh"
