#!/usr/bin/env python3
"""Verify the target, run the embedded defaults and publish one clean profile."""
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

from artifacts import (REPO, BUILDINFO, capacities, config_digest, profile_files, regular, seal,
                       sha256, staging, verify_manifest, verify_runtime, verify_upstream)
from firmware import extract_initrd

tree, mode, output = Path(sys.argv[1]).resolve(), sys.argv[2], Path(sys.argv[3])
if config_digest() != sys.argv[4]:
    raise SystemExit('Build inputs changed during compilation, please rebuild')
target = tree / 'bin/targets/mediatek/filogic'
files = {key: regular(target / name) for key, name in profile_files(mode).items()}
upstream = {f.name for f in files.values()} | BUILDINFO
verify_upstream(target, upstream, target / 'sha256sums')
subprocess.run(['sha256sum', '-c', '--quiet', 'sha256sums'], cwd=target, check=True)
packages = verify_manifest(files['manifest'], mode, tree / 'tmp/.packageinfo')


def git(path, *args):
    return subprocess.check_output(['git', '--no-optional-locks', *args], cwd=path, text=True).strip()


def sources():
    revisions = {
        'openwrt': git(tree, 'rev-parse', 'HEAD'),
        'configuration_git_commit': git(REPO, 'rev-parse', 'HEAD'),
        'configuration_dirty': bool(git(REPO, 'status', '--porcelain')),
        'configuration_inputs_sha256': config_digest(),
        'argon': git(tree / 'package/luci-theme-argon', 'rev-parse', 'HEAD'),
    }
    if (tree / 'feeds.conf.default').read_bytes() != (target / 'feeds.buildinfo').read_bytes():
        raise ValueError('Resolved build feeds differ from the pinned feed list')
    for line in (tree / 'feeds.conf.default').read_text().splitlines():
        if line.startswith('src-git '):
            _, name, url = line.split()
            actual = git(tree / 'feeds' / name, 'rev-parse', 'HEAD')
            if actual != url.rsplit('^', 1)[1]:
                raise ValueError(f'Unexpected revision of {name}')
            revisions[name] = actual
    return revisions


def recovery_root(image, work, rootfs, report):
    initrd = work / 'initrd-root'
    extract_initrd(image, initrd)
    modules = list((initrd / 'lib/modules').glob('*/mtd-rw.ko'))
    if len(modules) != 1:
        raise ValueError('Expected exactly one mtd-rw module')
    report['mtd_rw_installed_bytes'] = regular(modules[0]).stat().st_size
    report['initrd_regular_file_bytes'] = sum(p.stat().st_size for p in initrd.rglob('*')
                                             if not p.is_symlink() and p.is_file())
    for name in ('etc/uci-defaults/zzz-custom', 'etc/init.d/ttyd', 'usr/bin/ttyd', 'usr/bin/mosdns',
                 'usr/bin/xray', 'usr/bin/sing-box', 'usr/bin/v2ray', 'usr/bin/hysteria'):
        if (initrd / name).exists() or (initrd / name).is_symlink():
            raise ValueError(f'Unexpected file in recovery: {name}')
    # Repack only for the common QEMU harness. All files come from the FIT.
    # The unprivileged CPIO extraction otherwise leaks the runner UID into
    # /etc/dropbear and prevents a real guest key login in the test chroot.
    subprocess.run(['mksquashfs', str(initrd), str(rootfs), '-noappend', '-no-progress', '-all-root',
                    '-processors', '1', '-comp', 'gzip'], check=True, stdout=subprocess.DEVNULL)


def verify_sysupgrade(image, work, rootfs, report):
    metadata = work / 'metadata.json'
    subprocess.run([str(tree / 'staging_dir/host/bin/fwtool'), '-i', str(metadata), str(image)], check=True)
    if json.loads(metadata.read_text())['supported_devices'] != ['xiaomi,redmi-router-ax6000-' + mode]:
        raise ValueError('Wrong firmware device metadata')
    with rootfs.open('rb') as stream:
        header = stream.read(96)
    if (header[:4] != b'hsqs' or struct.unpack_from('<H', header, 20)[0] != 4
            or struct.unpack_from('<I', header, 12)[0] != 256 * 1024):
        raise ValueError('Expected an XZ SquashFS with 256 KiB blocks')
    report['squashfs'] = {'compression': 'xz', 'block_bytes': 256 * 1024,
                          'bytes_used': struct.unpack_from('<Q', header, 40)[0]}


report = {'profile': mode, 'note': 'Logical UBI budget before UBIFS overhead and actual bad blocks'}
revisions = sources()
with tempfile.TemporaryDirectory() as temp, staging(output) as stage:
    work = Path(temp)
    rootfs = work / 'root.squashfs'
    report.update(capacities(files, mode, rootfs))
    if mode == 'recovery':
        recovery_root(files['recovery'], work, rootfs, report)
    else:
        verify_sysupgrade(files['sysupgrade'], work, rootfs, report)
    for overlay in (tree / 'files/etc').rglob('*'):
        if overlay.is_file():
            name = overlay.relative_to(tree / 'files').as_posix()
            embedded = subprocess.check_output(['unsquashfs', '-cat', str(rootfs), name])
            if embedded != overlay.read_bytes():
                raise ValueError(f'Image overlay mismatch: {name}')
    runtime_file = stage / 'runtime.json'
    command = [sys.executable, '-EsB', str(REPO / 'scripts/verify-runtime.py'), str(rootfs), str(runtime_file)]
    if os.environ.get('AX6000_RUNTIME') == 'native-chroot':
        command.append('--native-chroot')
    elif os.environ.get('AX6000_RUNTIME') == 'binfmt':
        # Only the hosted job requests this backend. Keep the report owned by
        # the builder and give the verifier a private network with loopback.
        if os.environ.get('GITHUB_ACTIONS') != 'true':
            raise ValueError('The privileged binfmt launcher is reserved for hosted CI')
        runtime_file.touch(exist_ok=False)
        command = ['sudo', '-n', 'unshare', '--mount', '--net', '--pid', '--fork', '--kill-child',
                   '--mount-proc', '/bin/sh', '-ec', 'ip link set lo up; exec "$@"', 'runtime',
                   *command, '--binfmt']
    subprocess.run(command, check=True)
    if sources() != revisions:
        raise ValueError('Build inputs changed during validation')
    for name in upstream:
        shutil.copy2(target / name, stage / name)
    for name, source in [('sources.lock', REPO / 'sources.lock'), ('requested.config', tree / 'requested.config'),
                         ('final.config', tree / '.config'), ('upstream-sha256sums', target / 'sha256sums')]:
        shutil.copy2(source, stage / name)
    (stage / 'build-sources.json').write_text(json.dumps(revisions, indent=2) + '\n')
    (stage / 'capacity.json').write_text(json.dumps(report, indent=2) + '\n')
    # Bind the reusable DHCP-test root to the exact image that passed QEMU.
    runtime = json.loads((stage / 'runtime.json').read_text())
    runtime['tested_root_sha256'] = sha256(rootfs)
    tested_image = files['recovery' if mode == 'recovery' else 'sysupgrade']
    runtime['tested_image_sha256'] = sha256(tested_image)
    verify_runtime(runtime, mode, tested_image, packages)
    (stage / 'runtime.json').write_text(json.dumps(runtime, indent=2) + '\n')
    seal(stage)
    shutil.copyfile(rootfs, tree / f'{mode}-verified-root.squashfs')
print(json.dumps(report, indent=2))
