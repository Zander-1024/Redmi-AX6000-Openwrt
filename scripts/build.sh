#!/usr/bin/env bash
set -euo pipefail
src=$(CDPATH='' cd -- "$(dirname -- "$0")/.." && pwd)
mode=${1:-all}
tree=${OPENWRT_TREE:-/work/openwrt}
output=${BUILD_OUTPUT:-/output}
jobs=${BUILD_JOBS:-8}
mkdir -p "$output"
if [[ "$mode" == check ]]; then
    python3 "$src/scripts/openwrt-docs.py" verify
    LC_ALL=C.UTF-8 shellcheck --severity=warning "$src/diy-part1.sh" "$src"/scripts/*.sh "$src"/files/etc/uci-defaults/*
    python3 -m unittest discover -s "$src/tests" -v
    exit
fi
# Collection and repackaging share this lock with profile changes.
exec 9>"$(dirname "$tree")/ax6000-build.lock"
flock -n 9 || { echo 'Another build uses this Docker volume' >&2; exit 1; }
case "$mode" in
    all) modes=(ubootmod stock recovery);;
    stock|ubootmod|recovery) modes=("$mode");;
    package) exec python3 "$src/scripts/bundle.py" "$output";;
    *) exit 2;;
esac
[[ "$jobs" =~ ^[1-9][0-9]*$ ]] || { echo 'BUILD_JOBS must be a positive integer' >&2; exit 2; }
stage=${AX6000_STAGE:-full}
case "$stage:$mode" in
    full:*|compile:stock|compile:ubootmod|compile:recovery|collect:stock|collect:ubootmod|collect:recovery) ;;
    *) echo 'Compile and collect stages require a single build profile' >&2; exit 2;;
esac
stamp="$(dirname "$tree")/ax6000-compiled"
export CURL_OPTIONS="${CURL_OPTIONS:---speed-limit 1024 --speed-time 90}"
inputs=$(PYTHONPATH="$src/scripts" python3 -c 'from artifacts import config_digest; print(config_digest())')
# shellcheck source=../sources.lock
source "$src/sources.lock"
if [[ "$stage" == collect ]]; then
    test "$(cat "$stamp")" = "$mode $inputs" ||
        { echo 'No matching compiled profile and build-input fingerprint' >&2; exit 1; }
    test "$(git -C "$tree" rev-parse HEAD)" = "$OPENWRT_COMMIT"
    exec python3 "$src/scripts/collect.py" "$tree" "$mode" "$output/$mode" "$inputs"
fi
# A new compile invalidates any previous profile in this shared work tree.
rm -f "$stamp"
if [[ ! -d "$tree/.git" ]]; then
    git clone --depth=1 --branch "$OPENWRT_REF" "$OPENWRT_URL" "$tree"
fi
test "$(git -C "$tree" rev-parse HEAD)" = "$OPENWRT_COMMIT"
cd "$tree"
bash "$src/diy-part1.sh"
for profile in "${modes[@]}"; do
    mkdir -p files
    # Delete only this dedicated build tree's previous overlay.
    rsync -a --delete "$src/files/" files/
    if [[ "$profile" == recovery ]]; then
        rm -f files/etc/uci-defaults/zzz-custom
    fi
    python3 "$src/scripts/configure.py" "$tree" "$profile"
    make defconfig
    python3 "$src/scripts/verify-config.py" "$tree" "$profile"
    make download -j"$jobs"
    make -j"$jobs" || make -j1 V=s
    if [[ "$stage" == compile ]]; then
        printf '%s %s\n' "$profile" "$inputs" >"$stamp"
    else
        python3 "$src/scripts/collect.py" "$tree" "$profile" "$output/$profile" "$inputs"
    fi
done
if [[ "$mode" == all ]]; then
    python3 "$src/scripts/bundle.py" "$output"
fi
