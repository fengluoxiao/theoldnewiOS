"""Final-link prerequisite selection for the embedded AArch64 dylib."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/aarch64_ios_embed.py"


def load_embed():
    spec = importlib.util.spec_from_file_location("aarch64_ios_embed", SCRIPT)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot import {SCRIPT}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class AArch64EmbedInputTests(unittest.TestCase):
    def setUp(self):
        self.embed = load_embed()

    def test_only_missing_relative_objects_and_archives_are_selected(self):
        with tempfile.TemporaryDirectory(prefix="oldnewios-embed-inputs-") as name:
            build = Path(name)
            (build / "libpresent.a").write_bytes(b"archive")
            (build / "libqmp.a.p").mkdir()
            (build / "libqmp.a.p/monitor.o").write_bytes(b"object")
            link = [
                "/Applications/Xcode.app/usr/bin/clang++",
                "-Wl,-exported_symbols_list,/tmp/exports",
                "-L/Applications/Xcode.app/lib",
                "libpresent.a",
                "libqmp.a.p/monitor.o",
                "libblock.a.p/block_core.o",
                "hw/arm/libltm-pvrtc.a",
                "-dynamiclib",
                "-o",
                "libAArch64System.dylib",
            ]
            self.assertEqual(
                self.embed.link_input_targets(build, link),
                ["hw/arm/libltm-pvrtc.a", "libblock.a.p/block_core.o"],
            )

    def test_otool_named_and_numeric_platforms_are_normalized(self):
        self.assertEqual(self.embed.parse_otool_platform("platform IOS\nminos 16.0\nsdk 27.0"), 2)
        self.assertEqual(self.embed.parse_otool_platform("platform IOSSIMULATOR"), 7)
        self.assertEqual(self.embed.parse_otool_platform("platform 2"), 2)
        self.assertIsNone(self.embed.parse_otool_platform("no build version"))

    def test_ensure_uses_one_ninja_invocation_and_verifies_results(self):
        with tempfile.TemporaryDirectory(prefix="oldnewios-embed-build-") as name:
            build = Path(name)
            link = ["libblock.a.p/block_core.o", "hw/arm/libltm-pvrtc.a"]
            calls = []
            original_run = self.embed.run

            def fake_run(args, cwd, capture=True):
                calls.append((list(args), Path(cwd)))
                for target in args[3:]:
                    output = build / target
                    output.parent.mkdir(parents=True, exist_ok=True)
                    output.write_bytes(b"built")
                return ""

            self.embed.run = fake_run
            try:
                with mock.patch.object(self.embed.shutil, "which", return_value="ninja"):
                    built = self.embed.ensure_link_inputs(build, link)
            finally:
                self.embed.run = original_run

            self.assertEqual(
                built, ["hw/arm/libltm-pvrtc.a", "libblock.a.p/block_core.o"]
            )
            self.assertEqual(len(calls), 1)
            args, cwd = calls[0]
            self.assertEqual(Path(args[0]).name, "ninja")
            self.assertEqual(args[1:3], ["-C", build])
            self.assertEqual(args[3:], built)
            self.assertEqual(cwd, build)

    def test_incomplete_ninja_result_is_an_error_not_a_partial_link(self):
        with tempfile.TemporaryDirectory(prefix="oldnewios-embed-build-") as name:
            build = Path(name)
            link = ["libblock.a.p/block_core.o"]
            original_run = self.embed.run
            self.embed.run = lambda *args, **kwargs: ""
            try:
                with mock.patch.object(self.embed.shutil, "which", return_value="ninja"):
                    with self.assertRaisesRegex(
                        RuntimeError, "did not produce final-link inputs"
                    ):
                        self.embed.ensure_link_inputs(build, link)
            finally:
                self.embed.run = original_run


if __name__ == "__main__":
    unittest.main()
