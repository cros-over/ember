#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-} != --isolated ]]; then
    exec xvfb-run -a -s "-screen 0 ${EMBER_SIZE:-1366x768}x24" dbus-run-session -- bash tests/smoke.sh --isolated
fi
if [[ -z ${EMBER_SESSION:-} ]]; then
    export EMBER_CHROME=${EMBER_CHROME:-${XDG_CACHE_HOME:-$HOME/.cache}/ember/chrome-chromeos/chrome}
fi
tmp=$(mktemp -d)
export XDG_CONFIG_HOME=$tmp/config XDG_RUNTIME_DIR=$tmp
export EMBER_TEST_FILE=$tmp/typed EMBER_SMOKE_TEST=1
export EMBER_TEST_LAUNCH=$tmp/launched
export XDG_DATA_HOME=$tmp/data
mkdir -p "$XDG_DATA_HOME/applications"
cat >"$tmp/probe" <<'EOF'
#!/bin/sh
test -S "$WAYLAND_DISPLAY" && test "$GDK_BACKEND" = wayland || exit 1
grep -q 'NoNewPrivs:.*0' /proc/self/status || exit 1
printf '%s' "$WAYLAND_DISPLAY" >"$EMBER_TEST_LAUNCH"
EOF
chmod 700 "$tmp/probe"
cat >"$XDG_DATA_HOME/applications/ember-probe.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=EmberProbe
Icon=galculator
Exec=$tmp/probe
EOF
if [[ ${EMBER_NATIVE_APPS:-0} == 1 ]]; then
    g++ -std=c++20 -Wall -Wextra -Werror -I. tests/launch.cc -o "$tmp/send"
fi
bash "${EMBER_SESSION:-src/ember-session}" >"$tmp/log" 2>&1 &
session=$!
cleanup() {
    if kill -0 "$session" 2>/dev/null; then
        kill "$session"
        wait "$session" || true
    fi
    if [[ ! -f $tmp/pass ]]; then tail -100 "$tmp/log"; fi
    rm -rf -- "$tmp"
}
trap cleanup EXIT
for ((i=0; i<300; i++)); do
    if ! kill -0 "$session" 2>/dev/null; then
        wait "$session"
        exit 1
    fi
    if compgen -G "$tmp/ember.*/keys" >/dev/null; then break; fi
    sleep .1
done
socket=("$tmp"/ember.*/wayland-0)
WAYLAND_DISPLAY=${socket[0]} wayland-info >"$tmp/interfaces"
grep -q xdg_wm_base "$tmp/interfaces"
xdotool getwindowfocus getwindowgeometry | grep -q "${EMBER_SIZE:-1366x768}"
size=${EMBER_SIZE:-1366x768}
cx=$((${size%x*}/2))
cy=$((${size#*x}/2))
sleep 3
if [[ ${EMBER_NATIVE_APPS:-0} == 1 ]]; then
    apps=${socket[0]%/*}/apps
    key=$(awk '/^EmberProbe$/ {print NR-1}' "$apps/names")
    test -n "$key"
    test "$(stat -c %s "$apps/$key.rgba")" = 16384
    if "$tmp/send" "$apps/launch" '1;echo'; then exit 1; fi
    "$tmp/send" "$apps/launch" 999
    sleep .2
    test ! -e "$tmp/launched"
    "$tmp/send" "$apps/launch" "$key"
    sleep .5
    test "$(cat "$tmp/launched")" = "${socket[0]}"
    rm "$tmp/launched"
    echo 'PASS: C++ launcher transport, icon, unknown ID rejection and GIO launch'
fi
python3 - "$session" "$tmp" <<'PY'
from pathlib import Path
import sys
from PIL import ImageGrab

pid = sys.argv[1]
children = Path(f"/proc/{pid}/task/{pid}/children").read_text().split()
ash = next(Path("/proc") / p for p in children
           if b"--ash-host-window-bounds=" in Path(f"/proc/{p}/cmdline").read_bytes())
fonts = (ash / "maps").read_text()
(Path(sys.argv[2]) / "ash.pid").write_text(ash.name)
if ash.joinpath("exe").resolve().name == "ember_shell":
    for library in ("libblink_core.so", "libblink_modules.so", "libv8.so", "libchrome.so"):
        assert library not in fonts, library
for family in ("GoogleSans", "Roboto"):
    assert f"/fonts/{family}.ttf" in fonts, f"Ash did not load {family}"
screen = ImageGrab.grab(xdisplay="")
sky = screen.getpixel((screen.width // 10, screen.height // 10))
coast = screen.getpixel((screen.width // 10, screen.height * 4 // 5))
assert sky[2] > sky[0] and sky[2] - coast[2] > 60, "Expected coastal wallpaper"
PY
if [[ ${EMBER_TEST_ASH_LAUNCHER:-0} == 1 ]]; then
    xdotool mousemove 24 "$((cy * 2 - 24))" click 1
    sleep 1
    xdotool type --delay 80 emberprobe
    sleep 1
    xdotool key Return
    for ((i=0; i<50; i++)); do
        [[ -f $tmp/launched ]] && break
        sleep .1
    done
    test "$(cat "$tmp/launched")" = "${socket[0]}" || { echo 'Ash search did not launch the probe'; exit 1; }
    rm "$tmp/launched"
    echo 'PASS: native Ash search and activation'
fi
if [[ -n ${EMBER_TERMINAL_ASSETS:-} ]]; then
    xdotool mousemove 24 "$((cy * 2 - 24))" click 1
    sleep 1
    xdotool type --delay 80 Terminal
    sleep 1
    xdotool key Return
    sleep 5
else
    xdotool key F12
fi
sleep 3
xdotool mousemove 500 300 click 1; sleep .4
xdotool type --delay 40 'grep -q "NoNewPrivs:.*0" /proc/self/status && touch "$EMBER_TEST_FILE"'
xdotool key Return
sleep 1
test -f "$EMBER_TEST_FILE"
if [[ -n ${EMBER_TERMINAL_ASSETS:-} ]]; then
    grep -q 'NotoSansMono' "/proc/$(cat "$tmp/ash.pid")/maps" || {
        echo "Terminal did not load Noto Sans Mono" >&2
        exit 1
    }
fi
xdotool key ctrl+shift+alt+q
for ((i=0; i<160; i++)); do
    kill -0 "$session" 2>/dev/null || break
    sleep .1
done
if kill -0 "$session" 2>/dev/null; then echo 'Logout timed out'; exit 1; fi
wait "$session"
test ! -S "${socket[0]}"
touch "$tmp/pass"
echo 'PASS: Ash geometry, fonts, wallpaper, Exo, terminal input and logout'
