#!/bin/bash
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
revision=$(cat "$here/revision")
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
mkdir -p "$root"
cd "$root"
export PATH="$root/depot_tools:$PATH"
if [[ ! -d depot_tools ]]; then
    git clone https://chromium.googlesource.com/chromium/tools/depot_tools.git
fi
if [[ ! -e .gclient ]]; then
    cat >.gclient <<'EOF'
solutions = [{
  "name": "src",
  "url": "https://chromium.googlesource.com/chromium/src.git",
  "managed": False,
  "custom_deps": {},
}]
target_os = ["chromeos"]
EOF
fi
if [[ ! -d src/.git ]]; then
    git init -q src
    git -C src remote add origin https://chromium.googlesource.com/chromium/src.git
fi
if ! git -C src rev-parse --verify HEAD >/dev/null 2>&1; then
    git -C src fetch --progress --no-tags --depth=1 origin "$revision"
    git -C src checkout --detach "$revision"
fi
if [[ $(git -C src rev-parse HEAD) != "$revision" ]]; then
    echo "Expected Chromium $revision. Choose a separate EMBER_BUILD_ROOT." >&2
    exit 1
fi
gclient sync --no-history --shallow --nohooks --jobs=4
gclient runhooks
