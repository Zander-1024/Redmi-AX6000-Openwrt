#!/bin/bash
# Run from the locked OpenWrt source tree before loading the build config.
set -euo pipefail

SCRIPT_DIR=$(CDPATH='' cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
# shellcheck source=sources.lock
. "$SCRIPT_DIR/sources.lock"

[ "$(git rev-parse HEAD)" = "$OPENWRT_COMMIT" ] || {
    echo "OpenWrt checkout does not match sources.lock" >&2
    exit 1
}

# Rebuild from the release's own pinned feeds, not a second hand-maintained list.
# This also makes repeated execution independent of previously added feed lines.
if [ -e feeds.conf ] || [ -L feeds.conf ]; then
    echo "Unexpected feeds.conf would override the pinned feeds.conf.default" >&2
    exit 1
fi
feeds_tmp=$(mktemp)
recipe_tmp=$(mktemp)
trap 'rm -f "$feeds_tmp" "$recipe_tmp"' EXIT
{
    printf 'src-git passwall_packages %s^%s\n' "$PASSWALL_PACKAGES_URL" "$PASSWALL_PACKAGES_COMMIT"
    printf 'src-git passwall2 %s^%s\n' "$PASSWALL2_URL" "$PASSWALL2_COMMIT"
    printf 'src-git mosdns %s^%s\n' "$MOSDNS_URL" "$MOSDNS_COMMIT"
    git show "$OPENWRT_COMMIT:feeds.conf.default"
} > "$feeds_tmp"
mv "$feeds_tmp" feeds.conf.default

# Argon 3.x includes its settings UI; do not add luci-app-argon-config.
argon=package/luci-theme-argon
if [ ! -e "$argon" ]; then
    git init -q "$argon"
    git -C "$argon" remote add origin "$ARGON_URL"
fi
[ -d "$argon/.git" ] && [ "$(git -C "$argon" remote get-url origin)" = "$ARGON_URL" ] &&
    [ -z "$(git -C "$argon" status --porcelain)" ] || {
    echo "Unexpected or modified Argon checkout" >&2
    exit 1
}
if [ "$(git -C "$argon" rev-parse --verify -q HEAD || true)" != "$ARGON_COMMIT" ]; then
    git -C "$argon" fetch --depth=1 origin "refs/tags/$ARGON_REF"
    test "$(git -C "$argon" rev-parse 'FETCH_HEAD^{commit}')" = "$ARGON_COMMIT"
    git -C "$argon" checkout --detach "$ARGON_COMMIT"
fi

# scripts/feeds replaces checkouts when their pinned revision changes. Refuse
# local edits first, except for the exact Go dependency adjustment made below.
go_recipe() {
    git -C feeds/passwall_packages show "HEAD:$1/Makefile" |
        sed 's|^PKG_BUILD_DEPENDS:=golang/host$|PKG_BUILD_DEPENDS:=golang1.27/host|'
}

for feed in feeds/*/.git; do
    [ -d "$feed" ] || continue
    path=${feed%/.git}
    changes=$(git -C "$path" status --porcelain)
    while IFS= read -r change; do
        [ -n "$change" ] || continue
        case "$path:$change" in
            'feeds/passwall_packages: M xray-core/Makefile'|'feeds/passwall_packages: M v2ray-plugin/Makefile')
                name=${change# M }
                go_recipe "${name%/Makefile}" | cmp -s - "$path/$name" && continue ;;
        esac
        echo "Refusing modified feed: $path ($change)" >&2
        exit 1
    done <<< "$changes"
done
./scripts/feeds update -a
while read -r type source url; do
    [ "$type" = src-git ] || continue
    expected=${url##*^}
    [[ "$expected" =~ ^[0-9a-f]{40}$ ]] &&
        [ "$(git -C "feeds/$source" rev-parse HEAD)" = "$expected" ] || {
        echo "Unpinned or unexpected revision for $source" >&2
        exit 1
    }
done < feeds.conf.default

# OpenWrt defaults to Go 1.26.9. The pinned go.mod files require 1.27
# and 1.26.11 respectively. Both can use the release's official Go 1.27.1.
for package in xray-core v2ray-plugin; do
    recipe=feeds/passwall_packages/$package/Makefile
    case "$package" in
        xray-core) name=Xray-core; version=26.11.9 ;;
        v2ray-plugin) name=v2ray-plugin; version=5.57.0 ;;
    esac
    go_recipe "$package" > "$recipe_tmp"
    grep -Fxq "PKG_NAME:=$name" "$recipe_tmp"
    grep -Fxq "PKG_VERSION:=$version" "$recipe_tmp"
    test "$(grep '^PKG_BUILD_DEPENDS:' "$recipe_tmp")" = 'PKG_BUILD_DEPENDS:=golang1.27/host'
    cmp -s "$recipe_tmp" "$recipe" || cat "$recipe_tmp" > "$recipe"
done
./scripts/feeds update -i passwall_packages

# Install the requested feed packages and let scripts/feeds follow their
# dependencies. Installing every source adds unrelated, broken Kconfig choices.
# Remove only generated links, including those from an older install -a.
if [ -d package/feeds ]; then
    find package/feeds -mindepth 2 -maxdepth 2 -type l -lname '../../../feeds/*' -delete
fi
export LC_ALL=C
mapfile -t roots < <(comm -12 \
    <(sed -n 's/^CONFIG_PACKAGE_\(.*\)=y$/\1/p' "$SCRIPT_DIR/.config" "$SCRIPT_DIR/configs/recovery.config" | sort -u) \
    <(sed -n 's/^Package: //p' feeds/*.index | sort -u))
# These optional dependencies are referenced by base-tree recipes. Installing
# their metadata does not enable them in either firmware.
./scripts/feeds install "${roots[@]}" libpam libtirpc libev ruby libnetsnmp
