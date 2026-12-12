import math
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from firmware import budget, MIB, PEB, LEB, ENV_SIZE, RECOVERY_SIZE


class CapacityTests(unittest.TestCase):
    def test_stock_root_boundary(self):
        blocks = 80 * MIB // PEB
        # 20 bad blocks across the 128 MiB chip, plus six UBI metadata blocks.
        maximum = (blocks - 26 - math.ceil(8 * MIB / LEB)) * LEB
        self.assertGreaterEqual(budget(80 * MIB, [maximum], 8 * MIB)['logical_data_bytes'], 8 * MIB)
        with self.assertRaises(ValueError):
            budget(80 * MIB, [maximum + 1], 8 * MIB)

    def test_ubootmod_includes_recovery_and_both_environments(self):
        # Large firmware can fit without a recovery volume, but must fail with it.
        large = 96 * MIB
        self.assertGreaterEqual(budget(0x7a80000, [large], 16 * MIB)['logical_data_bytes'], 16 * MIB)
        with self.assertRaises(ValueError):
            budget(0x7a80000, [large, ENV_SIZE, ENV_SIZE, RECOVERY_SIZE], 16 * MIB)

    def test_empty_image_rejected(self):
        with self.assertRaises(ValueError):
            budget(80 * MIB, [0], 8 * MIB)

    def test_previous_partition_based_false_pass_is_rejected(self):
        with self.assertRaises(ValueError):
            budget(80 * MIB, [70598656], 8 * MIB)

    def test_reserve_does_not_shrink_with_partition(self):
        for partition in (30 * MIB, 80 * MIB, 0x7a80000):
            report = budget(partition, [MIB])
            self.assertEqual(report['bad_block_reserve_pebs'], 20)
            self.assertEqual(report['metadata_reserve_pebs'], 6)

    def test_growth_accounts_for_partial_last_leb(self):
        for size in (1, LEB - 1, LEB, LEB + 1, 74354998):
            payloads = [size, ENV_SIZE, ENV_SIZE, RECOVERY_SIZE]
            report = budget(0x7a80000, payloads, 16 * MIB)
            self.assertEqual(size + report['payload_growth_limit_bytes'], 85073920)
            payloads[0] += report['payload_growth_limit_bytes']
            self.assertEqual(budget(0x7a80000, payloads, 16 * MIB)['payload_growth_limit_bytes'], 0)
            payloads[0] += 1
            with self.assertRaises(ValueError):
                budget(0x7a80000, payloads, 16 * MIB)

    def test_invalid_geometry(self):
        for partition, sizes, minimum in ((PEB + 1, [1], 0), (80 * MIB, [], 0), (80 * MIB, [1], -1)):
            with self.assertRaises(ValueError):
                budget(partition, sizes, minimum)
