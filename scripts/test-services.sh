#!/usr/bin/env bash
# Linux Docker with ARM64 binfmt (including Docker Desktop). No router or WAN.
set -euo pipefail
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
profile=${1:-ubootmod}
case "$profile" in stock|ubootmod) ;; *) exit 2;; esac
# shellcheck source=../sources.lock
source "$src/sources.lock"
docker run --rm --init --network none --user 0:0 --memory 512m --memory-swap 512m \
    --mount type=volume,src=ax6000-openwrt-build,dst=/build,readonly \
    --mount "type=bind,src=$src/build-output/$profile,dst=/evidence,readonly" \
    --mount "type=bind,src=$src/scripts,dst=/tests,readonly" \
    "ax6000-builder:${OPENWRT_REF#v}" python3 -u /tests/test-services.py "$profile"
