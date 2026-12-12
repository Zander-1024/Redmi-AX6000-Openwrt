#!/usr/bin/env bash
# Compatibility entry point for callers of the original packaging script.
set -euo pipefail
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
export BUILD_OUTPUT=${1:?Expected build output directory}
# Standalone callers may not have the builder's /work volume.
if [[ -z "${OPENWRT_TREE:-}" && ! -d /work ]]; then
    export OPENWRT_TREE="$BUILD_OUTPUT/openwrt"
fi
exec bash "$src/scripts/build.sh" package
