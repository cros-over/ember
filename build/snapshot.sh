#!/bin/bash
set -eu
cd "$(dirname "$0")/.."
bash build/terminal.sh
export EMBER_TERMINAL_ASSETS="${EMBER_BUILD_ROOT:-$HOME/ember-build}/terminal"
export EMBER_SNAPSHOT_APPS=1
exec bash preview.sh
