"""Deterministic controls for the xcode-27 UniXNU QEMU preparation and proof path."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest import mock
import zlib


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts" / "firmware"))

import unixnu_qemu_contract as contract
import unixnu_qemu_observe as observe
import unixnu_qemu_prepare as prepare


def der(tag: int, body: bytes) -> bytes:
    if len(body) < 128:
        return bytes((tag, len(body))) + body
    length = len(body).to_bytes((len(body).bit_length() + 7) // 8, "big")
    return bytes((tag, 0x80 | len(length))) + length + body


def trust_module(*, count: int = 1, fill: int = 7) -> bytes:
    return (
        struct.pack("<5I", 2, 1, 2, 3, 4)
        + struct.pack("<I", count)
        + bytes((fill,)) * (count * 24)
    )


def im4p(magic: bytes, module: bytes) -> bytes:
    return der(
        0x30,
        der(0x16, b"IM4P")
        + der(0x16, magic)
        + der(0x16, b"sha256")
        + der(0x04, module),
    )


def png_bytes(width: int, height: int, pixels: list[tuple[int, int, int]]) -> bytes:
    if len(pixels) != width * height:
        raise ValueError("pixel count")
    rows = b"".join(
        b"\0" + b"".join(bytes(pixels[y * width + x]) for x in range(width))
        for y in range(height)
    )

    def chunk(kind: bytes, body: bytes) -> bytes:
        return (
            struct.pack(">I", len(body))
            + kind
            + body
            + struct.pack(">I", zlib.crc32(kind + body) & 0xFFFFFFFF)
        )

    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class TrustPreparationTests(unittest.TestCase):
    def test_trust_modules_are_verified_and_bundled_in_original_order(self):
        static = trust_module(fill=1)
        system = trust_module(fill=2)
        patched_members = {
            "static": {
                "name": "static",
                "magic": b"trst",
                "sha256": hashlib.sha256(static).hexdigest(),
            },
            "system": {
                "name": "system",
                "magic": b"trcs",
                "sha256": hashlib.sha256(system).hexdigest(),
            },
        }
        with mock.patch.object(prepare, "TRUST_MEMBERS", patched_members):
            bundle, report = prepare.made_trust_bundle(
                im4p(b"trst", static), im4p(b"trcs", system)
            )
        self.assertEqual(bundle[:12], struct.pack("<3I", 2, 12, 12 + len(static)))
        self.assertEqual(bundle[12:12 + len(static)], static)
        self.assertEqual(bundle[12 + len(static):], system)
        self.assertEqual(report["original_static_sha256"], hashlib.sha256(static).hexdigest())
        self.assertEqual(report["original_system_sha256"], hashlib.sha256(system).hexdigest())

    def test_wrong_trust_digest_is_rejected(self):
        module = trust_module()
        with self.assertRaises(ValueError):
            prepare.im4p_module(im4p(b"trst", module), magic=b"trst", expected_sha256="0" * 64)

    def test_stage_volumes_moves_and_records_exact_pin(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            cache, volumes = root / "cache", root / "volumes"
            cache.mkdir()
            body = b"synthetic volume bytes"
            member = "synthetic.dmg"
            (cache / member).write_bytes(body)
            (cache / (member + ".json")).write_text("{}\n", encoding="utf-8")
            pins = {
                "OS": {
                    "name": member,
                    "component": "OS",
                    "sha256": hashlib.sha256(body).hexdigest(),
                }
            }
            with mock.patch.object(prepare, "VOLUME_MEMBERS", pins):
                rows = prepare.stage_volumes(cache, volumes)
            self.assertEqual(rows[0]["sha256"], hashlib.sha256(body).hexdigest())
            self.assertTrue((volumes / member).is_file())
            self.assertFalse((cache / member).exists())
            self.assertTrue((volumes / "synthetic.json").is_file())


class ObserverTests(unittest.TestCase):
    def test_parser_and_sanitizer(self):
        rows = observe.parse_processes(
            "   42  run     SpringBoard\n  101  zombie  old\n  2 processes\n"
        )
        self.assertEqual(rows[0], {"pid": 42, "state": "run", "name": "SpringBoard"})
        self.assertEqual(rows[1]["state"], "zombie")
        counters = observe.parse_counters(
            "native_legacy_stage = 10 (0xa)\n"
            "native_legacy_frame_count = 3 (0x3)\n"
        )
        self.assertEqual(counters, {"native_legacy_stage": 10, "native_legacy_frame_count": 3})
        text = observe.sanitize_text(
            "Authorization: Bearer secret https://x.test/a?token=abc seed=123", ("123",)
        )
        self.assertNotIn("secret", text)
        self.assertNotIn("abc", text)
        self.assertIn("seed=***", text)

    def test_png_stats_accepts_visible_frame_and_rejects_black(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            width = height = 32
            black = [(0, 0, 0)] * (width * height)
            visible = list(black)
            palette = [(255, 255, 255), (255, 200, 0), (0, 220, 255), (255, 100, 180)]
            for y in range(4, 12):
                for x in range(4, 12):
                    visible[y * width + x] = palette[(x + y) % len(palette)]
            visible_path, black_path = root / "visible.png", root / "black.png"
            visible_path.write_bytes(png_bytes(width, height, visible))
            black_path.write_bytes(png_bytes(width, height, black))
            stats = observe.png_pixel_stats(visible_path)
            black_stats = observe.png_pixel_stats(black_path)
        self.assertGreaterEqual(stats["distinct_sampled_colors"], 4)
        self.assertGreater(stats["bright_fraction"], 0.05)
        self.assertEqual(black_stats["distinct_sampled_colors"], 1)
        self.assertEqual(black_stats["nonblack_fraction"], 0.0)

    def test_observer_requires_springboard_frame_and_post_springboard_screenshot(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run_root = root / "run"
            run_dir = run_root / "20261222-010203"
            output = root / "evidence"
            run_dir.mkdir(parents=True)
            output.mkdir()
            (run_dir / "command.txt").write_text(
                "qemu -qmp unix:/tmp/not-needed,server=on,wait=off\n", encoding="utf-8"
            )
            (run_dir / "serial.log").write_text(
                "UNIXNU: loader ok\nDARWINBOOT: kernel va 0x1 pa 0x2\n", encoding="utf-8"
            )
            fake = root / "fake_qemu_ps.py"
            width = height = 32
            palette = [(255, 255, 255), (255, 200, 0), (0, 200, 255), (255, 80, 80)]
            pixels = [(0, 0, 0)] * (width * height)
            for y in range(2, 16):
                for x in range(2, 16):
                    pixels[y * width + x] = palette[(x + y) % len(palette)]
            shot = png_bytes(width, height, pixels)
            fake.write_text(
                "from pathlib import Path\n"
                "import sys\n"
                f"shot=bytes.fromhex({shot.hex()!r})\n"
                f"run=Path({str(run_dir)!r})\n"
                "if '--log' in sys.argv:\n"
                "    Path(sys.argv[sys.argv.index('--log')+1]).write_text('launchd started SpringBoard\\n')\n"
                "elif '--value' in sys.argv:\n"
                "    (run/'screen-001s.png').write_bytes(shot)\n"
                "    print('native_legacy_stage = 10 (0xa)')\n"
                "    print('native_legacy_frame_count = 2 (0x2)')\n"
                "    print('native_legacy_client_calls = 1 (0x1)')\n"
                "else:\n"
                "    print('1 run launchd')\n"
                "    print('42 run SpringBoard')\n"
                "    print('3 processes')\n",
                encoding="utf-8",
            )
            with mock.patch.object(observe, "_send_qmp_quit", return_value=True):
                passed, evidence = observe.observe(
                    run_root,
                    fake,
                    output,
                    timeout_seconds=5.0,
                    sample_seconds=0.05,
                    screenshot_settle_seconds=0.06,
                    masks=(),
                    existing=set(),
                )
            self.assertTrue(passed, evidence)
            self.assertTrue((output / "boot-evidence.json").is_file())
            self.assertTrue((output / "proof-screen.png").is_file())
            self.assertEqual(evidence["springboard_pid"], 42)
            self.assertGreaterEqual(evidence["max_native_legacy_frame_count"], 2)

    def test_observer_fails_closed_without_springboard(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            run_root = root / "run"
            run_dir = run_root / "run"
            output = root / "evidence"
            run_dir.mkdir(parents=True)
            (run_dir / "command.txt").write_text("qemu -qmp unix:/tmp/none,server=on,wait=off\n")
            fake = root / "fake_qemu_ps.py"
            fake.write_text(
                "import sys\n"
                "if '--log' in sys.argv:\n"
                "    open(sys.argv[sys.argv.index('--log')+1],'w').write('no board\\n')\n"
                "elif '--value' in sys.argv:\n"
                "    print('native_legacy_stage = 4')\n"
                "    print('native_legacy_frame_count = 0')\n"
                "else:\n"
                "    print('1 run launchd')\n",
                encoding="utf-8",
            )
            with mock.patch.object(observe, "_send_qmp_quit", return_value=True):
                passed, evidence = observe.observe(
                    run_root,
                    fake,
                    output,
                    timeout_seconds=0.25,
                    sample_seconds=0.03,
                    screenshot_settle_seconds=0.04,
                    masks=(),
                    existing=set(),
                )
            self.assertFalse(passed)
            self.assertFalse(evidence["passed"])
            self.assertFalse(evidence["springboard_running"])


class ContractTests(unittest.TestCase):
    GOOD_WORKFLOW = f"""\
name: test
on: workflow_dispatch
jobs:
  boot:
    runs-on: xcode-27
    steps:
      - run: |
          # {contract.CORE_COMMIT}
          # {contract.QEMU_COMMIT}
          # {contract.UEFI_COMMIT}
          export UNIXNU_QEMU_ACCEL=tcg
          python3 unixnu_qemu_prepare.py
          python3 scripts/firmware/unixnu_qemu_observe.py
          python3 run-qemu.py --os-root --accel tcg
      - uses: actions/upload-artifact@v4
        with:
          path: boot/evidence/
"""

    def test_workflow_contract_accepts_xcode27_small_evidence_only(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "workflow.yml"
            path.write_text(self.GOOD_WORKFLOW, encoding="utf-8")
            result = contract.validate_workflow(path)
        self.assertEqual(result["status"], "passed")

    def test_workflow_contract_rejects_firmware_upload_and_linux(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "workflow.yml"
            bad = self.GOOD_WORKFLOW.replace("boot/evidence/", "out/image.dmg")
            bad = bad.replace("runs-on: xcode-27", "runs-on: ubuntu-latest")
            path.write_text(bad, encoding="utf-8")
            with self.assertRaises(ValueError) as caught:
                contract.validate_workflow(path)
        message = str(caught.exception)
        self.assertIn("non-xcode-27", message)
        self.assertIn(".dmg", message)

    def test_evidence_contract_binds_screenshot_and_kernel_log(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            shot = root / "proof-screen.png"
            log = root / "kernel.log"
            width = height = 32
            pixels = [(0, 0, 0)] * (width * height)
            palette = [(255, 255, 255), (255, 200, 0), (0, 220, 255), (255, 100, 180)]
            for y in range(2, 12):
                for x in range(2, 12):
                    pixels[y * width + x] = palette[(x + y) % len(palette)]
            shot.write_bytes(png_bytes(width, height, pixels))
            log.write_text("launchd started SpringBoard\n", encoding="utf-8")
            stats = observe.png_pixel_stats(shot)
            evidence = {
                "schema": 1,
                "scope": "xcode-27 standalone UniXNU-qemu TCG boot; not embedded iOS27 app proof",
                "passed": True,
                "springboard_running": True,
                "springboard_pid": 42,
                "max_native_legacy_stage": 10,
                "max_native_legacy_frame_count": 2,
                "last_processes": [{"pid": 42, "state": "run", "name": "SpringBoard"}],
                "screenshot": {
                    "file": "proof-screen.png",
                    "sha256": contract.sha256_file(shot),
                    **stats,
                },
                "kernel_log": {"file": "kernel.log", "sha256": contract.sha256_file(log)},
                "samples": [{}],
            }
            evidence_path = root / "boot-evidence.json"
            evidence_path.write_text(json.dumps(evidence), encoding="utf-8")
            result = contract.verify_evidence(evidence_path)
            self.assertEqual(result["status"], "passed")
            shot.write_bytes(b"tampered")
            with self.assertRaises(ValueError):
                contract.verify_evidence(evidence_path)

    def test_log_collection_sanitizes_and_ignores_binary_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source, output = root / "source", root / "output"
            source.mkdir()
            (source / "a.log").write_text(
                "seed 123 https://cdn.test/file?token=abc\n", encoding="utf-8"
            )
            (source / "binary.log").write_bytes(b"abc\0def")
            result = contract.collect_logs([source], output, masks=("123",))
            self.assertEqual([row["path"] for row in result["logs"]], ["a.log"])
            copied = (output / "a.log").read_text(encoding="utf-8")
            self.assertNotIn("123", copied)
            self.assertNotIn("token=abc", copied)
            self.assertFalse((output / "binary.log").exists())


if __name__ == "__main__":
    unittest.main()
