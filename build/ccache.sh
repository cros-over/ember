#!/bin/bash
set -euo pipefail
root=${EMBER_BUILD_ROOT:-$HOME/ember-build}
mkdir -p "$root/ccache"
# Chromium uses Clang modules, which ccache only caches in depend mode. That mode ignores
# system headers, so the files that pin their versions are hashed instead.
cat > "$root/ccache/ccache.conf" <<EOF
max_size = ${EMBER_CCACHE_SIZE:-50G}
base_dir = $root/src
depend_mode = true
sloppiness = modules,include_file_mtime,include_file_ctime,time_macros
extra_files_to_hash = $root/src/DEPS:$root/src/build/linux/sysroot_scripts/sysroots.json
EOF
