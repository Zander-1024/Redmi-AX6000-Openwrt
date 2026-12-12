"""Shared rules for the files accepted by collection and offline packaging."""
import contextlib
import hashlib
import json
import re
import tempfile
from pathlib import Path

from firmware import MIB, stock_budget, ubootmod_budget, verify_factory, verify_fit

REPO = Path(__file__).resolve().parents[1]
PROFILES = ('stock', 'ubootmod', 'recovery')
BUILDINFO = {'config.buildinfo', 'feeds.buildinfo', 'version.buildinfo'}
REPORTS = {'sources.lock', 'requested.config', 'final.config', 'upstream-sha256sums',
           'build-sources.json', 'capacity.json', 'runtime.json'}
ENGINES = {'xray-core', 'hysteria', 'v2ray-core', 'v2ray-plugin'}
CUSTOM_PACKAGES = ENGINES | {'luci-app-passwall2', 'geoview', 'chinadns-ng', 'mosdns', 'luci-app-mosdns', 'geo2txt',
                            'v2ray-geoip', 'v2ray-geosite', 'luci-theme-argon', 'wget-ssl'}


def profile_files(mode):
    base = 'openwrt-mediatek-filogic-xiaomi_redmi-router-ax6000-'
    if mode == 'stock':
        base += 'stock'
        files = {'sysupgrade': base + '-squashfs-sysupgrade.bin'}
    elif mode == 'ubootmod':
        base += 'ubootmod'
        files = {'sysupgrade': base + '-squashfs-sysupgrade.itb'}
    elif mode == 'recovery':
        base += 'ubootmod'
        files = {'recovery': base + '-initramfs-recovery.itb', 'factory': base + '-initramfs-factory.ubi',
                 'bl2': base + '-preloader.bin', 'fip': base + '-bl31-uboot.fip'}
    else:
        raise ValueError(f'Unknown profile: {mode}')
    return dict(files, manifest=base + '.manifest')


def config_digest():
    # Fingerprint actual build inputs, including checks applied to a dirty
    # local tree. Changing only documentation does not require recompilation.
    inputs = [REPO / name for name in ('.config', 'sources.lock', 'diy-part1.sh', 'docker/Dockerfile',
              'scripts/build.sh', 'scripts/configure.py', 'scripts/collect.py', 'scripts/firmware.py',
              'scripts/artifacts.py', 'scripts/verify-config.py', 'scripts/verify-runtime.py',
              'scripts/runtime_checks.py')]
    inputs += [p for d in ('files', 'configs', 'patches') for p in (REPO / d).rglob('*') if p.is_file()]
    digest = hashlib.sha256()
    for path in sorted(inputs):
        digest.update(path.relative_to(REPO).as_posix().encode() + b'\0' + path.read_bytes() + b'\0')
    return digest.hexdigest()


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def regular(path):
    if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
        raise ValueError(f'Expected a nonempty regular file: {path}')
    return path


def checksums(directory, names):
    return ''.join(f'{sha256(regular(directory / name))}  {name}\n' for name in sorted(names))


def seal(directory):
    names = {path.name for path in directory.iterdir()} - {'SHA256SUMS'}
    (directory / 'SHA256SUMS').write_text(checksums(directory, names))


def verify_seal(directory, names):
    if directory.is_symlink() or {p.name for p in directory.iterdir()} != names | {'SHA256SUMS'}:
        raise ValueError(f'Unexpected or missing files in {directory}')
    if regular(directory / 'SHA256SUMS').read_text() != checksums(directory, names):
        raise ValueError(f'Incomplete or incorrect SHA256SUMS in {directory}')


def verify_upstream(directory, names, sums):
    # sha256sum -c alone also succeeds for a valid but truncated list.
    entries = {}
    for line in sums.read_text().splitlines():
        match = re.fullmatch(r'([a-f0-9]{64}) [ *](.+)', line)
        if not match or match[2] in entries:
            raise ValueError(f'Invalid or duplicate upstream checksum: {line}')
        entries[match[2]] = match[1]
    for name in names:
        if entries.get(name) != sha256(regular(directory / name)):
            raise ValueError(f'Missing or incorrect upstream checksum: {name}')


@contextlib.contextmanager
def staging(destination):
    """Populate a clean sibling, keeping the previous output on failure."""
    if destination.is_symlink() or (destination.exists() and not destination.is_dir()):
        raise ValueError(f'Expected an output directory: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=destination.parent, prefix=f'.{destination.name}-') as temp:
        new, old = Path(temp) / 'new', Path(temp) / 'old'
        new.mkdir()
        yield new
        if destination.exists():
            destination.rename(old)
        try:
            new.rename(destination)
        except OSError:
            if old.exists():
                old.rename(destination)
            raise


def verify_manifest(manifest, mode, metadata=None):
    packages = {}
    for line in manifest.read_text().splitlines():
        name, _, version = line.partition(' - ')
        if not name or not version or name in packages:
            raise ValueError(f'Malformed or duplicate manifest entry: {line}')
        packages[name] = version
    required = {'fwtool', 'jsonfilter', 'fitblk', 'fit-check-sign', 'dropbear', 'firewall4',
                'mtd', 'ubi-utils', 'uboot-envtools'}
    forbidden = {'sing-box', 'sing-box-tiny', 'luci-app-passwall', 'luci-app-argon-config', 'opkg', 'adguardhome', 'luci-app-adguardhome'}
    if mode == 'recovery':
        required.update({'kmod-mtd-rw', 'dnsmasq', 'wpad-basic-mbedtls'})
        forbidden.update(CUSTOM_PACKAGES | {'ttyd', 'uhttpd', 'nlbwmon'})
        forbidden.update(p for p in packages if p.startswith('luci'))
    else:
        required.update(CUSTOM_PACKAGES | {'wpad-mbedtls', 'apk-mbedtls', 'luci-app-package-manager',
                        'luci-app-ddns', 'luci-app-upnp', 'luci-app-ttyd', 'ttyd', 'dnsmasq-full',
                        'kmod-nft-core', 'kmod-nft-tproxy', 'kmod-nft-socket',
                        'libpcre2', 'nlbwmon', 'luci-app-nlbwmon', 'luci-i18n-nlbwmon-zh-cn',
                        'luci-i18n-passwall2-zh-cn', 'luci-i18n-mosdns-zh-cn'})
        required.update(s.removeprefix('CONFIG_PACKAGE_').removesuffix('=y')
                        for s in (REPO / '.config').read_text().splitlines()
                        if s.startswith('CONFIG_PACKAGE_ddns-scripts') and s.endswith('=y'))
        forbidden.update({'kmod-mtd-rw', 'dnsmasq', 'wget-nossl'})
        forbidden.update(p for p in packages if p.startswith('wpad-basic'))
    missing, unwanted = required - packages.keys(), forbidden & packages.keys()
    if missing or unwanted:
        raise ValueError(f'Invalid image packages: {missing=}, {unwanted=}')
    if mode != 'recovery' and metadata is not None:
        # Cached APKs can coexist across lock revisions, notably the geo databases.
        versions = {}
        for record in metadata.read_text().split('\nPackage: ')[1:]:
            name, _, body = record.partition('\n')
            if name in CUSTOM_PACKAGES:
                versions[name] = body.partition('Version: ')[2].split('\n', 1)[0]
        for name in sorted(CUSTOM_PACKAGES):
            if versions.get(name) != packages[name]:
                raise ValueError(f'{name}: manifest {packages[name]} differs from recipe {versions.get(name)}')
    return packages


def verify_runtime(runtime, mode, image, packages):
    if runtime.get('tested_image_sha256') != sha256(image):
        raise ValueError(f'{mode}: runtime checks belong to a different image')
    commits = {'network', 'dhcp', 'dropbear', 'system', 'wireless'}
    if mode != 'recovery':
        commits.update({'ttyd', 'luci', 'firewall', 'passwall', 'passwall2', 'mosdns', 'nlbwmon'})
        if not runtime.get('mosdns', {}).get('ad_rule_lines'):
            raise ValueError(f'{mode}: missing MosDNS runtime checks')
        if runtime.get('passwall2_shunt') != {'type': 'Xray', 'protocol': '_shunt',
                                             'write_ipset_direct': '0', 'enable_geoview_ip': '0'}:
            raise ValueError(f'{mode}: unverified Xray shunt or early IP bypass')
        # MosDNS prints its release suffix. Xray and v2ray-plugin print only
        # their upstream version, without OpenWrt's APK revision.
        versions = {name: packages[name].rsplit('-r', 1)[0] for name in ('xray-core', 'v2ray-plugin')}
        versions['mosdns'] = packages['mosdns']
        if runtime.get('binary_versions') != versions:
            raise ValueError(f'{mode}: executable versions differ from manifest')
    if (runtime.get('quick') is not False or runtime.get('lan', {}).get('ipaddr') != '192.168.10.1/24'
            or not re.fullmatch('[a-f0-9]{64}', runtime.get('tested_root_sha256', ''))
            or not commits.issubset(runtime.get('commit_failures_rejected', []))):
        raise ValueError(f'{mode}: incomplete runtime checks')


def capacities(files, mode, rootfs=None):
    if mode == 'stock':
        return stock_budget(files['sysupgrade'], rootfs)
    if mode == 'ubootmod':
        budget = ubootmod_budget(files['sysupgrade'])
        verify_fit(files['sysupgrade'], mode, rootfs)
        return {'ubi': budget}
    for key, magic, limit in [('bl2', b'SPINAND!', MIB), ('fip', b'\x01\x00\x64\xaa', 2 * MIB)]:
        with files[key].open('rb') as stream:
            if stream.read(len(magic)) != magic or files[key].stat().st_size > limit:
                raise ValueError(f'Invalid {key} image header or size')
    report = verify_factory(files['factory'], files['recovery'])
    if rootfs is None:  # During collection extract_initrd() also validates this FIT.
        verify_fit(files['recovery'], mode)
    return report


def verify_profile(directory, mode):
    names = profile_files(mode)
    upstream = set(names.values()) | BUILDINFO
    verify_seal(directory, upstream | REPORTS)
    verify_upstream(directory, upstream, directory / 'upstream-sha256sums')
    files = {key: directory / name for key, name in names.items()}
    packages = verify_manifest(files['manifest'], mode)
    revisions = json.loads((directory / 'build-sources.json').read_text())
    if ((directory / 'sources.lock').read_bytes() != (REPO / 'sources.lock').read_bytes()
            or revisions.get('configuration_inputs_sha256') != config_digest()):
        raise ValueError(f'{mode}: outdated build inputs, rebuild this profile')
    capacity = json.loads((directory / 'capacity.json').read_text())
    if capacity.get('profile') != mode or any(capacity.get(k) != v for k, v in capacities(files, mode).items()):
        raise ValueError(f'{mode}: stale or inconsistent capacity report')
    runtime = json.loads((directory / 'runtime.json').read_text())
    verify_runtime(runtime, mode, files['recovery' if mode == 'recovery' else 'sysupgrade'], packages)
    return revisions
