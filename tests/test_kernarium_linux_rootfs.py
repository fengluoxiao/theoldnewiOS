#!/usr/bin/env python3
"""Contracts for the format-4 Kernarium Linux package builder."""

from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
if __name__ == "__main__":
    sys.path.insert(0, str(ROOT))
SCRIPT = ROOT / "scripts/firmware/kernarium_linux_rootfs.py"
SPEC = importlib.util.spec_from_file_location("kernarium_linux_rootfs", SCRIPT)
builder = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(builder)


def static_arm64_elf() -> bytes:
    """Return a minimal ELF64 AArch64 ET_EXEC with one PT_LOAD segment."""
    data = bytearray(120)
    data[:4] = b"\x7fELF"
    data[4:7] = bytes((2, 1, 1))
    struct.pack_into("<HHI", data, 16, 2, 183, 1)
    struct.pack_into("<Q", data, 32, 64)
    struct.pack_into("<HHH", data, 52, 64, 56, 1)
    struct.pack_into("<I", data, 64, 1)
    struct.pack_into("<Q", data, 72, 120)
    struct.pack_into("<Q", data, 80, 0x400000)
    struct.pack_into("<Q", data, 96, 0)
    struct.pack_into("<Q", data, 104, 4)
    data.extend(b"CODE")
    return bytes(data)


def arm64_linux_image() -> bytes:
    """Return a minimal raw arm64 Linux Image with the pinned magic."""
    data = bytearray(4096)
    struct.pack_into("<QQQ", data, 8, 0x80000, 4096, 0)
    data[56:60] = b"ARM\x64"
    return bytes(data)


def make_prepared_package(directory: Path) -> tuple[Path, Path, Path]:
    package = directory / "prepared"
    root = package / "root"
    disks = package / "disks"
    launchd = root / "sbin/launchd"
    launchd.parent.mkdir(parents=True)
    launchd.write_bytes(b"prepared launchd fixture")
    (root / "System/Library").mkdir(parents=True)
    (root / "System/Library/Marker").write_bytes(b"prepared system fixture")
    disks.mkdir()
    disk = disks / "disk0s1"
    with disk.open("wb") as stream:
        stream.truncate(16 * 1024 * 1024)
        stream.seek(32)
        stream.write(b"NXSB")
        stream.seek(4096)
        stream.write(b"APFS container metadata fixture")
        stream.seek(1024 * 1024 + 8192)
        stream.write(b"second nonzero sparse block")
        stream.flush()
    return package, root, disk


def install_fake_mke2fs(arguments: list[str], **kwargs: object) -> mock.Mock:
    tree = Path(arguments[arguments.index("-d") + 1])
    image = Path(arguments[-2])
    blocks = int(arguments[-1])
    if not (tree / "ios-root/sbin/launchd").is_file():
        return mock.Mock(returncode=1, stdout="missing staged launchd")
    if not (tree / builder.SEED_RELATIVE_PATH).is_file():
        return mock.Mock(returncode=1, stdout="missing sparse disk seed")
    if not (tree / "disks").is_dir() or any((tree / "disks").iterdir()):
        return mock.Mock(returncode=1, stdout="disks mount directory must be empty")
    with image.open("r+b") as stream:
        stream.seek(1080)
        stream.write(b"\x53\xef")
    if image.stat().st_size // builder.EXT4_BLOCK_BYTES != blocks:
        return mock.Mock(returncode=1, stdout="blocks mismatch")
    return mock.Mock(returncode=0, stdout="")


def materialize_seed_for_test(seed: bytes) -> bytes:
    magic, version, header_size, size, count, nonzero, flags = builder.SEED_HEADER.unpack_from(seed)
    if (magic, version, header_size, flags) != (
            builder.SEED_MAGIC, builder.SEED_VERSION,
            builder.SEED_HEADER.size, 0):
        raise AssertionError("bad seed header")
    output = bytearray(size)
    position = header_size
    restored = 0
    for _index in range(count):
        offset, length = builder.SEED_RECORD.unpack_from(seed, position)
        position += builder.SEED_RECORD.size
        output[offset:offset + length] = seed[position:position + length]
        position += length
        restored += length
    if position != len(seed) or restored != nonzero:
        raise AssertionError("seed byte count mismatch")
    return bytes(output)


@contextmanager
def sparse_allocation_check():
    with mock.patch.object(builder, "_allocated_bytes", return_value=0):
        yield


def compact_members() -> tuple[dict[str, object], ...]:
    rows = (
        (0, "alpha.bin", b"alpha", True),
        (1, "beta.bin", b"bravo-bytes", False),
        (2, "gamma.bin", b"charlie", False),
    )
    members: list[dict[str, object]] = []
    for index, name, payload, manifest_is_transfer in rows:
        transfer_digest = hashlib.sha384(payload).digest()
        manifest_digest = transfer_digest if manifest_is_transfer else \
            hashlib.sha384(b"manifest:" + payload).digest()
        members.append({
            "index": index,
            "name": name,
            "payload_size": len(payload),
            "manifest_sha384": manifest_digest.hex(),
            "transfer_sha384": transfer_digest.hex(),
            "transfer_digest_policy": (
                "pinned-manifest-sha384" if manifest_is_transfer
                else "aea1-container-sha384"
            ),
        })
    return tuple(members)


def compact_upload_bytes(members: tuple[dict[str, object], ...]) -> bytes:
    chunks: list[bytes] = []
    for member in members:
        chunks.append(builder.encode_upload_header(member))
        if member["index"] == 0:
            chunks.append(b"alpha")
        elif member["index"] == 1:
            chunks.append(b"bravo-bytes")
        else:
            chunks.append(b"charlie")
    return b"".join(chunks)


def write_tiny_compact_seed(work: Path, data_gib: int = 48
                            ) -> tuple[Path, dict[str, object]]:
    work.mkdir(parents=True, exist_ok=True)
    seed = work / "data-ext4.seed"
    layout = builder.compact_disk_layout(data_gib)
    payload = b"EXT4" + b"\0" * (builder.SEED_BLOCK_BYTES - 4)
    record = builder.SEED_RECORD.pack(0, len(payload))
    header = builder.SEED_HEADER.pack(
        builder.COMPACT_EXT4_SEED_MAGIC, builder.COMPACT_EXT4_SEED_VERSION,
        builder.SEED_HEADER.size, layout["partition_bytes"], 1,
        len(payload), 0,
    )
    seed.write_bytes(header + record + payload)
    seed.chmod(0o444)
    content_digest = hashlib.sha256(
        layout["partition_bytes"].to_bytes(8, "big") +
        (0).to_bytes(8, "big") + payload
    ).hexdigest()
    return seed, {
        **layout,
        "ext4_label": "kernarium-data",
        "seed_path": builder.COMPACT_EXT4_SEED_GUEST_PATH,
        "restore_target": "/dev/ubdb1",
        "seed_size_bytes": seed.stat().st_size,
        "seed_sha256": hashlib.sha256(seed.read_bytes()).hexdigest(),
        "record_count": 1,
        "nonzero_bytes": len(payload),
        "sparse_content_sha256": content_digest,
        "seed_permissions": "0444",
    }


def write_fcs_key_fixture(path: Path) -> bytes:
    prefix = b"-----BEGIN PRIVATE KEY-----\n"
    suffix = b"-----END PRIVATE KEY-----\n"
    data = prefix + b"A" * (241 - len(prefix) - len(suffix)) + suffix
    path.write_bytes(data)
    return data


def install_fake_mkfs_erofs(arguments: list[str], **kwargs: object) -> mock.Mock:
    if arguments[1:-2] != [
        "-T", "0", "-U", "clear", "-b", "4096",
        "--fsalignblks=4096", "-L", builder.COMPACT_EROFS_LABEL,
    ]:
        return mock.Mock(returncode=1, stdout="erofs metadata flags mismatch")
    tree = Path(arguments[-1])
    image = Path(arguments[-2])
    for relative in (
        "sbin/init", "usr/local/bin/ikernel", "usr/local/bin/fwprep",
        builder.COMPACT_EXT4_SEED_RELATIVE_PATH,
        builder.COMPACT_FCS_KEY_RELATIVE_PATH,
    ):
        if not (tree / relative).is_file():
            return mock.Mock(returncode=1, stdout=f"missing /{relative}")
    for relative in ("dev", "proc", "sys", "disks"):
        if not (tree / relative).is_dir():
            return mock.Mock(returncode=1, stdout=f"missing /{relative}")
    with image.open("xb") as stream:
        stream.truncate(builder.COMPACT_MIN_ROOTFS_BYTES)
        stream.seek(1024)
        stream.write(b"\xe2\xe1\xf5\xe0")
        stream.flush()
        os.fsync(stream.fileno())
    return mock.Mock(returncode=0, stdout="")


class KernariumLinuxRootfsTests(unittest.TestCase):
    def test_vgpu_helper_imports_when_loaded_from_script_directory(self) -> None:
        code = (
            "import importlib.util, sys\n"
            "from pathlib import Path\n"
            f"script = Path({str(SCRIPT)!r})\n"
            "sys.path.insert(0, str(script.parent))\n"
            "spec = importlib.util.spec_from_file_location("
            "'oldnew_kernarium_linux_rootfs', script)\n"
            "module = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(module)\n"
            "assert callable(module.stage_vgpu_payload)\n"
        )
        environment = os.environ.copy()
        environment.pop("PYTHONPATH", None)
        with tempfile.TemporaryDirectory() as directory:
            completed = subprocess.run(
                [sys.executable, "-c", code],
                cwd=directory,
                env=environment,
                capture_output=True,
                text=True,
                check=False,
            )
        self.assertEqual(completed.returncode, 0, completed.stderr)

    def test_remove_tree_makes_readonly_directories_writable(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "tree"
            nested = root / "locked"
            nested.mkdir(parents=True)
            (nested / "payload").write_bytes(b"fixture")
            nested.chmod(0o555)
            root.chmod(0o555)

            builder._remove_tree(root)

            self.assertFalse(root.exists())

    def test_stages_format_four_contract_and_lossless_disk_seed(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package, ios_root, disk = make_prepared_package(base)
            original_disk = disk.read_bytes()
            ikernel = base / "ikernel"
            ikernel.write_bytes(static_arm64_elf())
            init = base / "init"
            init.write_bytes(static_arm64_elf())
            output = base / "package"
            captured: dict[str, bytes] = {}

            def fake_mke2fs(arguments: list[str], **kwargs: object) -> mock.Mock:
                result = install_fake_mke2fs(arguments, **kwargs)
                tree = Path(arguments[arguments.index("-d") + 1])
                captured["seed"] = (tree / builder.SEED_RELATIVE_PATH).read_bytes()
                return result

            with sparse_allocation_check(), \
                    mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")) as resolve, \
                    mock.patch.object(builder.subprocess, "run", side_effect=fake_mke2fs) as run:
                receipt = builder.build_package(
                    ios_root, ikernel, output, init_binary=init,
                    overlay_bytes=1 * 1024 * 1024 * 1024,
                )

            firmware_bytes = (output / "firmware.json").read_bytes()
            self.assertEqual(firmware_bytes, (output / "manifest.json").read_bytes())
            self.assertEqual(
                (output / "receipt.json").read_bytes(),
                (output / "linux-rootfs-receipt.json").read_bytes(),
            )
            manifest = json.loads(firmware_bytes)
            self.assertEqual(manifest["format"], 4)
            self.assertEqual(manifest["backend"], "kernarium-linux-ikernel")
            self.assertEqual(manifest["name"], "iPhone XR · iOS 18.7.13 (22H401)")
            self.assertEqual(manifest["device"], "iPhone11,8")
            self.assertEqual(manifest["board"], "n841ap")
            self.assertEqual(manifest["osVersion"], "18.7.13")
            self.assertEqual(manifest["build"], "22H401")
            self.assertTrue(manifest["externalPackage"])
            self.assertEqual(manifest["linuxRootfs"], "linux-rootfs.ext4")
            self.assertEqual(manifest["rootfsSHA256"],
                             manifest["artifacts"]["linuxRootfsSha256"])
            self.assertEqual(manifest["overlay"], "linux-overlay.ext4")
            self.assertEqual(manifest["overlaySHA256"],
                             manifest["artifacts"]["overlaySha256"])
            self.assertEqual(manifest["overlayGiB"], 1)
            self.assertFalse(manifest["overlayIncluded"])
            self.assertEqual(manifest["linuxRootfsReceipt"], "linux-rootfs-receipt.json")
            self.assertEqual(manifest["receipt"], "receipt.json")
            self.assertEqual(manifest["artifacts"]["overlayGiB"], 1)
            self.assertFalse(manifest["artifacts"]["overlayIncluded"])
            self.assertEqual(manifest["hostlink"], {
                "transport": "vsock", "guestPort": 27042, "tcpPort": 0,
            })
            self.assertEqual(manifest["artifacts"]["disk0s1DeliveryPath"], "/disks/disk0s1")
            self.assertEqual(manifest["artifacts"]["disk0s1SeedPath"], builder.SEED_GUEST_PATH)
            self.assertEqual(manifest["artifacts"]["disk0s1LogicalBytes"], len(original_disk))
            self.assertEqual(manifest["artifacts"]["disk0s1SeedSha256"],
                             receipt["disk0s1"]["seed_sha256"])
            self.assertEqual(
                (output / "firmware.json").read_bytes(),
                json.dumps(manifest, indent=2, sort_keys=True).encode("utf-8") + b"\n",
            )

            image = output / "linux-rootfs.ext4"
            overlay = output / "linux-overlay.ext4"
            self.assertEqual(image.stat().st_size, 512 * 1024 * 1024)
            self.assertEqual(stat.S_IMODE(image.stat().st_mode), 0o444)
            self.assertFalse(overlay.exists())
            self.assertEqual(manifest["artifacts"]["linuxRootfsSha256"],
                             receipt["linux_rootfs_image"]["sha256"])
            self.assertEqual(manifest["artifacts"]["overlaySha256"],
                             receipt["overlay"]["sha256"])
            self.assertEqual(manifest["rootfsSHA256"],
                             receipt["linux_rootfs_image"]["sha256"])
            self.assertEqual(manifest["overlaySHA256"],
                             receipt["overlay"]["sha256"])
            self.assertTrue(receipt["linux_rootfs_image"]["read_only"])
            self.assertTrue(receipt["overlay"]["sparse"])
            self.assertTrue(receipt["overlay"]["disposable"])
            self.assertEqual(receipt["overlay"]["permissions"], "0644")
            self.assertEqual(receipt["overlay"]["size_gib"], 1)
            self.assertFalse(receipt["overlay"]["included"])
            self.assertEqual(receipt["overlay"]["created_by"], "app-on-import")
            self.assertEqual(receipt["delivery"], {
                "kind": "external-format4-folder",
                "importable_folder": True,
                "ipa_embedded": False,
                "ipa_embed_limit_bytes": 150 * 1024 * 1024,
                "overlay_included": False,
                "overlay_created_by": "app-on-import",
            })
            self.assertEqual((output / "ikernel").read_bytes(), ikernel.read_bytes())
            self.assertEqual(
                [item["path"] for item in receipt["guest_tree"]["required_contents"]],
                [
                    "/sbin/init", "/usr/local/bin/ikernel",
                    "/ios-root/sbin/launchd", builder.SEED_GUEST_PATH,
                ],
            )
            self.assertEqual(materialize_seed_for_test(captured["seed"]), original_disk)
            self.assertLess(len(captured["seed"]), len(original_disk))
            self.assertEqual(receipt["disk0s1"]["logical_size_bytes"], len(original_disk))
            self.assertEqual(receipt["disk0s1"]["seed_size_bytes"], len(captured["seed"]))
            self.assertEqual(receipt["disk0s1"]["delivery_path"], "/disks/disk0s1")
            self.assertEqual(receipt["disk0s1"]["materialization"], "tmpfs-sparse-restore")
            self.assertTrue(receipt["disk0s1"]["avoids_overlay_copy_up"])
            self.assertFalse(receipt["disk0s1"]["persistent"])
            self.assertEqual(len(receipt["disk0s1"]["sparse_content_sha256"]), 64)
            self.assertEqual(receipt["rootfs_plan"]["selected_bytes"], 512 * 1024 * 1024)
            self.assertEqual(receipt["rootfs_plan"]["disk0s1_logical_size_bytes"], len(original_disk))
            self.assertGreater(receipt["rootfs_plan"]["disk0s1_sparse_savings_bytes"], 0)
            self.assertEqual(receipt["signature_policy"], "skipped-idroid-parity")
            self.assertFalse(receipt["guest_signature_verification"])
            self.assertFalse(receipt["apple_boot_authorization_required"])
            self.assertFalse(receipt["guest_execution_proven"])
            self.assertFalse(receipt["ios_userspace_boot_proven"])
            self.assertFalse(receipt["springboard_visible"])
            self.assertFalse(receipt["touch_verified"])
            self.assertTrue(receipt["linux_init"]["externally_built"])
            self.assertEqual(receipt["linux_init"]["panel_arguments"], [
                "--panel-port", "0", "--panel-vsock-port", "27042",
            ])
            resolve.assert_called_once_with(None)
            command = run.call_args.args[0]
            self.assertIn("-d", command)
            self.assertEqual(Path(command[-2]).name, "linux-rootfs.ext4")

            overlay.write_bytes(b"unexpected")
            with self.assertRaisesRegex(builder.PackageError, "must not embed"):
                builder._verify_package(output, receipt, firmware_bytes)

    def test_package_directory_and_explicit_disk_path_resolve(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, ios_root, disk = make_prepared_package(Path(temporary))
            self.assertEqual(builder.resolve_prepared_inputs(package),
                             (ios_root.resolve(), disk.resolve()))
            self.assertEqual(builder.resolve_prepared_inputs(ios_root),
                             (ios_root.resolve(), disk.resolve()))
            self.assertEqual(builder.resolve_prepared_inputs(ios_root, disk),
                             (ios_root.resolve(), disk.resolve()))

    def test_disk_rejects_bad_magic_and_missing_sibling(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            package, ios_root, disk = make_prepared_package(Path(temporary))
            with disk.open("r+b") as stream:
                stream.seek(32)
                stream.write(b"NOPE")
            with self.assertRaisesRegex(builder.PackageError, "NXSB"):
                builder.resolve_prepared_inputs(ios_root)
            disk.unlink()
            with self.assertRaisesRegex(builder.PackageError, "does not exist"):
                builder.resolve_prepared_inputs(ios_root)

    def test_self_contained_overlay_mode_is_sparse_and_verified(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package, ios_root, _disk = make_prepared_package(base)
            ikernel = base / "ikernel"
            ikernel.write_bytes(static_arm64_elf())
            init = base / "init"
            init.write_bytes(static_arm64_elf())
            output = base / "package"

            with sparse_allocation_check(), \
                    mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")), \
                    mock.patch.object(builder.subprocess, "run", side_effect=install_fake_mke2fs):
                receipt = builder.build_package(
                    ios_root, ikernel, output, init_binary=init,
                    overlay_bytes=1 * 1024 * 1024 * 1024, include_overlay=True,
                )

            firmware_bytes = (output / "firmware.json").read_bytes()
            manifest = json.loads(firmware_bytes)
            overlay = output / "linux-overlay.ext4"
            self.assertTrue(manifest["overlayIncluded"])
            self.assertTrue(manifest["artifacts"]["overlayIncluded"])
            self.assertTrue(overlay.is_file())
            self.assertEqual(overlay.stat().st_size, 1 * 1024 * 1024 * 1024)
            self.assertEqual(manifest["overlaySHA256"], receipt["overlay"]["sha256"])
            self.assertTrue(receipt["overlay"]["included"])
            self.assertEqual(receipt["overlay"]["created_by"], "packager")
            self.assertTrue(receipt["delivery"]["overlay_included"])
            self.assertEqual(receipt["delivery"]["overlay_created_by"], "packager")

    def test_overlay_size_and_manifest_mode_are_strictly_validated(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package, ios_root, _disk = make_prepared_package(base)
            ikernel = base / "ikernel"
            ikernel.write_bytes(static_arm64_elf())
            init = base / "init"
            init.write_bytes(static_arm64_elf())
            for label, overlay_bytes in (
                ("below minimum", 1024 * 1024 * 1024 - 4096),
                ("non-integral GiB", 1024 * 1024 * 1024 + 4096),
                ("above maximum", 32 * 1024 * 1024 * 1024 + 4096),
            ):
                with self.subTest(label):
                    output = base / label.replace(" ", "-")
                    with self.assertRaisesRegex(builder.PackageError, "whole number between 1 and 32 GiB"):
                        builder.build_package(
                            ios_root, ikernel, output, init_binary=init,
                            overlay_bytes=overlay_bytes,
                        )
                    self.assertFalse(output.exists())

            output = base / "strict-mode"
            with sparse_allocation_check(), \
                    mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")), \
                    mock.patch.object(builder.subprocess, "run", side_effect=install_fake_mke2fs):
                receipt = builder.build_package(
                    ios_root, ikernel, output, init_binary=init,
                    overlay_bytes=1 * 1024 * 1024 * 1024,
                )
            firmware_bytes = (output / "firmware.json").read_bytes()
            manifest = json.loads(firmware_bytes)
            for value in (0, "false", None, []):
                altered = json.loads(firmware_bytes)
                altered["overlayIncluded"] = value
                altered["artifacts"]["overlayIncluded"] = value
                altered_bytes = (
                    json.dumps(altered, indent=2, sort_keys=True).encode("utf-8") + b"\n"
                )
                (output / "firmware.json").write_bytes(altered_bytes)
                (output / "manifest.json").write_bytes(altered_bytes)
                with self.subTest(overlayIncluded=value):
                    with self.assertRaisesRegex(builder.PackageError, "overlay declaration is inconsistent"):
                        builder._verify_package(output, receipt, altered_bytes)
            self.assertFalse(manifest["overlayIncluded"])

    def test_plan_grows_from_staged_tree_and_enforces_explicit_minimum(self) -> None:
        usage = {
            "files": 1, "directories": 2, "symlinks": 0,
            "logical_file_bytes": 2 * 1024 * 1024 * 1024,
            "rounded_file_bytes": 2 * 1024 * 1024 * 1024,
            "symlink_bytes": 0, "entry_bytes": 32,
        }
        with mock.patch.object(builder, "_tree_usage", return_value=usage):
            plan = builder.plan_rootfs(Path("unused"))
        self.assertGreater(plan["recommended_bytes"], 2 * 1024 * 1024 * 1024)
        self.assertEqual(plan["recommended_bytes"] % builder.ROOTFS_PLAN_ALIGNMENT, 0)
        self.assertGreaterEqual(plan["recommended_bytes"], plan["minimum_bytes"])

        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package, ios_root, disk = make_prepared_package(base)
            ikernel = base / "ikernel"
            ikernel.write_bytes(static_arm64_elf())
            init = base / "init"
            init.write_bytes(static_arm64_elf())
            with mock.patch.object(builder, "plan_rootfs", return_value={
                **plan, "minimum_bytes": 1024 * 1024 * 1024,
                "recommended_bytes": 1088 * 1024 * 1024,
            }):
                with self.assertRaisesRegex(builder.PackageError, "below the staged-tree requirement"):
                    builder.build_package(
                        ios_root, ikernel, base / "too-small", init_binary=init,
                        overlay_bytes=1 * 1024 * 1024 * 1024,
                        rootfs_bytes=builder.MIN_ROOTFS_BYTES,
                    )
            self.assertFalse((base / "too-small").exists())

    def test_mke2fs_failure_and_missing_ext4_magic_remove_partial_image(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            tree = base / "tree"
            tree.mkdir()
            image = base / "rootfs.ext4"
            failed = mock.Mock(returncode=1, stdout="fixture formatter error")
            with mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")), \
                    mock.patch.object(builder.subprocess, "run", return_value=failed):
                with self.assertRaisesRegex(builder.PackageError, "fixture formatter error"):
                    builder.format_ext4_image(tree, image, 512 * 1024 * 1024)
            self.assertFalse(image.exists())

            with mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")), \
                    mock.patch.object(builder.subprocess, "run", return_value=mock.Mock(
                        returncode=0, stdout="",
                    )):
                with self.assertRaisesRegex(builder.PackageError, "ext4 superblock"):
                    builder.format_ext4_image(tree, image, 512 * 1024 * 1024)
            self.assertFalse(image.exists())

    def test_output_validation_checks_hash_size_mode_magic_and_sparseness(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            rootfs = base / "rootfs.ext4"
            with rootfs.open("wb") as stream:
                stream.truncate(4096)
                stream.seek(1080)
                stream.write(b"\x53\xef")
            os.chmod(rootfs, 0o444)
            digest = hashlib.sha256(rootfs.read_bytes()).hexdigest()
            self.assertTrue(builder._verify_rootfs_image(
                rootfs, size_bytes=4096, expected_sha256=digest,
            )["read_only"])
            with self.assertRaisesRegex(builder.PackageError, "SHA-256"):
                builder._verify_rootfs_image(rootfs, size_bytes=4096, expected_sha256="0" * 64)
            os.chmod(rootfs, 0o644)
            with self.assertRaisesRegex(builder.PackageError, "read-only"):
                builder._verify_rootfs_image(rootfs, size_bytes=4096, expected_sha256=digest)

            overlay = base / "overlay.ext4"
            with overlay.open("wb") as stream:
                stream.truncate(1024 * 1024)
            os.chmod(overlay, 0o644)
            overlay_digest = hashlib.sha256(overlay.read_bytes()).hexdigest()
            with mock.patch.object(builder, "_allocated_bytes", return_value=0):
                self.assertTrue(builder._verify_overlay(
                    overlay, size_bytes=1024 * 1024, expected_sha256=overlay_digest,
                )["sparse"])
            with mock.patch.object(builder, "_allocated_bytes", return_value=1024 * 1024):
                with self.assertRaisesRegex(builder.PackageError, "not sparse"):
                    builder._verify_overlay(
                        overlay, size_bytes=1024 * 1024, expected_sha256=overlay_digest,
                    )
            os.chmod(overlay, 0o444)
            with self.assertRaisesRegex(builder.PackageError, "writable"):
                builder._verify_overlay(
                    overlay, size_bytes=1024 * 1024,
                )

    def test_init_materializes_disk_on_tmpfs_before_exec_and_disables_tcp(self) -> None:
        source = builder.INIT_SOURCE
        for token in (
            '"/usr/local/share/kernarium/disk0s1.seed"',
            '"/disks/disk0s1"',
            '"tmpfs"',
            '"mode=0755,nosuid,nodev,size=8192m"',
            "SYS_mount",
            "SYS_ftruncate",
            "SYS_pwrite64",
            "O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC",
            'ArgPanelPort[] = "--panel-port"',
            'ZeroPort[] = "0"',
            'ArgVsockPort[] = "--panel-vsock-port"',
            'VsockPort[] = "27042"',
            'ArgRoot[] = "--root"',
            'ArgRootPath[] = "/ios-root"',
            'ArgLaunchd[] = "/sbin/launchd"',
            "SYS_execve",
            "MS_NOSUID | MS_NODEV",
        ):
            self.assertIn(token, source)
        self.assertIn("bl  kernarium_init_main", builder.INIT_ASSEMBLY)
        self.assertNotIn("Android", builder.INIT_ASSEMBLY + source)
        self.assertNotIn("qemu", (builder.INIT_ASSEMBLY + source).lower())
        self.assertNotIn("SYS_fstat", source)
        self.assertNotIn("memset", source)
        self.assertLess(source.index("SYS_mount"), source.index("SYS_execve"))
        self.assertLess(source.index("SYS_pwrite64"), source.index("SYS_execve"))

    def test_resolve_zig_requires_the_pinned_version(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            zig = Path(temporary) / "zig"
            zig.write_text("fixture", encoding="utf-8")
            with mock.patch.object(
                    builder.subprocess, "run",
                    return_value=mock.Mock(returncode=0, stdout="0.14.1\n")) as run:
                self.assertEqual(
                    builder._resolve_zig(zig),
                    (zig.resolve(), "0.14.1"),
                )
            self.assertEqual(run.call_args.args[0], [str(zig.resolve()), "version"])
            with mock.patch.object(
                    builder.subprocess, "run",
                    return_value=mock.Mock(returncode=0, stdout="0.13.0\n")):
                with self.assertRaisesRegex(builder.PackageError, "Zig version mismatch"):
                    builder._resolve_zig(zig)

    def test_build_init_uses_pinned_zig_musl_and_static_no_runtime_flags(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            zig = base / "zig"
            zig.write_text("fixture", encoding="utf-8")

            def fake_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                Path(arguments[-1]).write_bytes(static_arm64_elf())
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(
                    builder, "_resolve_zig",
                    return_value=(zig.resolve(), builder.ZIG_VERSION)), \
                 mock.patch.object(builder.subprocess, "run", side_effect=fake_run) as run:
                binary, report = builder.build_init_elf(base / "work", zig=zig)
            self.assertTrue(binary.is_file())
            command = run.call_args.args[0]
            self.assertEqual(command[:2], [str(zig.resolve()), "cc"])
            self.assertIn("-target", command)
            self.assertIn("aarch64-linux-musl", command)
            self.assertIn("-O2", command)
            for flag in ("-nostdlib", "-static", "-ffreestanding",
                         "-fno-builtin", "-fno-stack-protector", "-Wl,-e,_start"):
                self.assertIn(flag, command)
            self.assertNotIn("-fuse-ld=lld", command)
            self.assertTrue(any(Path(item).suffix == ".c" for item in command))
            self.assertTrue(any(Path(item).suffix == ".S" for item in command))
            self.assertEqual(report["elf"]["machine"], "EM_AARCH64")
            self.assertEqual(report["target"], "aarch64-linux-musl")
            self.assertEqual(report["zig_version"], builder.ZIG_VERSION)
            self.assertNotIn("ndk_revision", report)
            self.assertNotIn("android_api", report)
            self.assertEqual(report["disk_materialization"]["delivery_path"], "/disks/disk0s1")
            self.assertTrue(report["disk_materialization"]["avoids_overlay_copy_up"])

    def test_symlinks_and_readonly_modes_are_preserved_without_following(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            package, root, _disk = make_prepared_package(base)
            outside = base / "outside-secret"
            outside.write_bytes(b"must not be copied or hashed")
            try:
                (root / "System/External").symlink_to(outside)
                directory_link = root / "Locked"
                directory_link.mkdir()
                (directory_link / "Nested").mkdir()
                (directory_link / "Nested/File").write_bytes(b"nested")
                os.chmod(directory_link / "Nested/File", 0o751)
                os.chmod(directory_link, 0o555)
            except (OSError, NotImplementedError) as error:
                self.skipTest(f"symlink or POSIX directory mode unavailable: {error}")

            ikernel = base / "ikernel"
            ikernel.write_bytes(static_arm64_elf())
            init = base / "init"
            init.write_bytes(static_arm64_elf())
            observed: dict[str, object] = {}

            def fake_mke2fs(arguments: list[str], **kwargs: object) -> mock.Mock:
                tree = Path(arguments[arguments.index("-d") + 1])
                link = tree / "ios-root/System/External"
                observed["is_link"] = link.is_symlink()
                observed["target"] = os.readlink(link) if link.is_symlink() else None
                observed["secret_exists"] = (tree / "ios-root/System/outside-secret").exists()
                observed["mode"] = stat.S_IMODE(
                    (tree / "ios-root/Locked/Nested/File").stat().st_mode
                )
                observed["dir_mode"] = stat.S_IMODE(
                    (tree / "ios-root/Locked").stat().st_mode
                )
                return install_fake_mke2fs(arguments, **kwargs)

            with sparse_allocation_check(), \
                    mock.patch.object(builder, "resolve_mke2fs", return_value=Path("mke2fs")), \
                    mock.patch.object(builder.subprocess, "run", side_effect=fake_mke2fs):
                builder.build_package(
                    package, ikernel, base / "output", init_binary=init,
                    overlay_bytes=1 * 1024 * 1024 * 1024,
                )
            self.assertTrue(observed["is_link"])
            self.assertEqual(observed["target"], str(outside))
            self.assertFalse(observed["secret_exists"])
            self.assertEqual(observed["mode"], 0o751)
            self.assertEqual(observed["dir_mode"], 0o555)

    def test_compact_partition_layout_matches_framework_gpt_and_marker(self) -> None:
        layout = builder.compact_disk_layout(48)
        self.assertEqual(layout["disk_bytes"], 48 * 1024 * 1024 * 1024)
        self.assertEqual(layout["disk_bytes"], 51539607552)
        self.assertEqual(layout["disk_sectors"], 100663296)
        self.assertEqual(layout["table_sectors"], 32)
        self.assertEqual(layout["first_usable_lba"], 2048)
        self.assertEqual(layout["last_usable_lba"], 100663262)
        self.assertEqual(layout["partition_sectors"], 100661215)
        self.assertEqual(layout["partition_bytes"], 51538542080)
        self.assertEqual(builder.compact_partition_bytes(48), 51538542080)
        self.assertEqual(layout["ext4_blocks"], 12582651)
        self.assertEqual(layout["ext4_bytes"], 51538538496)
        self.assertEqual(layout["partition_trailing_bytes"], 3584)
        self.assertEqual(layout["marker_partition_offset"], 1024)
        self.assertEqual(layout["marker_disk_offset"], 2048 * 512 + 1024)
        self.assertEqual(
            builder.COMPACT_PARTITION_MARKER,
            b"KERNARIUM NEW USER DATA v1\n",
        )
        self.assertEqual(builder.COMPACT_DATA_GIB, 48)
        self.assertEqual(builder.COMPACT_DATA_LAYOUT, 2)
        self.assertEqual(builder.COMPACT_IMAGE_BOOT_API_VERSION, 65)
        for invalid in (0, 31, 65, True):
            with self.subTest(invalid=invalid):
                with self.assertRaisesRegex(builder.PackageError, "32-64"):
                    builder.compact_disk_layout(invalid)

    def test_compact_ext4_seed_builder_roundtrips_nonzero_extents(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            work = base / "seed-work"
            layout = builder.compact_disk_layout(48)
            image_bytes = bytearray(2 * builder.SEED_BLOCK_BYTES)
            image_bytes[:4] = b"META"
            image_bytes[1080:1082] = b"\x53\xef"
            label = builder.COMPACT_EXT4_LABEL.ljust(16, b"\0")
            image_bytes[1144:1160] = label
            image_bytes[4096:4104] = b"TAILMARK"
            captured: dict[str, object] = {}

            def fake_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                captured["command"] = arguments
                image = Path(arguments[-2])
                image.write_bytes(image_bytes)
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(
                    builder, "_create_sparse_file",
                    side_effect=lambda path, size: captured.setdefault(
                        "requested_size", size,
                    )), \
                    mock.patch.object(builder, "resolve_mke2fs",
                                      return_value=Path("mke2fs")), \
                    mock.patch.object(builder, "_logical_file_size",
                                      return_value=layout["ext4_bytes"]), \
                    mock.patch.object(builder, "_ext4_nonzero_ranges",
                                      return_value=[(0, 2 * builder.SEED_BLOCK_BYTES)]), \
                    mock.patch.object(builder.subprocess, "run", side_effect=fake_run):
                seed, report = builder.format_compact_ext4_seed(48, work)

            command = captured["command"]
            self.assertEqual(command[0], "mke2fs")
            for token in (
                "-F", "-t", "ext4", "-b", "4096", "-m", "0",
                "-L", "kernarium-data",
                "-E", "lazy_itable_init=1,lazy_journal_init=1",
            ):
                self.assertIn(token, command)
            self.assertEqual(command[-1], str(layout["ext4_blocks"]))
            self.assertEqual(captured["requested_size"], layout["ext4_bytes"])
            self.assertTrue(seed.is_file())
            self.assertFalse((work / "data-ext4.img").exists())
            self.assertEqual(stat.S_IMODE(seed.stat().st_mode), 0o444)
            raw = seed.read_bytes()
            magic, version, header_size, logical, count, nonzero, flags = \
                builder.SEED_HEADER.unpack_from(raw)
            self.assertEqual(magic, b"KET4SEED")
            self.assertEqual((version, header_size, flags), (1, 48, 0))
            self.assertEqual(logical, layout["partition_bytes"])
            self.assertEqual((count, nonzero), (1, 8192))
            offset, length = builder.SEED_RECORD.unpack_from(raw, 48)
            self.assertEqual((offset, length), (0, 8192))
            restored = raw[48 + 16:]
            self.assertEqual(restored, bytes(image_bytes))
            self.assertEqual(report["seed_path"], builder.COMPACT_EXT4_SEED_GUEST_PATH)
            self.assertEqual(report["seed_size_bytes"], len(raw))
            self.assertEqual(report["seed_sha256"], hashlib.sha256(raw).hexdigest())
            self.assertEqual(report["ext4_label"], "kernarium-data")
            with self.assertRaisesRegex(builder.PackageError, "already exists|not empty"):
                builder.format_compact_ext4_seed(48, work)

    def test_erofs_formatter_is_reproducible_readonly_and_cleans_failures(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            tree = base / "root"
            (tree / "sbin").mkdir(parents=True)
            (tree / "sbin/init").write_bytes(b"init")
            image = base / "linux-rootfs.erofs"
            commands: list[list[str]] = []

            def fake_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                commands.append(arguments)
                image_path = Path(arguments[-2])
                with image_path.open("xb") as stream:
                    stream.truncate(builder.COMPACT_MIN_ROOTFS_BYTES)
                    stream.seek(1024)
                    stream.write(b"\xe2\xe1\xf5\xe0")
                    stream.flush()
                    os.fsync(stream.fileno())
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(builder, "resolve_mkfs_erofs",
                                   return_value=Path("mkfs.erofs")) as resolve, \
                    mock.patch.object(builder.subprocess, "run", side_effect=fake_run):
                report = builder.format_erofs_image(tree, image)
            resolve.assert_called_once_with(None)
            self.assertTrue(builder._erofs_magic_present(image))
            self.assertEqual(image.stat().st_size, builder.COMPACT_MIN_ROOTFS_BYTES)
            self.assertEqual(stat.S_IMODE(image.stat().st_mode), 0o444)
            self.assertEqual(report["format"], "erofs")
            self.assertEqual(report["permissions"], "0444")
            self.assertEqual(report["reproducible_timestamp"], 0)
            self.assertEqual(report["uuid"], "cleared")
            self.assertEqual(
                commands[0][:9],
                [
                    "mkfs.erofs", "-T", "0", "-U", "clear", "-b", "4096",
                    "--fsalignblks=4096", "-L",
                ],
            )
            self.assertEqual(commands[0][9], builder.COMPACT_EROFS_LABEL)

            failed_image = base / "failed.erofs"
            def failing_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                Path(arguments[-2]).write_bytes(b"partial")
                return mock.Mock(returncode=1, stdout="fixture erofs failure")

            with mock.patch.object(builder, "resolve_mkfs_erofs",
                                   return_value=Path("mkfs.erofs")), \
                    mock.patch.object(builder.subprocess, "run", side_effect=failing_run):
                with self.assertRaisesRegex(builder.PackageError, "fixture erofs failure"):
                    builder.format_erofs_image(tree, failed_image)
            self.assertFalse(failed_image.exists())

    def test_erofs_formatter_enforces_minimum_and_16mib_alignment(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            tree = base / "root"
            (tree / "sbin").mkdir(parents=True)
            (tree / "sbin/init").write_bytes(b"init")
            image = base / "linux-rootfs.erofs"
            commands: list[list[str]] = []

            def minimum_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                commands.append(arguments)
                image_path = Path(arguments[-2])
                with image_path.open("xb") as stream:
                    stream.truncate(builder.COMPACT_ROOTFS_PLAN_ALIGNMENT)
                    stream.seek(1024)
                    stream.write(b"\xe2\xe1\xf5\xe0")
                    stream.flush()
                    os.fsync(stream.fileno())
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(
                    builder, "resolve_mkfs_erofs",
                    return_value=Path("mkfs.erofs")), \
                    mock.patch.object(
                        builder.subprocess, "run", side_effect=minimum_run,
                    ):
                report = builder.format_erofs_image(tree, image)

            self.assertEqual(commands[0][7], "--fsalignblks=4096")
            self.assertEqual(report["size_bytes"], builder.COMPACT_MIN_ROOTFS_BYTES)
            self.assertEqual(image.stat().st_size, builder.COMPACT_MIN_ROOTFS_BYTES)
            self.assertEqual(
                image.stat().st_size % builder.COMPACT_ROOTFS_PLAN_ALIGNMENT,
                0,
            )
            verified = builder._verify_compact_rootfs_image(
                image,
                size_bytes=builder.COMPACT_MIN_ROOTFS_BYTES,
                expected_sha256=hashlib.sha256(image.read_bytes()).hexdigest(),
            )
            self.assertEqual(verified["size_bytes"], builder.COMPACT_MIN_ROOTFS_BYTES)

            maximum = base / "maximum.erofs"
            with maximum.open("xb") as stream:
                stream.truncate(builder.COMPACT_MAX_ROOTFS_BYTES)
                stream.seek(1024)
                stream.write(b"\xe2\xe1\xf5\xe0")
                stream.flush()
                os.fsync(stream.fileno())
            maximum.chmod(0o444)
            maximum_report = builder._verify_compact_rootfs_image(
                maximum,
                size_bytes=builder.COMPACT_MAX_ROOTFS_BYTES,
                expected_sha256=hashlib.sha256(maximum.read_bytes()).hexdigest(),
            )
            self.assertEqual(maximum_report["size_bytes"], builder.COMPACT_MAX_ROOTFS_BYTES)

            unaligned = base / "unaligned.erofs"
            unaligned_size = builder.COMPACT_MIN_ROOTFS_BYTES + 4096
            with unaligned.open("xb") as stream:
                stream.truncate(unaligned_size)
                stream.seek(1024)
                stream.write(b"\xe2\xe1\xf5\xe0")
                stream.flush()
                os.fsync(stream.fileno())
            unaligned.chmod(0o444)
            with self.assertRaisesRegex(
                    builder.PackageError, "must be 16 MiB aligned"):
                builder._verify_compact_rootfs_image(
                    unaligned,
                    size_bytes=unaligned_size,
                    expected_sha256=hashlib.sha256(unaligned.read_bytes()).hexdigest(),
                )

            rejected = base / "rejected-unaligned.erofs"

            def unaligned_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                image_path = Path(arguments[-2])
                with image_path.open("xb") as stream:
                    stream.truncate(unaligned_size)
                    stream.seek(1024)
                    stream.write(b"\xe2\xe1\xf5\xe0")
                    stream.flush()
                    os.fsync(stream.fileno())
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(
                    builder, "resolve_mkfs_erofs",
                    return_value=Path("mkfs.erofs")), \
                    mock.patch.object(
                        builder.subprocess, "run", side_effect=unaligned_run,
                    ):
                with self.assertRaisesRegex(
                        builder.PackageError, "not 16 MiB aligned"):
                    builder.format_erofs_image(tree, rejected)
            self.assertFalse(rejected.exists())

    def test_compact_init_uses_arm64_open_flags_for_prepared_marker(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        self.assertRegex(source, r"(?m)^#define O_DIRECTORY\s+040000$")
        self.assertRegex(source, r"(?m)^#define O_NOFOLLOW\s+0100000$")
        self.assertIn("O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC", source)
        self.assertIn("O_RDONLY | O_DIRECTORY | O_CLOEXEC", source)

    def test_compact_init_validates_and_syncs_prepared_files_before_boot(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        self.assertIn("#define SYS_syncfs       267", source)
        self.assertIn("synced = sys_call(SYS_syncfs, directory);", source)
        resume = source[source.index("if (resume_prepared) {"):
                        source.index("long connection = listen_for_upload();")]
        self.assertLess(resume.index("verify_prepared_cache()"), resume.index("run_fwprep(0)"))
        self.assertLess(resume.index("sync_prepared_data()"), resume.index("write_prepared_marker()"))
        install = source[source.index("int status = run_fwprep(repair_cache ? 2 : 1);"):]
        success = install[install.index("if (!data_disk_is_apfs()") :]
        checkpoints = [success.index(call) for call in (
            "verify_prepared_cache()", "sync_prepared_data()", "cleanup_upload()",
            "write_prepared_marker()", "send_completion((int)connection, 0)", "exec_ikernel()",
        )]
        self.assertEqual(checkpoints, sorted(checkpoints))

    def test_compact_cache_repair_preserves_live_ios_and_apfs_data(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        self.assertIn('"/disks/ios-root-cache-repair"', source)
        self.assertIn('"-staged"', source)
        self.assertIn('"repair-cache"', source)
        repair = source[source.index("int kernarium_init_main(void)"):]
        repair = repair[repair.index("if (resume_prepared) {"):
                        repair.index('long connection = listen_for_upload();')]
        self.assertIn("repair_cache = 1;", repair)
        self.assertIn('run_fwprep(repair_cache ? 2 : 1)', source)
        self.assertIn("verify_cache_directory(repair_cache ? RepairCacheDir : CacheDir)", source)
        self.assertIn("if (repair_cache && run_fwprep(3) != 0)", source)
        self.assertIn("existing user data was kept", source)
        repaired = source.index("if (repair_cache && run_fwprep(3) != 0)")
        refreshed = source.index("int dataStatus = run_fwprep(0);", repaired)
        synced = source.index("if (sync_prepared_data() != 0)", refreshed)
        self.assertLess(refreshed, synced)
        self.assertIn("prepared data refresh after cache repair failed", source)
        self.assertLess(source.index("sync_prepared_data() != 0", repair.index("repair_cache = 1;")),
                        source.index("write_prepared_marker() != 0", repair.index("repair_cache = 1;")))

    def test_compact_cache_file_bounds_with_native_fixture(self) -> None:
        compiler = os.environ.get("ZIG") or shutil.which("zig")
        if not compiler:
            self.skipTest("native C fixture requires Zig on PATH or in ZIG")
        source = builder.COMPACT_INIT_SOURCE
        decoders = source[source.index("static u32 load_u32"):
                          source.index("static u64 rot_right")]
        compare = source[source.index("static int bytes_equal"):
                         source.index("static int bytes_zero")]
        bounds = source[source.index("static int cache_file_has_mapped_bytes"):
                        source.index("static int verify_cache_directory")]
        self.assertIn("static int cache_file_name_is_mapped(", bounds)
        self.assertNotIn("verify_cache_directory", bounds)
        fixture = ROOT / "tests/firmware-kernarium-cache-bounds.c"
        with tempfile.TemporaryDirectory() as temporary:
            work = Path(temporary)
            (work / "cache-bounds.inc").write_text(decoders + compare + bounds, encoding="ascii")
            executable = work / ("cache-bounds.exe" if os.name == "nt" else "cache-bounds")
            subprocess.run([compiler, "cc", "-std=c11", "-Wall", "-Wextra", "-Werror",
                            "-I", str(work), str(fixture), "-o", str(executable)],
                           check=True, timeout=120)
            subprocess.run([executable], check=True, timeout=10)

    def test_compact_cache_name_filter_matches_go_allowlist(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        self.assertIn(
            'static const char prefix[] = "dyld_shared_cache_arm64e";',
            source,
        )
        self.assertIn("static int cache_file_name_is_mapped(", source)
        self.assertIn("if (!cache_file_name_is_mapped(name, name_size)) continue;", source)
        self.assertNotIn("ignored_suffixes", source)
        fixture = (ROOT / "tests/firmware-kernarium-cache-bounds.c").read_text(
            encoding="utf-8"
        )
        for name, expected in (
            ("dyld_shared_cache_arm64e", 1),
            ("dyld_shared_cache_arm64e.000", 1),
            ("dyld_shared_cache_arm64e.000.dyldsymbols", 1),
            ("dyld_shared_cache_arm64e.a2s", 0),
            ("dyld_shared_cache_arm64e.symbols", 0),
            ("dyld_shared_cache_arm64e.000.dyld", 0),
            ("dyld_shared_cache_arm64e.000.dyldsym.bols", 0),
        ):
            self.assertIn(f'expect_name("{name}", {expected});', fixture)

    def test_compact_init_source_binds_marker_seed_and_persistent_upload(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        for token in (
            'PartitionMarker[] = "KERNARIUM NEW USER DATA v1\\n"',
            'SeedMagic[] = "KET4SEED"',
            'UploadMagic[] = "KFPROV01"',
            'CompletionMagic[] = "KFPACK01"',
            '"/usr/local/share/kernarium/data-ext4.seed"',
            '"/usr/local/share/kernarium/fcs-key-22H401.pem"',
            '"/dev/ubdb1"',
            '"/dev/null"',
            '"/disks"',
            '"/disks/ios-root"',
            '"/disks/ios-root.legacy-conflict"',
            '"/disks/disks/disk0s1"',
            '"/disks/fwprep-scratch"',
            '"/disks/kernarium-fwprep-upload"',
            '"/disks/kernarium-fwprep-upload/094-32062-048.dmg.aea.key"',
            '"/disks/kernarium-fwprep-upload/094-31934-048.dmg.aea.key"',
            '"/disks/prepared/22H401.ready"',
            '"/disks/prepared.legacy-marker"',
            '"/disks/ios-root/.system-volume"',
            '"/disks/ios-root/private/var/.data-volume"',
            'Ext4Type[] = "ext4"',
            "UploadManifestDigests[3][48]",
            "UploadTransferUsesManifest[3] = {1, 0, 0}",
            "memcpy(supplied_digest, header + 40, 48);",
            "bytes_equal(supplied_digest, UploadManifestDigests[index], 48)",
            "memcpy(transfer_digest, supplied_digest, 48);",
            "upload payload SHA-384 mismatch",
            "static int copy_fcs_key(const char *destination)",
            "static int install_fcs_keys(void)",
            "O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600",
            "total != FCS_KEY_BYTES",
            "cannot install offline FCS key cache",
            "offline FCS key cache installation failed",
            'FwprepDeviceKey[] = FWPREP_DEVICE_KEY',
            '"/usr/local/bin/fwprep"',
            '"/usr/local/bin/ikernel"',
            'ArgInstall[] = "install"',
            'ArgData[] = "data"',
            'ArgFirmware[] = "-firmware"',
            'ArgRoot[] = "-root"',
            'ArgIkernelRoot[] = "--root"',
            'ArgIkernel[] = "-ikernel"',
            'ArgDevice[] = "-device"',
            'ArgPanelPort[] = "--panel-port"',
            'ArgVsockPort[] = "--panel-vsock-port"',
            'ArgLaunchd[] = "/sbin/launchd"',
            'EnvTmp[] = "TMPDIR=/disks/tmp"',
            "51538542080ULL",
            "137438953472ULL",
            "0xcbbb9d5dc1059ed8ULL",
            "#define SHA",
        ):
            if token == "#define SHA":
                self.assertIn("Sha384Iv", source)
                self.assertIn("Sha384K", source)
            else:
                self.assertIn(token, source)
        for macro, number in (
            ("SYS_mkdirat", 34), ("SYS_unlinkat", 35), ("SYS_renameat", 38),
            ("SYS_mount", 40), ("SYS_openat", 56), ("SYS_statx", 291),
            ("SYS_pipe2", 59),
            ("SYS_pwrite64", 68), ("SYS_fsync", 82), ("SYS_fdatasync", 83),
            ("SYS_nanosleep", 101), ("SYS_socket", 198), ("SYS_bind", 200),
            ("SYS_listen", 201), ("SYS_accept", 202), ("SYS_shutdown", 210),
            ("SYS_clone", 220), ("SYS_execve", 221), ("SYS_accept4", 242),
            ("SYS_wait4", 260),
            ("EBUSY", 16),
            ("MS_NOATIME", 1024),
        ):
            self.assertRegex(source, rf"#define {macro}\s+{number}\b")
        self.assertRegex(source, r"#define DEVICE_KEY\s+\"iPhone11,8-22H401\"")
        self.assertRegex(source, r"#define FWPREP_DEVICE_KEY\s+\"iPhone11,8\"")
        self.assertRegex(source, r"#define FCS_KEY_BYTES\s+241\b")
        self.assertEqual(builder.DEVICE_KEY, "iPhone11,8-22H401")
        self.assertEqual(builder.FWPREP_DEVICE_KEY, "iPhone11,8")
        self.assertEqual(builder.FCS_KEY_BYTES, 241)
        self.assertEqual(builder.PREPARED_MARKER_CONTENT, "iPhone11,8-22H401\n")
        self.assertIn("arguments[9] = (char *)FwprepDeviceKey;", source)
        ikernel_exec = source[
            source.index("static int exec_ikernel(void)"):
            source.index("static int classify_partition", source.index(
                "static int exec_ikernel(void)"
            ))
        ]
        self.assertIn("(char *)ArgIkernelRoot", ikernel_exec)
        self.assertNotIn("(char *)ArgRoot", ikernel_exec)
        self.assertIn("(char *)ArgRoot", source[source.index("static int run_fwprep"):])
        cleanup = source[
            source.index("static int cleanup_upload(void)"):
            source.index("static int prepare_directory_with_cleanup(void)")
        ]
        self.assertIn("UploadKeyPaths[index]", cleanup)
        install_keys = source.index("if (install_fcs_keys() != 0)")
        fresh_install = source.index(
            "int status = run_fwprep(repair_cache ? 2 : 1);", install_keys
        )
        self.assertLess(install_keys, fresh_install)
        self.assertIn("put_u32(address + 4, 27043);", source)
        self.assertIn('VsockPort[] = "27042"', source)
        self.assertEqual(source.count("MS_BIND"), 2)
        self.assertIn("mount_filesystem(GpuBundlePath, GpuMountPoint, 0, MS_BIND, 0)", source)
        self.assertNotIn('"/disks/disk0s1"', source)

        self.assertNotIn('"/disks/.disk0s1.tmp"', source)
        self.assertIn(
            'static const char DataDiskPath[] = "/disks/disks/disk0s1";',
            source,
        )
        self.assertIn("DataDiskPath", source[source.index("data_disk_is_apfs"):])
        self.assertNotIn("newfs_apfs", source)
        self.assertIn(
            "mount_filesystem(DataDevice, DisksDir, Ext4Type,",
            source,
        )
        self.assertIn(
            "MS_NOSUID | MS_NODEV | MS_NOATIME, 0) != 0)",
            source,
        )
        self.assertNotIn("NoAtime", source)
        self.assertNotIn('"noatime"', source)
        self.assertNotIn("UploadDigests", source)
        devmount = source[
            source.index("static int mount_devtmpfs(void)"):
            source.index("static int empty_file_exists", source.index("static int mount_devtmpfs(void)"))
        ]
        self.assertIn("if (path_exists(DevNull)) return 0;", devmount)
        self.assertIn("result == -EBUSY && path_exists(DevNull)", devmount)
        self.assertIn("if (mount_devtmpfs() != 0)", source)
        self.assertNotIn("ensure_directory(DevDir)", source)
        self.assertNotIn(
            "mount_filesystem(DevTmpfsSource, DevDir, DevTmpfsType,",
            source,
        )
        self.assertNotIn(
            "mount_filesystem(Ext4Source, DisksDir, Ext4Type,",
            source,
        )
        self.assertIn("SYS_pwrite64", source)
        self.assertIn("SYS_fdatasync", source)
        self.assertIn("SYS_clone", source)
        self.assertIn("SYS_wait4", source)
        self.assertNotIn('"tmpfs"', source)
        self.assertNotIn("size=8192m", source)
        self.assertNotIn('"/tmp', source)
        self.assertNotIn("mkfs", source.lower())
        self.assertNotIn("qemu", source.lower())
        self.assertNotIn("android", source.lower())
        marker_check = source.index("if (marker_matches((int)device))")
        restore_call = source.index("restore_data_seed()", marker_check)
        formatted_check = source.index("ext4_layout_matches((int)device)", restore_call)
        self.assertLess(restore_call, formatted_check)
        self.assertIn("if (!fresh)", source)
        self.assertIn("int resume_prepared = 0;", source)
        self.assertIn("if (prepared_marker_valid())", source)
        self.assertIn("else if (prepared_root_complete())", source)
        self.assertIn(
            "incomplete prepared root; accepting a replacement upload",
            source,
        )
        self.assertNotIn(
            "if (!prepared_root_complete()) return report_prepared_invalid();",
            source,
        )
        self.assertIn("empty_file_exists(SystemVolumeMarker)", source)
        self.assertIn("empty_file_exists(DataVolumeMarker)", source)
        self.assertIn("recover_marker = 1;", source)
        self.assertIn('"legacy prepared root data recovery failed"', source)
        recovery = source.index("recover_marker = 1;")
        recovery_data = source.index("int status = run_fwprep(0);", recovery)
        recovery_disk = source.index("if (!data_disk_is_apfs()", recovery_data)
        recovery_marker = source.index(
            "write_prepared_marker() != 0", recovery_disk
        )
        recovery_warning = source.index(
            'warn("continuing without a durable prepared marker");',
            recovery_marker,
        )
        recovery_exec = source.index("return exec_ikernel();", recovery_warning)
        upload = source.index("long connection = listen_for_upload();")
        self.assertLess(recovery_marker, upload)
        self.assertLess(recovery_warning, recovery_exec)
        incomplete = source.index(
            "incomplete prepared root; accepting a replacement upload"
        )
        self.assertLess(incomplete, upload)
        fresh_marker = source.index(
            "write_prepared_marker() != 0", fresh_install
        )
        fresh_warning = source.index(
            'warn("continuing without a durable prepared marker");',
            fresh_marker,
        )
        fresh_completion = source.index(
            "send_completion((int)connection, 0)", fresh_warning
        )
        fresh_exec = source.index("return exec_ikernel();", fresh_completion)
        self.assertLess(fresh_marker, fresh_warning)
        self.assertLess(fresh_warning, fresh_completion)
        self.assertLess(fresh_completion, fresh_exec)
        self.assertIn(
            'write_text(2, "kernarium compact init: warning: ");',
            source,
        )
        for stage_error in (
            "cannot create prepared marker temporary file",
            "cannot write prepared marker temporary file",
            "cannot sync prepared marker temporary file",
            "cannot close prepared marker temporary file",
            "cannot rename prepared marker",
            "prepared marker verification failed",
        ):
            self.assertIn(stage_error, source)
        ensure_directory = source[
            source.index("static int ensure_directory(const char *path)"):
            source.index("static int mount_filesystem", source.index(
                "static int ensure_directory(const char *path)"
            ))
        ]
        self.assertIn("AT_SYMLINK_NOFOLLOW, STATX_TYPE", ensure_directory)
        self.assertIn("load_u16(metadata + 28)", ensure_directory)
        self.assertIn("(mode & S_IFMT) != S_IFDIR", ensure_directory)
        self.assertIn("result != -EEXIST", ensure_directory)
        ensure_ios_root = source[
            source.index("static int ensure_ios_root_directory(void)"):
            source.index("static int ensure_prepared_directory(void)")
        ]
        self.assertIn("inspected == -ENOENT", ensure_ios_root)
        self.assertIn("AT_SYMLINK_NOFOLLOW, STATX_TYPE", ensure_ios_root)
        self.assertIn("(mode & S_IFMT) == S_IFDIR", ensure_ios_root)
        self.assertIn("fail_path_errno(", ensure_ios_root)
        self.assertIn("O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC", ensure_ios_root)
        self.assertIn("SYS_renameat", ensure_ios_root)
        self.assertIn('warn("preserved the non-directory iOS root path as legacy conflict");',
                      ensure_ios_root)
        self.assertLess(
            ensure_ios_root.index("IosRootLegacyPath"),
            ensure_ios_root.index("SYS_renameat"),
        )
        self.assertIn("index == 0 ? ensure_ios_root_directory()", source)
        marker_valid = source[
            source.index("static int prepared_marker_valid(void)"):
            source.index("static int write_prepared_marker(void)")
        ]
        self.assertIn("if (!prepared_root_complete()) return 0;", marker_valid)
        ensure_prepared = source[
            source.index("static int ensure_prepared_directory(void)"):
            source.index("static int mount_filesystem", source.index(
                "static int ensure_prepared_directory(void)"
            ))
        ]
        self.assertIn("PreparedMarkerContent", ensure_prepared)
        self.assertIn("O_NOFOLLOW | O_NONBLOCK", ensure_prepared)
        self.assertIn("O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC", ensure_prepared)
        self.assertIn("SYS_renameat", ensure_prepared)
        self.assertIn('warn("preserved the legacy flat prepared marker");',
                      ensure_prepared)
        self.assertIn("index == 4 ? ensure_prepared_directory()", source)
        self.assertIn('write_text(2, path);', source)
        marker_write = source[
            source.index("static int write_prepared_marker(void)"):
            source.index("static int cleanup_upload(void)")
        ]
        self.assertIn(
            "prepared marker directory fsync failed; verifying marker",
            marker_write,
        )
        self.assertLess(
            marker_write.index(
                "prepared marker directory fsync failed; verifying marker"
            ),
            marker_write.index("if (!prepared_marker_valid())"),
        )
        prepare = source.index("static int prepare_data_volume(void)")
        prepare_end = source.index("static int path_exists", prepare)
        prepare_body = source[prepare:prepare_end]
        for forbidden in (
            "SYS_openat", "SYS_ftruncate", "mount_filesystem", "DataDiskPath"
        ):
            self.assertNotIn(forbidden, prepare_body)
        self.assertIn("fwprep install failed", source)
        self.assertIn("cannot report the final preparation status", source)

    def test_pinned_fcs_key_contract_accepts_only_verified_pem(self) -> None:
        self.assertEqual(
            builder.FCS_KEY["source_url"],
            "https://wkms-public.apple.com/fcs-keys/"
            "tfzVNN0Y0Cx2Ui85j26oZueGJBTAlgN-HzOViDodmHU=",
        )
        self.assertEqual(
            builder.FCS_KEY_SHA256,
            "073f2e2f082595f4b409856024f2f5bbf23e66cb01afc1dbee0608c3e0237b23",
        )
        self.assertEqual(builder.FCS_KEY_BYTES, 241)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "fcs-key.pem"
            raw = write_fcs_key_fixture(path)
            digest = hashlib.sha256(raw).hexdigest()
            with mock.patch.object(builder, "FCS_KEY_SHA256", digest):
                report = builder.fcs_key_report(path)
            self.assertEqual(report["sha256"], digest)
            self.assertEqual(report["size_bytes"], 241)
            self.assertEqual(report["in_image_path"], builder.COMPACT_FCS_KEY_GUEST_PATH)
            self.assertEqual(
                report["cache_paths"],
                [
                    "/disks/kernarium-fwprep-upload/094-32062-048.dmg.aea.key",
                    "/disks/kernarium-fwprep-upload/094-31934-048.dmg.aea.key",
                ],
            )
            self.assertEqual(report["cache_mode"], "0600")
            with mock.patch.object(builder, "FCS_KEY_SHA256", "0" * 64):
                with self.assertRaisesRegex(
                        builder.PackageError, "does not match firmware/sources.json"):
                    builder.fcs_key_report(path)

    def test_compact_init_compile_uses_pinned_zig_and_compact_source(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            zig = base / "zig"
            zig.write_text("fixture", encoding="utf-8")

            def fake_run(arguments: list[str], **kwargs: object) -> mock.Mock:
                source = next(Path(item) for item in arguments if str(item).endswith(".c"))
                self.assertEqual(source.read_text(encoding="utf-8"), builder.COMPACT_INIT_SOURCE)
                self.assertIn("void *memcpy(", source.read_text(encoding="utf-8"))
                Path(arguments[-1]).write_bytes(static_arm64_elf())
                return mock.Mock(returncode=0, stdout="")

            with mock.patch.object(
                    builder, "_resolve_zig",
                    return_value=(zig.resolve(), builder.ZIG_VERSION)), \
                 mock.patch.object(builder.subprocess, "run", side_effect=fake_run) as run:
                binary, report = builder.build_compact_init_elf(base / "work", zig=zig)
            self.assertTrue(binary.is_file())
            command = run.call_args.args[0]
            self.assertEqual(command[:2], [str(zig.resolve()), "cc"])
            self.assertIn("aarch64-linux-musl", command)
            self.assertIn("-O2", command)
            for flag in (
                "-nostdlib", "-static", "-ffreestanding", "-fno-builtin",
                "-fno-stack-protector", "-Wl,-e,_start",
            ):
                self.assertIn(flag, command)
            self.assertNotIn("-fuse-ld=lld", command)
            self.assertIn("kernarium-compact-init.S", " ".join(map(str, command)))
            self.assertIn("kernarium-compact-init.c", " ".join(map(str, command)))
            self.assertEqual(report["image_boot_api_version"], 65)
            self.assertEqual(report["elf"]["machine"], "EM_AARCH64")
            self.assertEqual(report["target"], "aarch64-linux-musl")
            self.assertEqual(report["zig_version"], builder.ZIG_VERSION)
            self.assertEqual(
                report["data_materialization"]["upload_directory"],
                "/disks/kernarium-fwprep-upload",
            )
            self.assertEqual(report["data_materialization"]["mount_path"], "/disks")
            self.assertTrue(report["data_materialization"]["persistent"])
            self.assertTrue(report["data_materialization"]["avoids_tmpfs_upload"])

    def test_compact_upload_protocol_roundtrips_and_stages_exact_bytes(self) -> None:
        members = compact_members()
        self.assertEqual(len(builder.COMPACT_MEMBERS), 3)
        self.assertEqual(builder.PROTOCOL_HEADER_SIZE, 96)
        self.assertEqual(builder.PROTOCOL_COMPLETION_SIZE, 16)
        self.assertEqual(builder.PROTOCOL_UPLOAD_VSOCK_PORT, 27043)
        for index, expected in enumerate(builder.COMPACT_MEMBERS):
            self.assertEqual(expected["index"], index)
            self.assertEqual(len(expected["manifest_sha384"]), 96)
            self.assertEqual(expected["payload_size"] % 1, 0)
        self.assertEqual(
            [member["transfer_digest_policy"] for member in builder.COMPACT_MEMBERS],
            [
                "pinned-manifest-sha384",
                "aea1-container-sha384",
                "aea1-container-sha384",
            ],
        )
        for member in members:
            encoded = builder.encode_upload_header(member)
            self.assertEqual(encoded[:8], b"KFPROV01")
            self.assertEqual(len(encoded), 96 + len(member["name"]))
            decoded = builder.decode_upload_header(encoded)
            self.assertEqual(decoded["index"], member["index"])
            self.assertEqual(decoded["name"], member["name"])
            self.assertEqual(decoded["payload_size"], member["payload_size"])
            self.assertEqual(
                decoded["transfer_sha384_hex"], member["transfer_sha384"],
            )
        self.assertNotEqual(
            members[1]["manifest_sha384"], members[1]["transfer_sha384"],
        )

        with tempfile.TemporaryDirectory() as temporary:
            staging = Path(temporary) / "upload"
            result = builder.verify_compact_upload(
                io.BytesIO(compact_upload_bytes(members)),
                members=members,
                staging_dir=staging,
                chunk_size=3,
            )
            self.assertEqual(result["status"], 0)
            self.assertEqual(result["status_name"], "ok")
            self.assertEqual(result["members"], 3)
            self.assertEqual(result["payload_bytes"], 23)
            self.assertEqual(result["staged"], [
                str((staging / "alpha.bin").resolve()),
                str((staging / "beta.bin").resolve()),
                str((staging / "gamma.bin").resolve()),
            ])
            self.assertEqual((staging / "alpha.bin").read_bytes(), b"alpha")
            self.assertEqual((staging / "beta.bin").read_bytes(), b"bravo-bytes")
            self.assertEqual((staging / "gamma.bin").read_bytes(), b"charlie")
            self.assertFalse(list(staging.glob("*.partial")))
            self.assertEqual(list(staging.glob(".*.partial")), [])

    def test_compact_upload_rejects_each_header_and_payload_mismatch(self) -> None:
        members = compact_members()
        first = members[0]
        header_cases = (
            ("magic", {"magic": b"BADMAGIC"}, 1, "header fields"),
            ("version", {"version": 2}, 1, "header fields"),
            ("header_size", {"header_size": 95}, 1, "header fields"),
            ("flags", {"flags": 1}, 1, "header fields"),
            ("reserved0", {"reserved0": 1}, 1, "header fields"),
            ("reserved1", {"reserved1": 1}, 1, "header fields"),
            ("index", {"index": 1}, 2, "order mismatch"),
            ("name_length", {"name_length": 8}, 3, "name mismatch"),
            ("name", {"name": "alpha.bix"}, 3, "name mismatch"),
            ("payload_size", {"payload_size": 6}, 4, "size mismatch"),
            ("pinned_digest", {"sha384": "0" * 96}, 5, "pinned transfer digest"),
        )
        for label, changes, expected_status, message in header_cases:
            with self.subTest(label=label):
                encoded = builder.encode_upload_header(first, **changes)
                result = builder.verify_compact_upload(
                    io.BytesIO(encoded), members=members,
                )
                self.assertEqual(result["status"], expected_status)
                self.assertIn(message, result["error"])

        aea_manifest_header = builder.encode_upload_header(
            members[1], sha384=members[1]["manifest_sha384"],
        )
        manifest_result = builder.verify_compact_upload(
            io.BytesIO(
                builder.encode_upload_header(members[0]) + b"alpha" +
                aea_manifest_header + b"bravo-bytes"
            ),
            members=members,
        )
        self.assertEqual(manifest_result["status"], 5)
        self.assertIn("AEA1 transfer digest policy", manifest_result["error"])

        stream = bytearray(compact_upload_bytes(members))
        stream[96 + len(first["name"])] ^= 0x01
        digest_result = builder.verify_compact_upload(
            io.BytesIO(bytes(stream)), members=members,
        )
        self.assertEqual(digest_result["status"], 6)
        self.assertIn("actual SHA-384", digest_result["error"])

    def test_compact_upload_rejects_truncation_trailing_and_io_errors(self) -> None:
        members = compact_members()
        valid = compact_upload_bytes(members)
        for label, data, expected_status in (
            ("truncated-header", valid[:40], 8),
            ("truncated-name", valid[:100], 8),
            ("truncated-payload", valid[:-1], 8),
            ("trailing-byte", valid + b"X", 8),
        ):
            with self.subTest(label=label):
                result = builder.verify_compact_upload(
                    io.BytesIO(data), members=members,
                )
                self.assertEqual(result["status"], expected_status)
                self.assertEqual(result["status_name"], "vsock_error")
                self.assertEqual(result["staged"], [])

        with tempfile.TemporaryDirectory() as temporary:
            staging = Path(temporary) / "upload"
            staging.mkdir()
            (staging / "alpha.bin").write_bytes(b"occupied")
            result = builder.verify_compact_upload(
                io.BytesIO(valid), members=members, staging_dir=staging,
            )
            self.assertEqual(result["status"], 7)
            self.assertIn("cannot create staged upload", result["error"])
            self.assertEqual((staging / "alpha.bin").read_bytes(), b"occupied")

        with self.assertRaisesRegex(builder.CompactProtocolError, "truncated") as caught:
            builder.decode_upload_header(b"short")
        self.assertEqual(caught.exception.status, 8)
        with self.assertRaisesRegex(builder.CompactProtocolError, "trailing"):
            builder.decode_upload_header(builder.encode_upload_header(first := members[0]) + b"X")

    def test_completion_codec_accepts_only_exact_status_table(self) -> None:
        for name, status in builder.PROTOCOL_STATUSES.items():
            encoded = builder.encode_completion(status)
            self.assertEqual(len(encoded), 16)
            self.assertEqual(encoded[:8], b"KFPACK01")
            decoded = builder.decode_completion(encoded)
            self.assertEqual(decoded["status"], status)
            self.assertEqual(decoded["status_name"], name)
            self.assertEqual(decoded["reserved"], 0)
        for bad in (b"", b"KFPACK01", b"KFPACK01" + b"\0" * 9,
                    builder.PROTOCOL_COMPLETION.pack(b"BADMAGIC", 0, 0),
                    builder.PROTOCOL_COMPLETION.pack(b"KFPACK01", 0, 1),
                    builder.PROTOCOL_COMPLETION.pack(b"KFPACK01", 14, 0)):
            with self.subTest(bad=bad):
                with self.assertRaises(builder.PackageError):
                    builder.decode_completion(bad)
        with self.assertRaises(ValueError):
            builder.encode_completion(14)
        with self.assertRaises(ValueError):
            builder.encode_completion(True)

    def test_compact_package_manifest_seed_budget_and_verifier(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            ikernel = base / "ikernel"
            fwprep = base / "fwprep"
            init = base / "init"
            fcs_key = base / "fcs-key.pem"
            ikernel.write_bytes(static_arm64_elf() + b"KERNEL")
            fwprep.write_bytes(static_arm64_elf() + b"FWPREP")
            init.write_bytes(static_arm64_elf() + b"INIT")
            fcs_key_bytes = write_fcs_key_fixture(fcs_key)
            fcs_key_sha = hashlib.sha256(fcs_key_bytes).hexdigest()
            output = base / "compact-package"
            captured: dict[str, object] = {}

            def fake_seed(data_gib: int, work: Path, **kwargs: object
                          ) -> tuple[Path, dict[str, object]]:
                seed, report = write_tiny_compact_seed(work, data_gib)
                captured["seed"] = seed.read_bytes()
                return seed, report

            with mock.patch.object(
                    builder, "format_compact_ext4_seed", side_effect=fake_seed,
                    ) as seed_builder, \
                    mock.patch.object(
                        builder, "resolve_mkfs_erofs",
                        return_value=Path("mkfs.erofs"),
                    ), \
                    mock.patch.object(
                        builder.subprocess, "run",
                        side_effect=install_fake_mkfs_erofs,
                    ), \
                    mock.patch.object(builder, "FCS_KEY_SHA256", fcs_key_sha):
                receipt = builder.build_compact_package(
                    ikernel, fwprep, output, fcs_key_path=fcs_key,
                    init_binary=init,
                )

            seed_builder.assert_called_once()
            manifest_bytes = (output / "firmware.json").read_bytes()
            self.assertEqual(manifest_bytes, (output / "manifest.json").read_bytes())
            self.assertEqual(
                (output / "receipt.json").read_bytes(),
                (output / "linux-rootfs-receipt.json").read_bytes(),
            )
            manifest = json.loads(manifest_bytes)
            self.assertEqual(manifest["format"], 4)
            self.assertEqual(manifest["packageMode"], "compact-image-boot")
            self.assertEqual(manifest["backend"], "kernarium-linux-ikernel")
            self.assertEqual(manifest["memoryMiB"], 4096)
            self.assertEqual(manifest["vcpuCount"], 4)
            self.assertEqual(manifest["name"], "iPhone XR · iOS 18.7.13 (22H401)")
            self.assertEqual((manifest["device"], manifest["board"]), ("iPhone11,8", "n841ap"))
            self.assertEqual((manifest["osVersion"], manifest["build"]), ("18.7.13", "22H401"))
            self.assertTrue(manifest["externalPackage"])
            self.assertEqual(manifest["linuxRootfs"], "linux-rootfs.erofs")
            self.assertEqual(manifest["rootfsFormat"], "erofs")
            self.assertEqual(manifest["linuxRootfsReceipt"], "linux-rootfs-receipt.json")
            self.assertEqual(manifest["receipt"], "receipt.json")
            self.assertEqual(manifest["imageInit"], "/sbin/init")
            self.assertEqual(manifest["dataDisk"], "linux-data.img")
            self.assertEqual(manifest["dataDiskGiB"], 48)
            self.assertEqual(manifest["dataLayout"], 2)
            self.assertEqual(manifest["overlayGiB"], 48)
            self.assertFalse(manifest["overlayIncluded"])
            self.assertEqual(manifest["ikernelArtifact"], "ikernel")
            self.assertNotIn("overlay", manifest)
            self.assertNotIn("overlaySHA256", manifest)
            self.assertNotIn("overlaySha256", manifest["artifacts"])
            self.assertEqual(manifest["hostlink"], {
                "transport": "vsock", "guestPort": 27042, "tcpPort": 0,
            })
            artifacts = manifest["artifacts"]
            self.assertEqual(artifacts["rootfsFormat"], "erofs")
            self.assertEqual(artifacts["dataDiskBytes"], 48 * 1024 * 1024 * 1024)
            self.assertEqual(artifacts["overlayBytes"], artifacts["dataDiskBytes"])
            self.assertEqual(artifacts["imageBootApiVersion"], 65)
            self.assertEqual(artifacts["compactDataSeedBytes"], len(captured["seed"]))
            self.assertEqual(
                artifacts["compactDataSeedSha256"],
                hashlib.sha256(captured["seed"]).hexdigest(),
            )
            self.assertEqual(artifacts["ikernelSha256"], hashlib.sha256(ikernel.read_bytes()).hexdigest())
            self.assertEqual(artifacts["fwprepSha256"], hashlib.sha256(fwprep.read_bytes()).hexdigest())
            self.assertEqual(artifacts["initSha256"], hashlib.sha256(init.read_bytes()).hexdigest())
            self.assertEqual(
                artifacts["fcsKeySha256"],
                fcs_key_sha,
            )
            self.assertEqual(artifacts["fcsKeyBytes"], 241)
            self.assertEqual(
                artifacts["linuxRootfsSha256"],
                hashlib.sha256((output / "linux-rootfs.erofs").read_bytes()).hexdigest(),
            )
            self.assertEqual(manifest["rootfsSHA256"], artifacts["linuxRootfsSha256"])
            self.assertEqual(artifacts["rootfsBytes"], builder.COMPACT_MIN_ROOTFS_BYTES)
            rootfs = output / "linux-rootfs.erofs"
            self.assertTrue(builder._erofs_magic_present(rootfs))
            self.assertEqual(stat.S_IMODE(rootfs.stat().st_mode), 0o444)
            self.assertFalse((output / "linux-data.img").exists())
            self.assertFalse((output / "linux-overlay.ext4").exists())
            self.assertEqual((output / "ikernel").read_bytes(), ikernel.read_bytes())
            self.assertEqual((output / "fwprep").read_bytes(), fwprep.read_bytes())
            if os.name == "posix":
                self.assertTrue((output / "ikernel").stat().st_mode & 0o111)
                self.assertTrue((output / "fwprep").stat().st_mode & 0o111)
            self.assertEqual(
                [item["path"] for item in receipt["guest_tree"]["required_contents"]],
                [
                    "/sbin/init", "/usr/local/bin/ikernel",
                    "/usr/local/bin/fwprep",
                    builder.COMPACT_EXT4_SEED_GUEST_PATH,
                    builder.COMPACT_FCS_KEY_GUEST_PATH,
                ],
            )
            self.assertEqual(receipt["data_partition"]["partition_bytes"], 51538542080)
            self.assertEqual(
                receipt["data_partition"]["ext4_mount_options"],
                "MS_NOATIME",
            )
            self.assertEqual(receipt["data_partition"]["seed_size_bytes"], len(captured["seed"]))
            self.assertTrue(receipt["data_partition"]["restores_only_when_marker_matches"])
            self.assertTrue(receipt["data_partition"]["restores_when_framework_marker_matches"])
            self.assertFalse(receipt["data_partition"]["raw_empty_disk_initialization"])
            self.assertFalse(receipt["data_partition"]["guest_mkfs_executed"])
            self.assertFalse(receipt["data_partition"]["already_ext4_is_overwritten"])
            self.assertEqual(receipt["linux_init"]["in_image_path"], "/sbin/init")
            self.assertEqual(receipt["linux_init"]["upload_vsock_port"], 27043)
            self.assertEqual(
                receipt["linux_init"]["upload_member_order"],
                [member["name"] for member in builder.COMPACT_MEMBERS],
            )
            self.assertEqual(receipt["linux_init"]["fwprep_install_arguments"], [
                "install", "-firmware", "/disks/kernarium-fwprep-upload",
                "-root", "/disks/ios-root", "-ikernel",
                "/usr/local/bin/ikernel", "-device", "iPhone11,8",
            ])
            self.assertEqual(
                receipt["data_partition"]["prepared_marker_content"],
                "iPhone11,8-22H401\n",
            )
            self.assertEqual(receipt["fcs_key"], {
                "source_path": str(fcs_key.resolve()),
                "source_url": (
                    "https://wkms-public.apple.com/fcs-keys/"
                    "tfzVNN0Y0Cx2Ui85j26oZueGJBTAlgN-HzOViDodmHU="
                ),
                "sha256": fcs_key_sha,
                "size_bytes": 241,
                "applicable_files": [
                    "094-32062-048.dmg.aea",
                    "094-31934-048.dmg.aea",
                ],
                "in_image_path": (
                    "/usr/local/share/kernarium/fcs-key-22H401.pem"
                ),
                "cache_paths": [
                    "/disks/kernarium-fwprep-upload/094-32062-048.dmg.aea.key",
                    "/disks/kernarium-fwprep-upload/094-31934-048.dmg.aea.key",
                ],
                "cache_mode": "0600",
            })
            self.assertTrue(receipt["linux_init"]["externally_built"])
            measured = builder.inspect_package_budget(output)
            self.assertEqual(receipt["package_budget"]["transfer_bytes"], measured["total_bytes"])
            self.assertEqual(receipt["package_budget"]["limit_bytes"], 150 * 1024 * 1024)
            self.assertTrue(measured["within_limit"])
            self.assertEqual(receipt["guest_execution_proven"], False)
            self.assertFalse(receipt["ios_userspace_boot_proven"])
            self.assertEqual(receipt["signature_policy"], "skipped-idroid-parity")

            tampered = json.loads(manifest_bytes)
            tampered["overlay"] = "forbidden.img"
            tampered_bytes = (
                json.dumps(tampered, indent=2, sort_keys=True) + "\n"
            ).encode("utf-8")
            (output / "firmware.json").write_bytes(tampered_bytes)
            (output / "manifest.json").write_bytes(tampered_bytes)
            with mock.patch.object(builder, "FCS_KEY_SHA256", fcs_key_sha):
                with self.assertRaisesRegex(builder.PackageError, "must omit"):
                    builder._verify_compact_package(output, receipt, tampered_bytes)
                (output / "firmware.json").write_bytes(manifest_bytes)
                (output / "manifest.json").write_bytes(manifest_bytes)
                builder._verify_compact_package(output, receipt, manifest_bytes)

    def test_idroidmony_compact_package_manifest_initrd_and_relay_contract(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            ikernel = base / "ikernel"
            fwprep = base / "fwprep"
            init = base / "init"
            kernel = base / "Image"
            fcs_key = base / "fcs-key.pem"
            ikernel.write_bytes(static_arm64_elf() + b"KERNEL")
            fwprep.write_bytes(static_arm64_elf() + b"FWPREP")
            init.write_bytes(static_arm64_elf() + b"INIT")
            kernel.write_bytes(arm64_linux_image())
            fcs_key_bytes = write_fcs_key_fixture(fcs_key)
            fcs_key_sha = hashlib.sha256(fcs_key_bytes).hexdigest()
            output = base / "idroidmony-package"

            def fake_seed(data_gib: int, work: Path, **kwargs: object
                          ) -> tuple[Path, dict[str, object]]:
                return write_tiny_compact_seed(work, data_gib)

            def fake_mount_init(work: Path, **kwargs: object
                                ) -> tuple[Path, dict[str, object]]:
                work.mkdir(parents=True, exist_ok=True)
                binary = work / "initramfs-init"
                payload = static_arm64_elf() + b"MOUNT-INIT"
                binary.write_bytes(payload)
                return binary, {
                    "source_sha256": "b" * 64,
                    "size_bytes": len(payload),
                    "sha256": hashlib.sha256(payload).hexdigest(),
                    "elf": builder.inspect_static_aarch64_elf(
                        payload, label="fixture mount init"),
                    "zig_version": "0.14.1",
                    "target": "aarch64-linux-musl",
                    "image_boot_api_version": builder.COMPACT_IMAGE_BOOT_API_VERSION,
                    "rootfs_source": "/dev/vda",
                    "rootfs_mount": "/newroot",
                    "rootfs_format": "erofs",
                    "execs": "/sbin/init",
                }

            with mock.patch.object(
                    builder, "format_compact_ext4_seed", side_effect=fake_seed), \
                    mock.patch.object(
                        builder, "resolve_mkfs_erofs",
                        return_value=Path("mkfs.erofs")), \
                    mock.patch.object(
                        builder.subprocess, "run",
                        side_effect=install_fake_mkfs_erofs), \
                    mock.patch.object(
                        builder, "build_idroidmony_initramfs_init_elf",
                        side_effect=fake_mount_init), \
                    mock.patch.object(builder, "FCS_KEY_SHA256", fcs_key_sha):
                receipt = builder.build_compact_package(
                    ikernel,
                    fwprep,
                    output,
                    fcs_key_path=fcs_key,
                    init_binary=init,
                    runtime=builder.COMPACT_RUNTIME_IDROIDMONY_JIT,
                    kernel_path=kernel,
                )

            manifest_bytes = (output / "firmware.json").read_bytes()
            manifest = json.loads(manifest_bytes)
            self.assertEqual(manifest["backend"], builder.COMPACT_BACKEND_IDROIDMONY_JIT)
            self.assertEqual(manifest["linuxRuntime"], builder.COMPACT_RUNTIME_IDROIDMONY_JIT)
            self.assertEqual(manifest["kernelArtifact"], "linux-Image")
            self.assertEqual(manifest["initrdArtifact"], "linux-initrd.gz")
            self.assertEqual(manifest["hostlink"], builder.COMPACT_IDROIDMONY_HOSTLINK)
            self.assertEqual(manifest["hostBattery"]["wireMagic"], "IDBT")
            self.assertEqual(manifest["hostBattery"]["wireBytes"], 40)
            self.assertTrue(manifest["hostBattery"]["firstReportBeforeLaunchd"])
            self.assertEqual(manifest["hostBattery"]["refreshSeconds"], 15)
            self.assertEqual(manifest["imageInit"], "/sbin/init")
            self.assertEqual(manifest["memoryMiB"], 4096)
            self.assertEqual(manifest["vcpuCount"], 4)
            artifacts = manifest["artifacts"]
            self.assertEqual(artifacts["kernelBytes"], len(kernel.read_bytes()))
            self.assertEqual(
                artifacts["kernelSha256"],
                hashlib.sha256(kernel.read_bytes()).hexdigest(),
            )
            initrd = output / "linux-initrd.gz"
            initrd_report = builder.inspect_idroidmony_initramfs(initrd)
            self.assertEqual(initrd_report["format"], "gzip-newc-cpio")
            self.assertEqual(artifacts["initrdBytes"], initrd.stat().st_size)
            self.assertEqual(artifacts["initrdSha256"], initrd_report["sha256"])
            self.assertEqual(receipt["linux_runtime"], "idroidmony-jit")
            self.assertEqual(receipt["kernel"]["sha256"], artifacts["kernelSha256"])
            self.assertEqual(receipt["initrd"]["sha256"], artifacts["initrdSha256"])
            self.assertEqual(receipt["source_pins"]["idroidmony"]["commit"],
                             builder.LOCK["ios_userspace"]["idroidmony"]["commit"])
            self.assertEqual(
                receipt["source_pins"]["linux_kernel"]["sha256"],
                builder.LOCK["ios_userspace"]["idroidmony"]["linux"]["sha256"],
            )
            records = receipt["package_budget"]["file_records"]
            self.assertEqual(
                {record["path"] for record in records},
                {
                    "firmware.json", "manifest.json", "receipt.json",
                    "linux-rootfs-receipt.json", "linux-rootfs.erofs",
                    "ikernel", "fwprep", "linux-Image", "linux-initrd.gz",
                },
            )
            self.assertEqual(receipt["linux_init"]["upload_transport"],
                             "virtio-console")
            self.assertEqual(receipt["linux_init"]["panel_arguments"], [
                "--panel-port", "0", "--panel-socket", "/run/panel.sock",
            ])
            self.assertEqual(receipt["linux_init"]["launchd_arguments"], [
                "--root", "/disks/ios-root", "--panel-port", "0",
                "--panel-socket", "/run/panel.sock",
                "--battery-socket", "/run/battery.sock", "/sbin/launchd",
            ])
            self.assertEqual(receipt["linux_init"]["host_battery"]["console"],
                             "moe.n4tsu.droidmony.dev")
            self.assertEqual(receipt["linux_init"]["host_battery"]["wire_record_bytes"], 40)
            self.assertEqual(receipt["data_partition"]["device_candidates"], [
                "/dev/vdb1", "/dev/vdb",
            ])
            self.assertEqual(
                receipt["data_partition"]["restore_target"],
                "first-valid-of:/dev/vdb1,/dev/vdb",
            )
            self.assertFalse(receipt["data_partition"]["restores_only_when_marker_matches"])
            self.assertTrue(receipt["data_partition"]["restores_when_framework_marker_matches"])
            self.assertTrue(receipt["data_partition"]["raw_empty_disk_initialization"])
            self.assertNotIn("upload_vsock_port", receipt["linux_init"])
            with mock.patch.object(builder, "FCS_KEY_SHA256", fcs_key_sha):
                builder._verify_compact_package(output, receipt, manifest_bytes)

            kernel.write_bytes(b"not an arm64 image".ljust(4096, b"\0"))
            os.chmod(output / "linux-Image", 0o644)
            (output / "linux-Image").write_bytes(kernel.read_bytes())
            with mock.patch.object(builder, "FCS_KEY_SHA256", fcs_key_sha):
                with self.assertRaisesRegex(builder.PackageError, "raw arm64 Image"):
                    builder._verify_compact_package(output, receipt, manifest_bytes)

    def test_idroidmony_init_sources_use_console_relay_and_data_fallback(self) -> None:
        source = builder.IDROIDMONY_INIT_SOURCE
        self.assertLess(
            source.index('static const char DataDevice[] = "/dev/vdb1";'),
            source.index('static const char RawDataDevice[] = "/dev/vdb";'),
        )
        self.assertIn("select_data_device()", source)
        self.assertIn("raw_disk_is_empty", source)
        self.assertIn("COMPACT_RAW_DISK_BYTES 51539607552ULL", source)
        self.assertIn(
            "bytes != COMPACT_RAW_DISK_BYTES && bytes != COMPACT_DISK_BYTES",
            source,
        )
        self.assertIn(
            "read_at(device, Buffer, SEED_BLOCK, 0)",
            source,
        )
        self.assertIn(
            "read_at(device, Buffer, SEED_BLOCK,\n"
            "                   bytes - SEED_BLOCK) == 0",
            source,
        )
        self.assertIn("candidates[index] == RawDataDevice", source)
        self.assertIn("ActiveDataDevice == RawDataDevice", source)
        self.assertIn("restore_data_seed()", source)
        self.assertIn('static const char ArgBatterySocket[] = "--battery-socket";', source)
        self.assertIn('static const char BatterySocket[] = "/run/battery.sock";', source)
        self.assertIn('"moe.n4tsu.droidmony.dev", "/dev/vport0p3"', source)
        self.assertIn("relay_battery_console(console)", source)
        self.assertIn("start_battery_bridge()", source)
        self.assertIn('arguments[argument_count++] = (char *)ArgBatterySocket;', source)
        self.assertIn('arguments[argument_count++] = (char *)BatterySocket;', source)
        self.assertIn("write_socket_some_nosignal", source)
        self.assertIn("MSG_DONTWAIT", source)
        self.assertIn('"moe.n4tsu.droidmony.dev"', source)
        self.assertIn('"/run/battery.sock"', source)
        self.assertIn("SYS_getsockopt", source)
        self.assertIn("SO_ERROR", source)
        self.assertIn("socket_error_length[4] = {4, 0, 0, 0};", source)
        self.assertIn("(long)socket_error_length", source)
        self.assertIn("BatteryBridgeStopSignal = 15", source)
        self.assertNotIn("BatteryBridgeChild, SIGTERM", source)
        self.assertIn("battery_console = start_battery_bridge()", source)
        self.assertIn("relay_battery_console(console)", source)
        self.assertIn('open_named_console("moe.n4tsu.droidmony.snd"', source)
        self.assertIn('open_named_console(\n        "moe.n4tsu.droidmony.ctl"', source)
        self.assertIn('/dev/vport0p2', source)
        self.assertIn('/dev/vport0p1', source)
        self.assertNotIn('/dev/hvc0', source)
        self.assertNotIn('/dev/hvc1', source)
        self.assertIn('mount_filesystem(TmpfsSource, RunDir, TmpfsType', source)
        self.assertIn('fail("cannot mount tmpfs /run")', source)
        self.assertIn("SYS_ppoll", source)
        self.assertIn("relay_panel(panel, child)", source)
        relay = source[source.index("static int exec_ikernel(void)"):
                       source.index("static int select_data_device(void)")]
        self.assertIn("ArgPanelSocket", relay)
        self.assertIn("PanelSocket", relay)
        self.assertNotIn("--panel-vsock-port", relay)
        self.assertNotIn("AF_VSOCK", relay)
        mount_init = builder.IDROIDMONY_INITRAMFS_INIT_SOURCE
        self.assertIn('static const char RootSource[] = "/dev/vda";', mount_init)
        self.assertIn('static const char NewRootDev[] = "/newroot/dev";', mount_init)
        self.assertIn('static const char DevTmpfsData[] = "mode=0755";', mount_init)
        self.assertIn("SYS_chroot", mount_init)
        self.assertIn('static const char InitPath[] = "/sbin/init";', mount_init)
        root_mount = mount_init.index("(long)RootSource")
        new_root_dev = mount_init.index("ensure_directory(NewRootDev)")
        dev_mount = mount_init.index("(long)NewRootDev")
        mode_check = mount_init.index("confirm_directory_mode(NewRootDev, 0755)")
        chroot = mount_init.index("sys_call(SYS_chroot")
        self.assertLess(root_mount, new_root_dev)
        self.assertLess(new_root_dev, dev_mount)
        self.assertLess(dev_mount, mode_check)
        self.assertLess(mode_check, chroot)
        self.assertIn("STATX_TYPE | STATX_MODE", mount_init)
        self.assertIn("(mode & S_IFMT) == S_IFDIR", mount_init)

    def test_compact_package_rejects_missing_dynamic_and_wrong_size_inputs(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            ikernel = base / "ikernel"
            fwprep = base / "fwprep"
            init = base / "init"
            ikernel.write_bytes(static_arm64_elf())
            fwprep.write_bytes(static_arm64_elf())
            init.write_bytes(static_arm64_elf())
            output = base / "output"
            with self.assertRaisesRegex(builder.PackageError, "does not exist"):
                builder.build_compact_package(ikernel, base / "missing", output, init_binary=init)
            fwprep.write_bytes(b"not an elf")
            with self.assertRaisesRegex(builder.PackageError, "not an ELF"):
                builder.build_compact_package(ikernel, fwprep, output, init_binary=init)
            fwprep.write_bytes(static_arm64_elf())
            dynamic = bytearray(static_arm64_elf())
            struct.pack_into("<I", dynamic, 64, 3)
            fwprep.write_bytes(bytes(dynamic))
            with self.assertRaisesRegex(builder.PackageError, "PT_INTERP"):
                builder.build_compact_package(ikernel, fwprep, output, init_binary=init)
            fwprep.write_bytes(static_arm64_elf())
            with self.assertRaisesRegex(builder.PackageError, "requires a 48 GiB"):
                builder.build_compact_package(
                    ikernel, fwprep, output, init_binary=init, data_gib=49,
                )
            output.mkdir()
            with self.assertRaisesRegex(builder.PackageError, "already exists"):
                builder.build_compact_package(ikernel, fwprep, output, init_binary=init)
            self.assertEqual(list(output.iterdir()), [])

    def test_package_budget_exact_limit_sparse_overage_and_symlink_rejection(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary) / "package"
            root.mkdir()
            (root / "a.bin").write_bytes(b"a" * 10)
            (root / "b.bin").write_bytes(b"b" * 5)
            report = builder.inspect_package_budget(root, limit_bytes=15)
            self.assertEqual(report["total_bytes"], 15)
            self.assertEqual(report["files"], 2)
            self.assertTrue(report["within_limit"])
            with self.assertRaisesRegex(builder.PackageError, "above the 14-byte"):
                builder.inspect_package_budget(root, limit_bytes=14)

            big = root / "huge.bin"
            with big.open("wb") as stream:
                stream.truncate(builder.COMPACT_PACKAGE_LIMIT_BYTES + 1)
            with self.assertRaisesRegex(builder.PackageError, "above the 157286400-byte"):
                builder.inspect_package_budget(root)
            big.unlink()

            fake_link = mock.Mock(st_mode=stat.S_IFLNK | 0o777)
            with mock.patch.object(
                    builder, "_tree_entries",
                    return_value=[(root / "link", "link", fake_link)]):
                with self.assertRaisesRegex(builder.PackageError, "contains a symlink"):
                    builder.inspect_package_budget(root)

    def test_compact_gpu_is_optional_and_keeps_the_cpu_panel(self) -> None:
        source = builder.COMPACT_INIT_SOURCE
        startup = source[source.index("static int start_gpu_host(void)"):
                         source.index("static int classify_partition")]
        self.assertLess(startup.index("if (executable < 0) return 0;"),
                        startup.index("syscall6(SYS_clone"))
        self.assertIn("attempt < 100", startup)
        self.assertIn("sleep_milliseconds(100)", startup)
        self.assertIn("gpu_host_is_listening()", startup)
        self.assertIn("empty_gpu_mount_point()", startup)
        self.assertIn("sys_call2(SYS_kill, child, SIGKILL)", startup)
        self.assertIn("(char *)ArgVsockPort, (char *)VsockPort", startup)
        self.assertIn('"--gpu-optional"', startup)
        self.assertIn('"--gpu-only"', startup)
        self.assertIn('"SBRendererService"', startup)
        self.assertNotIn('"--display"', startup)

    def test_compact_gpu_refuses_old_ikernel_or_unverified_init(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            ikernel = root / "ikernel"
            fwprep = root / "fwprep"
            ikernel.write_bytes(static_arm64_elf())
            fwprep.write_bytes(static_arm64_elf())
            with self.assertRaisesRegex(builder.PackageError, "optional GPU attach"):
                builder.build_compact_package(
                    ikernel, fwprep, root / "package", vgpu_runtime=root / "gpu",
                )
            with self.assertRaisesRegex(builder.PackageError, "built-in compact initializer"):
                builder.build_compact_package(
                    ikernel, fwprep, root / "package", init_binary=root / "old-init",
                    vgpu_runtime=root / "gpu",
                )

    def test_compact_cli_defaults_and_required_inputs(self) -> None:
        fake_receipt = {"schema": 1, "status": "fixture"}
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            ikernel = base / "ikernel"
            fwprep = base / "fwprep"
            fcs_key = base / "fcs-key.pem"
            output = base / "package"
            with mock.patch.object(
                    builder, "build_compact_package",
                    return_value=fake_receipt) as build:
                captured = io.StringIO()
                with redirect_stdout(captured):
                    result = builder.main([
                        "--compact", "--ikernel", str(ikernel),
                        "--fwprep", str(fwprep), "--fcs-key", str(fcs_key),
                        "--output", str(output),
                    ])
            self.assertEqual(result, 0)
            build.assert_called_once_with(
                ikernel,
                fwprep,
                output,
                fcs_key_path=fcs_key,
                init_binary=None,
                zig=None,
                mke2fs=None,
                mkfs_erofs=None,
                vgpu_runtime=None,
                runtime=builder.COMPACT_RUNTIME_KERNARIUM,
                kernel_path=None,
                data_gib=48,
            )
            self.assertEqual(json.loads(captured.getvalue()), fake_receipt)
            with self.assertRaises(SystemExit) as caught:
                builder.main([
                    "--compact", "--ikernel", str(ikernel), "--output", str(output),
                ])
            self.assertEqual(caught.exception.code, 1)
            with self.assertRaises(SystemExit) as caught:
                builder.main([
                    "--compact", "--ikernel", str(ikernel),
                    "--fwprep", str(fwprep), "--output", str(output),
                ])
            self.assertEqual(caught.exception.code, 1)

    def test_idroidmony_cli_requires_kernel_and_passes_runtime(self) -> None:
        fake_receipt = {"schema": 1, "status": "fixture"}
        with tempfile.TemporaryDirectory() as temporary:
            base = Path(temporary)
            ikernel = base / "ikernel"
            fwprep = base / "fwprep"
            kernel = base / "Image"
            fcs_key = base / "fcs-key.pem"
            output = base / "package"
            with mock.patch.object(
                    builder, "build_compact_package",
                    return_value=fake_receipt) as build:
                captured = io.StringIO()
                with redirect_stdout(captured):
                    result = builder.main([
                        "--compact", "--runtime", "idroidmony-jit",
                        "--ikernel", str(ikernel), "--fwprep", str(fwprep),
                        "--kernel", str(kernel), "--fcs-key", str(fcs_key),
                        "--output", str(output),
                    ])
            self.assertEqual(result, 0)
            build.assert_called_once_with(
                ikernel,
                fwprep,
                output,
                fcs_key_path=fcs_key,
                init_binary=None,
                zig=None,
                mke2fs=None,
                mkfs_erofs=None,
                vgpu_runtime=None,
                runtime="idroidmony-jit",
                kernel_path=kernel,
                data_gib=48,
            )
            self.assertEqual(json.loads(captured.getvalue()), fake_receipt)
            with self.assertRaises(SystemExit) as caught:
                builder.main([
                    "--compact", "--runtime", "idroidmony-jit",
                    "--ikernel", str(ikernel), "--fwprep", str(fwprep),
                    "--fcs-key", str(fcs_key), "--output", str(output),
                ])
            self.assertEqual(caught.exception.code, 1)
            with self.assertRaises(SystemExit) as caught:
                builder.main([
                    "--compact", "--ikernel", str(ikernel),
                    "--fwprep", str(fwprep), "--kernel", str(kernel),
                    "--fcs-key", str(fcs_key), "--output", str(output),
                ])
            self.assertEqual(caught.exception.code, 1)

    def test_signature_policy_and_source_pins(self) -> None:
        self.assertEqual(builder.signature_policy_report(), {
            "guest_signature_verification": False,
            "apple_boot_authorization_required": False,
            "signature_policy": "skipped-idroid-parity",
        })
        with mock.patch.dict(builder.LOCK["ios_userspace"]["guest"], {
            "guest_signature_verification": True,
        }, clear=False):
            with self.assertRaisesRegex(builder.PackageError, "metadata-only signature policy"):
                builder.signature_policy_report()
        self.assertEqual(builder.DEVICE_ID, "iPhone11,8")
        self.assertEqual(builder.BOARD, "n841ap")
        self.assertEqual(builder.DEVICE["os_version"], "18.7.13")
        self.assertEqual(builder.DEVICE["build"], "22H401")
        self.assertEqual(builder.ZIG_VERSION, "0.14.1")
        self.assertEqual(builder.IKERNEL["zig_version"], "0.14.1")
        self.assertEqual(builder.IKERNEL["toolchain_target"], "aarch64-linux-musl")
        self.assertNotIn("ndk_revision", builder.IKERNEL)
        self.assertNotIn("android_api", builder.IKERNEL)
        self.assertFalse(builder.DEVICE["android_intermediate"])


if __name__ == "__main__":
    unittest.main()
