from __future__ import annotations

from hashlib import sha256
import importlib.util
import json
from pathlib import Path
import plistlib
import re
import struct
import tempfile
import unittest
from unittest.mock import patch


SCRIPT = Path(__file__).resolve().parents[1] / "scripts/firmware/idroid_vgpu_payload.py"
SPEC = importlib.util.spec_from_file_location("idroid_vgpu_payload", SCRIPT)
assert SPEC and SPEC.loader
payload = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(payload)


def write_elf(path: Path, *, dependencies: tuple[str, ...] = (),
              interpreter: str | None = None, machine: int = 183,
              runpath: str | None = None) -> None:
    file_size = 1024
    base = 0x10000
    strings = bytearray(b"\0")
    entries = [(5, base + 768)]

    def add_string(tag: int, value: str) -> None:
        entries.append((tag, len(strings)))
        strings.extend(value.encode("ascii") + b"\0")

    if interpreter is None:
        add_string(14, path.name)
    for name in dependencies:
        add_string(1, name)
    if runpath is not None:
        add_string(29, runpath)
    entries += [(10, len(strings)), (0, 0)]
    data = bytearray(file_size)
    data[:7] = b"\x7fELF\x02\x01\x01"
    struct.pack_into("<HHIQQQIHHHHHH", data, 16, 3, machine, 1, base + 480, 64, 0, 0,
                     64, 56, 3 if interpreter else 2, 0, 0, 0)
    struct.pack_into("<IIQQQQQQ", data, 64, 1, 5, 0, base, 0, file_size, file_size, 4096)
    dynamic_bytes = 16 * len(entries)
    struct.pack_into("<IIQQQQQQ", data, 120, 2, 4, 512, base + 512, 0,
                     dynamic_bytes, dynamic_bytes, 8)
    if interpreter:
        encoded = interpreter.encode("ascii") + b"\0"
        struct.pack_into("<IIQQQQQQ", data, 176, 3, 4, 320, base + 320, 0,
                         len(encoded), len(encoded), 1)
        data[320:320 + len(encoded)] = encoded
    for index, entry in enumerate(entries):
        struct.pack_into("<qQ", data, 512 + 16 * index, *entry)
    data[768:768 + len(strings)] = strings
    path.write_bytes(data)


def write_bundle_image(path: Path, *, subtype: int = 0x80000002,
                       platform: int = 2, minimum: int = (18 << 16)) -> None:
    path.write_bytes(struct.pack("<14I", 0xFEEDFACF, 0x0100000C, subtype, 8, 1, 24, 0, 0,
                                 0x32, 24, platform, minimum, 27 << 16, 0))


class IdroidVgpuPayloadTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        base = Path(temporary.name)
        self.runtime = base / "runtime"
        self.rootfs = base / "rootfs"
        self.rootfs.mkdir()
        self.libs = self.runtime / "lib"
        self.libs.mkdir(parents=True)
        self.bundle = self.runtime / payload.BUNDLE
        signature = self.bundle / "_CodeSignature"
        signature.mkdir(parents=True)
        (signature / "CodeResources").write_bytes(b"resource")
        (self.bundle / payload.WIRE_MARKER).touch()
        self.metadata = self.bundle / "Info.plist"
        self.metadata.write_bytes(plistlib.dumps({
            "CFBundleExecutable": payload.BUNDLE_EXE,
            "CFBundlePackageType": "BNDL",
            "CFBundleSupportedPlatforms": ["iPhoneOS"],
            "LSMinimumSystemVersion": "18.0",
            "NSPrincipalClass": "RgfxMetalDevice",
        }))
        self.bundle_executable = self.bundle / payload.BUNDLE_EXE
        write_bundle_image(self.bundle_executable)
        self.program = self.runtime / "gpu-host"
        write_elf(self.program, dependencies=("libreims_vgpu.so", "libc.so.6"),
                  interpreter=str(payload.LOADER_PATH), runpath="$ORIGIN/lib")
        write_elf(self.runtime / "reims-vgpu-compile", dependencies=("libc.so.6",),
                  interpreter=str(payload.LOADER_PATH))
        write_elf(self.runtime / payload.LOADER)
        for name in sorted(payload.REQUIRED_LIBRARIES):
            dependencies = (payload.LOADER,) if name == "libc.so.6" else ("libc.so.6",)
            write_elf(self.libs / name, dependencies=dependencies)

    def assert_rejected(self, message: str) -> None:
        with self.assertRaisesRegex(payload.PayloadError, message):
            payload.stage_vgpu_payload(self.runtime, self.rootfs)
        self.assertEqual(list(self.rootfs.iterdir()), [])

    def test_stages_known_paths_and_reports_exact_hashes(self) -> None:
        report = payload.stage_vgpu_payload(self.runtime, self.rootfs)
        runtime = self.rootfs.joinpath(*payload.RUNTIME_DIR.parts[1:])
        loader = self.rootfs.joinpath(*payload.LOADER_PATH.parts[1:])
        self.assertEqual(loader.read_bytes(), (self.runtime / payload.LOADER).read_bytes())
        self.assertEqual((runtime / "gpu-host").read_bytes(), self.program.read_bytes())
        self.assertEqual(json.loads((runtime / "virtio_icd.json").read_bytes()), {
            "file_format_version": "1.0.0",
            "ICD": {"api_version": "1.3.0", "library_path":
                    "/usr/local/libexec/idroid-vgpu/lib/libvulkan_virtio.so"},
        })
        self.assertEqual(report["schema"], 1)
        self.assertEqual(report["wire_version"], 3)
        self.assertEqual(report["vulkan_api_version"], "1.3.0")
        self.assertEqual(report["total_bytes"], sum(file["size_bytes"] for file in report["files"]))
        self.assertEqual(len(report["files"]), 12)
        self.assertEqual([file["path"] for file in report["files"]],
                         sorted(file["path"] for file in report["files"]))
        for file in report["files"]:
            data = (self.rootfs / file["path"].lstrip("/")).read_bytes()
            self.assertEqual(file["size_bytes"], len(data))
            self.assertEqual(file["sha256"], sha256(data).hexdigest())
        executables = {file["path"].rsplit("/", 1)[-1] for file in report["files"] if file["executable"]}
        self.assertEqual(executables, {"gpu-host", "reims-vgpu-compile", payload.LOADER,
                                      payload.BUNDLE_EXE})

    def test_rejects_android_loader_and_foreign_architecture(self) -> None:
        write_elf(self.program, dependencies=("libc.so.6",), interpreter="/system/bin/linker64")
        self.assert_rejected("GNU/Linux interpreter")
        write_elf(self.program, dependencies=("libc.so.6",),
                  interpreter=str(payload.LOADER_PATH), machine=62)
        self.assert_rejected("wrong AArch64 ELF")

    def test_checks_transitive_dependencies_and_runtime_search_path(self) -> None:
        library = self.libs / payload.ICD_LIBRARY
        write_elf(library, dependencies=("libdrm.so.2",))
        self.assert_rejected("unresolved ELF dependencies.*libdrm.so.2")
        write_elf(self.libs / "libdrm.so.2", dependencies=("libc.so.6",), runpath="/opt/other")
        self.assert_rejected("ELF library search path escapes")

    def test_requires_glibc_loader_and_venus_library(self) -> None:
        (self.libs / "libc.so.6").unlink()
        self.assert_rejected("missing=.*libc.so.6")
        write_elf(self.libs / "libc.so.6")
        (self.libs / payload.ICD_LIBRARY).unlink()
        self.assert_rejected("missing=.*libvulkan_virtio.so")

    def test_rejects_missing_wire_marker_and_unexpected_paths(self) -> None:
        marker = self.bundle / payload.WIRE_MARKER
        marker.unlink()
        self.assert_rejected("invalid contents.*wire-version-3")
        marker.touch()
        (self.libs / "nested").mkdir()
        self.assert_rejected("invalid iDroid GPU library layout")

    def test_bounds_executable_and_bundle_metadata(self) -> None:
        write_bundle_image(self.bundle_executable, platform=7)
        self.assert_rejected("not for the iPhoneOS device")
        write_bundle_image(self.bundle_executable, minimum=27 << 16)
        self.assert_rejected("unsupported guest iOS version")
        write_bundle_image(self.bundle_executable, subtype=0)
        self.assert_rejected("ARM64e Mach-O")
        write_bundle_image(self.bundle_executable)
        metadata = plistlib.loads(self.metadata.read_bytes())
        metadata["LSMinimumSystemVersion"] = "27.0"
        self.metadata.write_bytes(plistlib.dumps(metadata))
        self.assert_rejected("Info.plist requires an unsupported guest iOS version")
        metadata["LSMinimumSystemVersion"] = "18.0"
        self.metadata.write_bytes(plistlib.dumps(metadata))
        self.metadata.write_bytes(b"invalid plist")
        self.assert_rejected("invalid iDroid GPU payload")

    def test_rejects_existing_destination_without_overwrite(self) -> None:
        loader = self.rootfs.joinpath(*payload.LOADER_PATH.parts[1:])
        loader.parent.mkdir()
        loader.write_bytes(b"keep")
        with self.assertRaisesRegex(payload.PayloadError, "refusing to overwrite"):
            payload.stage_vgpu_payload(self.runtime, self.rootfs)
        self.assertEqual(loader.read_bytes(), b"keep")
        self.assertFalse((self.rootfs / "usr").exists())

    def test_rejects_symbolic_link(self) -> None:
        target = self.runtime.parent / "linked"
        self.program.rename(target)
        try:
            self.program.symlink_to(target)
        except OSError as error:
            self.skipTest(f"symlink creation unavailable: {error}")
        self.assert_rejected("expected a real file")

    def test_rejects_oversize_before_parsing_or_copying(self) -> None:
        with patch.object(payload, "MAX_PAYLOAD_BYTES", 256), \
                patch.object(payload, "_elf_dependencies") as inspect:
            self.assert_rejected("exceeds the file budget")
        inspect.assert_not_called()


class IdroidVenusProbeTests(unittest.TestCase):
    def test_embedded_shader_dispatch_dimensions_match_glsl_and_host(self) -> None:
        probe = SCRIPT.with_name("idroid_venus_probe.c").read_text(encoding="utf-8")
        shader = SCRIPT.with_name("idroid_venus_probe.comp").read_text(encoding="utf-8")
        self.assertRegex(probe, r"WORKGROUP_WIDTH = 64\b")
        self.assertRegex(shader, r"local_size_x\s*=\s*64\b")
        embedded = re.search(r"ProbeShader\[\] = \{([^}]+)\}", probe)
        self.assertIsNotNone(embedded)
        words = [int(word, 16) for word in re.findall(r"0x[0-9a-f]+", embedded[1])]
        self.assertEqual(words[:2], [0x07230203, 0x00010000])
        cursor = 5
        local_sizes = []
        while cursor < len(words):
            instruction = words[cursor]
            count, operation = instruction >> 16, instruction & 0xFFFF
            self.assertGreaterEqual(count, 1)
            self.assertLessEqual(cursor + count, len(words))
            if operation == 16 and count == 6 and words[cursor + 2] == 17:
                local_sizes.append(words[cursor + 3:cursor + 6])
            cursor += count
        self.assertEqual(local_sizes, [[64, 1, 1]])

    def test_success_requires_the_compute_result_not_just_transfer(self) -> None:
        probe = SCRIPT.with_name("idroid_venus_probe.c").read_text(encoding="utf-8")
        stages = (
            "vkCmdFillBuffer(commands, buffer",
            "VK_PIPELINE_STAGE_TRANSFER_BIT, VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT",
            "vkCmdDispatch(commands, BUFFER_BYTES / (sizeof(uint32_t) * WORKGROUP_WIDTH)",
            "VK_PIPELINE_STAGE_COMPUTE_SHADER_BIT, VK_PIPELINE_STAGE_HOST_BIT",
            "CHECK(vkQueueSubmit(queue, 1, &submit, fence))",
            "CHECK(vkWaitForFences(device, 1, &fence, VK_TRUE, UINT64_C(3000000000)))",
            "if (words[index] != expected) return failed(\"Vulkan compute readback mismatch\"",
            "PASS, Vulkan compute dispatched",
        )
        indexes = [probe.index(stage) for stage in stages]
        self.assertEqual(indexes, sorted(indexes))
        self.assertIn("driver.driverID != VK_DRIVER_ID_MESA_VENUS", probe)
        self.assertIn("deviceType == VK_PHYSICAL_DEVICE_TYPE_CPU", probe)
        self.assertIn("Pattern ^ ((index + 1u) * 257u)", probe)


if __name__ == "__main__":
    unittest.main()
