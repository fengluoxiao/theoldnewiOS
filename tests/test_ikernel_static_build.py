#!/usr/bin/env python3
"""Focused contracts for the pinned static ikernel ELF builder."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import shlex
import struct
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/firmware/ikernel_static_build.py"
SPEC = importlib.util.spec_from_file_location("ikernel_static_build", SCRIPT)
ikernel = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(ikernel)


def elf64_aarch64(program_headers: list[tuple[int, int, bytes]] | None = None,
                  *, elf_class: int = 2, machine: int = 183) -> bytes:
    """Create a minimal ELF with entries `(type, offset, payload)` for parser tests."""
    program_headers = program_headers or [(1, 0, b"")]
    header_size = 64
    entry_size = 56
    program_offset = header_size
    payload_start = program_offset + entry_size * len(program_headers)
    output = bytearray(payload_start)
    output[:4] = b"\x7fELF"
    output[4] = elf_class
    output[5] = 1
    output[6] = 1
    struct.pack_into("<HHI", output, 16, 2, machine, 1)
    struct.pack_into("<Q", output, 32, program_offset)
    struct.pack_into("<HHH", output, 52, header_size, entry_size, len(program_headers))
    for index, (kind, requested_offset, payload) in enumerate(program_headers):
        offset = requested_offset if requested_offset else payload_start
        position = program_offset + index * entry_size
        struct.pack_into("<I", output, position, kind)
        struct.pack_into("<Q", output, position + 8, offset)
        struct.pack_into("<Q", output, position + 32, len(payload))
        if payload:
            if offset < len(output):
                output[offset:offset + len(payload)] = payload
            else:
                output.extend(b"\0" * (offset - len(output)))
                output.extend(payload)
    return bytes(output)


class IkernelStaticBuildTests(unittest.TestCase):
    def test_accepts_static_arm64_linux_elf(self) -> None:
        report = ikernel.inspect_static_aarch64_elf(elf64_aarch64())
        self.assertEqual(report["class"], "ELF64")
        self.assertEqual(report["machine"], "EM_AARCH64")
        self.assertFalse(report["pt_interp"])
        self.assertEqual(report["dt_needed"], [])

    def test_rejects_dynamic_interpreter(self) -> None:
        with self.assertRaisesRegex(ValueError, "PT_INTERP"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64([(3, 0, b"/lib/ld.so\0")]))

    def test_rejects_needed_shared_library(self) -> None:
        dynamic = struct.pack("<qQ", 1, 0) + struct.pack("<qQ", 0, 0)
        with self.assertRaisesRegex(ValueError, "DT_NEEDED"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64([(2, 0, dynamic)]))

    def test_rejects_non_arm64_and_non_64_bit_images(self) -> None:
        with self.assertRaisesRegex(ValueError, "AArch64"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64(machine=62))
        with self.assertRaisesRegex(ValueError, "ELF64"):
            ikernel.inspect_static_aarch64_elf(elf64_aarch64(elf_class=1))

    def test_rejects_out_of_bounds_program_headers(self) -> None:
        malformed = bytearray(elf64_aarch64())
        struct.pack_into("<Q", malformed, 32, 0x100000)
        with self.assertRaisesRegex(ValueError, "out of bounds"):
            ikernel.inspect_static_aarch64_elf(bytes(malformed))

    def test_source_and_toolchain_are_exactly_pinned(self) -> None:
        self.assertEqual(ikernel.IKERNEL_LOCK["commit"], "b534aa4ff51ad004a20562465ad694f84eb6ae03")
        self.assertEqual(ikernel.ZIG_VERSION, "0.14.1")
        self.assertEqual(ikernel.IKERNEL_LOCK["zig_version"], "0.14.1")
        self.assertIn("static AArch64 Linux/musl ELF", ikernel.IKERNEL_LOCK["runtime_target"])
        self.assertEqual(ikernel.IKERNEL_LOCK["toolchain_target"], "aarch64-linux-musl")
        self.assertEqual(
            ikernel.IKERNEL_LOCK["linux_compat_patch"],
            "scripts/firmware/ikernel-linux-musl.patch",
        )
        self.assertEqual(
            ikernel.IKERNEL_LOCK["container_expected_patch"],
            "scripts/firmware/ikernel-container-expected.patch",
        )
        self.assertEqual(
            ikernel.IKERNEL_LOCK["frame_hash_patch"],
            "scripts/firmware/ikernel-frame-hash.patch",
        )
        self.assertEqual(
            ikernel.IKERNEL_LOCK["gpu_optional_patch"],
            "scripts/firmware/ikernel-gpu-optional.patch",
        )
        self.assertNotIn("ndk_revision", ikernel.IKERNEL_LOCK)
        self.assertNotIn("android_api", ikernel.IKERNEL_LOCK)

    def test_resolve_zig_requires_the_pinned_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            zig = Path(temporary) / "zig"
            zig.write_text("fixture", encoding="utf-8")
            with mock.patch.object(ikernel, "command", return_value="0.14.1\n") as command:
                self.assertEqual(
                    ikernel.resolve_zig(zig),
                    (zig.resolve(), "0.14.1"),
                )
                command.assert_called_once_with([zig.resolve(), "version"], capture=True)
            with mock.patch.object(ikernel, "command", return_value="0.13.0\n"):
                with self.assertRaisesRegex(ikernel.BuildError, "Zig version mismatch"):
                    ikernel.resolve_zig(zig)

    def test_zig_wrappers_use_static_musl_with_reserved_x18(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            zig = Path("/opt/homebrew/bin/zig")
            cxx, cc, asm = ikernel.make_zig_wrappers(Path(temporary), zig)
            for wrapper in (cxx, cc, asm):
                text = wrapper.read_text(encoding="utf-8")
                for token in (
                    "-target aarch64-linux-musl",
                    "-O2",
                    "-ffixed-x18",
                    "-mno-outline-atomics",
                    "-pthread",
                ):
                    self.assertIn(token, text)
            quoted = shlex.quote(str(zig))
            self.assertIn(f"exec {quoted} c++", cxx.read_text(encoding="utf-8"))
            self.assertIn(f"exec {quoted} cc", cc.read_text(encoding="utf-8"))
            self.assertIn(f"exec {quoted} cc", asm.read_text(encoding="utf-8"))

    def test_cmake_disables_linker_dependency_files_for_zig_driver(self) -> None:
        source = SCRIPT.read_text(encoding="utf-8")
        self.assertIn('"-DCMAKE_LINK_DEPENDS_USE_LINKER=OFF"', source)

    def test_linux_musl_patch_is_reviewed_and_scoped(self) -> None:
        patch = ikernel.COMPAT_PATCH.read_bytes()
        text = patch.decode("utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in text.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(set(paths), ikernel.COMPAT_CHANGED_FILES)
        self.assertTrue(patch.startswith(b"diff --git a/kernel/bsd_fd.cpp"))
        self.assertTrue(ikernel.PANEL_CHANGED_FILES.isdisjoint(ikernel.COMPAT_CHANGED_FILES))
        for token in (
            "memcpy(out, &r, 144)",
            "offsetof(struct ::rusage, ru_maxrss) == 32",
            "#include <time.h>",
            "struct dirent",
            "struct flock",
            "#include <sys/types.h>",
            "#if defined(__ANDROID__) || defined(__GLIBC__)",
        ):
            self.assertIn(token, text)

    def test_fatal_guest_fault_maps_use_read_only_metadata(self) -> None:
        text = ikernel.COMPAT_PATCH.read_text(encoding="utf-8")
        signals = text.split("diff --git a/kernel/signals.cpp", 1)[1]
        signals = signals.split("\ndiff --git ", 1)[0]
        added = "\n".join(line[1:] for line in signals.splitlines()
                          if line.startswith("+") and not line.startswith("+++"))
        for token in (
            "#if defined(__linux__) && !defined(__ANDROID__)",
            "sig == SIGBUS && si->si_code == BUS_ADRERR && vm::in_guest(fault_address)",
            'open("/proc/self/maps", O_RDONLY | O_CLOEXEC)',
            "syscall(SYS_ioctl, fd, PROCMAP_QUERY, &mapping)",
            "mapping.vma_start <= address && address < mapping.vma_end",
            "open(path, O_PATH | O_CLOEXEC)",
            "fstat(fd, &file) == 0 && S_ISREG(file.st_mode)",
            "file.st_ino == mapping.inode",
            "major(file.st_dev) == mapping.dev_major",
            "minor(file.st_dev) == mapping.dev_minor",
            "file_size=unknown",
            "mapping=unknown",
            "write(kLogFd, line, static_cast<size_t>(end - line))",
            "errno = saved_errno",
        ):
            self.assertIn(token, added)
        for token in ("vma_name_addr", "build_id_addr", "readlink(", "read_guest(",
                      "mmap(", "mprotect(", "O_RDWR", "O_CREAT", "vsnprintf("):
            self.assertNotIn(token, added)

    def test_panel_vsock_patch_is_limited_to_hostlink_and_cli(self) -> None:
        patch = ikernel.PANEL_PATCH.read_bytes()
        text = patch.decode("utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in text.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(paths, ["kernel/hostlink.cpp", "kernel/hostlink.h", "kernel/main.cpp"])
        for token in (
            "#include <linux/vm_sockets.h>",
            "sockaddr_vm address{};",
            "address.svm_family = AF_VSOCK;",
            "address.svm_cid = VMADDR_CID_ANY;",
            "int g_vsock_port = 0;",
            "listen_vsock(g_vsock_port, 4, \"panel\")",
            "poll(fds, 3, timeout)",
            "accept_link(fds[i].fd, i == 1, i == 2)",
            "--panel-vsock-port N",
            "--panel-vsock-port",
        ):
            self.assertIn(token, text)
        self.assertNotIn("kernel/signals.cpp", text)
        self.assertNotIn("kernel/codesign.cpp", text)

    def test_frame_hash_patch_prevents_aarch64_xor_cancellation(self) -> None:
        patch = ikernel.FRAME_HASH_PATCH.read_text(encoding="utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in patch.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(paths, ["kernel/hostlink.cpp"])
        self.assertEqual(ikernel.FRAME_HASH_CHANGED_FILES, {"kernel/hostlink.cpp"})
        self.assertIn("uint64x2_t q2 = vreinterpretq_u64_u8(v2);", patch)
        self.assertIn("uint64x2_t q3 = vreinterpretq_u64_u8(v3);", patch)
        added = "\n".join(
            line[1:] for line in patch.splitlines()
            if line.startswith("+") and not line.startswith("+++")
        )
        self.assertNotIn("veorq_u64", added)
        self.assertEqual(added.count("vgetq_lane_u64"), 8)

    def test_optional_gpu_boot_has_one_bounded_handshake_and_keeps_strict_mode(self) -> None:
        patch = ikernel.GPU_OPTIONAL_PATCH.read_text(encoding="utf-8")
        self.assertEqual(
            {line.split(" b/", 1)[1] for line in patch.splitlines() if line.startswith("diff --git ")},
            ikernel.GPU_OPTIONAL_CHANGED_FILES,
        )
        self.assertIn('!strcmp(argv[i], "--gpu-optional")', patch)
        self.assertIn("if (!gpu_optional) exit(2);", patch)
        self.assertIn("gpu_record && !gpu::use_record(gpu_record)", patch)
        self.assertIn("continuing with CPU rendering", patch)
        self.assertIn("HandshakeClock::now() + std::chrono::seconds(2)", patch)
        self.assertIn("nonblocking ? SOCK_NONBLOCK : 0", patch)
        self.assertIn("socket_io(fd, POLLOUT, deadline,", patch)
        self.assertIn("socket_io(fd, POLLIN, deadline,", patch)
        self.assertIn("deadline - HandshakeClock::now()", patch)
        self.assertIn("exchange(fd, rq, nullptr, rp, bytes, nullptr, deadline)", patch)

    def test_container_expected_patch_is_limited_to_sandbox_process_state(self) -> None:
        patch = ikernel.CONTAINER_PATCH.read_bytes()
        text = patch.decode("utf-8")
        paths = [
            line.split(" b/", 1)[1]
            for line in text.splitlines()
            if line.startswith("diff --git a/")
        ]
        self.assertEqual(paths, [
            "kernel/bsd.cpp",
            "kernel/proc.cpp",
            "kernel/proc.h",
            "kernel/sandbox.cpp",
            "kernel/sandbox.h",
        ])
        self.assertEqual(set(paths), ikernel.CONTAINER_CHANGED_FILES)
        for token in (
            'call == 0x43 && identity::ios()',
            'sandbox::container_expected(a[2])',
            'bool container_from_env',
            'same_container(',
            'CFFIXED_USER_HOME',
            'self().container_from_env',
            'p.container_from_env',
            'bool container_expected()',
            'trap::copy_in(out, uargs, sizeof out)',
            'trap::copy_out(out[i], &answer[i], sizeof answer[i])',
        ):
            self.assertIn(token, text)
        self.assertNotIn('Android', text)
        self.assertNotIn('kernel/hostlink.cpp', text)
        self.assertNotIn('kernel/codesign.cpp', text)

    def test_receipt_retains_idroid_metadata_only_signature_policy(self) -> None:
        self.assertEqual(ikernel.signature_policy_report(), {
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "signature_policy": "skipped-idroid-parity",
        })
        with mock.patch.dict(ikernel.LOCK["ios_userspace"]["guest"], {
            "apple_boot_authorization_required": True,
        }, clear=False):
            with self.assertRaisesRegex(ikernel.BuildError, "metadata-only signature policy"):
                ikernel.signature_policy_report()


if __name__ == "__main__":
    unittest.main()
