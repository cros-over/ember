#!/bin/bash
# Signs in through the login screen with a real LightDM and test accounts, in its own namespace.
# Set EMBER_LIGHTDM to a folder with LightDM's unpacked packages if LightDM is not installed.
set -euo pipefail
cd "$(dirname "$0")/.."
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
lightdm=${EMBER_LIGHTDM:-}
case ${1:-} in
    '')
        export EMBER_TEST_UID=$UID EMBER_TEST_TMP=$(mktemp -d)
        echo "Logs: $EMBER_TEST_TMP"
        exec unshare -rm --propagation private bash tests/greeter.sh --mount ;;
    --mount)
        cp -r /etc/pam.d "$EMBER_TEST_TMP/pam"
        printf 'auth required pam_exec.so expose_authtok quiet %s/check\nauth required pam_permit.so\naccount required pam_permit.so\nsession required pam_permit.so\npassword required pam_deny.so\n' \
            "$EMBER_TEST_TMP" >"$EMBER_TEST_TMP/pam/lightdm"
        printf '%s required pam_permit.so\n' auth account session password >"$EMBER_TEST_TMP/pam/lightdm-greeter"
        printf 'root:x:0:0:root:/root:/bin/sh\nlightdm:x:%s:%s::/tmp:/usr/sbin/nologin\nada:x:%s:%s:Ada Lovelace:%s/home:/bin/bash\ngrace:x:1999:1999:Grace Hopper:/nonexistent:/bin/bash\n' \
            "$EMBER_TEST_UID" "$EMBER_TEST_UID" "$EMBER_TEST_UID" "$EMBER_TEST_UID" "$EMBER_TEST_TMP" >"$EMBER_TEST_TMP/passwd"
        mount --bind "$EMBER_TEST_TMP/pam" /etc/pam.d
        mount --bind "$EMBER_TEST_TMP/passwd" /etc/passwd
        exec unshare -U --map-user="$EMBER_TEST_UID" --map-group="$EMBER_TEST_UID" bash tests/greeter.sh --isolated ;;
    --isolated) ;;
    *) echo "Usage: $0" >&2; exit 2 ;;
esac

tmp=$EMBER_TEST_TMP
greeter=${EMBER_GREETER:-$PWD/src/ember-greeter}
if [[ -z ${EMBER_GREETER:-} ]]; then
    export EMBER_CHROME=${EMBER_CHROME:-$root/src/out/Ember/chrome}
fi
if [[ -n $lightdm ]]; then
    libs=$lightdm/usr/lib/x86_64-linux-gnu
    export LD_LIBRARY_PATH=$libs GI_TYPELIB_PATH=$libs/girepository-1.0 PATH=$lightdm/usr/sbin:$PATH
fi
mkdir -p "$tmp"/{home,cache,sessions,greeters,profile,bin}
cat >"$tmp/check" <<'CHECK'
#!/bin/bash
[[ $PAM_USER == ada && $(tr -d '\0') == 'größe yz' ]]
CHECK
# LightDM's test mode always starts Xephyr.
export PATH=$tmp/bin:$PATH
cat >"$tmp/bin/Xephyr" <<X
#!/bin/bash
display=\$1
while ((\$#)); do [[ \$1 == -auth ]] && auth=\$2; shift; done
echo "\$display \$auth" >"\$(<$tmp/current)/display"
exec Xvfb "\$display" -auth "\$auth" -screen 0 1366x768x24 -nolisten tcp
X
cat >"$tmp/run-greeter" <<X
#!/bin/bash
run=\$(<$tmp/current)
export HOME=$tmp/profile XDG_CACHE_HOME=$tmp/profile DBUS_SYSTEM_BUS_ADDRESS=\$(<$tmp/bus)
export LD_LIBRARY_PATH=${LD_LIBRARY_PATH:-} GI_TYPELIB_PATH=${GI_TYPELIB_PATH:-} EMBER_CHROME=${EMBER_CHROME:-}
[[ -e \$run/broken ]] && export EMBER_CHROME=/bin/false
setxkbmap de
status=0
"$greeter" >"\$run/greeter.log" 2>&1 &
greeter=\$!
trap 'kill \$greeter' TERM
wait \$greeter || status=\$?
if kill -0 \$greeter 2>/dev/null; then
    status=0
    wait \$greeter || status=\$?
fi
echo "\$status" >"\$run/status"
X
cat >"$tmp/session" <<X
#!/bin/bash
echo "\$USER \$DESKTOP_SESSION" >"\$(<$tmp/current)/started"
sleep 30
X
chmod 700 "$tmp"/{check,bin/Xephyr,run-greeter,session}
printf '[Desktop Entry]\nType=Application\nName=Test\nExec=%s/session\n' "$tmp" >"$tmp/sessions/test.desktop"
printf '[Desktop Entry]\nType=Application\nName=Ember\nExec=%s/run-greeter\n' "$tmp" >"$tmp/greeters/ember-greeter.desktop"
cat >"$tmp/lightdm.conf" <<X
[LightDM]
sessions-directory=$tmp/sessions
greeters-directory=$tmp/greeters
minimum-display-number=70
user-authority-in-system-dir=true
[Seat:*]
greeter-session=ember-greeter
user-session=test
session-wrapper=/usr/bin/env
X

dbus-daemon --session --fork --print-address --print-pid >"$tmp/bus.info"
head -1 "$tmp/bus.info" >"$tmp/bus"
export DBUS_SYSTEM_BUS_ADDRESS=$(<"$tmp/bus")
EMBER_TEST_BUS=$DBUS_SYSTEM_BUS_ADDRESS python3 tests/mock_power.py "$tmp/power" >"$tmp/power.log" 2>&1 &
mock=$!
daemon=
finish() {
    if [[ -n $daemon ]]; then
        kill "$daemon" 2>/dev/null || true
        wait "$daemon" || true
    fi
    kill "$mock" "$(sed -n 2p "$tmp/bus.info")" 2>/dev/null || true
}
trap finish EXIT
failed() {
    echo "FAIL: $1" >&2
    grep -v 'devicetype\|dbus' "$run/greeter.log" | tail -20 >&2 || true
    tail -30 "$run/log/lightdm.log" >&2 || true
    exit 1
}
wait_for() {
    for ((n=0; n<$1*10; n++)); do
        if "${@:3}"; then return; fi
        sleep .1
    done
    failed "$2"
}
begin() {
    run=$tmp/$1
    mkdir -p "$run"/{log,run}
    if [[ $1 == broken ]]; then touch "$run/broken"; fi
    echo "$run" >"$tmp/current"
    lightdm --debug --test-mode --config "$tmp/lightdm.conf" --log-dir "$run/log" --run-dir "$run/run" \
        --cache-dir "$tmp/cache" >"$run/daemon.log" 2>&1 &
    daemon=$!
}
appear() {
    wait_for 10 'LightDM started no display' test -s "$run/display"
    read -r DISPLAY XAUTHORITY <"$run/display"
    export DISPLAY XAUTHORITY
    wait_for 60 'The login screen did not appear' shown
    sleep 3
}
end() {
    kill "$daemon"
    wait "$daemon" || true
    daemon=
}
shown() { xwininfo -root -children 2>/dev/null | grep -q '1366x768+0+0'; }
refused() { grep -q 'Authentication complete with return value [1-9]' "$run/log/lightdm.log"; }
shot() {
    if [[ -n ${EMBER_SHOTS:-} ]]; then
        python3 -c 'import sys; from PIL import ImageGrab; ImageGrab.grab(xdisplay="").save(sys.argv[1])' "$EMBER_SHOTS/$1.png"
    fi
}

begin login
appear
shot greeter-start
xdotool mousemove 895 283 click 1
sleep 1
shot greeter-other
xdotool mousemove 471 283 click 1
sleep 1
memory=$(ps -eo pss=,args= | awk -v dir="$tmp/profile" 'index($0, dir) {total += $1} END {print int(total / 1024)}')
echo "Memory: $memory MB"
xdotool type 'wrong horse'
xdotool key Return
wait_for 15 'LightDM did not refuse the wrong password' refused
sleep 2
shot greeter-wrong
[[ ! -e $run/started && ! -e $run/status ]] || failed 'A wrong password got past the login screen'
echo 'PASS: a wrong password is refused'
xdotool type 'größe yz'
shot greeter-typed
xdotool key Return
wait_for 20 'The session did not start' test -s "$run/started"
[[ $(<"$run/started") == 'ada test' ]] || failed "Unexpected session: $(<"$run/started")"
[[ $(<"$run/status") == 0 ]] || failed "The login screen exited with $(<"$run/status")"
if pgrep -f "user-data-dir=$tmp/profile" >/dev/null; then failed 'Ash is still running after sign-in'; fi
echo 'PASS: the right password starts the session and closes the login screen'
end

begin shutdown
appear
xdotool mousemove 70 744 click 1
sleep 1
shot greeter-shutdown
xdotool mousemove 165 666 click 1
wait_for 15 'Shut down did not reach Linux' test -s "$tmp/power"
[[ $(<"$tmp/power") == PowerOff ]] || failed "Unexpected power request: $(<"$tmp/power")"
echo 'PASS: Shut down powers off the PC'
end

begin broken
wait_for 15 'The login screen did not give up' test -s "$run/status"
[[ $(<"$run/status") != 0 ]] || failed 'A login screen that cannot start reported success'
echo 'PASS: it exits with an error when it cannot start'
