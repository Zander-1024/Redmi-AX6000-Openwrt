"""Small synthetic containers exercising U-Boot and UBI integrity checks."""
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from firmware import FACTORY_LIMIT, FIT_MAGIC, LEB, PEB, verify_factory, verify_fit


class ImageTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.work = Path(temp.name)

    @staticmethod
    def with_crc(data):
        return data[:-4] + struct.pack('>I', zlib.crc32(data[:-4]) ^ 0xffffffff)

    def test_factory_tables_headers_and_recovery_must_match(self):
        recovery = self.work / 'recovery.itb'
        recovery.write_bytes(FIT_MAGIC + b'payload')
        factory = self.work / 'factory.ubi'
        table = bytearray(172)
        struct.pack_into('>II', table, 0, 1, 1)
        table[12:22] = b'\x01\x00\x00\x06kernel'
        layout = self.with_crc(table) + self.with_crc(bytes(172)) * 127
        ec = bytearray(64)
        ec[:5] = b'UBI#\x01'
        struct.pack_into('>II', ec, 16, 2048, PEB - LEB)
        image = bytearray()
        for i, data in enumerate((layout, layout, recovery.read_bytes())):
            vid = bytearray(64)
            vid[:6] = b'UBI!\x01\x01'
            struct.pack_into('>II', vid, 8, 0x7fffefff if i < 2 else 0, i if i < 2 else 0)
            image += self.with_crc(ec).ljust(2048, b'\xff') + self.with_crc(vid).ljust(2048, b'\xff')
            image += data.ljust(LEB, b'\xff')
        factory.write_bytes(image)
        self.assertEqual(verify_factory(factory, recovery)['factory_limit_bytes'], FACTORY_LIMIT)
        for pos in [1, 2048 + 4, PEB + 4096 + 172, PEB * 2 + 4096 + 5, len(image) - 1]:
            with self.subTest(offset=pos):
                edited = image.copy()
                edited[pos] ^= 1
                factory.write_bytes(edited)
                with self.assertRaises(ValueError):
                    verify_factory(factory, recovery)

    @unittest.skipUnless(all(shutil.which(x) for x in ('mkimage', 'dumpimage', 'fdtget', 'dtc')),
                         'Use scripts/ci-local.sh check for U-Boot tools')
    def test_ubootmod_checks_embedded_partition_and_payload_hashes(self):
        fit = self.work / 'upgrade.itb'
        root = self.work / 'root.img'
        parts = []
        for name, kind in [('kernel', 'kernel'), ('fdt', 'flat_dt'), ('root', 'filesystem')]:
            parts.append(f'''{name}-1 {{
                description = "{name}"; type = "{kind}"; arch = "arm64";
                compression = "none"; data = /incbin/("{name}.bin");
                hash-1 {{ algo = "crc32"; }}; hash-2 {{ algo = "sha1"; }};
            }};''')
        (self.work / 'fit.its').write_text('''/dts-v1/;
        / { description = "test"; #address-cells = <1>;
            images { ''' + '\n'.join(parts) + ''' };
            configurations { default = "config-1"; config-1 {
                kernel = "kernel-1"; fdt = "fdt-1"; loadables = "root-1";
            }; };
        };''')
        (self.work / 'kernel.bin').write_bytes(b'test kernel')
        payload = b'fake-squashfs-bytes'
        (self.work / 'root.bin').write_bytes(payload)

        def create(device='ubootmod', size='0x7a80000'):
            dts = '''/dts-v1/;
            / { compatible = "xiaomi,redmi-router-ax6000-DEVICE";
                soc { spi@1100a000 { flash@0 { partitions {
                    partition@580000 { label = "ubi"; reg = <0x580000 SIZE>; };
                }; }; }; };
            };'''.replace('DEVICE', device).replace('SIZE', size)
            subprocess.run(['dtc', '-q', '-O', 'dtb', '-o', 'fdt.bin', '-'], input=dts,
                           text=True, cwd=self.work, check=True)
            subprocess.run(['mkimage', '-E', '-p', '0x1000', '-f', 'fit.its', fit.name],
                           cwd=self.work, check=True, stdout=subprocess.DEVNULL)

        create()
        verify_fit(fit, 'ubootmod', root)
        self.assertEqual(root.read_bytes(), payload)
        fit.write_bytes(fit.read_bytes().replace(payload, b'x' * len(payload)))
        with self.assertRaisesRegex(ValueError, 'FIT hash'):
            verify_fit(fit, 'ubootmod')
        create(device='stock')
        with self.assertRaisesRegex(ValueError, 'device tree'):
            verify_fit(fit, 'ubootmod')
        create(size='0x5000000')
        with self.assertRaisesRegex(ValueError, 'partition geometry'):
            verify_fit(fit, 'ubootmod')
