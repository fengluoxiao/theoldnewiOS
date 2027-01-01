from __future__ import annotations

import copy
import gzip
import hashlib
import importlib.util
import json
import plistlib
from pathlib import Path
import struct
import unittest


ROOT = Path(__file__).resolve().parents[1]
SOURCES = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))


def load_verifier():
    spec = importlib.util.spec_from_file_location(
        "firmware_verifier_for_idroidmony_test",
        ROOT / "scripts/firmware/verify.py",
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def framework_binary(*, exports=(), dependencies=(), install_name=None,
                     minimum=16, sdk=27, platform=2):
    commands = [struct.pack(
        "<6I", 0x32, 24, platform, minimum << 16, sdk << 16, 0)]
    if install_name is not None:
        encoded = install_name.encode() + b"\0"
        length = 24 + len(encoded) + (-len(encoded) % 4)
        commands.append(
            struct.pack("<6I", 0x0D, length, 24, 0, 0, 0) +
            encoded + bytes(length - 24 - len(encoded))
        )
    for dependency in dependencies:
        encoded = dependency.encode() + b"\0"
        length = 24 + len(encoded) + (-len(encoded) % 4)
        commands.append(
            struct.pack("<6I", 0x0C, length, 24, 0, 0, 0) +
            encoded + bytes(length - 24 - len(encoded))
        )
    strings = bytearray(b"\0")
    symbols = bytearray()
    for export in exports:
        strings.extend(export.encode() + b"\0")
        symbols.extend(struct.pack("<IBBHQ", len(strings) - len(export) - 1, 0x0F, 1, 0, 0))
    symbol_offset = 32 + sum(map(len, commands)) + 24 + 16
    string_offset = symbol_offset + len(symbols)
    commands.append(struct.pack(
        "<6I", 0x02, 24, symbol_offset, len(exports), string_offset, len(strings)))
    symbol_data = bytes(symbols + strings)
    signature = struct.pack(">III", 0xFADE0CC0, 12, 0)
    command_size = sum(map(len, commands)) + 16
    signature_offset = 32 + command_size + len(symbol_data)
    commands.append(struct.pack("<4I", 0x1D, 16, signature_offset, len(signature)))
    header = struct.pack(
        "<8I", 0xFEEDFACF, 0x0100000C, 0, 6,
        len(commands), command_size, 0, 0)
    return header + b"".join(commands) + symbol_data + signature


def static_aarch64_elf():
    ident = b"\x7fELF" + bytes((2, 1, 1, 0)) + bytes(8)
    header = struct.pack(
        "<16sHHIQQQIHHHHHH",
        ident, 2, 183, 1, 0x400000, 64, 0, 0, 64, 56, 1, 0, 0, 0)
    body_size = 64
    program = struct.pack(
        "<IIQQQQQQ", 1, 5, 0, 0x400000, 0x400000,
        body_size, body_size, 0x1000)
    return header + program


def newc_entry(inode, name, mode, data):
    encoded = name.encode("ascii") + b"\0"
    fields = (
        inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0, len(encoded), 0)
    header = b"070701" + b"".join(f"{value:08X}".encode("ascii") for value in fields)
    entry = bytearray(header + encoded)
    entry.extend(b"\0" * (-len(entry) % 4))
    entry.extend(data)
    entry.extend(b"\0" * (-len(entry) % 4))
    return bytes(entry)


def initramfs(init_elf):
    archive = bytearray()
    for inode, (name, mode, data) in enumerate((
            (".", 0o040755, b""),
            ("dev", 0o040755, b""),
            ("newroot", 0o040755, b""),
            ("init", 0o100755, init_elf)), 1):
        archive.extend(newc_entry(inode, name, mode, data))
    trailer = b"TRAILER!!!\0"
    fields = (0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(trailer), 0)
    header = b"070701" + b"".join(f"{value:08X}".encode("ascii") for value in fields)
    archive.extend(header + trailer)
    archive.extend(b"\0" * (-len(archive) % 4))
    archive.extend(b"\0" * (-len(archive) % 512))
    return gzip.compress(bytes(archive), compresslevel=9, mtime=0), len(archive)


def kernel_image():
    image = bytearray(1024 * 1024)
    image[8:16] = (0x80000).to_bytes(8, "little")
    image[16:24] = len(image).to_bytes(8, "little")
    image[56:60] = b"ARM\x64"
    return bytes(image)


def build_fixture():
    verifier = load_verifier()
    root = "Payload/OldNewFirmware.app/"
    members = {}
    framework_receipts = {}
    dependencies = (
        "@rpath/MesaEGL.framework/MesaEGL",
        "@rpath/MesaGallium.framework/MesaGallium",
        "@rpath/KosmicKrisp.framework/KosmicKrisp",
    )
    for name, identifier in verifier.KERNARIUM_FRAMEWORK_IDENTIFIERS.items():
        resource = "Frameworks/" + name + ".framework"
        binary = framework_binary(
            exports=("_kernarium_runtime_get_api_v28",) if name == "KRuntime_6_18_4K" else (),
            dependencies=dependencies if name == "KRuntime_6_18_4K" else (),
        )
        members[root + resource + "/" + name] = binary
        members[root + resource + "/Info.plist"] = plistlib.dumps({
            "CFBundleExecutable": name,
            "CFBundleIdentifier": identifier,
        }, fmt=plistlib.FMT_XML)
        framework_receipts[name] = {
            "resource": resource,
            "binary_sha256": hashlib.sha256(binary).hexdigest(),
        }

    lock = SOURCES["ios_userspace"]["idroidmony"]
    machine = framework_binary(
        exports=tuple(lock["framework_exports"]),
        install_name=verifier.IDROIDMONTY_INSTALL_NAME,
    )
    machine_member = root + "Frameworks/machine.framework/machine"
    machine_info_member = root + "Frameworks/machine.framework/Info.plist"
    machine_signature_member = (
        root + "Frameworks/machine.framework/_CodeSignature/CodeResources"
    )
    members[machine_member] = machine
    members[machine_info_member] = plistlib.dumps({
        "CFBundleExecutable": "machine",
        "CFBundleIdentifier": lock["framework_identifier"],
        "CFBundleName": "machine",
        "CFBundlePackageType": "FMWK",
        "CFBundleShortVersionString": "1.0",
        "CFBundleVersion": "1",
        "MinimumOSVersion": "16.0",
        "CFBundleSupportedPlatforms": ["iPhoneOS"],
    }, fmt=plistlib.FMT_XML)
    members[machine_signature_member] = b"synthetic-code-resources"
    machine_sha = hashlib.sha256(machine).hexdigest()

    init_elf = static_aarch64_elf()
    initrd_bytes, initrd_unpacked = initramfs(init_elf)
    kernel = kernel_image()
    rootfs = b"synthetic-erofs-rootfs"
    ikernel = b"synthetic-ikernel"
    fwprep = b"synthetic-fwprep"
    initrd_sha = hashlib.sha256(initrd_bytes).hexdigest()
    kernel_sha = hashlib.sha256(kernel).hexdigest()
    init_sha = hashlib.sha256(init_elf).hexdigest()
    rootfs_sha = hashlib.sha256(rootfs).hexdigest()
    ikernel_sha = hashlib.sha256(ikernel).hexdigest()
    fwprep_sha = hashlib.sha256(fwprep).hexdigest()
    data_disk_bytes = verifier.IDROIDMONTY_DATA_GIB * 1024 * 1024 * 1024

    manifest = {
        "format": 4,
        "packageMode": "compact-image-boot",
        "backend": "idroidmony-jit-ikernel",
        "linuxRuntime": "idroidmony-jit",
        "externalPackage": True,
        "linuxRootfs": "linux-rootfs.erofs",
        "rootfsFormat": "erofs",
        "rootfsSHA256": rootfs_sha,
        "linuxRootfsReceipt": "linux-rootfs-receipt.json",
        "receipt": "receipt.json",
        "imageInit": "/sbin/init",
        "dataDisk": "linux-data.img",
        "dataDiskGiB": 48,
        "dataLayout": 2,
        "overlayGiB": 48,
        "overlayIncluded": False,
        "kernelArtifact": "linux-Image",
        "initrdArtifact": "linux-initrd.gz",
        "hostlink": copy.deepcopy(verifier.IDROIDMONTY_HOSTLINK),
        "memoryMiB": 4096,
        "vcpuCount": 4,
        "artifacts": {
            "linuxRootfsSha256": rootfs_sha,
            "rootfsBytes": len(rootfs),
            "rootfsFormat": "erofs",
            "dataDiskGiB": 48,
            "dataLayout": 2,
            "dataDiskBytes": data_disk_bytes,
            "overlayGiB": 48,
            "overlayBytes": data_disk_bytes,
            "overlayIncluded": False,
            "imageBootApiVersion": 65,
            "compactDataSeedBytes": 1234,
            "compactDataSeedSha256": "1" * 64,
            "ikernelSha256": ikernel_sha,
            "initSha256": init_sha,
            "fwprepSha256": fwprep_sha,
            "fcsKeySha256": "2" * 64,
            "fcsKeyBytes": 2345,
            "kernelSha256": kernel_sha,
            "kernelBytes": len(kernel),
            "initrdSha256": initrd_sha,
            "initrdBytes": len(initrd_bytes),
        },
        "execution": {
            "androidGuestBuilt": False,
            "linuxInitExecutionProven": False,
            "ikernelExecutionProven": False,
            "iosLaunchdExecutionProven": False,
            "springboardVisible": False,
        },
    }
    manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode()
    manifest_sha = hashlib.sha256(manifest_bytes).hexdigest()
    package_payloads = {
        "linux-rootfs.erofs": rootfs,
        "ikernel": ikernel,
        "fwprep": fwprep,
        "linux-Image": kernel,
        "linux-initrd.gz": initrd_bytes,
        "firmware.json": manifest_bytes,
        "manifest.json": manifest_bytes,
    }
    idroidmony_pin = {
        "repository": lock["repository"],
        "commit": lock["commit"],
        "license": lock["license"],
        "framework": lock["framework"],
        "engine_tree_git_sha1": lock["engine_tree_git_sha1"],
    }
    linux_pin = {
        "repository": lock["repository"],
        "commit": lock["commit"],
        "version": lock["linux"]["version"],
        "url": lock["linux"]["url"],
        "sha256": lock["linux"]["sha256"],
        "kernel_patch_sha256": lock["linux"]["kernel_patch_sha256"],
        "kernel_config_sha256": lock["linux"]["kernel_config_sha256"],
        "slow_clock_sha256": lock["linux"]["slow_clock_sha256"],
    }
    package_receipt = {
        "schema": 1,
        "package_mode": "compact-image-boot",
        "image_boot_api_version": 65,
        "linux_runtime": "idroidmony-jit",
        "delivery": {
            "kind": "compact-external-format4-folder",
            "importable_folder": True,
            "ipa_embedded": False,
            "ipa_embed_limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
            "overlay_included": False,
            "data_disk_created_by": "kernarium-framework",
            "data_disk_precreated_by_package": False,
            "upload_directory": "/disks/kernarium-fwprep-upload",
            "upload_storage": "/disks ext4",
            "upload_uses_tmpfs": False,
        },
        "source_pins": {
            "kernarium": {
                "commit": SOURCES["ios_userspace"]["kernarium"]["commit"],
                "image_boot_api_version": 65,
            },
            "ikernel_and_fwprep": {
                "commit": SOURCES["ios_userspace"]["ikernel"]["commit"],
            },
            "idroidmony": idroidmony_pin,
            "linux_kernel": linux_pin,
        },
        "linux_rootfs_image": {
            "path": "linux-rootfs.erofs",
            "format": "erofs",
            "label": "kernarium-root",
            "size_bytes": len(rootfs),
            "sha256": rootfs_sha,
            "permissions": "0444",
            "read_only": True,
            "regular_file": True,
        },
        "ikernel": {
            "artifact_path": "ikernel",
            "size_bytes": len(ikernel),
            "sha256": ikernel_sha,
        },
        "fwprep": {
            "artifact_path": "fwprep",
            "size_bytes": len(fwprep),
            "sha256": fwprep_sha,
        },
        "kernel": {
            "artifact_path": "linux-Image",
            "format": "arm64-linux-Image",
            "magic": "ARMd",
            "size_bytes": len(kernel),
            "sha256": kernel_sha,
            "declared_image_size_bytes": len(kernel),
            "text_offset": 0x80000,
        },
        "initrd": {
            "artifact_path": "linux-initrd.gz",
            "format": "gzip-newc-cpio",
            "size_bytes": len(initrd_bytes),
            "sha256": initrd_sha,
            "uncompressed_bytes": initrd_unpacked,
            "entries": [{
                "name": "init",
                "size_bytes": len(init_elf),
                "mode": "0755",
                "sha256": init_sha,
                "inode": 4,
            }],
            "init_sha256": init_sha,
            "init_size_bytes": len(init_elf),
            "mount_init": {
                "sha256": init_sha,
                "size_bytes": len(init_elf),
                "elf": {
                    "class": "ELF64",
                    "endian": "little",
                    "type": "ET_EXEC",
                    "machine": "EM_AARCH64",
                    "pt_interp": False,
                    "dt_needed": [],
                },
                "target": "aarch64-linux-musl",
                "image_boot_api_version": 65,
                "rootfs_source": "/dev/vda",
                "rootfs_mount": "/newroot",
                "rootfs_format": "erofs",
                "execs": "/sbin/init",
            },
        },
        "linux_init": {
            "runtime": "idroidmony-jit",
            "upload_transport": "virtio-console",
            "upload_console": "moe.n4tsu.droidmony.snd",
            "upload_fallback": "/dev/vport0p2",
            "panel_console": "moe.n4tsu.droidmony.ctl",
            "panel_fallback": "/dev/vport0p1",
            "panel_socket": "/run/panel.sock",
            "panel_arguments": [
                "--panel-port", "0", "--panel-socket", "/run/panel.sock"],
            "upload_member_order": [
                "DeviceTree.n841ap.im4p", "094-32062-048.dmg.aea",
                "094-31934-048.dmg.aea"],
        },
        "data_partition": {
            "device_candidates": ["/dev/vdb1", "/dev/vdb"],
            "restore_target": "first-valid-of:/dev/vdb1,/dev/vdb",
            "guest_mkfs_executed": False,
            "already_ext4_is_overwritten": False,
            "restores_only_when_marker_matches": False,
            "restores_when_framework_marker_matches": True,
            "raw_empty_disk_initialization": True,
        },
        "manifest": {
            "path": "firmware.json",
            "compatibility_path": "manifest.json",
            "sha256": manifest_sha,
            "compatibility_sha256": manifest_sha,
        },
        "package_budget": {
            "limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
            "transfer_bytes": 0,
            "files": 0,
            "file_records": [],
        },
        "guest_execution_proven": False,
        "ios_userspace_boot_proven": False,
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "springboard_visible": False,
        "signature_policy": "skipped-idroid-parity",
    }
    for _ in range(32):
        receipt_bytes = (json.dumps(package_receipt, indent=2, sort_keys=True) + "\n").encode()
        package_payloads["receipt.json"] = receipt_bytes
        package_payloads["linux-rootfs-receipt.json"] = receipt_bytes
        records = [
            {"path": path, "size_bytes": len(data)}
            for path, data in sorted(package_payloads.items())
        ]
        measured = {
            "limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
            "transfer_bytes": sum(record["size_bytes"] for record in records),
            "files": len(records),
            "file_records": records,
        }
        if measured == package_receipt["package_budget"]:
            break
        package_receipt["package_budget"] = measured
    else:
        raise AssertionError("synthetic receipt budget did not stabilize")
    package_files = {
        path: hashlib.sha256(data).hexdigest()
        for path, data in package_payloads.items()
    }
    package_bytes = sum(len(data) for data in package_payloads.values())
    package_sha = hashlib.sha256(
        "".join(f"{path} {digest}\n" for path, digest in sorted(package_files.items())).encode()
    ).hexdigest()
    package_prefix = root + "KernariumLinux/"
    for path, data in package_payloads.items():
        members[package_prefix + path] = data
    engine_files = {
        "ios/engine/engine.sh": lock["engine"]["script_sha256"],
        "ios/engine/engine.patch": lock["engine"]["patch_sha256"],
        "ios/engine/board.h": lock["engine"]["board_header_sha256"],
        "ios/engine/venus.patch": lock["engine"]["venus_patch_sha256"],
        "ios/engine/venus_config.h": lock["engine"]["venus_config_sha256"],
    }
    backend = {
        "runtime": "iDroidmony JIT Linux + iDroid ikernel",
        "framework": "Frameworks/machine.framework",
        "framework_sha256": machine_sha,
        "frameworks": framework_receipts,
        "idroidmony": {
            "source_commit": lock["commit"],
            "source_files": engine_files,
            "framework": "Frameworks/machine.framework",
            "binary_sha256": machine_sha,
            "framework_receipt_sha256": "3" * 64,
            "kernel_receipt_sha256": "4" * 64,
            "kernel_image_sha256": kernel_sha,
            "kernel_image_bytes": len(kernel),
            "exports": list(lock["framework_exports"]),
        },
        "compact_package": {
            "resource": "KernariumLinux",
            "sha256": package_sha,
            "files": package_files,
            "bytes": package_bytes,
            "limit_bytes": verifier.KERNARIUM_PACKAGE_LIMIT_BYTES,
            "manifest_sha256": manifest_sha,
            "receipt_sha256": hashlib.sha256(package_payloads["receipt.json"]).hexdigest(),
        },
        "kernarium_commit": SOURCES["ios_userspace"]["kernarium"]["commit"],
        "ikernel_commit": SOURCES["ios_userspace"]["ikernel"]["commit"],
        "android_guest": False,
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "signature_policy": "skipped-idroid-parity",
        "guest_execution_proven": False,
        "ios_launchd_proven": False,
        "springboard_proven": False,
    }
    return {
        "verifier": verifier,
        "root": root,
        "members": members,
        "backend": backend,
        "manifest": manifest,
        "receipt": package_receipt,
        "package_files": package_files,
        "package_data": package_payloads,
        "package_bytes": package_bytes,
        "manifest_sha": manifest_sha,
        "machine_member": machine_member,
        "machine_info_member": machine_info_member,
        "machine_signature_member": machine_signature_member,
        "machine_sha": machine_sha,
        "kernel": kernel,
        "initrd": initrd_bytes,
        "init_elf": init_elf,
    }


class IDroidmonyVerifierTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.fixture = build_fixture()
        cls.verifier = cls.fixture["verifier"]

    def fresh(self):
        fixture = copy.deepcopy({
            key: value for key, value in self.fixture.items() if key != "verifier"
        })
        fixture["verifier"] = self.verifier
        return fixture

    def validate(self, fixture):
        return fixture["verifier"].validate_ios_userspace_backend(
            fixture["backend"],
            list(fixture["members"]),
            fixture["members"].__getitem__,
            fixture["root"],
            SOURCES,
        )

    def replace_machine(self, fixture, binary):
        digest = hashlib.sha256(binary).hexdigest()
        fixture["members"][fixture["machine_member"]] = binary
        fixture["backend"]["framework_sha256"] = digest
        fixture["backend"]["idroidmony"]["binary_sha256"] = digest

    def test_validates_full_idroidmony_backend_and_preserves_legacy_frameworks(self):
        fixture = self.fresh()
        result = self.validate(fixture)
        self.assertEqual(result["runtime"], "iDroidmony JIT Linux + iDroid ikernel")
        self.assertEqual(result["binary"]["exports"], list(
            fixture["verifier"].REQUIRED_IDROIDMONTY_EXPORTS))
        self.assertEqual(result["binary"]["install_name"], "@rpath/machine.framework/machine")
        self.assertEqual(set(result["frameworks"]), set(
            fixture["verifier"].KERNARIUM_FRAMEWORK_IDENTIFIERS))
        self.assertEqual(result["idroidmony"]["kernel_image_sha256"],
                         hashlib.sha256(fixture["kernel"]).hexdigest())
        self.assertLessEqual(result["compact_package"]["bytes"],
                             fixture["verifier"].KERNARIUM_PACKAGE_LIMIT_BYTES)
        self.assertEqual(result["signature_policy"], "skipped-idroid-parity")

    def test_machine_framework_requires_signed_members_and_install_name(self):
        fixture = self.fresh()
        fixture["members"][fixture["machine_info_member"] + ".extra"] = b"extra"
        with self.assertRaisesRegex(ValueError, "_CodeSignature/CodeResources"):
            self.validate(fixture)

        fixture = self.fresh()
        del fixture["members"][fixture["machine_signature_member"]]
        with self.assertRaisesRegex(ValueError, "_CodeSignature/CodeResources"):
            self.validate(fixture)

        fixture = self.fresh()
        fixture["members"][fixture["machine_member"]] += b"\0"
        with self.assertRaisesRegex(ValueError, "machine.framework SHA-256"):
            self.validate(fixture)

        fixture = self.fresh()
        wrong = framework_binary(
            exports=tuple(SOURCES["ios_userspace"]["idroidmony"]["framework_exports"]),
            install_name="@rpath/wrong.framework/machine",
        )
        self.replace_machine(fixture, wrong)
        with self.assertRaisesRegex(ValueError, "install name"):
            self.validate(fixture)

        fixture = self.fresh()
        fixture["members"][fixture["machine_info_member"]] = plistlib.dumps({
            "CFBundleExecutable": "machine",
            "CFBundleIdentifier": "wrong.identifier",
            "CFBundleName": "machine",
            "CFBundlePackageType": "FMWK",
            "CFBundleShortVersionString": "1.0",
            "CFBundleVersion": "1",
            "MinimumOSVersion": "16.0",
            "CFBundleSupportedPlatforms": ["iPhoneOS"],
        }, fmt=plistlib.FMT_XML)
        with self.assertRaisesRegex(ValueError, "Info.plist identity"):
            self.validate(fixture)

    def test_machine_framework_requires_all_nine_exports(self):
        fixture = self.fresh()
        exports = tuple(SOURCES["ios_userspace"]["idroidmony"]["framework_exports"][:-1])
        incomplete = framework_binary(
            exports=exports,
            install_name="@rpath/machine.framework/machine",
        )
        self.replace_machine(fixture, incomplete)
        with self.assertRaisesRegex(ValueError, "missing mandatory host exports"):
            self.validate(fixture)

    def test_kernel_image_magic_and_static_initramfs_are_strict(self):
        verifier = self.fixture["verifier"]
        kernel = bytearray(self.fixture["kernel"])
        kernel[56:60] = b"NOPE"
        with self.assertRaisesRegex(ValueError, "ARM64 Image magic"):
            verifier.inspect_arm64_linux_image(bytes(kernel))
        with self.assertRaisesRegex(ValueError, "gzip"):
            verifier.inspect_idroidmony_initramfs(b"not gzip")
        raw, _ = initramfs(self.fixture["init_elf"])
        unpacked = gzip.decompress(raw)
        broken = unpacked.replace(b"newroot", b"wrongrt")
        with self.assertRaisesRegex(ValueError, "exact mount-init tree"):
            verifier.inspect_idroidmony_initramfs(gzip.compress(broken, mtime=0))
        dynamic = bytearray(self.fixture["init_elf"])
        dynamic[64:68] = (3).to_bytes(4, "little")
        with self.assertRaisesRegex(ValueError, "PT_INTERP"):
            verifier.inspect_static_aarch64_elf(bytes(dynamic), "test init")

    def test_manifest_hostlink_and_source_pin_drift_are_rejected(self):
        fixture = self.fresh()
        fixture["manifest"]["hostlink"]["panelPort"] = "vsock"
        with self.assertRaisesRegex(ValueError, "hostlink"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["manifest"]["vcpuCount"] = 2
        with self.assertRaisesRegex(ValueError, "resource or data-disk contract"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["backend"]["idroidmony"]["source_files"] = {
            **fixture["backend"]["idroidmony"]["source_files"],
            "ios/engine/engine.sh": "0" * 64,
        }
        with self.assertRaisesRegex(ValueError, "source, framework, or ABI receipt"):
            self.validate(fixture)

        fixture = self.fresh()
        fixture["receipt"]["kernel"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "kernel receipt"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["receipt"]["data_partition"]["raw_empty_disk_initialization"] = False
        with self.assertRaisesRegex(ValueError, "data-partition receipt"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["receipt"]["linux_init"]["panel_fallback"] = "/dev/hvc0"
        with self.assertRaisesRegex(ValueError, "init transport receipt"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["receipt"]["initrd"]["sha256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "initrd receipt"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        mutated_sources = copy.deepcopy(SOURCES)
        mutated_sources["ios_userspace"]["idroidmony"]["commit"] = "0" * 40
        with self.assertRaisesRegex(ValueError, "source lock"):
            fixture["verifier"].validate_ios_userspace_backend(
                fixture["backend"], list(fixture["members"]),
                fixture["members"].__getitem__, fixture["root"], mutated_sources)

    def test_package_budget_records_and_old_runtime_isolation_are_enforced(self):
        fixture = self.fresh()
        fixture["receipt"]["package_budget"]["file_records"][0]["size_bytes"] += 1
        with self.assertRaisesRegex(ValueError, "file records"):
            fixture["verifier"].validate_idroidmony_package(
                fixture["manifest"], fixture["receipt"], fixture["package_files"],
                fixture["package_data"], fixture["backend"]["idroidmony"],
                fixture["package_bytes"], fixture["manifest_sha"])

        fixture = self.fresh()
        fixture["backend"]["runtime"] = "Kernarium Linux + iDroid ikernel"
        fixture["backend"]["framework"] = "Frameworks/KRuntime_6_18_4K.framework"
        fixture["backend"]["framework_sha256"] = fixture["backend"]["frameworks"][
            "KRuntime_6_18_4K"]["binary_sha256"]
        fixture["backend"]["idroidmony"] = None
        with self.assertRaisesRegex(ValueError, "Undeclared Kernarium framework"):
            self.validate(fixture)


if __name__ == "__main__":
    unittest.main()
