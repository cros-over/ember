#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
revision=89d52925598244727ff55899b5490ad19859868b
mkdir -p "$root"
cd "$root"
exec 8>terminal.lock
flock 8
if [[ ! -d libapps/.git ]]; then
    git init -q libapps
    git -C libapps remote add origin https://chromium.googlesource.com/apps/libapps
fi
if ! git -C libapps rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C libapps -c protocol.version=0 fetch --depth=155 origin "$revision"
    git -C libapps checkout --detach "$revision"
fi
[[ $(git -C libapps rev-parse HEAD) == "$revision" ]] || {
    echo "Expected libapps $revision" >&2
    exit 1
}
if ! git -C libapps rev-parse --verify refs/tags/nassh-0.83 >/dev/null 2>&1; then
    git -C libapps fetch origin tag nassh-0.83
fi
if [[ ! -f libapps/nassh/dist/crosh.zip ]]; then
    libapps/nassh/bin/mkdist --crosh-only
fi
mkdir -p terminal
unzip -oq libapps/nassh/dist/crosh.zip -d terminal
install -m644 "$here/../src/terminal/terminal_info.js" terminal/js/terminal_info.js
test -s terminal/html/terminal.html.gz
test -s terminal/js/terminal_main.js.gz
