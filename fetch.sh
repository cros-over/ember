#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
python3 src/ember_account.py
revision=1783197
digest=3d24bc6b3328992caf50be4d109d82f132785e1a361b51def7138d6750c4a162
cache=${XDG_CACHE_HOME:-$HOME/.cache}/ember
mkdir -p "$cache"
cd "$cache"
if [[ ! -f ash.zip ]]; then
    curl -fSL --retry 3 -o ash.zip.part \
        "https://storage.googleapis.com/chromium-browser-snapshots/Linux_ChromiumOS_Full/$revision/chrome-chromeos.zip"
    mv ash.zip.part ash.zip
fi
echo "$digest  ash.zip" | sha256sum -c -
unzip -qo ash.zip
./chrome-chromeos/chrome --version
