"""Regression tests for the publication boundary, independent of a build cache."""
import contextlib
import io
import json
import os
import runpy
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from artifacts import (CUSTOM_PACKAGES, REPO, profile_files, seal, sha256, staging,
                       verify_manifest, verify_runtime, verify_seal, verify_upstream)
from bundle import archive, package


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)
        self.output = self.work / 'release'
        self.output.mkdir()
        self.names = {'ax6000-migrate.sh', '迁移与恢复.md'}
        for name in self.names:
            (self.output / name).write_text(name)
        seal(self.output)

    def test_require_exact_set_and_complete_checksums(self):
        verify_seal(self.output, self.names)
        sums = self.output / 'SHA256SUMS'
        verify_upstream(self.output, self.names, sums)
        first = sums.read_text().splitlines()[0] + '\n'
        for invalid in [first, first * 2, 'xx  filename\n']:
            sums.write_text(invalid)
            with self.assertRaises(ValueError):
                verify_seal(self.output, self.names)
            with self.assertRaises(ValueError):
                verify_upstream(self.output, self.names, sums)

    def test_changed_files_and_unlisted_files_fail(self):
        unexpected = self.output / 'old.bin'
        unexpected.write_bytes(b'old')
        with self.assertRaises(ValueError):
            verify_seal(self.output, self.names)
        unexpected.unlink()
        (self.output / 'ax6000-migrate.sh').write_bytes(b'different')
        with self.assertRaises(ValueError):
            verify_seal(self.output, self.names)

    def test_reject_symlink_even_if_contents_match(self):
        file = self.output / 'ax6000-migrate.sh'
        file.rename(self.work / 'source')
        file.symlink_to(self.work / 'source')
        with self.assertRaises(ValueError):
            verify_seal(self.output, self.names)
        with self.assertRaises(ValueError):
            archive(self.output, self.work / 'test.tgz')

    def test_failed_stage_preserves_old_output_and_success_replaces_it(self):
        with self.assertRaisesRegex(RuntimeError, 'abort'):
            with staging(self.output) as stage:
                (stage / 'wrong').touch()
                raise RuntimeError('abort')
        verify_seal(self.output, self.names)
        with staging(self.output) as stage:
            (stage / 'new').write_bytes(b'new')
        self.assertEqual(list(self.output.iterdir()), [self.output / 'new'])
        self.assertEqual(list(self.work.iterdir()), [self.output])

    def test_archive_reproducible_across_timestamps_and_modes(self):
        one, two = self.work / 'one.tgz', self.work / 'two.tgz'
        archive(self.output, one)
        for file in self.output.iterdir():
            os.utime(file, (123456, 123456))
            file.chmod(0o600)
        archive(self.output, two)
        self.assertEqual(sha256(one), sha256(two))
        with tarfile.open(one) as tar:
            self.assertEqual(tar.getmember('./ax6000-migrate.sh').mode, 0o755)
            self.assertEqual(tar.getmember('./迁移与恢复.md').mode, 0o644)
            self.assertEqual(tar.extractfile('./SHA256SUMS').read(), (self.output / 'SHA256SUMS').read_bytes())

    def test_mixed_revisions_cannot_replace_previous_release(self):
        with patch('bundle.verify_profile', side_effect=[{'ref': 1}, {'ref': 2}, {'ref': 1}]):
            with self.assertRaisesRegex(ValueError, 'source locks differ'):
                package(self.work)
        verify_seal(self.output, self.names)

    def test_release_links_and_checksums_follow_the_workflow_commit(self):
        notes = runpy.run_path(str(REPO / 'scripts/release-notes.py'))['notes']
        for mode, key in [('ubootmod', 'ubi'), ('stock', 'root')]:
            folder = self.work / mode
            folder.mkdir()
            (folder / profile_files(mode)['sysupgrade']).write_text(mode)
            (folder / 'capacity.json').write_text(json.dumps({key: {'logical_data_bytes': 12345678}}))
        full = self.work / 'ubootmod'
        (full / profile_files('ubootmod')['manifest']).write_text(
            ''.join(f'{name} - 1.0-r1\n' for name in sorted(CUSTOM_PACKAGES)))
        (full / 'sources.lock').write_text('OPENWRT_REF=v1.0.0\n')
        source = full / 'build-sources.json'
        commit = 'a' * 40
        meta = {'configuration_git_commit': commit, 'configuration_dirty': False, 'openwrt': 'b' * 40}
        env = {'GITHUB_ACTIONS': 'true', 'GITHUB_REPOSITORY': 'test/firmware', 'GITHUB_SHA': commit}
        with patch.dict(os.environ, env, clear=True), contextlib.redirect_stdout(io.StringIO()) as result:
            source.write_text(json.dumps(meta))
            notes(self.work)
            body = result.getvalue()
            self.assertIn(f'https://github.com/test/firmware/blob/{commit}/docs/optimization.md', body)
            self.assertIn('Xray `1.0-r1`', body)
            for mode in ('ubootmod', 'stock'):
                name = profile_files(mode)['sysupgrade']
                self.assertIn(f'{sha256(self.work / mode / name)}  {name}', body)
            for invalid in [{'configuration_git_commit': 'c' * 40}, {'configuration_dirty': True}]:
                source.write_text(json.dumps(meta | invalid))
                with self.assertRaisesRegex(ValueError, 'workflow commit'):
                    notes(self.work)

    def test_runtime_requires_same_image_and_executable_versions(self):
        image = self.work / 'sysupgrade.itb'
        image.write_bytes(b'image')
        packages = {'xray-core': '1.0-r1', 'v2ray-plugin': '2.0-r2', 'mosdns': '3.0-r15'}
        versions = {'xray-core': '1.0', 'v2ray-plugin': '2.0', 'mosdns': '3.0-r15'}
        shunt = {'type': 'Xray', 'protocol': '_shunt', 'write_ipset_direct': '0', 'enable_geoview_ip': '0'}
        runtime = {'quick': False, 'lan': {'ipaddr': '192.168.10.1/24'}, 'tested_image_sha256': sha256(image),
                   'passwall2_shunt': shunt,
                   'tested_root_sha256': '0' * 64, 'binary_versions': versions, 'mosdns': {'ad_rule_lines': 10},
                   'commit_failures_rejected': ['network', 'dhcp', 'dropbear', 'system', 'wireless', 'ttyd',
                                                'luci', 'firewall', 'passwall', 'passwall2', 'mosdns', 'nlbwmon']}
        verify_runtime(runtime, 'ubootmod', image, packages)
        for change in [{'quick': True}, {'tested_image_sha256': '0' * 64}, {'commit_failures_rejected': []},
                       {'passwall2_shunt': {}}, {'passwall2_shunt': shunt | {'write_ipset_direct': '1'}},
                       {'passwall2_shunt': shunt | {'enable_geoview_ip': '1'}},
                       {'binary_versions': versions | {'xray-core': '0.1'}}, {'binary_versions': {}}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify_runtime(runtime | change, 'ubootmod', image, packages)

    def test_manifest_rejects_reselected_sing_box_and_stale_apks(self):
        path = self.work / profile_files('ubootmod')['manifest']
        packages = set(CUSTOM_PACKAGES)
        packages.update('''fwtool jsonfilter fitblk fit-check-sign dropbear firewall4 mtd ubi-utils uboot-envtools
                        kmod-nft-core kmod-nft-tproxy kmod-nft-socket
                        wpad-mbedtls apk-mbedtls luci-app-package-manager luci-app-ddns luci-app-upnp
                        luci-app-ttyd ttyd dnsmasq-full libpcre2 nlbwmon luci-app-nlbwmon luci-i18n-nlbwmon-zh-cn
                        luci-i18n-passwall2-zh-cn luci-i18n-mosdns-zh-cn'''.split())
        packages.update(s.removeprefix('CONFIG_PACKAGE_').removesuffix('=y') for s in (REPO / '.config').read_text().splitlines()
                        if s.startswith('CONFIG_PACKAGE_ddns-scripts') and s.endswith('=y'))
        valid = ''.join(f'{name} - 1.0-r1\n' for name in sorted(packages))
        path.write_text(valid)
        metadata = self.work / '.packageinfo'
        metadata.write_text(''.join(f'\nPackage: {name}\nVersion: 1.0-r1\n' for name in packages))
        verify_manifest(path, 'ubootmod', metadata)
        for invalid in [valid + 'sing-box - 1.0-r1\n', valid + 'mosdns - 1.0-r1\n',
                        valid.replace('xray-core - 1.0-r1\n', ''), valid.replace('kmod-nft-tproxy - 1.0-r1\n', ''),
                        valid.replace('v2ray-geoip - 1', 'v2ray-geoip - 0')]:
            path.write_text(invalid)
            with self.assertRaises(ValueError):
                verify_manifest(path, 'ubootmod', metadata)
