#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
prefix=${DESTDIR:-}
archive=${1:?Pass the path to the verified ash.zip archive}
digest=3d24bc6b3328992caf50be4d109d82f132785e1a361b51def7138d6750c4a162
install -d "$prefix/opt/ember"
stage=$(mktemp -d "$prefix/opt/ember/install.XXXXXXXX")
trap 'rm -rf -- "$stage"' EXIT
cp "$archive" "$stage/ash.zip"
echo "$digest  $stage/ash.zip" | sha256sum -c -
python3 -I src/ember_account.py "$(dirname "$archive")/avatars" "$stage/avatars"
install -d "$prefix/usr/local/lib/ember/avatars"
install -m644 "$stage"/avatars/*.png "$prefix/usr/local/lib/ember/avatars/"
install -m644 src/avatars.txt src/ember_account.py src/ember_linux.py src/ember_apps.py src/ember_files.py src/ember_controls.py src/ember_connections.py src/ember_devices.py "$prefix/usr/local/lib/ember/"
install -d "$prefix/usr/local/lib/ember/assets/fonts"
install -m644 src/assets/{coast.png,terminal.png,settings.png,fonts.conf} "$prefix/usr/local/lib/ember/assets/"
install -m644 src/assets/fonts/* "$prefix/usr/local/lib/ember/assets/fonts/"
unzip -qo "$stage/ash.zip" -d "$prefix/opt/ember"
install -Dm755 src/ember-session "$prefix/usr/local/bin/ember-session"
install -Dm755 src/ember-terminal "$prefix/usr/local/bin/ember-terminal"
install -Dm755 src/ember-login-shell "$prefix/usr/local/bin/ember-login-shell"
install -Dm644 src/ember.desktop "$prefix/usr/share/xsessions/ember.desktop"
if [[ ${2:-} == --lightdm-default ]]; then
    file="$prefix/etc/lightdm/lightdm.conf.d/90-ember.conf"
    install -d "$(dirname "$file")"
    printf '[Seat:*]\nuser-session=ember\n' > "$file"
fi
