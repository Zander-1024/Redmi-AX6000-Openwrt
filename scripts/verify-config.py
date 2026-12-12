#!/usr/bin/env python3
"""Check resolved configuration before spending time compiling a profile."""
import sys
from pathlib import Path

tree, mode = Path(sys.argv[1]).resolve(), sys.argv[2]
if mode not in ('stock', 'ubootmod', 'recovery'):
    raise SystemExit(f'Unknown build profile: {mode}')
requested = (tree / 'requested.config').read_text().splitlines()
required = {s for s in requested if s.startswith('CONFIG_')}
disabled = {s[2:-len(' is not set')] for s in requested
            if s.startswith('# CONFIG_') and s.endswith(' is not set')}
final = set((tree / '.config').read_text().splitlines())
layout = 'stock' if mode == 'stock' else 'ubootmod'
devices = {s for s in final if s.startswith('CONFIG_TARGET_') and '_DEVICE_' in s and s.endswith('=y')}
if devices != {f'CONFIG_TARGET_mediatek_filogic_DEVICE_xiaomi_redmi-router-ax6000-{layout}=y'}:
    raise SystemExit(f'Unexpected target selection: {devices}')
required.add('CONFIG_USE_APK=y')
required.update(f'# CONFIG_FEED_{feed} is not set' for feed in ('passwall_packages', 'passwall2', 'mosdns'))
if mode == 'recovery':
    required.update({'CONFIG_PACKAGE_kmod-mtd-rw=y', 'CONFIG_TARGET_ROOTFS_INITRAMFS=y'})
    disabled.update('CONFIG_PACKAGE_' + package for package in
                    ('xray-core', 'sing-box', 'hysteria', 'mosdns', 'v2ray-core', 'ttyd', 'luci'))
    providers = {'mtd-rw': 'packages/kernel/mtd-rw'}
else:
    required.update({'CONFIG_PACKAGE_dnsmasq-full=y', '# CONFIG_TARGET_ROOTFS_INITRAMFS is not set',
                     'CONFIG_PACKAGE_libpcre2=y', 'CONFIG_PACKAGE_kmod-nft-core=y',
                     'CONFIG_PACKAGE_kmod-nft-tproxy=y', 'CONFIG_PACKAGE_kmod-nft-socket=y'})
    disabled.update({'CONFIG_PACKAGE_kmod-mtd-rw', 'CONFIG_PACKAGE_sing-box', 'CONFIG_PACKAGE_sing-box-tiny'})
    providers = {
        'luci-app-passwall2': 'passwall2/luci-app-passwall2',
        'xray-core': 'passwall_packages/xray-core',
        'hysteria': 'passwall_packages/hysteria', 'v2ray-plugin': 'passwall_packages/v2ray-plugin',
        'v2ray-geodata': 'passwall_packages/v2ray-geodata', 'geoview': 'passwall_packages/geoview',
        'chinadns-ng': 'passwall_packages/chinadns-ng',
        'mosdns': 'mosdns/mosdns', 'luci-app-mosdns': 'mosdns/luci-app-mosdns',
        'geo2txt': 'mosdns/geo2txt', 'v2ray-core': 'packages/net/v2ray-core',
        'nlbwmon': 'packages/net/nlbwmon', 'luci-app-nlbwmon': 'luci/applications/luci-app-nlbwmon',
        'ttyd': 'packages/utils/ttyd', 'wget': 'packages/net/wget',
    }
    metadata = (tree / 'feeds/passwall_packages.tmp/.packageinfo').read_text()
    for package in ('xray-core', 'v2ray-plugin'):
        recipes = [s for s in metadata.split('Source-Makefile:') if f'\nPackage: {package}\n' in s]
        if len(recipes) != 1 or 'Build-Depends: golang1.27/host\n' not in recipes[0]:
            raise SystemExit(f'{package}: expected official golang1.27/host dependency')
missing = required - final
unwanted = {s for s in final if s.endswith(('=y', '=m')) and s.split('=', 1)[0] in disabled}
if missing or unwanted:
    raise SystemExit(f'Unexpected defconfig result: {sorted(missing)=}, {sorted(unwanted)=}')
for package, source in providers.items():
    installed = tree / 'package/feeds' / source.split('/')[0] / package
    if not installed.is_symlink() or installed.resolve(strict=True) != tree / 'feeds' / source:
        raise SystemExit(f'Unexpected provider for {package}: {installed}')
print(f'{mode}: resolved package providers, device, APK and initramfs configuration verified')
