#!/usr/bin/env bash
# Host entry point: all build dependencies and execution stay inside Docker.
set -euo pipefail
root=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
mode=${1:-all}
case "$mode" in all|stock|ubootmod|recovery|check|package) ;; *) echo 'Usage: ./scripts/ci-local.sh [all|stock|ubootmod|recovery|check|package]' >&2; exit 2;; esac
# shellcheck source=../sources.lock
source "$root/sources.lock"
image=ax6000-builder:${OPENWRT_REF#v}
volume=${AX6000_BUILD_VOLUME:-ax6000-openwrt-build}
platform=()
apple_silicon=false
if [[ "$(uname -s):$(uname -m)" == Darwin:arm64 ]]; then
    platform=(--platform linux/amd64)
    apple_silicon=true
fi
docker info >/dev/null
docker build "${platform[@]}" -t "$image" -f "$root/docker/Dockerfile" "$root/docker"
mkdir -p "$root/build-output"
mounts=(--init
    --mount "type=bind,src=$root,dst=/src,readonly"
    --mount "type=bind,src=$root/build-output,dst=/output"
    --mount "type=volume,src=$volume,dst=/work"
    -e "BUILD_JOBS=${BUILD_JOBS:-8}")

if ! $apple_silicon || [[ "$mode" == check || "$mode" == package ]]; then
    exec docker run --rm "${platform[@]}" "${mounts[@]}" "$image" bash /src/scripts/build.sh "$mode"
fi

# Build unprivileged as before. Use chroot only for collection, in a separate
# container with no external network. PRoot nested under x86 translation
# cannot reliably resolve paths in the ARM64 image.
profiles=("$mode")
if [[ "$mode" == all ]]; then
    profiles=(ubootmod stock recovery)
fi
for profile in "${profiles[@]}"; do
    docker run --rm "${platform[@]}" "${mounts[@]}" -e AX6000_STAGE=compile \
        "$image" bash /src/scripts/build.sh "$profile"
    docker run --rm "${platform[@]}" "${mounts[@]}" --user 0 --network none --cap-add SYS_ADMIN \
        -e AX6000_STAGE=collect -e AX6000_RUNTIME=native-chroot \
        "$image" bash -ec '
            for dir in /src /work/openwrt /work/openwrt/package/luci-theme-argon /work/openwrt/feeds/*; do
                if [[ -d "$dir/.git" ]]; then git config --global --add safe.directory "$dir"; fi
            done
            exec bash /src/scripts/build.sh "$1"
        ' collect "$profile"
done
if [[ "$mode" == all ]]; then
    docker run --rm "${platform[@]}" "${mounts[@]}" "$image" bash /src/scripts/build.sh package
fi
