from __future__ import annotations

import json
from pathlib import Path
import unittest

from scripts.firmware import aarch64_dmg_smoke
from scripts.firmware import simulator_engine

ROOT = Path(__file__).resolve().parents[1]


class Aarch64DmgContractTests(unittest.TestCase):
    def test_lzfse_source_is_reproducibly_pinned_and_in_dependency_closure(self):
        manifest = json.loads((ROOT / 'firmware/dependencies.json').read_text(encoding='utf-8'))
        spec = manifest['sources']['lzfse']
        self.assertEqual(spec['version'], '1.0-88e2d278')
        self.assertEqual(spec['size'], 50685)
        self.assertEqual(
            spec['sha256'],
            '6a0dabed625c0d4801252d24b16e3ea947ebb95d48ea242c856fd41fadee0ec1')
        self.assertIn('88e2d2788b4021d0b2eb9fe2d97352ae9190f128', spec['url'])
        self.assertEqual(simulator_engine._specifications()['lzfse'], spec)
        self.assertIn('lzfse', simulator_engine.DEPENDENCIES)
        self.assertIn("'lzfse': ('liblzfse.a',)",
                      (ROOT / 'scripts/firmware/simulator_engine.py').read_text(encoding='utf-8'))

    def test_ios27_qemu_fails_closed_if_dmg_or_lzfse_is_absent(self):
        builder = (ROOT / 'scripts/firmware/aarch64_ios_device_build.py').read_text(encoding='utf-8')
        self.assertIn('"-Ddmg=enabled", "-Dlzfse=enabled"', builder)
        self.assertIn('"introspect", "--buildoptions"', builder)
        self.assertIn('option_values.get("dmg") != "enabled"', builder)
        self.assertIn('option_values.get("lzfse") != "enabled"', builder)
        self.assertIn('("block/dmg.c", "block/dmg-lzfse.c")', builder)
        self.assertIn('prefix / "lib/liblzfse.a"', builder)
        self.assertIn('ONFModernBlockdev(@"os", @"dmg"',
                      (ROOT / 'firmware/ios/ModernFirmwareBackend.inc').read_text(encoding='utf-8'))

    def test_smoke_image_has_a_valid_one_sector_lzfse_mish_table(self):
        payload = b'authored synthetic LZFSE stream'
        image = aarch64_dmg_smoke.create_synthetic_udif(payload)
        report = aarch64_dmg_smoke.validate_synthetic_udif(image, payload)
        self.assertEqual(report['trailer'], 'koly')
        self.assertEqual(report['chunk'], 'ULFO/LZFSE')
        self.assertEqual(report['sectors'], 1)
        self.assertEqual(report['payload_bytes'], len(payload))

    def test_native_smoke_uses_pinned_qemu_io_and_reads_all_sector_bytes(self):
        source = (ROOT / 'scripts/firmware/aarch64_dmg_smoke.py').read_text(encoding='utf-8')
        self.assertIn("'read -P %d 0 %d'", source)
        self.assertIn("'-f', 'dmg'", source)
        self.assertIn("'block/dmg.c', 'block/dmg-lzfse.c'", source)
        self.assertIn("'guest_boot': False", source)
        self.assertIn("'apple_firmware_accessed': False", source)


if __name__ == '__main__':
    unittest.main()
