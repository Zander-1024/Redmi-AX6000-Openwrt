import runpy
import unittest
from pathlib import Path

updates = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'scripts/check-updates.py'))


class UpdateTests(unittest.TestCase):
    def test_numeric_version_order_and_peeling_annotated_tags(self):
        refs = {
            'refs/tags/v25.12.6': 'tag',
            'refs/tags/v25.12.6^{}': 'release',
            'refs/tags/v25.12.9': 'a',
            'refs/tags/v25.12.10': 'b',
            'refs/tags/v26.0.0-rc1': 'c',
        }
        self.assertEqual(updates['release'](refs, updates['TAGS']['OPENWRT'], 'v25.12.6', 'release'), 'v25.12.10')

    def test_moved_or_missing_tag_fails(self):
        for refs in [{}, {'refs/tags/v3.2.1': 'different'}]:
            with self.assertRaises(ValueError):
                updates['release'](refs, updates['TAGS']['ARGON'], 'v3.2.1', 'pinned')

    def test_passwall_release_number(self):
        refs = {'refs/tags/26.12.1-9': 'release', 'refs/tags/26.12.1-10': 'new',
                'refs/tags/26.12.2-1-beta': 'beta'}
        self.assertEqual(updates['release'](refs, updates['TAGS']['PASSWALL2'], '26.12.1-9', 'release'),
                         '26.12.1-10')
