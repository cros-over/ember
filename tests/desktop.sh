#!/bin/bash
# Clicks through Quick Settings against simulated Linux tools. Never touches host hardware.
set -euo pipefail
cd "$(dirname "$0")/.."
if [[ ${1:-} != --isolated ]]; then
    exec xvfb-run -a -s "-screen 0 1366x768x24" dbus-run-session -- bash tests/desktop.sh --isolated
fi
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
if [[ -z ${EMBER_SESSION:-} ]]; then
    export EMBER_CHROME=${EMBER_CHROME:-$root/src/out/Ember/chrome} EMBER_NATIVE_APPS=1
    export EMBER_TERMINAL_ASSETS=${EMBER_TERMINAL_ASSETS:-$root/terminal}
fi
tmp=$(mktemp -d)
export XDG_CONFIG_HOME=$tmp/config XDG_RUNTIME_DIR=$tmp EMBER_SMOKE_TEST=1 EMBER_LOGIN_SESSION=1
export EMBER_MOCK=$tmp/mock
# The desktop must also start when no Linux apps are installed.
export XDG_DATA_HOME=$tmp/data XDG_DATA_DIRS=$tmp/data
mkdir "$tmp/data"
for name in glib-2.0 icons mime themes; do ln -s "/usr/share/$name" "$tmp/data/$name"; done
mkdir -p "$tmp/bin" "$EMBER_MOCK" "$XDG_CONFIG_HOME/ember/accounts"
echo '{"name": "Tester", "avatar": 85}' >"$XDG_CONFIG_HOME/ember/accounts/$UID.json"
cat >"$tmp/bin/backend" <<'MOCK'
#!/bin/bash
name=${0##*/}
[[ $name == *lock && -n ${WAYLAND_DISPLAY:-} ]] && exit 1
echo "$name $*" >>"$EMBER_MOCK/actions"
get() { cat "$EMBER_MOCK/$1" 2>/dev/null || echo "$2"; }
flip() { [[ $(get "$1" "$2") == "$2" ]] && echo "$3" >"$EMBER_MOCK/$1" || echo "$2" >"$EMBER_MOCK/$1"; }
case "$name $*" in
    'pactl get-sink-volume'*) echo "Volume: $(get volume 35%)" ;;
    'pactl get-sink-mute'*) echo "Mute: $(get muted no)" ;;
    'pactl get-default-source') echo alsa_input.mock ;;
    'pactl get-default-sink') get sink speakers ;;
    'pactl list sinks')
        for sink in speakers headset; do
            printf 'Sink #1\n\tName: %s\n\tDescription: Mock %s\n\tMute: %s\n\tVolume: mono: 1 / %s\n' \
                $sink $sink "$(get muted no)" "$(get volume 35%)"
        done ;;
    'pactl list sources') printf 'Source #1\n\tName: alsa_input.mock\n\tDescription: Mock microphone\n\tMute: no\n\tVolume: mono: 1 / 80%%\n' ;;
    'pactl set-default-sink'*) echo "$2" >"$EMBER_MOCK/sink" ;;
    'pactl get-source-mute'*) echo "Mute: $(get mic no)" ;;
    'pactl set-sink-volume'*) echo "$3" >"$EMBER_MOCK/volume" ;;
    'pactl set-sink-mute'*toggle) flip muted no yes ;;
    'pactl set-sink-mute'*) [[ $3 == 1 ]] && echo yes >"$EMBER_MOCK/muted" || echo no >"$EMBER_MOCK/muted" ;;
    'pactl set-source-mute'*) flip mic no yes ;;
    'brightnessctl -c backlight -m') echo "mock,backlight,60,$(get light 60%),100" ;;
    'brightnessctl '*set*) [[ ${!#} == [0-9]*% ]] && echo "${!#}" >"$EMBER_MOCK/light" ;;
    'nmcli radio wifi') get radio enabled ;;
    'nmcli radio wifi on') echo enabled >"$EMBER_MOCK/radio" ;;
    'nmcli radio wifi off') echo disabled >"$EMBER_MOCK/radio" ;;
    'nmcli '*IN-USE*) echo '*:55' ;;
    'nmcli '*) [[ $(get radio enabled) == enabled ]] && echo 'wifi:connected:Cedar Wireless' || echo 'wifi:unavailable:' ;;
    'busctl --system status org.bluez') echo PID=1 ;;
    'bluetoothctl show') echo "Powered: $(get bluetooth yes)" ;;
    'bluetoothctl power on') echo yes >"$EMBER_MOCK/bluetooth" ;;
    'bluetoothctl power off') echo no >"$EMBER_MOCK/bluetooth" ;;
    'bluetoothctl devices'*) echo 'Device FF:FF Test Headset' ;;
esac
MOCK
chmod 700 "$tmp/bin/backend"
for name in pactl brightnessctl nmcli busctl bluetoothctl systemctl i3lock xss-lock; do
    ln -s backend "$tmp/bin/$name"
done
export PATH=$tmp/bin:$PATH
for name in systemctl i3lock xss-lock; do [[ $(command -v $name) == "$tmp/bin/$name" ]] || exit 1; done

mock=
if python3 -c 'import dbusmock' 2>/dev/null; then
    { read -r DBUS_SYSTEM_BUS_ADDRESS; read -r bus; } < <(dbus-daemon --session --fork --print-address --print-pid)
    export DBUS_SYSTEM_BUS_ADDRESS EMBER_TEST_BUS=$DBUS_SYSTEM_BUS_ADDRESS
    python3 tests/mock_connections.py >"$tmp/services" 2>&1 &
    mock=$!
    for ((i=0; i<100; i++)); do grep -q ready "$tmp/services" && break; sleep .1; done
    grep -q ready "$tmp/services" || { cat "$tmp/services"; kill "$mock" "$bus"; exit 1; }
fi
bash "${EMBER_SESSION:-src/ember-session}" >"$tmp/log" 2>&1 &
session=$!
cleanup() {
    kill "$session" 2>/dev/null || true
    wait "$session" || true
    [[ -z $mock ]] || kill "$mock" "$bus" || true
    [[ -f $tmp/pass ]] || { tail -40 "$tmp/log"; tail -20 "$EMBER_MOCK/actions"; }
    rm -rf -- "$tmp"
}
trap cleanup EXIT
shot() {
    if [[ -n ${EMBER_SHOTS:-} ]]; then
        python3 -c 'import sys; from PIL import ImageGrab; ImageGrab.grab(xdisplay="").save(sys.argv[1])' \
            "$EMBER_SHOTS/$1.png"
    fi
}
click() { xdotool mousemove "$1" "$2" click 1; }
expect() {
    for ((n=0; n<50; n++)); do
        if grep -qxE -- "$1" "$EMBER_MOCK/actions"; then echo "PASS: $1"; return; fi
        sleep .1
    done
    echo "Missing action: $1" >&2
    shot failure
    exit 1
}
for ((i=0; i<300; i++)); do
    compgen -G "$tmp/ember.*/keys" >/dev/null && break
    kill -0 "$session" || exit 1
    sleep .1
done
sleep 4
status=("$tmp"/ember.*/apps/status)
python3 -c 'import json, sys
state = json.load(open(sys.argv[1]))
assert state["name"] == "Tester" and state["signal"] == 55 and state["volume"] == 35, state' "${status[0]}"
expect 'xss-lock -l -- i3lock -n -c 202938'
click 1320 744
sleep 2.5
shot quick-settings
click 1060 580
expect 'pactl set-sink-volume @DEFAULT_SINK@ [0-9]+%'
expect 'pactl set-sink-mute @DEFAULT_SINK@ 0'
click 1100 624
expect 'brightnessctl -c backlight set [0-9]+%'
click 987 361
expect 'nmcli radio wifi off'
click 1175 361
expect 'bluetoothctl power off'
click 987 436
expect 'pactl set-source-mute @DEFAULT_SOURCE@ toggle'
click 988 580
expect 'pactl set-sink-mute @DEFAULT_SINK@ toggle'
sleep 4.5
shot everything-off
click 1175 436
sleep 5
xdotool mousemove 725 238 click --repeat 3 1
xdotool type 'Ada: Lovelace'
click 937 404
for ((n=0; n<50; n++)); do
    [[ $(<"$XDG_CONFIG_HOME/ember/accounts/$UID.json") == '{"name": "Ada: Lovelace", "avatar": 48}' ]] && break
    sleep .1
done
sleep 1
shot profile
[[ $n -lt 50 ]] || { echo "Profile was not saved" >&2; cat "$XDG_CONFIG_HOME/ember/accounts/$UID.json"; exit 1; }
echo 'PASS: profile name and picture saved from Settings'
click 276 378
sleep 4
shot device
click 1050 212
sleep 1
xdotool key Down Return
expect 'pactl set-default-sink headset'
click 1165 537
expect 'pactl set-source-mute @DEFAULT_SOURCE@ 1'
xdotool key ctrl+w
sleep 1
click 1320 744
sleep 2
shot profile-tile
if [[ -n $mock ]]; then
    settled() {
        for ((n=0; n<80; n++)); do
            if python3 -c 'import json, sys
state = json.load(open(sys.argv[1]))
networks = {n["name"]: n["state"] for n in state["network"]["networks"]}
devices = {d["name"]: d["connected"] for d in state["bluetooth"]["devices"]}
prompt = (state["prompt"] or {}).get("code")
sys.exit(not eval(sys.argv[2]))' "$connections" "$1" 2>/dev/null; then echo "PASS: $2"; return; fi
            sleep .1
        done
        shot failure
        echo "Settings did not reach: $2" >&2
        cat "$connections" >&2
        exit 1
    }
    connections=$(echo "$tmp"/ember.*/apps)/connections
    click 1100 361
    sleep 5
    shot network
    click 1139 273
    sleep 1.5
    xdotool type 'correct horse'
    shot join
    xdotool key Return
    settled 'networks["Cedar Wireless"] == "connected"' 'Wi-Fi joined with a password'
    sleep 2
    shot joined
    click 276 242
    sleep 3
    shot bluetooth
    click 1147 426
    settled 'prompt == "048213"' 'Bluetooth pairing code shown'
    sleep 1.5
    shot pairing
    click 889 465
    settled 'devices["Pixel"]' 'Bluetooth device paired and connected'
    sleep 2
    shot paired
    xdotool key ctrl+w
    sleep 1
    click 1320 744
    sleep 2
else
    echo 'SKIP: network and Bluetooth pages need python3-dbusmock'
fi
echo 50% >"$EMBER_MOCK/volume"
xdotool key F9
expect 'pactl set-sink-volume @DEFAULT_SINK@ 45%'
xdotool key XF86AudioRaiseVolume
xdotool key XF86MonBrightnessUp
expect 'brightnessctl -c backlight -n 1 set \+5%'
click 1003 680
sleep 1
shot power-menu
click 1040 629
expect 'i3lock -c 202938'
if grep -q ^systemctl "$EMBER_MOCK/actions"; then echo 'Lock must not suspend' >&2; exit 1; fi
sleep 1
menu() {
    click 1320 744
    sleep 1.5
    click 1003 680
    sleep 1
}
menu
click 1040 593
expect 'systemctl suspend'
sleep 1
menu
click 1040 485
sleep 2
shot confirm
if grep -q poweroff "$EMBER_MOCK/actions"; then echo 'Shutdown skipped its confirmation' >&2; exit 1; fi
click 770 416
expect 'systemctl poweroff'
xdotool key ctrl+shift+alt+q
for ((i=0; i<160; i++)); do
    kill -0 "$session" 2>/dev/null || break
    sleep .1
done
if kill -0 "$session" 2>/dev/null; then echo 'Logout timed out' >&2; exit 1; fi
! compgen -G "$tmp/ember.*" >/dev/null || { echo 'Runtime directory was not removed' >&2; exit 1; }
touch "$tmp/pass"
echo 'PASS: Quick Settings, hardware keys, lock, suspend, shutdown and logout'
