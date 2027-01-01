from __future__ import annotations

from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import plistlib
import struct
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/idroidmony_engine_build.py"
SPEC = importlib.util.spec_from_file_location("idroidmony_engine_build", SCRIPT)
assert SPEC and SPEC.loader
engine = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(engine)


def macho_bytes(
    *,
    exports: tuple[str, ...] = engine.REQUIRED_EXPORTS,
    cpu: int = engine.CPU_TYPE_ARM64,
    filetype: int = engine.MH_DYLIB,
    platform_id: int = engine.PLATFORM_IOS,
    minimum: int = engine.MINIMUM_IOS_MAJOR << 16,
    sdk: int = engine.SDK_MAJOR << 16,
    install_name: str = engine.INSTALL_NAME,
) -> bytes:
    install = install_name.encode("ascii") + b"\0"
    install_size = (24 + len(install) + 7) & ~7
    install_command = (
        struct.pack("<6I", engine.LC_ID_DYLIB, install_size, 24, 0, 0x10000, 0x10000)
        + install
        + b"\0" * (install_size - 24 - len(install))
    )
    build_command = struct.pack(
        "<6I", engine.LC_BUILD_VERSION, 24, platform_id, minimum, sdk, 0
    )
    symtab_command_size = 24
    command_size = len(build_command) + len(install_command) + symtab_command_size
    symbols_offset = (32 + command_size + 7) & ~7
    string_table = bytearray(b"\0")
    symbols = bytearray()
    for name in exports:
        name_offset = len(string_table)
        string_table.extend(name.encode("utf-8") + b"\0")
        symbols.extend(struct.pack("<IBBHQ", name_offset, 0x0F, 1, 0, 0))
    string_offset = symbols_offset + len(symbols)
    symtab_command = struct.pack(
        "<6I",
        engine.LC_SYMTAB,
        symtab_command_size,
        symbols_offset,
        len(exports),
        string_offset,
        len(string_table),
    )
    header = struct.pack(
        "<8I", 0xFEEDFACF, cpu, 0, filetype, 3, command_size, 0, 0
    )
    data = bytearray(header + build_command + install_command + symtab_command)
    data.extend(b"\0" * (symbols_offset - len(data)))
    data.extend(symbols)
    data.extend(string_table)
    return bytes(data)


def write_framework(
    parent: Path,
    *,
    binary: bytes | None = None,
    info_overrides: dict | None = None,
) -> Path:
    framework = parent / engine.FRAMEWORK_NAME
    framework.mkdir(parents=True)
    (framework / engine.EXECUTABLE_NAME).write_bytes(
        macho_bytes() if binary is None else binary
    )
    info = {
        "CFBundleExecutable": engine.EXECUTABLE_NAME,
        "CFBundleIdentifier": engine.BUNDLE_IDENTIFIER,
        "CFBundleName": engine.EXECUTABLE_NAME,
        "CFBundlePackageType": "FMWK",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "MinimumOSVersion": f"{engine.MINIMUM_IOS_MAJOR}.0",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
    }
    if info_overrides:
        info.update(info_overrides)
    (framework / "Info.plist").write_bytes(plistlib.dumps(info))
    return framework


class IdroidmonyEngineBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)

    def test_pins_match_iDroidmony_and_upstream_revisions(self) -> None:
        self.assertEqual(
            engine.SOURCE_COMMIT, "62febf8785e284c35c9a34c37574fe19164ed7cd"
        )
        self.assertEqual(
            engine.ENGINE_TREE_GIT_SHA1,
            "8696256a6d764024f93af6ef9f8ec7d9cf37f331",
        )
        self.assertEqual(
            engine.WINDOWSIOS_COMMIT,
            "0071d6975287fd720b9046dfd3bd80b6f2aa765e",
        )
        self.assertEqual(
            engine.VIRGLRENDERER_COMMIT,
            "dd0652b13e589c4c124ea79123a3adcd85173f4f",
        )
        self.assertEqual(
            engine.ENGINE_FILE_SHA256["ios/engine/engine.sh"],
            "27bd1639ee3bd1837958e237f77853daf3b775106fa327faf4f4d72c109387eb",
        )
        self.assertEqual(
            engine.REQUIRED_EXPORTS,
            (
                "_dm_create",
                "_dm_run",
                "_dm_stop",
                "_dm_hold",
                "_dm_heat",
                "_dm_shown",
                "_dm_shared",
                "_dm_jit",
                "_dm_apart",
            ),
        )
        self.assertEqual(
            engine.verify_local_patch(),
            "d512a110b748536be9cc7ae39d7fb9ce3f372a9d2bbc0d7c156a4a0b11f5b94a",
        )

    def test_source_validation_accepts_crlf_checkout_with_lf_pins(self) -> None:
        source = self.base / "source"
        for relative in engine.ENGINE_FILE_SHA256:
            path = source / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"pinned fixture\r\n")
        script = source / engine.ENGINE_SCRIPT_RELATIVE
        script.write_bytes(
            b"pinned fixture\r\n"
            + engine.WINDOWSIOS_COMMIT.encode("ascii")
            + b"\r\n"
            + engine.VIRGLRENDERER_COMMIT.encode("ascii")
            + b"\r\n"
        )
        hashes = {
            relative: engine.sha256_lf(source / relative)
            for relative in engine.ENGINE_FILE_SHA256
        }
        with patch.object(
            engine,
            "git_output",
            side_effect=[
                engine.SOURCE_COMMIT,
                engine.ENGINE_TREE_GIT_SHA1,
                "",
            ],
        ), patch.object(engine, "ENGINE_FILE_SHA256", hashes):
            report = engine.verify_source(source)
        self.assertEqual(report["commit"], engine.SOURCE_COMMIT)
        self.assertEqual(report["engine_tree_git_sha1"], engine.ENGINE_TREE_GIT_SHA1)
        self.assertEqual(report["windowsios_commit"], engine.WINDOWSIOS_COMMIT)
        self.assertEqual(report["virglrenderer_commit"], engine.VIRGLRENDERER_COMMIT)

    def test_source_validation_rejects_dirty_or_mismatched_checkout(self) -> None:
        source = self.base / "source"
        source.mkdir()
        with patch.object(
            engine,
            "git_output",
            side_effect=[engine.SOURCE_COMMIT, "0" * 40],
        ):
            with self.assertRaisesRegex(engine.BuildError, "ios/engine tree changed"):
                engine.verify_source(source)
        with patch.object(
            engine,
            "git_output",
            side_effect=[
                engine.SOURCE_COMMIT,
                engine.ENGINE_TREE_GIT_SHA1,
                "?? ios/engine/rogue.h",
            ],
        ):
            with self.assertRaisesRegex(engine.BuildError, "tracked or untracked"):
                engine.verify_source(source)
        with patch.object(engine, "git_output", return_value="1" * 40):
            with self.assertRaisesRegex(engine.BuildError, "must be at"):
                engine.verify_source(source)

    def test_host_requires_darwin_arm64(self) -> None:
        self.assertEqual(
            engine.ensure_macos_arm64("Darwin", "arm64"), "macOS-arm64"
        )
        with self.assertRaisesRegex(engine.BuildError, "macOS"):
            engine.ensure_macos_arm64("Linux", "arm64")
        with self.assertRaisesRegex(engine.BuildError, "arm64 Mac"):
            engine.ensure_macos_arm64("Darwin", "x86_64")

    def test_xcode_validation_requires_major_27_toolchain_and_sdk(self) -> None:
        with patch.object(
            engine,
            "run_command",
            side_effect=[
                b"Xcode 27.1\nBuild version 27A123\n",
                b"27.2\n",
            ],
        ):
            self.assertEqual(
                engine.validate_xcode27(),
                {"xcode": "27.1", "iphoneos_sdk": "27.2"},
            )
        with patch.object(
            engine, "run_command", return_value=b"Xcode 26.4\nBuild version 26E1\n"
        ):
            with self.assertRaisesRegex(engine.BuildError, "Xcode 27"):
                engine.validate_xcode27()
        with patch.object(
            engine,
            "run_command",
            side_effect=[b"Xcode 27.1\n", b"26.4\n"],
        ):
            with self.assertRaisesRegex(engine.BuildError, "iPhoneOS 27 SDK"):
                engine.validate_xcode27()

    def test_macho_validation_checks_platform_sdk_install_name_and_exports(self) -> None:
        report = engine.inspect_macho(macho_bytes())
        self.assertEqual(report["architecture"], "arm64")
        self.assertEqual(report["filetype"], "MH_DYLIB")
        self.assertEqual(report["platform"], 2)
        self.assertEqual(report["minimum_ios"], "16.0")
        self.assertEqual(report["sdk"], "27.0")
        self.assertEqual(report["install_name"], engine.INSTALL_NAME)
        self.assertEqual(report["exports"], list(engine.REQUIRED_EXPORTS))

        with self.assertRaisesRegex(ValueError, "missing exports"):
            engine.inspect_macho(
                macho_bytes(exports=tuple(x for x in engine.REQUIRED_EXPORTS if x != "_dm_apart"))
            )
        with self.assertRaisesRegex(ValueError, "iOS device platform"):
            engine.inspect_macho(macho_bytes(platform_id=1))
        with self.assertRaisesRegex(ValueError, "iOS 16.0"):
            engine.inspect_macho(macho_bytes(minimum=15 << 16))
        with self.assertRaisesRegex(ValueError, "iOS 27 SDK"):
            engine.inspect_macho(macho_bytes(sdk=26 << 16))
        with self.assertRaisesRegex(ValueError, "install name"):
            engine.inspect_macho(macho_bytes(install_name="@rpath/wrong/machine"))
        with self.assertRaisesRegex(ValueError, "arm64 CPU"):
            engine.inspect_macho(macho_bytes(cpu=0x01000007))
        with self.assertRaisesRegex(ValueError, "MH_DYLIB"):
            engine.inspect_macho(macho_bytes(filetype=2))

    def test_framework_validation_requires_exact_bundle_and_plist_contract(self) -> None:
        framework = write_framework(self.base)
        report = engine.validate_framework(framework)
        self.assertEqual(report["framework_name"], engine.FRAMEWORK_NAME)
        self.assertEqual(report["macho"]["exports"], list(engine.REQUIRED_EXPORTS))
        self.assertEqual(
            report["info"]["bundle_identifier"], engine.BUNDLE_IDENTIFIER
        )
        self.assertEqual(
            {entry["path"] for entry in report["files"]},
            {engine.EXECUTABLE_NAME, "Info.plist"},
        )

        extra = write_framework(
            self.base / "extra", info_overrides={"MinimumOSVersion": "15.0"}
        )
        with self.assertRaisesRegex(engine.BuildError, "Info.plist has invalid fields"):
            engine.validate_framework(extra)
        extra_info = write_framework(self.base / "extra-file")
        (extra_info / "README").write_text("unexpected", encoding="utf-8")
        with self.assertRaisesRegex(engine.BuildError, "must contain exactly"):
            engine.validate_framework(extra_info)

    def test_publish_framework_copies_valid_bundle_and_refuses_overwrite(self) -> None:
        source = write_framework(self.base / "source")
        destination = self.base / "published" / engine.FRAMEWORK_NAME
        engine.publish_framework(source, destination)
        self.assertEqual(
            engine.validate_framework(destination)["binary_sha256"],
            engine.validate_framework(source)["binary_sha256"],
        )
        with self.assertRaisesRegex(engine.BuildError, "already exists"):
            engine.publish_framework(source, destination)

    def test_patched_source_uses_isolated_worktree_and_reviewed_patch(self) -> None:
        source = self.base / "source"
        source.mkdir()
        work = self.base / "work"
        work.mkdir()
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            rendered = [str(part) for part in argv]
            calls.append(rendered)
            if "add" in rendered:
                destination = Path(rendered[rendered.index("--detach") + 1])
                destination.mkdir()
            if "diff" in rendered and "--name-only" in rendered:
                return b"ios/engine/apple.c\n"
            return b""

        with patch.object(engine, "run_command", side_effect=fake_run):
            with engine.patched_source(source, work) as (
                    patched, build_work, patch_sha):
                self.assertEqual(patched, work / "source")
                self.assertEqual(build_work, work / "build")
                self.assertEqual(patch_sha, engine.LOCAL_PATCH_SHA256)

        self.assertIn("worktree", calls[0])
        self.assertIn("apply", calls[1])
        self.assertIn("--check", calls[1])
        self.assertIn("apply", calls[2])
        self.assertIn("remove", calls[-1])

    def test_build_orchestration_writes_deterministic_receipt(self) -> None:
        source = self.base / "fixture-source"
        source.mkdir()
        source_info = {
            "commit": engine.SOURCE_COMMIT,
            "engine_tree_git_sha1": engine.ENGINE_TREE_GIT_SHA1,
            "files": dict(engine.ENGINE_FILE_SHA256),
            "windowsios_commit": engine.WINDOWSIOS_COMMIT,
            "virglrenderer_commit": engine.VIRGLRENDERER_COMMIT,
        }
        calls: list[list[str]] = []

        def fake_run(argv, **kwargs):
            rendered = [str(part) for part in argv]
            calls.append(rendered)
            if rendered[:1] == ["sh"]:
                work = Path(rendered[2])
                write_framework(work)
            return b""

        @contextmanager
        def fake_patched_source(source_arg, work_arg):
            yield source_arg, work_arg / "build", engine.LOCAL_PATCH_SHA256

        reports = []
        for index in range(2):
            work = self.base / f"work-{index}"
            output = self.base / f"out-{index}" / engine.FRAMEWORK_NAME
            receipt = self.base / f"receipt-{index}.json"
            with patch.object(engine, "verify_source", return_value=source_info), \
                    patch.object(
                        engine,
                        "validate_xcode27",
                        return_value={"xcode": "27.1", "iphoneos_sdk": "27.2"},
                    ), \
                    patch.object(
                        engine,
                        "patched_source",
                        side_effect=fake_patched_source,
                    ), \
                    patch.object(engine, "run_command", side_effect=fake_run):
                reports.append(
                    engine.build(
                        source,
                        work,
                        output,
                        receipt,
                        platform_name="Darwin",
                        machine="arm64",
                    )
                )
            self.assertEqual(
                json.loads(receipt.read_text(encoding="utf-8")), reports[-1]
            )

        self.assertEqual(reports[0], reports[1])
        self.assertEqual(len(calls), 2)
        self.assertEqual(
            calls[0][0:2],
            ["sh", str(source.resolve() / engine.ENGINE_SCRIPT_RELATIVE)],
        )
        self.assertEqual(calls[0][3], "ios")
        self.assertEqual(reports[0]["build"]["runner"], "xcode-27")
        self.assertEqual(
            reports[0]["local_patch"]["sha256"],
            engine.LOCAL_PATCH_SHA256,
        )
        self.assertEqual(reports[0]["framework"]["macho"]["sdk"], "27.0")
        self.assertTrue(reports[0]["framework_built"])
        self.assertFalse(reports[0]["guest_executed"])
        self.assertFalse(reports[0]["guest_execution_proven"])
        self.assertFalse(reports[0]["ios_userspace_booted"])
        self.assertNotIn("built_at", reports[0])
        self.assertNotIn("generated_at", reports[0])

    def test_build_requires_empty_work_directory(self) -> None:
        source = self.base / "source"
        source.mkdir()
        work = self.base / "work"
        work.mkdir()
        (work / "stale").write_text("stale", encoding="utf-8")
        with patch.object(
            engine,
            "verify_source",
            return_value={"commit": engine.SOURCE_COMMIT},
        ), patch.object(
            engine,
            "validate_xcode27",
            return_value={"xcode": "27.1", "iphoneos_sdk": "27.2"},
        ):
            with self.assertRaisesRegex(engine.BuildError, "must be empty"):
                engine.build(
                    source,
                    work,
                    self.base / "out" / engine.FRAMEWORK_NAME,
                    self.base / "receipt.json",
                    platform_name="Darwin",
                    machine="arm64",
                )


if __name__ == "__main__":
    unittest.main()
