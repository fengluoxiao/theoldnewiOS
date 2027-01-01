from __future__ import annotations

import importlib.util
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/idroidmony_guest_kernel_build.py"
SPEC = importlib.util.spec_from_file_location("idroidmony_guest_kernel_build", SCRIPT)
assert SPEC and SPEC.loader
kernel = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(kernel)


def arm64_image(size: int = kernel.MIN_IMAGE_BYTES, *, magic: int = kernel.ARM64_IMAGE_MAGIC,
                header_size: int = kernel.MIN_IMAGE_BYTES) -> bytes:
    data = bytearray(size)
    struct.pack_into("<Q", data, 16, header_size)
    struct.pack_into("<I", data, 56, magic)
    return bytes(data)


class IdroidmonyGuestKernelBuildTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.base = Path(temporary.name)
        self.source = self.base / "source"
        (self.source / "ios/guest").mkdir(parents=True)
        self.patch_bytes = b"--- a/arch/arm64/Kconfig\n+++ b/arch/arm64/Kconfig\n"
        self.config_bytes = (
            b"CONFIG_BLK_DEV_INITRD=y\n"
            b"CONFIG_DEVTMPFS=y\n"
            b"CONFIG_NET=y\n"
            b"CONFIG_PCI=y\n"
            b"CONFIG_RD_GZIP=y\n"
            b"CONFIG_SERIAL_AMBA_PL011=y\n"
            b"CONFIG_UNIX=y\n"
            b"CONFIG_VIRTIO_BLK=y\n"
            b"CONFIG_VIRTIO_PCI=y\n"
            b"CONFIG_VIRTIO_CONSOLE=y\n"
            b"CONFIG_EROFS_FS=y\n"
            b"CONFIG_EXT4_FS=y\n"
            b"CONFIG_SECCOMP=y\n"
            b"CONFIG_SECCOMP_FILTER=y\n"
            b"CONFIG_USERFAULTFD=y\n"
            b"CONFIG_MEMFD_CREATE=y\n"
            b"CONFIG_NAMESPACES=y\n"
            b"CONFIG_COMPACTION=n\n"
        )
        self.slow_bytes = b"/* slow clock fixture */\n"

    def test_pins_match_iDroidmony_commit_and_linux_tarball(self) -> None:
        self.assertEqual(kernel.SOURCE_COMMIT, "62febf8785e284c35c9a34c37574fe19164ed7cd")
        self.assertEqual(kernel.KERNEL_VERSION, "6.12.123")
        self.assertEqual(
            kernel.KERNEL_SHA256,
            "392e4f76ff9c70efabf4dc6d35ed340934b8b8c58e1c02fe8e19c53d842d37d5",
        )
        self.assertEqual(kernel.KERNEL_URL,
                         "https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.123.tar.xz")
        self.assertEqual(kernel.PATCH_SHA256,
                         "e206d23afbb09a7a4de023edee2cfd40b03a267f027f97e9dc3dfe09335a926f")
        self.assertEqual(kernel.CONFIG_SHA256,
                         "92d17f40de568dd191747da11114cc076f1618ec168996ccf6a2025f14723a53")
        self.assertEqual(kernel.SLOW_SHA256,
                         "8f5ee03ef4509e0ab09010ca743eaca6645c3b159850d3a843ac9968ff2acd6a")

    def test_macos_host_build_supplies_libelf_elf_header_shim(self) -> None:
        shim = ROOT / "scripts/firmware/idroidmony-host-include/elf.h"
        byteswap = ROOT / "scripts/firmware/idroidmony-host-include/byteswap.h"
        workflow = (ROOT / ".github/workflows/firmware-public-package.yml").read_text(
            encoding="utf-8"
        )
        elf_text = shim.read_text(encoding="utf-8")
        self.assertIn("#include <libelf/libelf.h>\n", elf_text)
        self.assertIn("#define STT_SPARC_REGISTER 13\n", elf_text)
        self.assertIn("#define R_386_32 1\n", elf_text)
        self.assertIn("#define R_ARM_THM_JUMP19 51\n", elf_text)
        self.assertIn("#define R_MIPS_LO16 6\n", elf_text)
        self.assertIn("#define R_AARCH64_NONE 0\n", elf_text)
        self.assertIn("#define R_AARCH64_ABS64 257\n", elf_text)
        self.assertIn("#define R_AARCH64_PREL64 260\n", elf_text)
        self.assertIn("#define R_AARCH64_JUMP26 282\n", elf_text)
        self.assertIn("#define R_AARCH64_CALL26 283\n", elf_text)
        byteswap_text = byteswap.read_text(encoding="utf-8")
        self.assertIn("#define bswap_16(value) __builtin_bswap16", byteswap_text)
        self.assertIn("#define bswap_32(value) __builtin_bswap32", byteswap_text)
        self.assertIn("#define bswap_64(value) __builtin_bswap64", byteswap_text)
        self.assertIn("erofs-utils libelf", workflow)
        self.assertIn("idroidmony-host-include", workflow)
        self.assertIn("CPATH=", workflow)

    def test_macos_sorttable_compat_only_changes_expected_line_idempotently(self) -> None:
        tree = self.base / "linux"
        scripts = tree / "scripts"
        scripts.mkdir(parents=True)
        makefile = scripts / "Makefile"
        makefile.write_text(
            "# host tools\n"
            f"{kernel.SORTTABLE_FLAGS_LINE}\n"
            "HOSTLDLIBS_sorttable = -lpthread\n",
            encoding="utf-8",
        )
        kernel.install_macos_sorttable_compat(tree)
        once = makefile.read_text(encoding="utf-8")
        kernel.install_macos_sorttable_compat(tree)
        self.assertEqual(makefile.read_text(encoding="utf-8"), once)
        self.assertEqual(
            once,
            "# host tools\n"
            f"{kernel.SORTTABLE_FLAGS_LINE} {kernel.SORTTABLE_COMPAT_FLAG}\n"
            "HOSTLDLIBS_sorttable = -lpthread\n",
        )

    def test_macos_sorttable_compat_rejects_unexpected_makefile(self) -> None:
        tree = self.base / "bad-linux"
        scripts = tree / "scripts"
        scripts.mkdir(parents=True)
        makefile = scripts / "Makefile"
        makefile.write_text("hostprogs-always-y += sorttable\n", encoding="utf-8")
        with self.assertRaisesRegex(kernel.BuildError, "no unique sorttable"):
            kernel.install_macos_sorttable_compat(tree)
        makefile.write_text(
            f"{kernel.SORTTABLE_FLAGS_LINE} -DMCOUNT_SORT_ENABLED\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(kernel.BuildError, "unexpected sorttable"):
            kernel.install_macos_sorttable_compat(tree)

    def test_macos_modpost_uuid_compat_is_exact_and_idempotent(self) -> None:
        tree = self.base / "linux-modpost"
        source = tree / kernel.MODPOST_FILE2ALIAS
        source.parent.mkdir(parents=True)
        original = (
            "#include \"modpost.h\"\n"
            f"{kernel.MODPOST_UUID_TYPEDEF}\n"
            f"{kernel.MODPOST_DEVICETABLE_INCLUDE}\n"
            "static int tee(void) { return uuid->b[0]; }\n"
        )
        source.write_text(original, encoding="utf-8")
        kernel.install_macos_modpost_compat(tree)
        once = source.read_text(encoding="utf-8")
        kernel.install_macos_modpost_compat(tree)
        self.assertEqual(source.read_text(encoding="utf-8"), once)
        self.assertIn(
            kernel.MODPOST_UUID_RENAMED_TYPEDEF,
            once,
        )
        self.assertIn(
            f"{kernel.MODPOST_UUID_MACRO}{kernel.MODPOST_DEVICETABLE_INCLUDE}\n"
            f"{kernel.MODPOST_UUID_UNDEF}",
            once,
        )

    def test_macos_modpost_uuid_compat_rejects_unexpected_source(self) -> None:
        tree = self.base / "bad-modpost"
        source = tree / kernel.MODPOST_FILE2ALIAS
        source.parent.mkdir(parents=True)
        source.write_text("static int unrelated(void) { return 0; }\n", encoding="utf-8")
        with self.assertRaisesRegex(kernel.BuildError, "no unique Darwin uuid_t"):
            kernel.install_macos_modpost_compat(tree)

    def test_prepare_source_tree_installs_macos_compat_before_stamp(self) -> None:
        for relative, data in {
            kernel.PATCH_RELATIVE: self.patch_bytes,
            kernel.CONFIG_RELATIVE: self.config_bytes,
            kernel.SLOW_RELATIVE: self.slow_bytes,
        }.items():
            (self.source / relative).write_bytes(data)
        archive = self.base / kernel.KERNEL_TARBALL
        archive.write_bytes(b"fixture")
        tree = self.base / f"linux-{kernel.KERNEL_VERSION}"
        stamp = {"schema": 2, "fixture": True}

        def fake_extract(_archive: Path, destination: Path) -> None:
            scripts = destination / "scripts"
            scripts.mkdir(parents=True)
            (scripts / "Makefile").write_text(
                f"{kernel.SORTTABLE_FLAGS_LINE}\n", encoding="utf-8"
            )
            mod_source = destination / kernel.MODPOST_FILE2ALIAS
            mod_source.parent.mkdir(parents=True)
            mod_source.write_text(
                f"{kernel.MODPOST_UUID_TYPEDEF}\n"
                f"{kernel.MODPOST_DEVICETABLE_INCLUDE}\n",
                encoding="utf-8",
            )

        with patch.object(kernel, "extract_tarball", side_effect=fake_extract), \
                patch.object(kernel, "apply_kernel_patch"), \
                patch.object(kernel, "prepare_fragment", return_value=b"fragment\n"), \
                patch.object(kernel, "install_slow_clock"):
            prepared = kernel.prepare_source_tree(tree, self.source, archive, stamp)
        self.assertEqual(prepared, tree)
        self.assertEqual((tree / "fragment").read_bytes(), b"fragment\n")
        self.assertIn(
            f"{kernel.SORTTABLE_FLAGS_LINE} {kernel.SORTTABLE_COMPAT_FLAG}",
            (tree / "scripts/Makefile").read_text(encoding="utf-8"),
        )
        self.assertIn(
            kernel.MODPOST_UUID_MACRO,
            (tree / kernel.MODPOST_FILE2ALIAS).read_text(encoding="utf-8"),
        )
        self.assertEqual(
            json.loads((tree / kernel.STAMP_NAME).read_text(encoding="utf-8")), stamp
        )

    def test_cached_tarball_checksum_is_verified_before_use(self) -> None:
        archive = self.base / kernel.KERNEL_TARBALL
        archive.write_bytes(b"not the pinned kernel")
        with self.assertRaisesRegex(kernel.BuildError, "SHA-256 mismatch"):
            kernel.ensure_tarball(archive)

    def test_download_is_atomic_and_rejects_wrong_checksum(self) -> None:
        archive = self.base / "download" / kernel.KERNEL_TARBALL
        good = b"fixture kernel tarball"
        with patch.object(kernel, "KERNEL_SHA256", kernel.sha256_bytes(good)):
            self.assertEqual(
                kernel.ensure_tarball(archive, opener=lambda *a, **k: io.BytesIO(good), attempts=1),
                kernel.sha256_bytes(good),
            )
        self.assertEqual(archive.read_bytes(), good)
        self.assertFalse(archive.with_name(f"{archive.name}.partial").exists())

        bad = self.base / "bad" / kernel.KERNEL_TARBALL
        with self.assertRaisesRegex(kernel.BuildError, "SHA-256 mismatch"):
            kernel.ensure_tarball(bad, opener=lambda *a, **k: io.BytesIO(b"wrong"), attempts=1)
        self.assertFalse(bad.exists())

    def test_patch_targets_must_be_exact_and_relative(self) -> None:
        self.assertEqual(kernel.patch_targets(self.patch_bytes), {"arch/arm64/Kconfig"})
        with self.assertRaisesRegex(kernel.BuildError, "unsafe path"):
            kernel.patch_targets(b"--- a/../escape\n+++ b/../escape\n")
        with patch.object(kernel, "PATCH_SHA256", kernel.sha256_bytes(self.patch_bytes)):
            with self.assertRaisesRegex(kernel.BuildError, "targets changed"):
                kernel.validate_patch(self.patch_bytes)

    def test_source_validation_checks_commit_and_pinned_files(self) -> None:
        files = {
            kernel.PATCH_RELATIVE: self.patch_bytes,
            kernel.CONFIG_RELATIVE: self.config_bytes,
            kernel.SLOW_RELATIVE: self.slow_bytes,
        }
        for relative, data in files.items():
            (self.source / relative).write_bytes(data)
        with patch.object(kernel, "git_output", side_effect=[kernel.SOURCE_COMMIT, ""]), \
                patch.object(kernel, "PATCH_SHA256", kernel.sha256_bytes(self.patch_bytes)), \
                patch.object(kernel, "CONFIG_SHA256", kernel.sha256_bytes(self.config_bytes)), \
                patch.object(kernel, "SLOW_SHA256", kernel.sha256_bytes(self.slow_bytes)):
            report = kernel.verify_source(self.source)
        self.assertEqual(report["commit"], kernel.SOURCE_COMMIT)
        with patch.object(kernel, "git_output", return_value="0" * 40):
            with self.assertRaisesRegex(kernel.BuildError, "must be at"):
                kernel.verify_source(self.source)

    def test_source_hashes_and_patch_input_are_canonical_lf(self) -> None:
        files = {
            kernel.PATCH_RELATIVE: self.patch_bytes.replace(b"\n", b"\r\n"),
            kernel.CONFIG_RELATIVE: self.config_bytes.replace(b"\n", b"\r\n"),
            kernel.SLOW_RELATIVE: self.slow_bytes.replace(b"\n", b"\r\n"),
        }
        for relative, data in files.items():
            (self.source / relative).write_bytes(data)
        with patch.object(kernel, "git_output", side_effect=[kernel.SOURCE_COMMIT, ""]), \
                patch.object(kernel, "PATCH_SHA256", kernel.sha256_bytes(self.patch_bytes)), \
                patch.object(kernel, "CONFIG_SHA256", kernel.sha256_bytes(self.config_bytes)), \
                patch.object(kernel, "SLOW_SHA256", kernel.sha256_bytes(self.slow_bytes)):
            report = kernel.verify_source(self.source)
            self.assertEqual(
                kernel.prepare_fragment(files[kernel.CONFIG_RELATIVE]),
                self.config_bytes + b"CONFIG_CROSS_MEMORY_ATTACH=y\n",
            )
        self.assertEqual(
            report["files"][kernel.PATCH_RELATIVE.as_posix()],
            kernel.sha256_bytes(self.patch_bytes),
        )

    def test_fragment_forces_cross_memory_attach_once_after_fragment(self) -> None:
        config = (
            b"CONFIG_BLK_DEV_INITRD=y\n"
            b"CONFIG_DEVTMPFS=y\n"
            b"CONFIG_NET=y\n"
            b"CONFIG_PCI=y\n"
            b"CONFIG_RD_GZIP=y\n"
            b"CONFIG_SERIAL_AMBA_PL011=y\n"
            b"CONFIG_UNIX=y\n"
            b"CONFIG_VIRTIO_BLK=y\n"
            b"CONFIG_VIRTIO_PCI=y\n"
            b"CONFIG_VIRTIO_CONSOLE=y\n"
            b"CONFIG_EROFS_FS=y\n"
            b"CONFIG_EXT4_FS=y\n"
            b"CONFIG_SECCOMP=y\n"
            b"CONFIG_SECCOMP_FILTER=y\n"
            b"CONFIG_USERFAULTFD=y\n"
            b"CONFIG_MEMFD_CREATE=y\n"
            b"CONFIG_NAMESPACES=y\n"
            b"CONFIG_CROSS_MEMORY_ATTACH=n\n"
        )
        with patch.object(kernel, "CONFIG_SHA256", kernel.sha256_bytes(config)):
            fragment = kernel.prepare_fragment(config)
        self.assertEqual(fragment.count(b"CONFIG_CROSS_MEMORY_ATTACH="), 1)
        self.assertTrue(fragment.endswith(b"CONFIG_CROSS_MEMORY_ATTACH=y\n"))

    def test_effective_config_requires_idroid_prerequisites(self) -> None:
        config = (
            self.config_bytes.replace(b"CONFIG_COMPACTION=n\n", b"") +
            b"CONFIG_CROSS_MEMORY_ATTACH=y\n# CONFIG_COMPACTION is not set\n"
        )
        fragment = self.config_bytes + b"CONFIG_CROSS_MEMORY_ATTACH=y\n"
        required = kernel.validate_effective_config(config, fragment)
        self.assertEqual(required["CONFIG_CROSS_MEMORY_ATTACH"], "y")
        self.assertEqual(required["CONFIG_MEMFD_CREATE"], "y")
        kernel.validate_effective_config(
            config + b"CONFIG_VT=y\n",
            fragment + b"CONFIG_VT=n\n",
        )
        with self.assertRaisesRegex(kernel.BuildError, "unexpectedly enabled CONFIG_VT"):
            kernel.validate_effective_config(
                config + b"CONFIG_VT=y\n",
                fragment + b"# CONFIG_VT is not set\n",
            )
        with self.assertRaisesRegex(kernel.BuildError, "missing required"):
            kernel.validate_effective_config(
                config.replace(b"CONFIG_CROSS_MEMORY_ATTACH=y\n", b""), fragment
            )

    def test_slow_clock_edits_makefile_and_sched_clock_idempotently(self) -> None:
        time_dir = self.base / "linux/kernel/time"
        time_dir.mkdir(parents=True)
        (time_dir / "Makefile").write_text("obj-y += time.o", encoding="utf-8")
        (time_dir / "sched_clock.c").write_text(
            "void __init\nsched_clock_register(u64 (*read)(void))\n", encoding="utf-8"
        )
        with patch.object(kernel, "SLOW_SHA256", kernel.sha256_bytes(self.slow_bytes)):
            kernel.install_slow_clock(self.base / "linux", self.slow_bytes)
            kernel.install_slow_clock(self.base / "linux", self.slow_bytes)
        self.assertEqual((time_dir / "slow.c").read_bytes(), self.slow_bytes)
        self.assertEqual(
            (time_dir / "Makefile").read_text(encoding="utf-8").count("obj-y += slow.o"), 1
        )
        self.assertIn(
            "void\nsched_clock_register", (time_dir / "sched_clock.c").read_text(encoding="utf-8")
        )

    def test_patch_command_is_dry_run_then_applied(self) -> None:
        tree = self.base / "linux"
        tree.mkdir()
        (tree / "arch/arm64/include/asm").mkdir(parents=True)
        (tree / "arch/arm64/mm").mkdir(parents=True)
        (tree / "arch/arm64/include/asm/tlbflush.h").write_bytes(b"__tlb_only_here")
        (tree / "arch/arm64/mm/context.c").write_bytes(b"tlb_keeps")
        calls: list[tuple[list[str], bytes | None]] = []
        def fake_run(argv, **kwargs):
            calls.append(([str(part) for part in argv], kwargs.get("input_data")))
            return b""
        with patch.object(kernel, "validate_patch", return_value={"arch/arm64/Kconfig"}), \
                patch.object(kernel, "run_command", side_effect=fake_run):
            kernel.apply_kernel_patch(tree, self.patch_bytes)
        self.assertEqual([call[0] for call in calls], [
            ["patch", "-s", "-p1", "-d", str(tree), "--dry-run"],
            ["patch", "-s", "-p1", "-d", str(tree)],
        ])
        self.assertTrue(all(call[1] == self.patch_bytes for call in calls))

    def test_build_commands_and_environment_are_pinned(self) -> None:
        self.assertEqual(kernel.config_command(), ["make", "-s", "allnoconfig"])
        self.assertEqual(kernel.image_command(), ["make", "-s", "-j8", "Image"])
        self.assertEqual(kernel.config_command("gmake"), ["gmake", "-s", "allnoconfig"])
        self.assertEqual(
            kernel.image_command(make="gmake"),
            ["gmake", "-s", "-j8", "Image"],
        )
        environment = kernel.build_environment()
        self.assertEqual(environment["ARCH"], "arm64")
        self.assertEqual(environment["LLVM"], "1")
        self.assertEqual(environment["KBUILD_BUILD_USER"], "droidmony")
        self.assertEqual(environment["KBUILD_BUILD_HOST"], "github")
        self.assertEqual(environment["KBUILD_BUILD_TIMESTAMP"], "@0")
        with self.assertRaisesRegex(kernel.BuildError, "between 1 and 256"):
            kernel.image_command(0)
        with self.assertRaisesRegex(kernel.BuildError, "must not be empty"):
            kernel.config_command("")
        with self.assertRaisesRegex(kernel.BuildError, "must not be empty"):
            kernel.image_command(make="")

    def test_arm64_image_magic_and_size_validation(self) -> None:
        report = kernel.validate_arm64_image(arm64_image())
        self.assertEqual(report["magic"], "0x644d5241")
        self.assertEqual(report["size_bytes"], kernel.MIN_IMAGE_BYTES)
        with self.assertRaisesRegex(kernel.BuildError, "wrong arm64 magic"):
            kernel.validate_arm64_image(arm64_image(magic=0))
        with self.assertRaisesRegex(kernel.BuildError, "shorter than"):
            kernel.validate_arm64_image(b"short")
        with self.assertRaisesRegex(kernel.BuildError, "outside the accepted bounds"):
            kernel.validate_arm64_image(b"\0" * (kernel.MIN_IMAGE_BYTES - 1))

    def test_host_must_be_macos(self) -> None:
        self.assertEqual(kernel.ensure_macos("Darwin"), "macOS")
        with self.assertRaisesRegex(kernel.BuildError, "macOS/Xcode"):
            kernel.ensure_macos("Linux")

    def test_build_orchestrates_config_and_image_and_writes_deterministic_receipt(self) -> None:
        source = self.base / "fixture-source"
        source.mkdir()
        work = self.base / "work"
        work.mkdir()
        archive = work / kernel.KERNEL_TARBALL
        archive.write_bytes(b"cached fixture tarball")
        fragment = (
            self.config_bytes + b"CONFIG_CROSS_MEMORY_ATTACH=y\n"
        )
        effective = (
            fragment.replace(b"CONFIG_COMPACTION=n\n", b"") +
            b"# CONFIG_COMPACTION is not set\n"
        )
        calls: list[tuple[list[str], dict[str, str] | None]] = []

        def prepare(tree: Path, _source: Path, _archive: Path, _stamp: dict) -> Path:
            tree.mkdir(parents=True, exist_ok=True)
            (tree / "fragment").write_bytes(fragment)
            (tree / ".config").write_bytes(effective)
            (tree / "arch/arm64/boot").mkdir(parents=True, exist_ok=True)
            (tree / "arch/arm64/boot/Image").write_bytes(arm64_image())
            return tree

        def fake_run(argv, **kwargs):
            calls.append(([str(part) for part in argv], kwargs.get("env")))
            return b""

        source_info = {
            "commit": kernel.SOURCE_COMMIT,
            "files": {
                kernel.PATCH_RELATIVE.as_posix(): kernel.PATCH_SHA256,
                kernel.CONFIG_RELATIVE.as_posix(): kernel.CONFIG_SHA256,
                kernel.SLOW_RELATIVE.as_posix(): kernel.SLOW_SHA256,
            },
        }
        reports = []
        for index in range(2):
            output = self.base / f"output-{index}" / "Image"
            receipt = self.base / f"receipt-{index}.json"
            with patch.object(kernel, "verify_source", return_value=source_info), \
                    patch.object(kernel, "ensure_tarball", return_value=kernel.KERNEL_SHA256), \
                    patch.object(kernel, "prepare_source_tree", side_effect=prepare), \
                    patch.object(kernel, "run_command", side_effect=fake_run):
                reports.append(kernel.build(
                    source, work, output, receipt, platform_name="Darwin"
                ))
            self.assertEqual(json.loads(receipt.read_text(encoding="utf-8")), reports[-1])

        self.assertEqual(reports[0], reports[1])
        self.assertEqual([call[0] for call in calls], [
            ["make", "-s", "allnoconfig"],
            ["make", "-s", "-j8", "Image"],
            ["make", "-s", "allnoconfig"],
            ["make", "-s", "-j8", "Image"],
        ])
        self.assertEqual(calls[0][1]["ARCH"], "arm64")
        self.assertEqual(calls[0][1]["LLVM"], "1")
        self.assertIn("KCONFIG_ALLCONFIG", calls[0][1])
        self.assertNotIn("KCONFIG_ALLCONFIG", calls[1][1])
        report = reports[0]
        self.assertEqual(report["build"]["runner"], "xcode-27")
        self.assertEqual(report["build"]["arch"], "arm64")
        self.assertEqual(report["build"]["llvm"], "1")
        self.assertEqual(
            report["macos_host_tool_compat"]["makefile_entry"],
            f"{kernel.SORTTABLE_FLAGS_LINE} {kernel.SORTTABLE_COMPAT_FLAG}",
        )
        self.assertEqual(
            report["macos_host_tool_compat"]["modpost_source"],
            kernel.MODPOST_FILE2ALIAS,
        )
        self.assertEqual(report["image"]["magic"], "0x644d5241")
        self.assertTrue(report["kernel_built"])
        self.assertFalse(report["guest_executed"])
        self.assertFalse(report["guest_execution_proven"])
        self.assertNotIn("built_at", report)
        self.assertNotIn("generated_at", report)


if __name__ == "__main__":
    unittest.main()
