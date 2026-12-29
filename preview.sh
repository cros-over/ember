#!/bin/bash
set -eu
cd "$(dirname "$0")"
export EMBER_CHROME=${EMBER_CHROME:-${XDG_CACHE_HOME:-$HOME/.cache}/ember/chrome-chromeos/chrome}
test -x "${EMBER_SHELL:-$EMBER_CHROME}" || { echo 'Missing preview executable' >&2; exit 1; }
export XDG_CONFIG_HOME=${XDG_CONFIG_HOME:-$HOME/.config}/ember-preview
tmp=$(mktemp -d)
touch "$tmp/auth"
cookie=$(mcookie)
number=$((1000 + RANDOM))
xauth -f "$tmp/auth" add ":$number" . "$cookie"
Xephyr ":$number" -auth "$tmp/auth" -nolisten tcp -screen "${EMBER_SIZE:-1280x720}" \
    -title Ember &
server=$!
export DISPLAY=:$number XAUTHORITY="$tmp/auth"
cleanup() {
    kill "$server" 2>/dev/null || true
    wait "$server" || true
    rm -f "$tmp/auth" "$tmp/display"
    rmdir "$tmp"
}
trap cleanup EXIT
for ((i=0; i<100; i++)); do
    xdpyinfo >/dev/null 2>&1 && break
    kill -0 "$server"
    sleep .1
done
xdpyinfo >/dev/null
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-$tmp}
dbus-run-session -- bash src/ember-session
