#!/usr/bin/env python3
"""Package only matching, verified builds. Do not mix in old bootloaders."""
import gzip
import hashlib
import json
import shutil
import sys
import tarfile
from pathlib import Path

from artifacts import (PROFILES, REPO, profile_files, regular, seal, sha256, staging,
                       verify_profile, verify_seal)


def archive(source, destination):
    """Normalize timestamps, permissions and owners, then re-read every member."""
    names = sorted(entry.name for entry in source.iterdir())
    with destination.open('wb') as stream, gzip.GzipFile(
            filename='', mode='wb', fileobj=stream, compresslevel=1, mtime=0) as compressed:
        with tarfile.open(fileobj=compressed, mode='w', format=tarfile.GNU_FORMAT) as tar:
            for name in names:
                path = regular(source / name)
                entry = tarfile.TarInfo('./' + name)
                entry.mode = 0o755 if name == 'ax6000-migrate.sh' else 0o644
                entry.size = path.stat().st_size
                with path.open('rb') as payload:
                    tar.addfile(entry, payload)
    with tarfile.open(destination, 'r|gz') as tar:
        for name, entry in zip(names, tar, strict=True):
            if not entry.isfile() or entry.name != './' + name:
                raise ValueError(f'Unexpected archive member: {entry.name}')
            if hashlib.file_digest(tar.extractfile(entry), 'sha256').hexdigest() != sha256(source / name):
                raise ValueError(f'Corrupt archive member: {name}')


def migration(output, bundle, revisions):
    metadata = {'schema': 1, 'board': 'xiaomi,redmi-router-ax6000-ubootmod', 'sources': revisions}
    for key in ('sysupgrade', 'recovery', 'factory', 'bl2', 'fip'):
        profile = 'ubootmod' if key == 'sysupgrade' else 'recovery'
        name = profile_files(profile)[key]
        shutil.copyfile(output / profile / name, bundle / name)
        metadata[key] = name
    shutil.copy(REPO / 'scripts/ax6000-migrate.sh', bundle)
    shutil.copyfile(REPO / 'docs/ubootmod.md', bundle / '迁移与恢复.md')
    (bundle / 'bundle.json').write_text(json.dumps(metadata, indent=2) + '\n')
    seal(bundle)


def package(output):
    revisions = [verify_profile(output / p, p) for p in PROFILES]
    if not all(rev == revisions[0] for rev in revisions):
        raise ValueError('Build source locks differ')
    for name in ('version.buildinfo', 'feeds.buildinfo'):
        if len({(output / p / name).read_bytes() for p in PROFILES}) != 1:
            raise ValueError(f'Inconsistent {name}')
    if len({(output / p / profile_files(p)['manifest']).read_bytes() for p in ('stock', 'ubootmod')}) != 1:
        raise ValueError('Different package versions or selections in the two full images')
    with staging(output / 'release') as release, staging(output / 'migration') as bundle:
        migration(output, bundle, revisions[0])
        for name, directory in [('stock', output / 'stock'), ('ubootmod', output / 'ubootmod'), ('migration', bundle)]:
            archive(directory, release / f'ax6000-{name}.tar.gz')
        shutil.copyfile(bundle / '迁移与恢复.md', release / 'migration-and-recovery.md')
        seal(release)
        verify_seal(release, {'ax6000-stock.tar.gz', 'ax6000-ubootmod.tar.gz',
                              'ax6000-migration.tar.gz', 'migration-and-recovery.md'})
    print(f'Verified release: {output / "release"}')


if __name__ == '__main__':
    package(Path(sys.argv[1]).resolve())
