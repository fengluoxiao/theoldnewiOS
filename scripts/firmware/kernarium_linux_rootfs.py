#!/usr/bin/env python3
"""Build external format-4 Kernarium Linux packages.

The legacy external mode contains a read-only ext4 root filesystem built from
the complete prepared iOS root and APFS ``disks/disk0s1`` image.  The compact
mode instead carries the pinned static PID 1, ``fwprep``, and ``ikernel`` in a
read-only EROFS image plus a lossless sparse ext4 seed for the framework-managed
data partition.  The guest receives only the three pinned 22H401 firmware
members over vsock, prepares the persistent ext4 data volume, and boots the
same ikernel launchd entry point.  Neither mode executes guest code on the host.

The app creates the declared sparse overlay after import.  A self-contained
package that also carries that empty sparse overlay remains available for
explicit diagnostics, but it is not the delivery default.
"""

from __future__ import annotations

import argparse
import errno
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
from typing import Any, Iterator

try:
    from idroid_vgpu_payload import stage_vgpu_payload
except ModuleNotFoundError as error:
    if error.name != "idroid_vgpu_payload":
        raise
    from scripts.firmware.idroid_vgpu_payload import stage_vgpu_payload


ROOT = Path(__file__).resolve().parents[2]
LOCK = json.loads((ROOT / "firmware/sources.json").read_text(encoding="utf-8"))
KERNARIUM = LOCK["ios_userspace"]["kernarium"]
IKERNEL = LOCK["ios_userspace"]["ikernel"]
FCS_KEY = LOCK["ios_userspace"]["fcs_key_22h401"]
FCS_KEY_SHA256 = str(FCS_KEY["sha256"])
FCS_KEY_BYTES = int(FCS_KEY["size_bytes"])
DEVICE = LOCK["ios_userspace"]["guest"]
DEVICE_ID = "iPhone11,8"
BOARD = "n841ap"
ZIG_VERSION = str(IKERNEL.get("zig_version", "0.14.1"))
SIGNATURE_POLICY = "skipped-idroid-parity"

MIB = 1024 * 1024
GIB = 1024 * MIB
TIB = 1024 * GIB
DEFAULT_OVERLAY_BYTES = 4 * GIB
DEFAULT_OVERLAY_GIB = DEFAULT_OVERLAY_BYTES // GIB
MIN_OVERLAY_BYTES = 1 * GIB
MAX_OVERLAY_BYTES = 32 * GIB
IPA_EMBED_LIMIT_BYTES = 150 * MIB
MIN_ROOTFS_BYTES = 512 * MIB
MAX_ROOTFS_BYTES = 64 * GIB
ROOTFS_PLAN_ALIGNMENT = 64 * MIB
EXT4_BLOCK_BYTES = 4096

COMPACT_MIN_ROOTFS_BYTES = 32 * MIB
COMPACT_MAX_ROOTFS_BYTES = 128 * MIB
COMPACT_ROOTFS_PLAN_ALIGNMENT = 16 * MIB
COMPACT_METADATA_RESERVE_MIN_BYTES = 8 * MIB
COMPACT_DEFAULT_OVERLAY_BYTES = 48 * GIB
COMPACT_DEFAULT_OVERLAY_GIB = COMPACT_DEFAULT_OVERLAY_BYTES // GIB
COMPACT_MIN_OVERLAY_BYTES = 32 * GIB
COMPACT_MAX_OVERLAY_BYTES = 64 * GIB
COMPACT_PACKAGE_LIMIT_BYTES = IPA_EMBED_LIMIT_BYTES
COMPACT_DATA_GIB = COMPACT_DEFAULT_OVERLAY_GIB
COMPACT_DATA_LAYOUT = 2
COMPACT_IMAGE_BOOT_API_VERSION = 65
COMPACT_DATA_FILENAME = "linux-data.img"
COMPACT_ROOTFS_FILENAME = "linux-rootfs.erofs"
COMPACT_ROOTFS_FORMAT = "erofs"
COMPACT_EROFS_LABEL = "kernarium-root"
COMPACT_IMAGE_INIT = "/sbin/init"
COMPACT_RUNTIME_KERNARIUM = "kernarium"
COMPACT_RUNTIME_IDROIDMONY_JIT = "idroidmony-jit"
COMPACT_RUNTIMES = (COMPACT_RUNTIME_KERNARIUM, COMPACT_RUNTIME_IDROIDMONY_JIT)
COMPACT_BACKEND_KERNARIUM = "kernarium-linux-ikernel"
COMPACT_BACKEND_IDROIDMONY_JIT = "idroidmony-jit-ikernel"
COMPACT_KERNEL_ARTIFACT = "linux-Image"
COMPACT_INITRD_ARTIFACT = "linux-initrd.gz"
COMPACT_IDROIDMONY_HOSTLINK = {
    "transport": "virtio-console",
    "panelPort": "ctl",
    "provisioningPort": "snd",
    "devicePort": "dev",
    "tcpPort": 0,
}
COMPACT_IDROIDMONY_UPLOAD_CONSOLE = "moe.n4tsu.droidmony.snd"
COMPACT_IDROIDMONY_UPLOAD_FALLBACK = "/dev/vport0p2"
COMPACT_IDROIDMONY_PANEL_CONSOLE = "moe.n4tsu.droidmony.ctl"
COMPACT_IDROIDMONY_PANEL_FALLBACK = "/dev/vport0p1"
COMPACT_IDROIDMONY_DEV_CONSOLE = "moe.n4tsu.droidmony.dev"
COMPACT_IDROIDMONY_DEV_FALLBACK = "/dev/vport0p3"
COMPACT_IDROIDMONY_PANEL_SOCKET = "/run/panel.sock"
COMPACT_MAX_GUEST_INPUT_BYTES = 512 * MIB
COMPACT_MAX_INITRD_UNCOMPRESSED_BYTES = 512 * MIB
COMPACT_EXT4_LABEL = b"kernarium-data"
COMPACT_EXT4_LABEL_BYTES = 16
COMPACT_EXT4_SEED_RELATIVE_PATH = "usr/local/share/kernarium/data-ext4.seed"
COMPACT_EXT4_SEED_GUEST_PATH = "/" + COMPACT_EXT4_SEED_RELATIVE_PATH
COMPACT_EXT4_SEED_MAGIC = b"KET4SEED"
COMPACT_EXT4_SEED_VERSION = 1
COMPACT_FCS_KEY_RELATIVE_PATH = "usr/local/share/kernarium/fcs-key-22H401.pem"
COMPACT_FCS_KEY_GUEST_PATH = "/" + COMPACT_FCS_KEY_RELATIVE_PATH
COMPACT_DATA_DISK_GIB = 128
COMPACT_IOS_ROOT_PATH = "/disks/ios-root"
COMPACT_FWPREP_DATA_DISK_PATH = "/disks/disks/disk0s1"
COMPACT_FWPREP_SCRATCH_PATH = "/disks/fwprep-scratch"
COMPACT_PARTITION_MARKER = b"KERNARIUM NEW USER DATA v1\n"
COMPACT_PARTITION_FIRST_LBA = 2048
COMPACT_PARTITION_TABLE_SECTORS = 32
COMPACT_SECTOR_BYTES = 512
COMPACT_EXT4_MOUNT_OPTIONS = "MS_NOATIME"

BUILD_MANIFEST_SHA256 = "04781857cb64b59ea685e3cacb7bc24e70591185f5fedf3ff92615e4883294fc"
IPSW_SIZE_BYTES = 8683862315
DEVICE_KEY = "iPhone11,8-22H401"
FWPREP_DEVICE_KEY = "iPhone11,8"

PROTOCOL_UPLOAD_MAGIC = b"KFPROV01"
PROTOCOL_COMPLETION_MAGIC = b"KFPACK01"
PROTOCOL_READY_MAGIC = b"KFREADY1"
PROTOCOL_READY_ACK_MAGIC = b"KFACT001"
PROTOCOL_VERSION = 1
PROTOCOL_HEADER = struct.Struct("<8sIIIIIIQ48sQ")
PROTOCOL_COMPLETION = struct.Struct("<8sII")
PROTOCOL_READY = struct.Struct("<8sII")
PROTOCOL_UPLOAD_VSOCK_PORT = 27043
PROTOCOL_HEADER_SIZE = PROTOCOL_HEADER.size
PROTOCOL_COMPLETION_SIZE = PROTOCOL_COMPLETION.size
PROTOCOL_TEMP_DIRECTORY = "/disks/kernarium-fwprep-upload"
COMPACT_FCS_KEY_CACHE_PATHS = tuple(
    f"{PROTOCOL_TEMP_DIRECTORY}/{name}.key"
    for name in FCS_KEY["applicable_files"]
)
PREPARED_MARKER_DIRECTORY = "/disks/prepared"
PREPARED_MARKER_PATH = "/disks/prepared/22H401.ready"
PREPARED_MARKER_CONTENT = f"{DEVICE_KEY}\n"
PROTOCOL_STATUSES: dict[str, int] = {
    "ok": 0,
    "invalid_header": 1,
    "member_order_mismatch": 2,
    "member_name_mismatch": 3,
    "payload_size_mismatch": 4,
    "pinned_digest_mismatch": 5,
    "payload_sha384_mismatch": 6,
    "upload_io_error": 7,
    "vsock_error": 8,
    "fwprep_launch_error": 9,
    "fwprep_failed": 10,
    "cleanup_failed": 11,
    "prepared_marker_failed": 12,
    "prepared_state_invalid": 13,
}

COMPACT_MEMBERS: tuple[dict[str, Any], ...] = (
    {
        "index": 0,
        "name": "DeviceTree.n841ap.im4p",
        "ipsw_path": "Firmware/all_flash/DeviceTree.n841ap.im4p",
        "payload_size": 37026,
        "manifest_sha384": "2822c463c4e98fb2f9a74b25faf699cfc9ad7299e50977e3f60301c16903e13a62f802e722ba54a3d5867ff975dd65e4",
        "transfer_digest_policy": "pinned-manifest-sha384",
        "ipsw_storage": {
            "zip_method": 8,
            "compressed_bytes": 37041,
            "uncompressed_bytes": 37026,
            "crc32": "1459585477",
            "wire_encoding": "raw-uncompressed-member",
        },
    },
    {
        "index": 1,
        "name": "094-32062-048.dmg.aea",
        "ipsw_path": "094-32062-048.dmg.aea",
        "payload_size": 1677721600,
        "manifest_sha384": "f88a1e6d804e9436c8a1bb428b530bd89005db7795f3b2103fb8c80eb71f68ab6d6c27ba94985fa1e95c0ce3b1a71cbb",
        "transfer_digest_policy": "aea1-container-sha384",
        "ipsw_storage": {
            "zip_method": 0,
            "compressed_bytes": 1677721600,
            "uncompressed_bytes": 1677721600,
            "crc32": "1262627944",
            "wire_encoding": "stored-member-bytes",
        },
    },
    {
        "index": 2,
        "name": "094-31934-048.dmg.aea",
        "ipsw_path": "094-31934-048.dmg.aea",
        "payload_size": 6576668672,
        "manifest_sha384": "29a745ad915645f616561d617d16b48116a8ba4fab38012a70633a577eac6a8522e4babe7b5bd4f1d1a31798eae9eb39",
        "transfer_digest_policy": "aea1-container-sha384",
        "ipsw_storage": {
            "zip_method": 0,
            "compressed_bytes": 6576668672,
            "uncompressed_bytes": 6576668672,
            "crc32": "3316978875",
            "wire_encoding": "stored-member-bytes",
        },
    },
)

DISK_RELATIVE_PATH = "disks/disk0s1"
SEED_RELATIVE_PATH = "usr/local/share/kernarium/disk0s1.seed"
SEED_GUEST_PATH = "/" + SEED_RELATIVE_PATH
DISK_GUEST_PATH = "/" + DISK_RELATIVE_PATH
SEED_MAGIC = b"KDSKSEED"
SEED_VERSION = 1
SEED_HEADER = struct.Struct("<8sIIQQQQ")
SEED_RECORD = struct.Struct("<QQ")
SEED_BLOCK_BYTES = 4096
MAX_SEED_RECORD_BYTES = 4 * MIB
MAX_DISK_BYTES = 1 * TIB
FULL_SCAN_LIMIT_BYTES = 256 * MIB


class PackageError(RuntimeError):
    """Raised when a guest input or output package is not safe to stage."""


def signature_policy_report() -> dict[str, Any]:
    """Keep the accepted iDroid metadata-only policy visible in receipts."""
    if DEVICE.get("guest_signature_verification") is not False or \
            DEVICE.get("apple_boot_authorization_required") is not False or \
            DEVICE.get("signature_policy") != SIGNATURE_POLICY:
        raise PackageError("Kernarium Linux must retain the iDroid metadata-only signature policy")
    return {
        "guest_signature_verification": False,
        "apple_boot_authorization_required": False,
        "signature_policy": SIGNATURE_POLICY,
    }


# The entry point remains assembly so PID 1 immediately calls the freestanding
# C initializer below with no runtime library or interpreter dependency.
INIT_ASSEMBLY = r""".section .text.init,"ax",%progbits
.global _start
.type _start,%function
_start:
    bl  kernarium_init_main
    mov x8, #93
    svc #0
    brk #0
.size _start, .-_start

.section .note.GNU-stack,"",%progbits
"""


# Linux AArch64 syscall ABI code, intentionally independent of a userspace C
# runtime. It mounts a tmpfs over /disks, restores the lossless sparse
# disks/disk0s1 seed, then execs ikernel in place with TCP panel disabled and
# the hostlink panel listening only on vsock port 27042.
INIT_SOURCE = r"""typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long s64;

#define SYS_openat       56
#define SYS_close        57
#define SYS_read         63
#define SYS_write        64
#define SYS_pread64      67
#define SYS_pwrite64     68
#define SYS_ftruncate    46
#define SYS_mkdirat      34
#define SYS_mount        40
#define SYS_execve       221

#define AT_FDCWD        (-100)
#define O_RDONLY        0
#define O_RDWR          2
#define O_CREAT         0100
#define O_TRUNC         01000
#define O_CLOEXEC       02000000
#define EINTR           4
#define EEXIST          17
#define MS_NOSUID       2
#define MS_NODEV        4
#define SEED_HEADER     48
#define SEED_RECORD     16
#define SEED_BLOCK      4096
#define MAX_DISK        1099511627776ULL
#define BUFFER_SIZE     65536

static const char SeedPath[] = "/usr/local/share/kernarium/disk0s1.seed";
static const char DiskDir[] = "/disks";
static const char DiskPath[] = "/disks/disk0s1";
static const char TmpfsType[] = "tmpfs";
static const char MountOptions[] = "mode=0755,nosuid,nodev,size=8192m";
static const char IkernelPath[] = "/usr/local/bin/ikernel";
static const char ArgRoot[] = "--root";
static const char ArgRootPath[] = "/ios-root";
static const char ArgPanelPort[] = "--panel-port";
static const char ZeroPort[] = "0";
static const char ArgVsockPort[] = "--panel-vsock-port";
static const char VsockPort[] = "27042";
static const char ArgLaunchd[] = "/sbin/launchd";
static const char EnvPath[] = "PATH=/usr/sbin:/usr/bin:/sbin:/bin";
static const char EnvHome[] = "HOME=/";
static const char EnvTerm[] = "TERM=linux";

static u8 Buffer[BUFFER_SIZE] __attribute__((aligned(16)));

static inline long syscall6(long number, long a1, long a2, long a3,
                            long a4, long a5, long a6) {
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    register long x3 __asm__("x3") = a4;
    register long x4 __asm__("x4") = a5;
    register long x5 __asm__("x5") = a6;
    register long x8 __asm__("x8") = number;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
                     : "memory");
    return x0;
}

static long sys_call(long number, long a1) {
    return syscall6(number, a1, 0, 0, 0, 0, 0);
}

static long sys_call2(long number, long a1, long a2) {
    return syscall6(number, a1, a2, 0, 0, 0, 0);
}

static long sys_call3(long number, long a1, long a2, long a3) {
    return syscall6(number, a1, a2, a3, 0, 0, 0);
}

static long sys_call4(long number, long a1, long a2, long a3, long a4) {
    return syscall6(number, a1, a2, a3, a4, 0, 0);
}

static long sys_call5(long number, long a1, long a2, long a3, long a4, long a5) {
    return syscall6(number, a1, a2, a3, a4, a5, 0);
}

static u32 load_u32(const u8 *input) {
    return (u32)input[0] | (u32)input[1] << 8 |
           (u32)input[2] << 16 | (u32)input[3] << 24;
}

static u64 load_u64(const u8 *input) {
    u64 value = 0;
    for (unsigned index = 0; index < 8; ++index) value |= (u64)input[index] << (8 * index);
    return value;
}

static unsigned long text_length(const char *text) {
    unsigned long length = 0;
    while (text[length]) ++length;
    return length;
}

static void write_text(int descriptor, const char *text) {
    unsigned long remaining = text_length(text);
    while (remaining) {
        long written = sys_call4(SYS_write, descriptor, (long)text, remaining, 0);
        if (written == -EINTR) continue;
        if (written <= 0) return;
        text += (unsigned long)written;
        remaining -= (unsigned long)written;
    }
}

static int fail(const char *reason) {
    write_text(2, "kernarium init: ");
    write_text(2, reason);
    write_text(2, "\n");
    return 127;
}

static int read_exact(int descriptor, void *destination, u64 count) {
    u8 *output = destination;
    while (count) {
        long received = sys_call3(SYS_read, descriptor, (long)output, count);
        if (received == -EINTR) continue;
        if (received <= 0) return -1;
        output += (unsigned long)received;
        count -= (u64)received;
    }
    return 0;
}

static int seed_magic_invalid(const u8 *header) {
    static const u8 expected[8] = {'K', 'D', 'S', 'K', 'S', 'E', 'E', 'D'};
    for (unsigned index = 0; index < 8; ++index)
        if (header[index] != expected[index]) return 1;
    return 0;
}

static int write_at(int descriptor, const void *source, u64 count, u64 offset) {
    const u8 *input = source;
    while (count) {
        long written = sys_call5(SYS_pwrite64, descriptor, (long)input,
                                 count, (long)offset, 0);
        if (written == -EINTR) continue;
        if (written <= 0) return -1;
        input += (unsigned long)written;
        count -= (u64)written;
        offset += (u64)written;
    }
    return 0;
}

static int restore_disk(void) {
    long seed = sys_call4(SYS_openat, AT_FDCWD, (long)SeedPath,
                          O_RDONLY | O_CLOEXEC, 0);
    if (seed < 0) return fail("cannot open the disk0s1 sparse seed");

    u8 header[SEED_HEADER];
    if (read_exact((int)seed, header, SEED_HEADER) != 0 ||
        seed_magic_invalid(header)) {
        sys_call(SYS_close, seed);
        return fail("disk0s1 sparse seed header is invalid");
    }

    const u64 logical_size = load_u64(header + 16);
    const u64 record_count = load_u64(header + 24);
    const u64 nonzero_bytes = load_u64(header + 32);
    const u64 flags = load_u64(header + 40);
    if (load_u32(header + 8) != 1 || load_u32(header + 12) != SEED_HEADER ||
        flags != 0 || logical_size < SEED_BLOCK || logical_size > MAX_DISK ||
        record_count == 0 || nonzero_bytes == 0 ||
        nonzero_bytes > logical_size) {
        sys_call(SYS_close, seed);
        return fail("disk0s1 sparse seed dimensions are invalid");
    }

    long made = sys_call3(SYS_mkdirat, AT_FDCWD, (long)DiskDir, 0755);
    if (made < 0 && made != -EEXIST) {
        sys_call(SYS_close, seed);
        return fail("cannot create /disks");
    }
    long mounted = sys_call5(SYS_mount, (long)TmpfsType, (long)DiskDir,
                             (long)TmpfsType, MS_NOSUID | MS_NODEV,
                             (long)MountOptions);
    if (mounted < 0) {
        sys_call(SYS_close, seed);
        return fail("cannot mount the writable /disks tmpfs");
    }

    long disk = sys_call4(SYS_openat, AT_FDCWD, (long)DiskPath,
                          O_RDWR | O_CREAT | O_TRUNC | O_CLOEXEC, 0640);
    if (disk < 0) {
        sys_call(SYS_close, seed);
        return fail("cannot create /disks/disk0s1");
    }
    if (sys_call2(SYS_ftruncate, disk, (long)logical_size) < 0) {
        sys_call(SYS_close, disk);
        sys_call(SYS_close, seed);
        return fail("cannot size the sparse /disks/disk0s1 image");
    }

    u64 last_end = 0;
    u64 restored = 0;
    for (u64 index = 0; index < record_count; ++index) {
        u8 record[SEED_RECORD];
        if (read_exact((int)seed, record, SEED_RECORD) != 0) {
            sys_call(SYS_close, disk);
            sys_call(SYS_close, seed);
            return fail("disk0s1 sparse seed ended inside a record header");
        }
        const u64 offset = load_u64(record);
        const u64 length = load_u64(record + 8);
        if (!length || length % SEED_BLOCK || offset % SEED_BLOCK ||
            offset < last_end || offset > logical_size ||
            length > logical_size - offset || length > nonzero_bytes - restored) {
            sys_call(SYS_close, disk);
            sys_call(SYS_close, seed);
            return fail("disk0s1 sparse seed contains an invalid extent");
        }
        u64 consumed = 0;
        while (consumed < length) {
            u64 chunk = length - consumed;
            if (chunk > BUFFER_SIZE) chunk = BUFFER_SIZE;
            if (read_exact((int)seed, Buffer, chunk) != 0 ||
                write_at((int)disk, Buffer, chunk, offset + consumed) != 0) {
                sys_call(SYS_close, disk);
                sys_call(SYS_close, seed);
                return fail("cannot restore a disk0s1 sparse extent");
            }
            consumed += chunk;
        }
        last_end = offset + length;
        restored += length;
    }
    sys_call(SYS_close, seed);
    if (restored != nonzero_bytes || sys_call(SYS_close, disk) < 0)
        return fail("disk0s1 sparse seed size mismatch");

    char *const arguments[] = {
        (char *)IkernelPath, (char *)ArgRoot, (char *)ArgRootPath,
        (char *)ArgPanelPort, (char *)ZeroPort,
        (char *)ArgVsockPort, (char *)VsockPort,
        (char *)ArgLaunchd, 0
    };
    char *const environment[] = {
        (char *)EnvPath, (char *)EnvHome, (char *)EnvTerm, 0
    };
    sys_call3(SYS_execve, (long)IkernelPath, (long)arguments, (long)environment);
    return fail("exec ikernel failed");
}

int kernarium_init_main(void) {
    return restore_disk();
}
"""


# The compact image-boot path mounts the framework-managed GPT data partition,
# restores the preformatted ext4 seed only after matching the framework's
# fresh-disk marker (or, for the iDroidmony raw-disk fallback, after proving a
# correctly sized raw disk is empty), then receives the exact three pinned
# firmware inputs over vsock 27043. It never runs mkfs in the guest and never
# overwrites an already formatted ext4 data partition. The upload staging
# directory lives on that persistent ext4 partition, not in tmpfs; only a 1 MiB
# static receive buffer is used.
COMPACT_INIT_SOURCE = r"""typedef unsigned char u8;
typedef unsigned short u16;
typedef unsigned int u32;
typedef unsigned long long u64;
typedef long long s64;

void *memcpy(void *destination, const void *source, unsigned long count) {
    u8 *target = (u8 *)destination;
    const u8 *input = (const u8 *)source;
    for (unsigned long index = 0; index < count; ++index)
        target[index] = input[index];
    return destination;
}

#define SYS_mkdirat      34
#define SYS_unlinkat     35
#define SYS_renameat     38
#define SYS_mount        40
#define SYS_openat       56
#define SYS_close        57
#define SYS_pipe2        59
#define SYS_getdents64   61
#define SYS_lseek        62
#define SYS_read         63
#define SYS_write        64
#define SYS_pread64      67
#define SYS_pwrite64     68
#define SYS_statx        291
#define SYS_fsync        82
#define SYS_fdatasync    83
#define SYS_exit         93
#define SYS_nanosleep    101
#define SYS_kill         129
#define SYS_socket       198
#define SYS_bind         200
#define SYS_listen       201
#define SYS_accept       202
#define SYS_connect      203
#define SYS_getsockopt   209
#define SYS_shutdown     210
#define SYS_clone        220
#define SYS_execve       221
#define SYS_accept4      242
#define SYS_wait4        260
#define SYS_syncfs       267

#define AT_FDCWD         (-100)
#define AT_REMOVEDIR     0x200
#define O_RDONLY         0
#define O_WRONLY         1
#define O_RDWR           2
#define O_CREAT          0100
#define O_EXCL           0200
#define O_NONBLOCK       04000
#define O_TRUNC          01000
#define O_DIRECTORY      040000
#define O_NOFOLLOW       0100000
#define O_CLOEXEC        02000000
#define AT_SYMLINK_NOFOLLOW 0x100
#define STATX_TYPE       0x00000001U
#define S_IFMT           0170000
#define S_IFDIR          0040000
#define SOCK_STREAM      1
#define SOCK_SEQPACKET   5
#define SOCK_NONBLOCK    00004000
#define SOCK_CLOEXEC     02000000
#define AF_UNIX          1
#define SOL_SOCKET       1
#define SO_ERROR         4
#define AF_VSOCK         40
#define VMADDR_CID_ANY   0xffffffffU
#define SHUT_RDWR        2
#define MS_NOSUID        2
#define MS_NODEV         4
#define MS_NOATIME       1024
#define MS_BIND          4096
#define SEEK_END         2
#define EINTR            4
#define EAGAIN           11
#define EBUSY            16
#define EEXIST           17
#define ENOENT           2
#define SIGKILL          9
#define SIGCHLD          17
#define WNOHANG          1
#define SEED_HEADER      48
#define SEED_RECORD      16
#define SEED_BLOCK       4096
#define PROTOCOL_HEADER  96
#define PROTOCOL_NAME_MAX 64
#define UPLOAD_BUFFER    (1024 * 1024)
#define COMPACT_PARTITION_BYTES 51538542080ULL
#define COMPACT_DISK_BYTES 137438953472ULL
#define DEVICE_KEY       "iPhone11,8-22H401"
#define DEVICE_KEY_BYTES 18
#define FWPREP_DEVICE_KEY "iPhone11,8"
#define FCS_KEY_BYTES    241

static const char SeedPath[] =
    "/usr/local/share/kernarium/data-ext4.seed";
static const char FcsKeySource[] =
    "/usr/local/share/kernarium/fcs-key-22H401.pem";
static const char DevDir[] = "/dev";
static const char DevNull[] = "/dev/null";
static const char ProcDir[] = "/proc";
static const char SysDir[] = "/sys";
static const char DisksDir[] = "/disks";
static const char DataDevice[] = "/dev/ubdb1";
static const char IosRoot[] = "/disks/ios-root";
static const char RepairRoot[] = "/disks/ios-root-cache-repair";
static const char IosRootLegacyPath[] = "/disks/ios-root.legacy-conflict";
static const char DataDiskDir[] = "/disks/disks";
static const char DataDiskPath[] = "/disks/disks/disk0s1";
static const char ScratchPath[] = "/disks/fwprep-scratch";
static const char UploadDir[] = "/disks/kernarium-fwprep-upload";
static const char UploadPath0[] =
    "/disks/kernarium-fwprep-upload/DeviceTree.n841ap.im4p";
static const char UploadPath1[] =
    "/disks/kernarium-fwprep-upload/094-32062-048.dmg.aea";
static const char UploadPath2[] =
    "/disks/kernarium-fwprep-upload/094-31934-048.dmg.aea";
static const char UploadKeyPath1[] =
    "/disks/kernarium-fwprep-upload/094-32062-048.dmg.aea.key";
static const char UploadKeyPath2[] =
    "/disks/kernarium-fwprep-upload/094-31934-048.dmg.aea.key";
static const char PreparedDir[] = "/disks/prepared";
static const char PreparedLegacyPath[] = "/disks/prepared.legacy-marker";
static const char PreparedTemp[] = "/disks/prepared/.22H401.ready.tmp";
static const char PreparedMarker[] = "/disks/prepared/22H401.ready";
static const char LaunchdPath[] = "/disks/ios-root/sbin/launchd";
static const char CacheDir[] =
    "/disks/ios-root/private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld";
static const char RepairCacheDir[] =
    "/disks/ios-root-cache-repair/private/preboot/Cryptexes/OS/System/Library/Caches/com.apple.dyld";
static const char SystemVolumeMarker[] =
    "/disks/ios-root/.system-volume";
static const char DataVolumeMarker[] =
    "/disks/ios-root/private/var/.data-volume";
static const char FwprepPath[] = "/usr/local/bin/fwprep";
static const char IkernelPath[] = "/usr/local/bin/ikernel";
static const char FwprepDeviceKey[] = FWPREP_DEVICE_KEY;
static const char PartitionMarker[] = "KERNARIUM NEW USER DATA v1\n";
static const char SeedMagic[] = "KET4SEED";
static const char UploadMagic[] = "KFPROV01";
static const char CompletionMagic[] = "KFPACK01";
static const u8 PreparedMarkerContent[DEVICE_KEY_BYTES] = {
    'i','P','h','o','n','e','1','1',',','8','-','2','2','H','4','0','1','\n'
};
static const char DevTmpfsType[] = "devtmpfs";
static const char ProcType[] = "proc";
static const char SysfsType[] = "sysfs";
static const char Ext4Type[] = "ext4";
static const char DevTmpfsSource[] = "devtmpfs";
static const char ProcSource[] = "proc";
static const char SysfsSource[] = "sysfs";
static const char DevTmpfsData[] = "mode=0755";
static const char ArgInstall[] = "install";
static const char ArgData[] = "data";
static const char ArgRepairCache[] = "repair-cache";
static const char ArgStaged[] = "-staged";
static const char ArgFirmware[] = "-firmware";
static const char ArgRoot[] = "-root";
static const char ArgIkernelRoot[] = "--root";
static const char ArgIkernel[] = "-ikernel";
static const char ArgDevice[] = "-device";
static const char ArgPanelPort[] = "--panel-port";
static const char ZeroPort[] = "0";
static const char ArgVsockPort[] = "--panel-vsock-port";
static const char VsockPort[] = "27042";
static const char ArgLaunchd[] = "/sbin/launchd";
static const char EnvPath[] =
    "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin";
static const char EnvHome[] = "HOME=/";
static const char EnvTerm[] = "TERM=linux";
static const char EnvTmp[] = "TMPDIR=/disks/tmp";
static const char TmpDir[] = "/disks/tmp";
static const char GpuHostPath[] = "/usr/local/libexec/idroid-vgpu/gpu-host";
static const char GpuBundlePath[] = "/usr/local/libexec/idroid-vgpu/reims-graphics.bundle";
static const char GpuSocket[] = "@oldnew-idroid-vgpu";
static const char GpuExtensions[] = "/disks/ios-root/System/Library/Extensions";
static const char GpuMountPoint[] = "/disks/ios-root/System/Library/Extensions/reims-graphics.bundle";
static const char GpuLibraryPath[] = "LD_LIBRARY_PATH=/usr/local/libexec/idroid-vgpu/lib";
static const char GpuDriver[] = "VK_DRIVER_FILES=/usr/local/libexec/idroid-vgpu/virtio_icd.json";
static const char GpuCompilePath[] = "PATH=/usr/local/libexec/idroid-vgpu:/usr/local/bin:/usr/bin";
static const char GpuCacheHome[] = "XDG_CACHE_HOME=/disks/tmp";
/* Linux signal ABI value; this freestanding init does not include signal.h. */
static const int BatteryBridgeStopSignal = 15;
static long BatteryBridgeChild = -1;

static const char *const UploadPaths[3] = {
    UploadPath0, UploadPath1, UploadPath2
};
static const char *const UploadKeyPaths[2] = {
    UploadKeyPath1, UploadKeyPath2
};
static const char *const UploadNames[3] = {
    "DeviceTree.n841ap.im4p",
    "094-32062-048.dmg.aea",
    "094-31934-048.dmg.aea"
};
static const u32 UploadNameLengths[3] = {22, 21, 21};
static const u64 UploadPayloadSizes[3] = {
    37026ULL, 1677721600ULL, 6576668672ULL
};
/* Apple BuildManifest Digests are metadata. They equal raw file SHA-384 only
 * for the plain DeviceTree input. AEA1 manifests digest a different payload,
 * so their raw-container SHA-384 comes from the host's verified one-pass read
 * and is checked here only for transport integrity; the AEA decoder performs
 * the actual container integrity and authentication checks. */
static const u8 UploadManifestDigests[3][48] = {
    {0x28, 0x22, 0xc4, 0x63, 0xc4, 0xe9, 0x8f, 0xb2,
     0xf9, 0xa7, 0x4b, 0x25, 0xfa, 0xf6, 0x99, 0xcf,
     0xc9, 0xad, 0x72, 0x99, 0xe5, 0x09, 0x77, 0xe3,
     0xf6, 0x03, 0x01, 0xc1, 0x69, 0x03, 0xe1, 0x3a,
     0x62, 0xf8, 0x02, 0xe7, 0x22, 0xba, 0x54, 0xa3,
     0xd5, 0x86, 0x7f, 0xf9, 0x75, 0xdd, 0x65, 0xe4},
    {0xf8, 0x8a, 0x1e, 0x6d, 0x80, 0x4e, 0x94, 0x36,
     0xc8, 0xa1, 0xbb, 0x42, 0x8b, 0x53, 0x0b, 0xd8,
     0x90, 0x05, 0xdb, 0x77, 0x95, 0xf3, 0xb2, 0x10,
     0x3f, 0xb8, 0xc8, 0x0e, 0xb7, 0x1f, 0x68, 0xab,
     0x6d, 0x6c, 0x27, 0xba, 0x94, 0x98, 0x5f, 0xa1,
     0xe9, 0x5c, 0x0c, 0xe3, 0xb1, 0xa7, 0x1c, 0xbb},
    {0x29, 0xa7, 0x45, 0xad, 0x91, 0x56, 0x45, 0xf6,
     0x16, 0x56, 0x1d, 0x61, 0x7d, 0x16, 0xb4, 0x81,
     0x16, 0xa8, 0xba, 0x4f, 0xab, 0x38, 0x01, 0x2a,
     0x70, 0x63, 0x3a, 0x57, 0x7e, 0xac, 0x6a, 0x85,
     0x22, 0xe4, 0xba, 0xbe, 0x7b, 0x5b, 0xd4, 0xf1,
     0xd1, 0xa3, 0x17, 0x98, 0xea, 0xe9, 0xeb, 0x39}
};
static const u8 UploadTransferUsesManifest[3] = {1, 0, 0};
static const char *const UploadFailureReasons[] = {
    "firmware upload verified",
    "upload header fields are invalid",
    "upload member order mismatch",
    "upload member name mismatch",
    "upload member payload size mismatch",
    "upload transfer digest policy mismatch",
    "upload payload SHA-384 mismatch",
    "upload staging I/O failed",
    "upload vsock stream failed",
    "fwprep launch failed",
    "fwprep install failed",
    "upload staging cleanup failed",
    "prepared marker failed",
    "prepared state invalid"
};

static const u64 Sha384Iv[8] = {
    0xcbbb9d5dc1059ed8ULL, 0x629a292a367cd507ULL,
    0x9159015a3070dd17ULL, 0x152fecd8f70e5939ULL,
    0x67332667ffc00b31ULL, 0x8eb44a8768581511ULL,
    0xdb0c2e0d64f98fa7ULL, 0x47b5481dbefa4fa4ULL
};
static const u64 Sha384K[80] = {
    0x428a2f98d728ae22ULL, 0x7137449123ef65cdULL,
    0xb5c0fbcfec4d3b2fULL, 0xe9b5dba58189dbbcULL,
    0x3956c25bf348b538ULL, 0x59f111f1b605d019ULL,
    0x923f82a4af194f9bULL, 0xab1c5ed5da6d8118ULL,
    0xd807aa98a3030242ULL, 0x12835b0145706fbeULL,
    0x243185be4ee4b28cULL, 0x550c7dc3d5ffb4e2ULL,
    0x72be5d74f27b896fULL, 0x80deb1fe3b1696b1ULL,
    0x9bdc06a725c71235ULL, 0xc19bf174cf692694ULL,
    0xe49b69c19ef14ad2ULL, 0xefbe4786384f25e3ULL,
    0x0fc19dc68b8cd5b5ULL, 0x240ca1cc77ac9c65ULL,
    0x2de92c6f592b0275ULL, 0x4a7484aa6ea6e483ULL,
    0x5cb0a9dcbd41fbd4ULL, 0x76f988da831153b5ULL,
    0x983e5152ee66dfabULL, 0xa831c66d2db43210ULL,
    0xb00327c898fb213fULL, 0xbf597fc7beef0ee4ULL,
    0xc6e00bf33da88fc2ULL, 0xd5a79147930aa725ULL,
    0x06ca6351e003826fULL, 0x142929670a0e6e70ULL,
    0x27b70a8546d22ffcULL, 0x2e1b21385c26c926ULL,
    0x4d2c6dfc5ac42aedULL, 0x53380d139d95b3dfULL,
    0x650a73548baf63deULL, 0x766a0abb3c77b2a8ULL,
    0x81c2c92e47edaee6ULL, 0x92722c851482353bULL,
    0xa2bfe8a14cf10364ULL, 0xa81a664bbc423001ULL,
    0xc24b8b70d0f89791ULL, 0xc76c51a30654be30ULL,
    0xd192e819d6ef5218ULL, 0xd69906245565a910ULL,
    0xf40e35855771202aULL, 0x106aa07032bbd1b8ULL,
    0x19a4c116b8d2d0c8ULL, 0x1e376c085141ab53ULL,
    0x2748774cdf8eeb99ULL, 0x34b0bcb5e19b48a8ULL,
    0x391c0cb3c5c95a63ULL, 0x4ed8aa4ae3418acbULL,
    0x5b9cca4f7763e373ULL, 0x682e6ff3d6b2b8a3ULL,
    0x748f82ee5defb2fcULL, 0x78a5636f43172f60ULL,
    0x84c87814a1f0ab72ULL, 0x8cc702081a6439ecULL,
    0x90befffa23631e28ULL, 0xa4506cebde82bde9ULL,
    0xbef9a3f7b2c67915ULL, 0xc67178f2e372532bULL,
    0xca273eceea26619cULL, 0xd186b8c721c0c207ULL,
    0xeada7dd6cde0eb1eULL, 0xf57d4f7fee6ed178ULL,
    0x06f067aa72176fbaULL, 0x0a637dc5a2c898a6ULL,
    0x113f9804bef90daeULL, 0x1b710b35131c471bULL,
    0x28db77f523047d84ULL, 0x32caab7b40c72493ULL,
    0x3c9ebe0a15c9bebcULL, 0x431d67c49c100d4cULL,
    0x4cc5d4becb3e42b6ULL, 0x597f299cfc657e2aULL,
    0x5fcb6fab3ad6faecULL, 0x6c44198c4a475817ULL
};

struct Sha384State {
    u64 hash[8];
    u8 block[128];
    u32 used;
    u64 total;
};

static u8 Buffer[UPLOAD_BUFFER] __attribute__((aligned(16)));
static int ActiveConnection = -1;

static inline long syscall6(long number, long a1, long a2, long a3,
                            long a4, long a5, long a6) {
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    register long x3 __asm__("x3") = a4;
    register long x4 __asm__("x4") = a5;
    register long x5 __asm__("x5") = a6;
    register long x8 __asm__("x8") = number;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
                     : "memory");
    return x0;
}

static long sys_call(long number, long a1) {
    return syscall6(number, a1, 0, 0, 0, 0, 0);
}
static long sys_call2(long number, long a1, long a2) {
    return syscall6(number, a1, a2, 0, 0, 0, 0);
}
static long sys_call3(long number, long a1, long a2, long a3) {
    return syscall6(number, a1, a2, a3, 0, 0, 0);
}
static long sys_call4(long number, long a1, long a2, long a3, long a4) {
    return syscall6(number, a1, a2, a3, a4, 0, 0);
}
static long sys_call5(long number, long a1, long a2, long a3,
                      long a4, long a5) {
    return syscall6(number, a1, a2, a3, a4, a5, 0);
}

static void put_u16(u8 *output, u16 value) {
    output[0] = (u8)value;
    output[1] = (u8)(value >> 8);
}
static void put_u32(u8 *output, u32 value) {
    for (unsigned index = 0; index < 4; ++index)
        output[index] = (u8)(value >> (8 * index));
}
static void put_u64(u8 *output, u64 value) {
    for (unsigned index = 0; index < 8; ++index)
        output[index] = (u8)(value >> (8 * index));
}
static u16 load_u16(const u8 *input) {
    return (u16)((u16)input[0] | ((u16)input[1] << 8));
}
static u32 load_u32(const u8 *input) {
    return (u32)input[0] | ((u32)input[1] << 8) |
           ((u32)input[2] << 16) | ((u32)input[3] << 24);
}
static u64 load_u64(const u8 *input) {
    u64 value = 0;
    for (unsigned index = 0; index < 8; ++index)
        value |= (u64)input[index] << (8 * index);
    return value;
}
static u64 rot_right(u64 value, unsigned count) {
    return (value >> count) | (value << (64 - count));
}
static u64 load_be64(const u8 *input) {
    u64 value = 0;
    for (unsigned index = 0; index < 8; ++index)
        value = (value << 8) | input[index];
    return value;
}
static void store_be64(u8 *output, u64 value) {
    for (unsigned index = 0; index < 8; ++index)
        output[7 - index] = (u8)(value >> (8 * index));
}
static void store_be32(u8 *output, u32 value) {
    output[0] = (u8)(value >> 24);
    output[1] = (u8)(value >> 16);
    output[2] = (u8)(value >> 8);
    output[3] = (u8)value;
}

static unsigned long text_length(const char *text) {
    unsigned long length = 0;
    while (text[length]) ++length;
    return length;
}
static void write_text(int descriptor, const char *text) {
    unsigned long remaining = text_length(text);
    while (remaining) {
        long written = sys_call4(SYS_write, descriptor, (long)text,
                                 remaining, 0);
        if (written == -EINTR) continue;
        if (written <= 0) return;
        text += (unsigned long)written;
        remaining -= (unsigned long)written;
    }
}
static int fail(const char *reason) {
    write_text(2, "kernarium compact init: ");
    write_text(2, reason);
    write_text(2, "\n");
    return -1;
}
static int fail_path(const char *reason, const char *path) {
    write_text(2, "kernarium compact init: ");
    write_text(2, reason);
    write_text(2, ": ");
    write_text(2, path);
    write_text(2, "\n");
    return -1;
}
static int fail_path_errno(const char *reason, const char *path, long result) {
    char digits[24];
    unsigned long number = (unsigned long)(result < 0 ? -result : result);
    unsigned used = 0;
    do {
        digits[used++] = (char)('0' + number % 10);
        number /= 10;
    } while (number && used < sizeof(digits) - 1);
    digits[used] = 0;
    for (unsigned left = 0, right = used - 1; left < right; ++left, --right) {
        char temporary = digits[left];
        digits[left] = digits[right];
        digits[right] = temporary;
    }
    write_text(2, "kernarium compact init: ");
    write_text(2, reason);
    write_text(2, ": ");
    write_text(2, path);
    write_text(2, " (errno ");
    write_text(2, digits);
    write_text(2, ")\n");
    return -1;
}
static void warn(const char *reason) {
    write_text(2, "kernarium compact init: warning: ");
    write_text(2, reason);
    write_text(2, "\n");
}
static int bytes_equal(const u8 *left, const u8 *right, u32 length) {
    u32 different = 0;
    for (u32 index = 0; index < length; ++index)
        different |= left[index] ^ right[index];
    return different == 0;
}
static int bytes_zero(const u8 *input, u32 length) {
    u32 combined = 0;
    for (u32 index = 0; index < length; ++index) combined |= input[index];
    return combined == 0;
}
static int read_exact(int descriptor, void *destination, u64 count) {
    u8 *output = destination;
    while (count) {
        long received = sys_call3(SYS_read, descriptor, (long)output, count);
        if (received == -EINTR) continue;
        if (received <= 0) return -1;
        output += (unsigned long)received;
        count -= (u64)received;
    }
    return 0;
}
static int read_at(int descriptor, void *destination, u64 count, u64 offset) {
    u8 *output = destination;
    while (count) {
        long received = sys_call5(SYS_pread64, descriptor, (long)output,
                                  count, (long)offset, 0);
        if (received == -EINTR) continue;
        if (received <= 0) return -1;
        output += (unsigned long)received;
        count -= (u64)received;
        offset += (u64)received;
    }
    return 0;
}
static int write_at(int descriptor, const void *source, u64 count,
                    u64 offset) {
    const u8 *input = source;
    while (count) {
        long written = sys_call5(SYS_pwrite64, descriptor, (long)input,
                                 count, (long)offset, 0);
        if (written == -EINTR) continue;
        if (written < 0) return -1;
        if (written == 0) return -1;
        input += (unsigned long)written;
        count -= (u64)written;
        offset += (u64)written;
    }
    return 0;
}
static int write_all(int descriptor, const void *source, u64 count) {
    const u8 *input = source;
    while (count) {
        long written = sys_call3(SYS_write, descriptor, (long)input, count);
        if (written == -EINTR) continue;
        if (written <= 0) return -1;
        input += (unsigned long)written;
        count -= (u64)written;
    }
    return 0;
}
static int copy_fcs_key(const char *destination) {
    long input = sys_call4(SYS_openat, AT_FDCWD, (long)FcsKeySource,
                           O_RDONLY | O_CLOEXEC, 0);
    if (input < 0) return -1;
    long output = sys_call4(SYS_openat, AT_FDCWD, (long)destination,
                            O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (output < 0) {
        (void)sys_call(SYS_close, input);
        return -1;
    }
    u64 total = 0;
    int failed = 0;
    for (;;) {
        long received = sys_call3(SYS_read, input, (long)Buffer,
                                  sizeof(Buffer));
        if (received == -EINTR) continue;
        if (received < 0) {
            failed = 1;
            break;
        }
        if (received == 0) break;
        total += (u64)received;
        if (total > FCS_KEY_BYTES ||
            write_all((int)output, Buffer, (u64)received) != 0) {
            failed = 1;
            break;
        }
    }
    if (total != FCS_KEY_BYTES) failed = 1;
    if (sys_call(SYS_fsync, output) < 0) failed = 1;
    if (sys_call(SYS_close, output) < 0) failed = 1;
    if (sys_call(SYS_close, input) < 0) failed = 1;
    if (failed) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD, (long)destination, 0);
        return -1;
    }
    return 0;
}
static int install_fcs_keys(void) {
    for (unsigned index = 0; index < 2; ++index) {
        if (copy_fcs_key(UploadKeyPaths[index]) != 0) return -1;
    }
    return 0;
}
static int sleep_milliseconds(long milliseconds) {
    s64 seconds = milliseconds / 1000;
    s64 nanoseconds = (milliseconds % 1000) * 1000000;
    s64 request[2] = {seconds, nanoseconds};
    return (int)sys_call2(SYS_nanosleep, (long)request, 0);
}

static void sha384_transform(struct Sha384State *state, const u8 *block) {
    u64 w[80];
    for (unsigned index = 0; index < 16; ++index)
        w[index] = load_be64(block + index * 8);
    for (unsigned index = 16; index < 80; ++index) {
        u64 s0 = rot_right(w[index - 15], 1) ^
                 rot_right(w[index - 15], 8) ^ (w[index - 15] >> 7);
        u64 s1 = rot_right(w[index - 2], 19) ^
                 rot_right(w[index - 2], 61) ^ (w[index - 2] >> 6);
        w[index] = w[index - 16] + s0 + w[index - 7] + s1;
    }
    u64 a = state->hash[0], b = state->hash[1];
    u64 c = state->hash[2], d = state->hash[3];
    u64 e = state->hash[4], f = state->hash[5];
    u64 g = state->hash[6], h = state->hash[7];
    for (unsigned index = 0; index < 80; ++index) {
        u64 sum1 = rot_right(e, 14) ^ rot_right(e, 18) ^ rot_right(e, 41);
        u64 choose = (e & f) ^ ((~e) & g);
        u64 temp1 = h + sum1 + choose + Sha384K[index] + w[index];
        u64 sum0 = rot_right(a, 28) ^ rot_right(a, 34) ^ rot_right(a, 39);
        u64 majority = (a & b) ^ (a & c) ^ (b & c);
        u64 temp2 = sum0 + majority;
        h = g; g = f; f = e; e = d + temp1;
        d = c; c = b; b = a; a = temp1 + temp2;
    }
    state->hash[0] += a; state->hash[1] += b;
    state->hash[2] += c; state->hash[3] += d;
    state->hash[4] += e; state->hash[5] += f;
    state->hash[6] += g; state->hash[7] += h;
}
static void sha384_init(struct Sha384State *state) {
    for (unsigned index = 0; index < 8; ++index)
        state->hash[index] = Sha384Iv[index];
    state->used = 0;
    state->total = 0;
}
static void sha384_update(struct Sha384State *state, const u8 *data, u64 length) {
    state->total += length;
    if (state->used) {
        u32 room = 128 - state->used;
        u32 take = length < room ? (u32)length : room;
        for (u32 index = 0; index < take; ++index)
            state->block[state->used + index] = data[index];
        state->used += take;
        data += take;
        length -= take;
        if (state->used == 128) {
            sha384_transform(state, state->block);
            state->used = 0;
        }
    }
    while (length >= 128) {
        sha384_transform(state, data);
        data += 128;
        length -= 128;
    }
    for (u64 index = 0; index < length; ++index)
        state->block[state->used++] = data[index];
}
static void sha384_final(struct Sha384State *state, u8 output[48]) {
    u64 high_bits = state->total >> 61;
    u64 low_bits = state->total << 3;
    state->block[state->used++] = 0x80;
    if (state->used > 112) {
        while (state->used < 128) state->block[state->used++] = 0;
        sha384_transform(state, state->block);
        state->used = 0;
    }
    while (state->used < 112) state->block[state->used++] = 0;
    store_be64(state->block + 112, high_bits);
    store_be64(state->block + 120, low_bits);
    sha384_transform(state, state->block);
    for (unsigned index = 0; index < 6; ++index) {
        u64 word = state->hash[index];
        store_be32(output + index * 8, (u32)(word >> 32));
        store_be32(output + index * 8 + 4, (u32)word);
    }
}

static int send_completion(int connection, u32 status) {
    if (connection < 0) return -1;
    u8 completion[16];
    for (unsigned index = 0; index < 8; ++index)
        completion[index] = (u8)CompletionMagic[index];
    put_u32(completion + 8, status);
    put_u32(completion + 12, 0);
    int failed = write_all(connection, completion, 16) != 0;
    (void)sys_call2(SYS_shutdown, connection, SHUT_RDWR);
    return failed ? -1 : 0;
}
static int complete_failure(int connection, int status, const char *reason) {
    (void)fail(reason);
    if (connection >= 0) {
        (void)send_completion(connection, (u32)status);
        (void)sys_call(SYS_close, connection);
    }
    return status;
}

static int ensure_directory(const char *path) {
    long result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)path, 0755);
    if (result == 0) return 0;
    if (result != -EEXIST)
        return fail_path("cannot create required directory", path);
    u8 metadata[256];
    long inspected = sys_call5(SYS_statx, AT_FDCWD, (long)path,
                               AT_SYMLINK_NOFOLLOW, STATX_TYPE,
                               (long)metadata);
    if (inspected != 0)
        return fail_path_errno("cannot inspect existing required path",
                               path, inspected);
    u16 mode = load_u16(metadata + 28);
    if ((mode & S_IFMT) != S_IFDIR)
        return fail_path("existing required path is not a directory", path);
    return 0;
}
static int ensure_ios_root_directory(void) {
    long result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)IosRoot, 0755);
    if (result == 0) return 0;
    if (result != -EEXIST)
        return fail_path("cannot create required directory", IosRoot);
    u8 metadata[256];
    long inspected = sys_call5(SYS_statx, AT_FDCWD, (long)IosRoot,
                               AT_SYMLINK_NOFOLLOW, STATX_TYPE,
                               (long)metadata);
    if (inspected == -ENOENT) {
        result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)IosRoot, 0755);
        if (result == 0) return 0;
        if (result != -EEXIST)
            return fail_path("cannot create required directory", IosRoot);
        inspected = sys_call5(SYS_statx, AT_FDCWD, (long)IosRoot,
                              AT_SYMLINK_NOFOLLOW, STATX_TYPE,
                              (long)metadata);
    }
    if (inspected != 0)
        return fail_path_errno("cannot inspect existing iOS root path",
                               IosRoot, inspected);
    u16 mode = load_u16(metadata + 28);
    if ((mode & S_IFMT) == S_IFDIR) return 0;
    long backup = sys_call4(SYS_openat, AT_FDCWD,
                            (long)IosRootLegacyPath,
                            O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (backup < 0)
        return fail_path("cannot reserve legacy iOS root backup",
                         IosRootLegacyPath);
    if (sys_call(SYS_close, backup) != 0) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                        (long)IosRootLegacyPath, 0);
        return fail_path("cannot close legacy iOS root backup",
                         IosRootLegacyPath);
    }
    long renamed = sys_call4(SYS_renameat, AT_FDCWD, (long)IosRoot,
                             AT_FDCWD, (long)IosRootLegacyPath);
    if (renamed < 0) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                        (long)IosRootLegacyPath, 0);
        return fail_path("cannot preserve non-directory iOS root path",
                         IosRoot);
    }
    result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)IosRoot, 0755);
    if (result != 0)
        return fail_path("cannot create iOS root after preserving legacy path",
                         IosRoot);
    warn("preserved the non-directory iOS root path as legacy conflict");
    return 0;
}
static int ensure_prepared_directory(void) {
    long result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)PreparedDir, 0755);
    if (result == 0) return 0;
    if (result != -EEXIST)
        return fail_path("cannot create prepared marker directory", PreparedDir);
    u8 metadata[256];
    long inspected = sys_call5(SYS_statx, AT_FDCWD, (long)PreparedDir,
                               AT_SYMLINK_NOFOLLOW, STATX_TYPE,
                               (long)metadata);
    if (inspected != 0)
        return fail_path_errno("cannot inspect prepared marker path",
                               PreparedDir, inspected);
    u16 mode = load_u16(metadata + 28);
    if ((mode & S_IFMT) == S_IFDIR) return 0;
    long legacy = sys_call4(SYS_openat, AT_FDCWD, (long)PreparedDir,
                            O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0);
    if (legacy < 0)
        return fail_path("existing prepared path is not a directory or legacy marker",
                         PreparedDir);
    u8 content[DEVICE_KEY_BYTES];
    u8 extra;
    int matches = read_exact((int)legacy, content, DEVICE_KEY_BYTES) == 0 &&
                  bytes_equal(content, PreparedMarkerContent, DEVICE_KEY_BYTES) &&
                  sys_call3(SYS_read, legacy, (long)&extra, 1) == 0;
    long closed = sys_call(SYS_close, legacy);
    if (!matches || closed != 0)
        return fail_path("existing prepared path is not the expected legacy marker",
                         PreparedDir);
    long backup = sys_call4(SYS_openat, AT_FDCWD, (long)PreparedLegacyPath,
                            O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0600);
    if (backup < 0)
        return fail_path("cannot reserve legacy marker backup path", PreparedLegacyPath);
    if (sys_call(SYS_close, backup) != 0) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD, (long)PreparedLegacyPath, 0);
        return fail_path("cannot close legacy marker backup path", PreparedLegacyPath);
    }
    long renamed = sys_call4(SYS_renameat, AT_FDCWD, (long)PreparedDir,
                             AT_FDCWD, (long)PreparedLegacyPath);
    if (renamed < 0) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD, (long)PreparedLegacyPath, 0);
        return fail_path("cannot preserve legacy prepared marker", PreparedDir);
    }
    result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)PreparedDir, 0755);
    if (result != 0)
        return fail_path("cannot create prepared marker directory after preserving legacy marker",
                         PreparedDir);
    warn("preserved the legacy flat prepared marker");
    return 0;
}
static int mount_filesystem(const char *source, const char *target,
                            const char *type, unsigned long flags,
                            const char *data) {
    long result = sys_call5(SYS_mount, (long)source, (long)target,
                            (long)type, (long)flags, (long)data);
    return result == 0 ? 0 : -1;
}

static int marker_matches(int descriptor) {
    u8 marker[27];
    if (read_at(descriptor, marker, sizeof(marker), 1024) != 0) return 0;
    return bytes_equal(marker, (const u8 *)PartitionMarker, sizeof(marker));
}
static int ext4_layout_matches(int descriptor) {
    u8 magic[2];
    u8 label[16];
    static const u8 expected[14] = {
        'k','e','r','n','a','r','i','u','m','-','d','a','t','a'
    };
    if (read_at(descriptor, magic, 2, 1080) != 0) return 0;
    if (magic[0] != 0x53 || magic[1] != 0xef) return 0;
    if (read_at(descriptor, label, 16, 1144) != 0) return 0;
    return bytes_equal(label, expected, 14) && bytes_zero(label + 14, 2);
}

static int restore_data_seed(void) {
    long seed = sys_call4(SYS_openat, AT_FDCWD, (long)SeedPath,
                          O_RDONLY | O_CLOEXEC, 0);
    if (seed < 0) return -1;
    u8 header[SEED_HEADER];
    if (read_exact((int)seed, header, SEED_HEADER) != 0) {
        (void)sys_call(SYS_close, seed);
        return -1;
    }
    u64 logical = load_u64(header + 16);
    u64 records = load_u64(header + 24);
    u64 nonzero = load_u64(header + 32);
    u64 flags = load_u64(header + 40);
    if (!bytes_equal(header, (const u8 *)SeedMagic, 8) ||
        load_u32(header + 8) != 1 ||
        load_u32(header + 12) != SEED_HEADER ||
        logical != COMPACT_PARTITION_BYTES || flags != 0 ||
        records == 0 || nonzero == 0 || nonzero > logical) {
        (void)sys_call(SYS_close, seed);
        return -1;
    }
    long disk = sys_call4(SYS_openat, AT_FDCWD, (long)DataDevice,
                          O_RDWR | O_CLOEXEC, 0);
    if (disk < 0) {
        (void)sys_call(SYS_close, seed);
        return -1;
    }
    u64 last_end = 0;
    u64 restored = 0;
    for (u64 index = 0; index < records; ++index) {
        u8 record[SEED_RECORD];
        if (read_exact((int)seed, record, SEED_RECORD) != 0) {
            (void)sys_call(SYS_close, disk);
            (void)sys_call(SYS_close, seed);
            return -1;
        }
        u64 offset = load_u64(record);
        u64 length = load_u64(record + 8);
        if (!length || length % SEED_BLOCK || offset % SEED_BLOCK ||
            offset < last_end || offset > logical ||
            length > logical - offset || length > nonzero - restored) {
            (void)sys_call(SYS_close, disk);
            (void)sys_call(SYS_close, seed);
            return -1;
        }
        u64 consumed = 0;
        while (consumed < length) {
            u64 wanted = length - consumed;
            if (wanted > UPLOAD_BUFFER) wanted = UPLOAD_BUFFER;
            if (read_exact((int)seed, Buffer, wanted) != 0 ||
                write_at((int)disk, Buffer, wanted, offset + consumed) != 0) {
                (void)sys_call(SYS_close, disk);
                (void)sys_call(SYS_close, seed);
                return -1;
            }
            consumed += wanted;
        }
        last_end = offset + length;
        restored += length;
    }
    u8 extra;
    long trailing = sys_call3(SYS_read, seed, (long)&extra, 1);
    (void)sys_call(SYS_close, seed);
    if (restored != nonzero || trailing != 0 ||
        sys_call(SYS_fsync, disk) < 0 ||
        !ext4_layout_matches((int)disk)) {
        (void)sys_call(SYS_close, disk);
        return -1;
    }
    return (int)sys_call(SYS_close, disk) == 0 ? 0 : -1;
}

static int prepare_data_volume(void) {
    static const char *const directories[] = {
        IosRoot, DataDiskDir, ScratchPath, UploadDir, PreparedDir, TmpDir
    };
    for (unsigned index = 0;
         index < sizeof(directories) / sizeof(directories[0]); ++index) {
        int status = index == 0 ? ensure_ios_root_directory()
                    : index == 4 ? ensure_prepared_directory()
                                 : ensure_directory(directories[index]);
        if (status != 0) return -1;
    }
    return 0;
}

static int path_exists(const char *path) {
    long file = sys_call4(SYS_openat, AT_FDCWD, (long)path,
                          O_RDONLY | O_CLOEXEC, 0);
    if (file < 0) return 0;
    (void)sys_call(SYS_close, file);
    return 1;
}

static int mount_devtmpfs(void) {
    if (path_exists(DevNull)) return 0;
    long result = sys_call5(SYS_mount, (long)DevTmpfsSource, (long)DevDir,
                            (long)DevTmpfsType, MS_NOSUID, (long)DevTmpfsData);
    if (result == 0) return 0;
    if (result == -EBUSY && path_exists(DevNull)) return 0;
    return -1;
}

static int empty_file_exists(const char *path) {
    long file = sys_call4(SYS_openat, AT_FDCWD, (long)path,
                          O_RDONLY | O_CLOEXEC, 0);
    if (file < 0) return 0;
    u8 extra;
    long trailing = sys_call3(SYS_read, file, (long)&extra, 1);
    (void)sys_call(SYS_close, file);
    return trailing == 0;
}

static int prepared_root_complete(void) {
    return path_exists(LaunchdPath) &&
           empty_file_exists(SystemVolumeMarker) &&
           empty_file_exists(DataVolumeMarker);
}

static int cache_file_has_mapped_bytes(int file, u64 file_size) {
    u8 header[0x200];
    if (file_size < sizeof(header) || read_at(file, header, sizeof(header), 0) != 0 ||
        !bytes_equal(header, (const u8 *)"dyld_v1", 7)) return 0;
    u64 table = load_u32(header + 0x10);
    u64 count = load_u32(header + 0x14);
    u8 mapping[32];
    if (table < 0x18 || !count || table > file_size ||
        count > (file_size - table) / sizeof(mapping)) return 0;
    for (u64 index = 0; index < count; ++index) {
        if (read_at(file, mapping, sizeof(mapping), table + index * sizeof(mapping)) != 0)
            return 0;
        u64 size = load_u64(mapping + 8);
        u64 offset = load_u64(mapping + 16);
        if (offset > file_size || size > file_size - offset) return 0;
    }
    return 1;
}

static int cache_file_name_is_mapped(const char *name, unsigned length) {
    static const char prefix[] = "dyld_shared_cache_arm64e";
    const unsigned prefix_length = sizeof(prefix) - 1;
    if (length < prefix_length ||
        !bytes_equal((const u8 *)name, (const u8 *)prefix, prefix_length))
        return 0;
    unsigned cursor = prefix_length;
    if (cursor == length) return 1;
    if (name[cursor++] != '.' || cursor == length ||
        name[cursor] < '0' || name[cursor] > '9') return 0;
    do {
        ++cursor;
    } while (cursor < length && name[cursor] >= '0' && name[cursor] <= '9');
    if (cursor == length) return 1;
    if (length - cursor < 6 || name[cursor] != '.' ||
        name[cursor + 1] != 'd' || name[cursor + 2] != 'y' ||
        name[cursor + 3] != 'l' || name[cursor + 4] != 'd')
        return 0;
    cursor += 5;
    if (cursor == length) return 0;
    while (cursor < length) {
        if (name[cursor] < 'a' || name[cursor] > 'z') return 0;
        ++cursor;
    }
    return 1;
}

static int verify_cache_directory(const char *cache_dir) {
    long directory = sys_call4(SYS_openat, AT_FDCWD, (long)cache_dir,
                              O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    if (directory < 0) return fail_path_errno("cannot open prepared cache directory", cache_dir, directory);
    int main_cache_found = 0;
    int valid = 1;
    u8 entries[4096];
    for (;;) {
        long count = sys_call3(SYS_getdents64, directory, (long)entries, sizeof(entries));
        if (count == -EINTR) continue;
        if (!count) break;
        if (count < 0) { valid = 0; break; }
        for (long index = 0; index < count;) {
            const u8 *entry = entries + index;
            if (count - index < 20) { valid = 0; break; }
            u16 record_size = load_u16(entry + 16);
            if (record_size < 20 || record_size > count - index) { valid = 0; break; }
            index += record_size;
            const char *name = (const char *)(entry + 19);
            unsigned name_size = 0;
            while (name_size < (unsigned)record_size - 19 && name[name_size]) ++name_size;
            if (name_size == (unsigned)record_size - 19) { valid = 0; break; }
            if (!cache_file_name_is_mapped(name, name_size)) continue;
            long file = sys_call4(SYS_openat, directory, (long)name,
                                  O_RDONLY | O_NOFOLLOW | O_NONBLOCK | O_CLOEXEC, 0);
            long length = file >= 0 ? sys_call3(SYS_lseek, file, 0, SEEK_END) : -1;
            valid = length > 0 && cache_file_has_mapped_bytes((int)file, (u64)length);
            if (file >= 0) (void)sys_call(SYS_close, file);
            if (!valid) {
                char detail[256];
                unsigned path_length = (unsigned)text_length(cache_dir);
                if (path_length > 200) path_length = 200;
                memcpy(detail, cache_dir, path_length);
                detail[path_length++] = '/';
                for (unsigned copy = 0; copy < name_size && path_length < sizeof(detail) - 1; ++copy)
                    detail[path_length++] = name[copy];
                detail[path_length] = 0;
                (void)fail_path("prepared cache has missing or invalid mapped bytes", detail);
                break;
            }
            if (name_size == sizeof("dyld_shared_cache_arm64e") - 1)
                main_cache_found = 1;
        }
        if (!valid) break;
    }
    (void)sys_call(SYS_close, directory);
    if (!valid || !main_cache_found) return fail_path("prepared cache is incomplete", cache_dir);
    return 0;
}

static int verify_prepared_cache(void) {
    return verify_cache_directory(CacheDir);
}

static int sync_prepared_data(void) {
    long directory = sys_call4(SYS_openat, AT_FDCWD, (long)DisksDir,
                              O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    if (directory < 0) return fail_path_errno("cannot open prepared data volume", DisksDir, directory);
    long synced;
    do {
        synced = sys_call(SYS_syncfs, directory);
    } while (synced == -EINTR);
    (void)sys_call(SYS_close, directory);
    if (synced < 0) return fail_path_errno("cannot sync prepared data volume", DisksDir, synced);
    return 0;
}

static int data_disk_is_apfs(void) {
    long disk = sys_call4(SYS_openat, AT_FDCWD, (long)DataDiskPath,
                          O_RDONLY | O_CLOEXEC, 0);
    if (disk < 0) return 0;
    long end = sys_call3(SYS_lseek, disk, 0, SEEK_END);
    u8 magic[4];
    int valid = (u64)end == COMPACT_DISK_BYTES &&
                read_at((int)disk, magic, 4, 32) == 0 &&
                magic[0] == 'N' && magic[1] == 'X' &&
                magic[2] == 'S' && magic[3] == 'B';
    (void)sys_call(SYS_close, disk);
    return valid;
}

static int prepared_marker_valid(void) {
    if (!prepared_root_complete()) return 0;
    long marker = sys_call4(SYS_openat, AT_FDCWD, (long)PreparedMarker,
                            O_RDONLY | O_CLOEXEC, 0);
    if (marker < 0) return 0;
    u8 content[DEVICE_KEY_BYTES];
    u8 extra;
    int valid = read_exact((int)marker, content, DEVICE_KEY_BYTES) == 0 &&
                bytes_equal(content, PreparedMarkerContent, DEVICE_KEY_BYTES) &&
                sys_call3(SYS_read, marker, (long)&extra, 1) == 0;
    (void)sys_call(SYS_close, marker);
    if (!valid) return 0;
    long launchd = sys_call4(SYS_openat, AT_FDCWD, (long)LaunchdPath,
                             O_RDONLY | O_CLOEXEC, 0);
    if (launchd < 0) return 0;
    (void)sys_call(SYS_close, launchd);
    return data_disk_is_apfs();
}

static int write_prepared_marker(void) {
    if (prepared_marker_valid()) return 0;
    (void)sys_call3(SYS_unlinkat, AT_FDCWD, (long)PreparedTemp, 0);
    long file = sys_call4(SYS_openat, AT_FDCWD, (long)PreparedTemp,
                          O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC, 0644);
    if (file < 0) {
        (void)fail("cannot create prepared marker temporary file");
        return -1;
    }
    int failed = 0;
    if (write_all((int)file, PreparedMarkerContent, DEVICE_KEY_BYTES) != 0) {
        (void)fail("cannot write prepared marker temporary file");
        failed = 1;
    }
    long synced;
    do {
        synced = sys_call(SYS_fsync, file);
    } while (synced == -EINTR);
    if (synced < 0) {
        (void)fail("cannot sync prepared marker temporary file");
        failed = 1;
    }
    if (sys_call(SYS_close, file) < 0) {
        (void)fail("cannot close prepared marker temporary file");
        failed = 1;
    }
    if (!failed) {
        long renamed;
        do {
            renamed = sys_call4(SYS_renameat, AT_FDCWD,
                                (long)PreparedTemp, AT_FDCWD,
                                (long)PreparedMarker);
        } while (renamed == -EINTR);
        if (renamed < 0) {
            (void)fail("cannot rename prepared marker");
            failed = 1;
        }
    }
    if (failed) {
        (void)sys_call3(SYS_unlinkat, AT_FDCWD, (long)PreparedTemp, 0);
        return -1;
    }
    long directory = sys_call4(SYS_openat, AT_FDCWD, (long)PreparedDir,
                               O_RDONLY | O_DIRECTORY | O_CLOEXEC, 0);
    if (directory < 0) {
        warn("cannot open prepared marker directory; verifying marker");
    } else {
        do {
            synced = sys_call(SYS_fsync, directory);
        } while (synced == -EINTR);
        if (synced < 0)
            warn("prepared marker directory fsync failed; verifying marker");
        (void)sys_call(SYS_close, directory);
    }
    if (!prepared_marker_valid()) {
        (void)fail("prepared marker verification failed");
        return -1;
    }
    return 0;
}

static int cleanup_upload(void) {
    int failed = 0;
    for (unsigned index = 0; index < 3; ++index) {
        long result = sys_call3(SYS_unlinkat, AT_FDCWD,
                                (long)UploadPaths[index], 0);
        if (result < 0 && result != -ENOENT) failed = 1;
    }
    for (unsigned index = 0; index < 2; ++index) {
        long result = sys_call3(SYS_unlinkat, AT_FDCWD,
                                (long)UploadKeyPaths[index], 0);
        if (result < 0 && result != -ENOENT) failed = 1;
    }
    long directory = sys_call3(SYS_unlinkat, AT_FDCWD, (long)UploadDir,
                               AT_REMOVEDIR);
    if (directory < 0 && directory != -ENOENT) failed = 1;
    return failed ? -1 : 0;
}

static int prepare_directory_with_cleanup(void) {
    if (cleanup_upload() != 0) return -1;
    long result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)UploadDir, 0700);
    return result == 0 ? 0 : -1;
}

static int listen_for_upload(void) {
    if (prepare_directory_with_cleanup() != 0) return -1;
    long listener = sys_call3(SYS_socket, AF_VSOCK,
                              SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (listener < 0) return -1;
    u8 address[16] = {0};
    put_u16(address, AF_VSOCK);
    put_u32(address + 4, 27043);
    put_u32(address + 8, VMADDR_CID_ANY);
    if (sys_call3(SYS_bind, listener, (long)address, 16) < 0 ||
        sys_call2(SYS_listen, listener, 8) < 0) {
        (void)sys_call(SYS_close, listener);
        return -1;
    }
    long connection = sys_call3(SYS_accept, listener, 0, 0);
    (void)sys_call(SYS_close, listener);
    return connection >= 0 ? (int)connection : -1;
}

static int report_prepared_invalid(void) {
    (void)fail("prepared data volume state is invalid");
    long listener = sys_call3(SYS_socket, AF_VSOCK,
                              SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (listener < 0) return 13;
    u8 address[16] = {0};
    put_u16(address, AF_VSOCK);
    put_u32(address + 4, 27043);
    put_u32(address + 8, VMADDR_CID_ANY);
    if (sys_call3(SYS_bind, listener, (long)address, 16) < 0 ||
        sys_call2(SYS_listen, listener, 8) < 0) {
        (void)sys_call(SYS_close, listener);
        return 13;
    }
    for (unsigned attempt = 0; attempt < 400; ++attempt) {
        long connection = sys_call4(SYS_accept4, listener, 0, 0,
                                    SOCK_NONBLOCK | SOCK_CLOEXEC);
        if (connection >= 0) {
            (void)send_completion((int)connection, 13);
            (void)sys_call(SYS_close, connection);
            break;
        }
        if (connection != -EAGAIN && connection != -EINTR) break;
        (void)sleep_milliseconds(25);
    }
    (void)sys_call(SYS_close, listener);
    return 13;
}

static int validate_upload_header(int connection, unsigned index,
                                  u64 *payload_size,
                                  u8 transfer_digest[48]) {
    u8 header[PROTOCOL_HEADER];
    if (read_exact(connection, header, PROTOCOL_HEADER) != 0) return 8;
    if (!bytes_equal(header, (const u8 *)UploadMagic, 8) ||
        load_u32(header + 8) != 1 ||
        load_u32(header + 12) != PROTOCOL_HEADER ||
        load_u32(header + 20) != 0 ||
        load_u32(header + 28) != 0 ||
        load_u64(header + 88) != 0) return 1;
    if (load_u32(header + 16) != index) return 2;
    if (load_u32(header + 24) != UploadNameLengths[index]) return 3;
    u8 name[PROTOCOL_NAME_MAX];
    u32 name_length = UploadNameLengths[index];
    if (read_exact(connection, name, name_length) != 0) return 8;
    if (!bytes_equal(name, (const u8 *)UploadNames[index], name_length))
        return 3;
    if (load_u64(header + 32) != UploadPayloadSizes[index]) return 4;
    u8 supplied_digest[48];
    memcpy(supplied_digest, header + 40, 48);
    if (UploadTransferUsesManifest[index]) {
        if (!bytes_equal(supplied_digest, UploadManifestDigests[index], 48))
            return 5;
    } else if (bytes_zero(supplied_digest, 48) ||
               bytes_equal(supplied_digest, UploadManifestDigests[index], 48)) {
        return 5;
    }
    memcpy(transfer_digest, supplied_digest, 48);
    *payload_size = load_u64(header + 32);
    return 0;
}

static int receive_member(int connection, unsigned index) {
    u64 payload_size = 0;
    u8 transfer_digest[48];
    int status = validate_upload_header(connection, index,
                                        &payload_size, transfer_digest);
    if (status) {
        (void)fail("upload header validation failed");
        return status;
    }
    long output = sys_call4(SYS_openat, AT_FDCWD, (long)UploadPaths[index],
                            O_WRONLY | O_CREAT | O_TRUNC | O_CLOEXEC, 0600);
    if (output < 0) {
        (void)fail("cannot open upload staging file");
        return 7;
    }
    struct Sha384State state;
    sha384_init(&state);
    u64 remaining = payload_size;
    while (remaining) {
        u64 wanted = remaining;
        if (wanted > UPLOAD_BUFFER) wanted = UPLOAD_BUFFER;
        long received = sys_call3(SYS_read, connection,
                                  (long)Buffer, wanted);
        if (received == -EINTR) continue;
        if (received <= 0) {
            (void)fail("upload vsock stream ended early");
            (void)sys_call(SYS_close, output);
            (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                            (long)UploadPaths[index], 0);
            return 8;
        }
        sha384_update(&state, Buffer, (u64)received);
        if (write_all((int)output, Buffer, (u64)received) != 0) {
            (void)fail("cannot write upload staging file");
            (void)sys_call(SYS_close, output);
            (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                            (long)UploadPaths[index], 0);
            return 7;
        }
        remaining -= (u64)received;
    }
    if (sys_call(SYS_fdatasync, output) < 0 ||
        sys_call(SYS_close, output) < 0) {
        (void)fail("cannot sync upload staging file");
        (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                        (long)UploadPaths[index], 0);
        return 7;
    }
    u8 actual[48];
    sha384_final(&state, actual);
    if (!bytes_equal(actual, transfer_digest, 48)) {
        (void)fail("upload payload SHA-384 mismatch");
        (void)sys_call3(SYS_unlinkat, AT_FDCWD,
                        (long)UploadPaths[index], 0);
        return 6;
    }
    return 0;
}

static int run_fwprep(int mode) {
    int pipe_descriptors[2] __attribute__((aligned(8)));
    if (sys_call2(SYS_pipe2, (long)pipe_descriptors, O_CLOEXEC) < 0)
        return 9;
    long child = syscall6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
    if (child < 0) {
        (void)sys_call(SYS_close, pipe_descriptors[0]);
        (void)sys_call(SYS_close, pipe_descriptors[1]);
        return 9;
    }
    if (child == 0) {
        if (ActiveConnection >= 0)
            (void)sys_call(SYS_close, ActiveConnection);
        (void)sys_call(SYS_close, pipe_descriptors[0]);
        char *arguments[11];
        if (mode == 1 || mode == 2) {
            arguments[0] = (char *)FwprepPath;
            arguments[1] = (char *)ArgInstall;
            arguments[2] = (char *)ArgFirmware;
            arguments[3] = (char *)UploadDir;
            arguments[4] = (char *)ArgRoot;
            arguments[5] = (char *)(mode == 2 ? RepairRoot : IosRoot);
            arguments[6] = (char *)ArgIkernel;
            arguments[7] = (char *)IkernelPath;
            arguments[8] = (char *)ArgDevice;
            arguments[9] = (char *)FwprepDeviceKey;
            arguments[10] = 0;
        } else if (mode == 3) {
            arguments[0] = (char *)FwprepPath;
            arguments[1] = (char *)ArgRepairCache;
            arguments[2] = (char *)ArgRoot;
            arguments[3] = (char *)IosRoot;
            arguments[4] = (char *)ArgStaged;
            arguments[5] = (char *)RepairRoot;
            arguments[6] = 0;
        } else {
            arguments[0] = (char *)FwprepPath;
            arguments[1] = (char *)ArgData;
            arguments[2] = (char *)ArgRoot;
            arguments[3] = (char *)IosRoot;
            arguments[4] = (char *)ArgIkernel;
            arguments[5] = (char *)IkernelPath;
            arguments[6] = 0;
        }
        char *environment[] = {
            (char *)EnvPath, (char *)EnvHome, (char *)EnvTerm,
            (char *)EnvTmp, 0
        };
        long exec_result = sys_call3(SYS_execve, (long)FwprepPath,
                                     (long)arguments,
                                     (long)environment);
        int error_number = exec_result < 0 ? -(int)exec_result : 1;
        if (error_number <= 0) error_number = 1;
        (void)write_all(pipe_descriptors[1],
                        &error_number, sizeof(error_number));
        (void)sys_call(SYS_close, pipe_descriptors[1]);
        (void)sys_call(SYS_exit, 127);
        for (;;) { }
    }
    (void)sys_call(SYS_close, pipe_descriptors[1]);
    int exec_error = 0;
    u8 report[sizeof(int)];
    long reported;
    do {
        reported = sys_call3(SYS_read, pipe_descriptors[0],
                             (long)report, sizeof(report));
    } while (reported == -EINTR);
    if (reported == (long)sizeof(report)) {
        exec_error = (int)load_u32(report);
        if (!exec_error) exec_error = 1;
    }
    (void)sys_call(SYS_close, pipe_descriptors[0]);
    int wait_status = 0;
    long waited;
    do {
        waited = sys_call4(SYS_wait4, child, (long)&wait_status, 0, 0);
    } while (waited == -EINTR);
    if (reported < 0 || exec_error || waited != child) return 9;
    return wait_status == 0 ? 0 : 10;
}

static int empty_gpu_mount_point(void) {
    if (ensure_directory("/disks/ios-root/System") != 0 ||
        ensure_directory("/disks/ios-root/System/Library") != 0 ||
        ensure_directory(GpuExtensions) != 0 || ensure_directory(GpuMountPoint) != 0)
        return 0;
    long directory = sys_call4(SYS_openat, AT_FDCWD, (long)GpuMountPoint,
                               O_RDONLY | O_DIRECTORY | O_NOFOLLOW | O_CLOEXEC, 0);
    if (directory < 0) return 0;
    u8 entries[256];
    int empty = 1;
    for (;;) {
        long count = sys_call3(SYS_getdents64, directory, (long)entries, sizeof(entries));
        if (count == -EINTR) continue;
        if (count == 0) break;
        if (count < 0) { empty = 0; break; }
        for (long offset = 0; offset < count;) {
            if (count - offset < 24) { empty = 0; break; }
            u16 length = load_u16(entries + offset + 16);
            const u8 *name = entries + offset + 19;
            if (length < 24 || length > count - offset || name[0] != '.' ||
                (name[1] != 0 && (name[1] != '.' || name[2] != 0))) {
                empty = 0;
                break;
            }
            offset += length;
        }
        if (!empty) break;
    }
    (void)sys_call(SYS_close, directory);
    return empty;
}

static int gpu_host_is_listening(void) {
    struct { u16 family; char path[sizeof(GpuSocket) - 1]; } address = {AF_UNIX, {0}};
    memcpy(address.path + 1, GpuSocket + 1, sizeof(GpuSocket) - 2);
    long socket = sys_call3(SYS_socket, AF_UNIX,
                            SOCK_SEQPACKET | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (socket < 0) return 0;
    long result = sys_call3(SYS_connect, socket, (long)&address,
                            sizeof(address.family) + sizeof(address.path));
    (void)sys_call(SYS_close, socket);
    return result == 0;
}

static int start_gpu_host(void) {
    long executable = sys_call4(SYS_openat, AT_FDCWD, (long)GpuHostPath,
                                 O_RDONLY | O_NOFOLLOW | O_CLOEXEC, 0);
    if (executable < 0) return 0;
    (void)sys_call(SYS_close, executable);
    long child = syscall6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
    if (child < 0) { warn("vGPU: could not start gpu-host; using CPU"); return 0; }
    if (child == 0) {
        char *const arguments[] = {
            (char *)GpuHostPath, (char *)"-v", (char *)"--no-frame-hint", (char *)"--surface-ram",
            (char *)"128", (char *)GpuSocket, 0
        };
        char *const environment[] = {
            (char *)GpuCompilePath, (char *)EnvHome, (char *)EnvTmp,
            (char *)GpuLibraryPath, (char *)GpuDriver, (char *)GpuCacheHome, 0
        };
        (void)sys_call3(SYS_execve, (long)GpuHostPath, (long)arguments, (long)environment);
        (void)sys_call(SYS_exit, 127);
        for (;;) { }
    }
    for (unsigned attempt = 0; attempt < 100; ++attempt) {
        long waited = sys_call4(SYS_wait4, child, 0, WNOHANG, 0);
        if (waited == -EINTR) continue;
        if (waited != 0) {
            warn("vGPU: gpu-host exited before attach; using CPU");
            return 0;
        }
        if (gpu_host_is_listening()) {
            if (empty_gpu_mount_point() &&
                mount_filesystem(GpuBundlePath, GpuMountPoint, 0, MS_BIND, 0) == 0) {
                warn("vGPU: gpu-host listening; requesting Metal for SBRendererService only");
                return 1;
            }
            break;
        }
        (void)sleep_milliseconds(100);
    }
    (void)sys_call2(SYS_kill, child, SIGKILL);
    (void)sys_call4(SYS_wait4, child, 0, WNOHANG, 0);
    warn("vGPU: host or bundle not ready; using CPU");
    return 0;
}

static int exec_ikernel(void) {
    int gpu_ready = start_gpu_host();
    char *arguments[14] = {
        (char *)IkernelPath, (char *)ArgIkernelRoot, (char *)IosRoot,
        (char *)ArgPanelPort, (char *)ZeroPort,
        (char *)ArgVsockPort, (char *)VsockPort
    };
    unsigned argument_count = 7;
    if (gpu_ready) {
        arguments[argument_count++] = (char *)"--gpu";
        arguments[argument_count++] = (char *)GpuSocket;
        arguments[argument_count++] = (char *)"--gpu-optional";
        arguments[argument_count++] = (char *)"--gpu-only";
        arguments[argument_count++] = (char *)"SBRendererService";
    }
    arguments[argument_count++] = (char *)ArgLaunchd;
    arguments[argument_count] = 0;
    char *const environment[] = {
        (char *)EnvPath, (char *)EnvHome, (char *)EnvTerm,
        (char *)EnvTmp, 0
    };
    (void)sys_call3(SYS_execve, (long)IkernelPath,
                    (long)arguments, (long)environment);
    return fail("exec ikernel failed");
}

static int classify_partition(int *fresh) {
    long device = sys_call4(SYS_openat, AT_FDCWD, (long)DataDevice,
                            O_RDWR | O_CLOEXEC, 0);
    if (device < 0) return -1;
    if (marker_matches((int)device)) {
        (void)sys_call(SYS_close, device);
        if (restore_data_seed() != 0) return -1;
        *fresh = 1;
        return 0;
    }
    int formatted = ext4_layout_matches((int)device);
    (void)sys_call(SYS_close, device);
    if (!formatted) return -1;
    *fresh = 0;
    return 0;
}

int kernarium_init_main(void) {
    if (mount_devtmpfs() != 0) {
        (void)fail("cannot mount devtmpfs");
        return 8;
    }
    (void)ensure_directory(ProcDir);
    if (mount_filesystem(ProcSource, ProcDir, ProcType,
                         MS_NOSUID | MS_NODEV, 0) != 0) {
        (void)fail("cannot mount proc");
        return 8;
    }
    (void)ensure_directory(SysDir);
    if (mount_filesystem(SysfsSource, SysDir, SysfsType,
                         MS_NOSUID | MS_NODEV, 0) != 0) {
        (void)fail("cannot mount sysfs");
        return 8;
    }
    (void)ensure_directory(DisksDir);
    int fresh = 0;
    if (classify_partition(&fresh) != 0) {
        (void)fail("data partition is neither framework-marked nor ext4");
        return 13;
    }
    if (mount_filesystem(DataDevice, DisksDir, Ext4Type,
                         MS_NOSUID | MS_NODEV | MS_NOATIME, 0) != 0) {
        (void)fail("cannot mount the ext4 data partition");
        return 13;
    }
    if (prepare_data_volume() != 0) {
        (void)fail("cannot prepare the persistent data volume");
        if (fresh) return 13;
        return report_prepared_invalid();
    }
    int recover_marker = 0;
    int resume_prepared = 0;
    int repair_cache = 0;
    if (!fresh) {
        if (prepared_marker_valid()) {
            resume_prepared = 1;
        } else if (prepared_root_complete()) {
            recover_marker = 1;
            resume_prepared = 1;
        } else {
            (void)fail("incomplete prepared root; accepting a replacement upload");
        }
    }
    if (resume_prepared) {
        if (verify_prepared_cache() != 0) {
            repair_cache = 1;
        } else {
            int status = run_fwprep(0);
            if (status) {
                (void)fail(recover_marker
                           ? "legacy prepared root data recovery failed"
                           : "prepared fwprep data failed");
                return status;
            }
            if (recover_marker) {
                if (!data_disk_is_apfs() || !prepared_root_complete()) {
                    return report_prepared_invalid();
                }
                if (sync_prepared_data() != 0) return report_prepared_invalid();
                if (write_prepared_marker() != 0)
                    warn("continuing without a durable prepared marker");
            }
            return exec_ikernel();
        }
    }
    long connection = listen_for_upload();
    if (connection < 0) {
        (void)fail("cannot accept firmware on vsock 27043");
        return 8;
    }
    ActiveConnection = (int)connection;
    for (unsigned index = 0; index < 3; ++index) {
        int status = receive_member((int)connection, index);
        if (status) {
            (void)fail(UploadNames[index]);
            (void)fail(status <= 13 ? UploadFailureReasons[status]
                                    : "unknown firmware upload failure");
            (void)cleanup_upload();
            return complete_failure((int)connection, status,
                                    "firmware upload verification failed");
        }
    }
    if (install_fcs_keys() != 0) {
        (void)fail("cannot install offline FCS key cache");
        (void)cleanup_upload();
        return complete_failure((int)connection, 7,
                                "offline FCS key cache installation failed");
    }
    int status = run_fwprep(repair_cache ? 2 : 1);
    if (status) {
        (void)cleanup_upload();
        return complete_failure((int)connection, status,
                                "fwprep install failed");
    }
    if (!data_disk_is_apfs() || !prepared_root_complete() ||
        verify_cache_directory(repair_cache ? RepairCacheDir : CacheDir) != 0) {
        return complete_failure((int)connection, 12,
                                "fwprep prepared evidence is incomplete");
    }
    if (repair_cache && run_fwprep(3) != 0) {
        return complete_failure((int)connection, 12,
                                "iOS cache replacement failed; existing user data was kept");
    }
    if (verify_prepared_cache() != 0) {
        return complete_failure((int)connection, 12,
                                "iOS cache replacement did not verify; existing user data was kept");
    }
    if (repair_cache) {
        int dataStatus = run_fwprep(0);
        if (dataStatus) {
            return complete_failure((int)connection, dataStatus,
                                    "prepared data refresh after cache repair failed");
        }
    }
    if (sync_prepared_data() != 0) {
        return complete_failure((int)connection, 12,
                                "cannot make the prepared firmware durable");
    }
    if (cleanup_upload() != 0) {
        return complete_failure((int)connection, 11,
                                "cannot clean firmware upload staging");
    }
    if (write_prepared_marker() != 0)
        warn("continuing without a durable prepared marker");
    if (send_completion((int)connection, 0) != 0) {
        (void)fail("cannot report the final preparation status");
    }
    (void)sys_call(SYS_close, connection);
    ActiveConnection = -1;
    return exec_ikernel();
}
"""


def _replace_c_section(source: str, start: str, end: str, replacement: str) -> str:
    if source.count(start) != 1 or source.count(end) != 1:
        raise RuntimeError(f"compact init source markers are not unique: {start!r}, {end!r}")
    begin = source.index(start)
    finish = source.index(end, begin)
    return source[:begin] + replacement + source[finish:]


def _build_idroidmony_init_source() -> str:
    source = COMPACT_INIT_SOURCE
    source = source.replace(
        "#define SYS_wait4        260\n",
        "#define SYS_ppoll        73\n"
        "#define SYS_sendto       206\n"
        "#define SYS_wait4        260\n",
        1,
    )
    source = source.replace(
        "#define WNOHANG          1\n",
        "#define WNOHANG          1\n"
        "#define POLLIN           0x001\n"
        "#define POLLOUT          0x004\n"
        "#define POLLERR          0x008\n"
        "#define POLLHUP          0x010\n"
        "#define EINPROGRESS      115\n"
        "#define ETIMEDOUT        110\n"
        "#define ECONNREFUSED     111\n"
        "#define MSG_DONTWAIT     0x0040\n"
        "#define MSG_NOSIGNAL     0x4000\n",
        1,
    )
    source = source.replace(
        "#define COMPACT_PARTITION_BYTES 51538542080ULL\n",
        "#define COMPACT_PARTITION_BYTES 51538542080ULL\n"
        "#define COMPACT_RAW_DISK_BYTES 51539607552ULL\n",
        1,
    )
    source = source.replace(
        'static const char DataDevice[] = "/dev/ubdb1";\n',
        'static const char DataDevice[] = "/dev/vdb1";\n'
        'static const char RawDataDevice[] = "/dev/vdb";\n'
        'static const char *ActiveDataDevice = DataDevice;\n',
        1,
    )
    source = source.replace(
        'static const char ArgVsockPort[] = "--panel-vsock-port";\n',
        'static const char ArgVsockPort[] = "--panel-vsock-port";\n'
        'static const char ArgPanelSocket[] = "--panel-socket";\n'
        'static const char PanelSocket[] = "/run/panel.sock";\n'
        'static const char ArgBatterySocket[] = "--battery-socket";\n'
        'static const char BatterySocket[] = "/run/battery.sock";\n',
        1,
    )
    source = source.replace(
        'static const char SysfsSource[] = "sysfs";\n',
        'static const char SysfsSource[] = "sysfs";\n'
        'static const char TmpfsSource[] = "tmpfs";\n'
        'static const char TmpfsType[] = "tmpfs";\n'
        'static const char RunDir[] = "/run";\n',
        1,
    )

    restore_start = "static int restore_data_seed(void) {"
    restore_end = "static int prepare_data_volume(void) {"
    restore_begin = source.index(restore_start)
    restore_finish = source.index(restore_end, restore_begin)
    restore_block = source[restore_begin:restore_finish].replace(
        "(long)DataDevice", "(long)ActiveDataDevice"
    )
    source = source[:restore_begin] + restore_block + source[restore_finish:]

    console_helpers = r'''static unsigned append_text(char *output, unsigned used,
                            unsigned capacity, const char *text) {
    while (*text && used + 1 < capacity) output[used++] = *text++;
    output[used] = 0;
    return used;
}
static unsigned append_digit(char *output, unsigned used,
                             unsigned capacity, unsigned value) {
    if (value > 9 || used + 1 >= capacity) return used;
    output[used++] = (char)('0' + value);
    output[used] = 0;
    return used;
}
static int console_name_matches(const char *wanted, const char *path) {
    long file = sys_call4(SYS_openat, AT_FDCWD, (long)path,
                          O_RDONLY | O_CLOEXEC, 0);
    if (file < 0) return 0;
    u8 name[64];
    long count = sys_call3(SYS_read, file, (long)name, sizeof(name) - 1);
    (void)sys_call(SYS_close, file);
    if (count <= 0) return 0;
    while (count > 0 &&
           (name[count - 1] == '\n' || name[count - 1] == '\r' ||
            name[count - 1] == ' ' || name[count - 1] == '\t'))
        --count;
    return (unsigned long)count == text_length(wanted) &&
           bytes_equal(name, (const u8 *)wanted, (u32)count);
}
static int resolve_named_console(const char *wanted, const char *fallback,
                                 char *output, unsigned capacity) {
    for (unsigned device = 0; device < 8; ++device) {
        for (unsigned port = 1; port < 9; ++port) {
            char sysfs[96] = {0};
            char device_path[64] = {0};
            unsigned used = 0;
            used = append_text(sysfs, used, sizeof(sysfs),
                               "/sys/class/virtio-ports/vport");
            used = append_digit(sysfs, used, sizeof(sysfs), device);
            used = append_text(sysfs, used, sizeof(sysfs), "p");
            used = append_digit(sysfs, used, sizeof(sysfs), port);
            (void)append_text(sysfs, used, sizeof(sysfs), "/name");
            used = 0;
            used = append_text(device_path, used, sizeof(device_path),
                               "/dev/vport");
            used = append_digit(device_path, used, sizeof(device_path), device);
            used = append_text(device_path, used, sizeof(device_path), "p");
            (void)append_digit(device_path, used, sizeof(device_path), port);
            if (console_name_matches(wanted, sysfs)) {
                unsigned length = (unsigned)text_length(device_path);
                if (length + 1 > capacity) return 0;
                memcpy(output, device_path, length + 1);
                return 1;
            }
        }
    }
    unsigned length = (unsigned)text_length(fallback);
    if (length + 1 > capacity) return 0;
    memcpy(output, fallback, length + 1);
    return 1;
}
static long open_named_console(const char *wanted, const char *fallback) {
    char path[96] = {0};
    if (!resolve_named_console(wanted, fallback, path, sizeof(path))) return -1;
    return sys_call4(SYS_openat, AT_FDCWD, (long)path,
                     O_RDWR | O_CLOEXEC, 0);
}
static int listen_for_upload(void) {
    if (prepare_directory_with_cleanup() != 0) return -1;
    return (int)open_named_console("moe.n4tsu.droidmony.snd", "/dev/vport0p2");
}
'''
    source = _replace_c_section(
        source,
        "static int listen_for_upload(void) {",
        "static int report_prepared_invalid(void) {",
        console_helpers,
    )

    provisioning_helpers = r'''#define SYS_fcntl 25
#define SYS_clock_gettime 113
#define F_GETFL 3
#define F_SETFL 4
#define CLOCK_MONOTONIC 1

static u64 provisioning_milliseconds(void) {
    u64 clock[2] = {0, 0};
    if (sys_call2(SYS_clock_gettime, CLOCK_MONOTONIC, (long)clock) != 0)
        return 0;
    return clock[0] * 1000 + clock[1] / 1000000;
}

static int await_provisioning_action(int connection, u32 state) {
    long flags = sys_call3(SYS_fcntl, connection, F_GETFL, 0);
    if (flags < 0 || sys_call3(SYS_fcntl, connection, F_SETFL,
                               flags | O_NONBLOCK) != 0) return -1;
    u8 ready[16] = {'K', 'F', 'R', 'E', 'A', 'D', 'Y', '1'};
    put_u32(ready + 8, state);
    put_u32(ready + 12, 0);
    if (write_all(connection, ready, sizeof(ready)) != 0) return -1;
    const u64 started = provisioning_milliseconds();
    u8 acknowledgement[16];
    u64 received = 0;
    for (;;) {
        long count = sys_call3(SYS_read, connection,
                               (long)(acknowledgement + received),
                               sizeof(acknowledgement) - received);
        if (count == -EINTR) continue;
        if (count > 0) {
            received += (u64)count;
            if (received == sizeof(acknowledgement)) break;
            continue;
        }
        if (count != -EAGAIN || !started) {
            (void)sys_call2(SYS_shutdown, connection, SHUT_RDWR);
            return -1;
        }
        const u64 now = provisioning_milliseconds();
        if (!now || now < started || now - started >= 30000) {
            (void)sys_call2(SYS_shutdown, connection, SHUT_RDWR);
            return -1;
        }
        (void)sleep_milliseconds(10);
    }
    if (!bytes_equal(acknowledgement, (const u8 *)"KFACT001", 8) ||
        load_u32(acknowledgement + 8) != state ||
        load_u32(acknowledgement + 12) != 0 ||
        sys_call3(SYS_fcntl, connection, F_SETFL, flags) != 0) {
        (void)sys_call2(SYS_shutdown, connection, SHUT_RDWR);
        return -1;
    }
    return 0;
}

'''
    source = source.replace(
        "static int run_fwprep(int mode) {",
        provisioning_helpers + "static int run_fwprep(int mode) {",
        1,
    )
    source = source.replace(
        "            return exec_ikernel();\n",
        "            long console = open_named_console(\n"
        '                "moe.n4tsu.droidmony.snd", "/dev/vport0p2");\n'
        "            if (console < 0 || await_provisioning_action(\n"
        "                    (int)console, 2) != 0) {\n"
        '                if (console >= 0) (void)sys_call(SYS_close, console);\n'
        '                (void)fail("host provisioning handshake failed for prepared guest");\n'
        "                return 8;\n"
        "            }\n"
        "            (void)sys_call(SYS_close, console);\n"
        "            return exec_ikernel();\n",
        1,
    )
    source = source.replace(
        "    ActiveConnection = (int)connection;\n",
        "    if (await_provisioning_action((int)connection,\n"
        "                                   resume_prepared ? 1 : 0) != 0) {\n"
        '        (void)fail("host provisioning handshake failed before firmware upload");\n'
        "        (void)sys_call2(SYS_shutdown, connection, SHUT_RDWR);\n"
        "        (void)sys_call(SYS_close, connection);\n"
        "        return 8;\n"
        "    }\n"
        "    ActiveConnection = (int)connection;\n",
        1,
    )

    invalid_report = r'''static int write_completion_record(int connection, u32 status) {
    u8 completion[16];
    for (unsigned index = 0; index < 8; ++index)
        completion[index] = (u8)CompletionMagic[index];
    put_u32(completion + 8, status);
    put_u32(completion + 12, 0);
    return write_all(connection, completion, 16);
}

static int report_prepared_invalid(void) {
    (void)fail("prepared data volume state is invalid");
    for (unsigned attempt = 0; attempt < 600; ++attempt) {
        int connection = (int)open_named_console(
            "moe.n4tsu.droidmony.snd", "/dev/vport0p2");
        if (connection >= 0) {
            (void)write_completion_record(connection, 13);
            (void)sys_call(SYS_close, connection);
        }
        (void)sleep_milliseconds(100);
    }
    return 13;
}

'''
    source = _replace_c_section(
        source,
        "static int report_prepared_invalid(void) {",
        "static int validate_upload_header(",
        invalid_report,
    )

    relay = r'''struct PollDescriptor {
    int descriptor;
    short events;
    short revents;
};

static int child_waited_nonblocking(long child, int *wait_status) {
    long waited;
    do {
        waited = sys_call4(SYS_wait4, child, (long)wait_status, WNOHANG, 0);
    } while (waited == -EINTR);
    return waited == child;
}

static int child_status_code(int wait_status) {
    if ((wait_status & 0x7f) == 0) return (wait_status >> 8) & 0xff;
    return 1;
}

static int write_socket_nosignal(int descriptor, const void *source, u64 count) {
    const u8 *input = source;
    while (count) {
        long written = syscall6(SYS_sendto, descriptor, (long)input, count,
                                MSG_NOSIGNAL, 0, 0);
        if (written == -EINTR) continue;
        if (written <= 0) return -1;
        input += (unsigned long)written;
        count -= (u64)written;
    }
    return 0;
}

static int write_socket_some_nosignal(int descriptor, const void *source,
                                      u64 count, u64 *written_out) {
    long written = syscall6(SYS_sendto, descriptor, (long)source, count,
                            MSG_NOSIGNAL | MSG_DONTWAIT, 0, 0);
    if (written == -EINTR || written == -EAGAIN) {
        *written_out = 0;
        return 0;
    }
    if (written <= 0) return -1;
    *written_out = (u64)written;
    return 0;
}

static int connect_panel_socket(void) {
    long socket = sys_call3(SYS_socket, AF_UNIX,
                            SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (socket < 0) return -1;
    struct {
        u16 family;
        char path[108];
    } address = {AF_UNIX, {0}};
    unsigned length = (unsigned)text_length(PanelSocket);
    memcpy(address.path, PanelSocket, length + 1);
    long connected = sys_call3(SYS_connect, socket, (long)&address,
                               sizeof(address.family) + length + 1);
    if (connected != 0) {
        (void)sys_call(SYS_close, socket);
        return -1;
    }
    return (int)socket;
}

static int connect_battery_socket(void) {
    long socket = sys_call3(SYS_socket, AF_UNIX,
                            SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (socket < 0) return -1;
    struct { u16 family; char path[108]; } address = {AF_UNIX, {0}};
    const unsigned length = (unsigned)text_length(BatterySocket);
    if (!length || length + 1 > sizeof(address.path)) {
        (void)sys_call(SYS_close, socket);
        return -1;
    }
    memcpy(address.path, BatterySocket, length + 1);
    long connected = sys_call3(SYS_connect, socket, (long)&address,
                               sizeof(address.family) + length + 1);
    if (connected == -EINPROGRESS || connected == -EAGAIN) {
        struct PollDescriptor event = {(int)socket, POLLOUT, 0};
        s64 timeout[2] = {2, 0};
        const long ready = sys_call5(SYS_ppoll, (long)&event, 1,
                                     (long)timeout, 0, 0);
        u8 socket_error[4] = {0};
        u8 socket_error_length[4] = {4, 0, 0, 0};
        if (ready <= 0 || sys_call5(SYS_getsockopt, socket, SOL_SOCKET,
                                    SO_ERROR, (long)socket_error,
                                    (long)socket_error_length) != 0)
            connected = -ETIMEDOUT;
        else
            connected = (long)load_u32(socket_error) == 0 ? 0 : -ECONNREFUSED;
    }
    if (connected != 0) {
        (void)sys_call(SYS_close, socket);
        return -1;
    }
    return (int)socket;
}

static int relay_battery_console(int console) {
    int socket = -1;
    u8 pending[4096];
    u64 pending_size = 0;
    for (;;) {
        if (socket < 0) {
            socket = connect_battery_socket();
            if (socket < 0) {
                (void)sleep_milliseconds(250);
                continue;
            }
        }
        struct PollDescriptor descriptors[2] = {
            {console, pending_size ? 0 : POLLIN, 0},
            {socket, pending_size ? POLLOUT : 0, 0},
        };
        s64 timeout[2] = {0, 100000000};
        const long ready = sys_call5(SYS_ppoll, (long)descriptors, 2,
                                     (long)timeout, 0, 0);
        if (ready == -EINTR || ready == 0) continue;
        if (ready < 0 || (descriptors[0].revents & (POLLERR | POLLHUP)) ||
            (descriptors[1].revents & (POLLERR | POLLHUP))) {
            if (socket >= 0) (void)sys_call(SYS_close, socket);
            socket = -1;
            pending_size = 0;
            if (descriptors[0].revents & (POLLERR | POLLHUP)) return -1;
            continue;
        }
        if (!pending_size && (descriptors[0].revents & POLLIN)) {
            const long count = sys_call3(SYS_read, console, (long)pending,
                                         sizeof(pending));
            if (count <= 0) return -1;
            pending_size = (u64)count;
        }
        if (pending_size && (descriptors[1].revents & POLLOUT)) {
            u64 written = 0;
            if (write_socket_some_nosignal(socket, pending, pending_size,
                                           &written) != 0) {
                (void)sys_call(SYS_close, socket);
                socket = -1;
                pending_size = 0;
                continue;
            }
            if (written == 0) continue;
            if (written < pending_size) {
                for (u64 index = written; index < pending_size; ++index)
                    pending[index - written] = pending[index];
            }
            pending_size -= written;
        }
    }
}

static int start_battery_bridge(void) {
    const int console = (int)open_named_console(
        "moe.n4tsu.droidmony.dev", "/dev/vport0p3");
    if (console < 0) return -1;
    const long child = syscall6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
    if (child < 0) {
        (void)sys_call(SYS_close, console);
        return -1;
    }
    if (child == 0) {
        const int status = relay_battery_console(console);
        (void)sys_call(SYS_close, console);
        (void)sys_call(SYS_exit, status == 0 ? 0 : 1);
        for (;;) { }
    }
    /* The relay child owns the console; do not keep a duplicate open in PID 1. */
    (void)sys_call(SYS_close, console);
    BatteryBridgeChild = child;
    return 1;
}

static void stop_battery_bridge(void) {
    if (BatteryBridgeChild < 0) return;
    (void)sys_call2(SYS_kill, BatteryBridgeChild, BatteryBridgeStopSignal);
    int wait_status = 0;
    long waited;
    do {
        waited = sys_call4(SYS_wait4, BatteryBridgeChild,
                           (long)&wait_status, 0, 0);
    } while (waited == -EINTR);
    BatteryBridgeChild = -1;
}

static int stop_panel_child(long child) {
    (void)sys_call2(SYS_kill, child, SIGKILL);
    int wait_status = 0;
    long waited;
    do {
        waited = sys_call4(SYS_wait4, child, (long)&wait_status, 0, 0);
    } while (waited == -EINTR);
    return waited == child ? child_status_code(wait_status) : 1;
}

static int relay_panel(int panel, long child) {
    int socket = -1;
    int wait_status = 0;
    for (unsigned attempt = 0; attempt < 600; ++attempt) {
        if (child_waited_nonblocking(child, &wait_status)) {
            (void)sys_call(SYS_close, panel);
            stop_battery_bridge();
            return child_status_code(wait_status);
        }
        socket = connect_panel_socket();
        if (socket >= 0) break;
        (void)sleep_milliseconds(100);
    }
    if (socket < 0) {
        (void)fail("ikernel panel socket did not become ready");
        stop_battery_bridge();
        return stop_panel_child(child);
    }
    struct PollDescriptor descriptors[2] = {
        {panel, POLLIN, 0}, {socket, POLLIN, 0}
    };
    for (;;) {
        descriptors[0].revents = 0;
        descriptors[1].revents = 0;
        s64 timeout[2] = {0, 100000000};
        long ready = sys_call5(SYS_ppoll, (long)descriptors, 2,
                               (long)timeout, 0, 0);
        if (ready == -EINTR) continue;
        if (ready < 0) break;
        if (descriptors[0].revents & POLLIN) {
            long count = sys_call3(SYS_read, panel, (long)Buffer,
                                   sizeof(Buffer));
            if (count <= 0 ||
                write_socket_nosignal(socket, Buffer, (u64)count) != 0) break;
        }
        if (descriptors[1].revents & POLLIN) {
            long count = sys_call3(SYS_read, socket, (long)Buffer,
                                   sizeof(Buffer));
            if (count <= 0 ||
                write_all(panel, Buffer, (u64)count) != 0) break;
        }
        if ((descriptors[0].revents |
             descriptors[1].revents) & (POLLERR | POLLHUP)) break;
        if (child_waited_nonblocking(child, &wait_status)) {
            (void)sys_call(SYS_close, socket);
            (void)sys_call(SYS_close, panel);
            stop_battery_bridge();
            return child_status_code(wait_status);
        }
    }
    (void)sys_call(SYS_close, socket);
    (void)sys_call(SYS_close, panel);
    stop_battery_bridge();
    return stop_panel_child(child);
}

static int exec_ikernel(void) {
    int gpu_ready = start_gpu_host();
    const int battery_console = start_battery_bridge();
    long child = syscall6(SYS_clone, SIGCHLD, 0, 0, 0, 0, 0);
    if (child < 0) {
        (void)fail("cannot start ikernel");
        stop_battery_bridge();
        return 1;
    }
    if (child == 0) {
        char *arguments[24] = {
            (char *)IkernelPath, (char *)ArgIkernelRoot, (char *)IosRoot,
            (char *)ArgPanelPort, (char *)ZeroPort,
            (char *)ArgPanelSocket, (char *)PanelSocket
        };
        unsigned argument_count = 7;
        if (battery_console >= 0) {
            arguments[argument_count++] = (char *)ArgBatterySocket;
            arguments[argument_count++] = (char *)BatterySocket;
        }
        if (gpu_ready) {
            arguments[argument_count++] = (char *)"--gpu";
            arguments[argument_count++] = (char *)GpuSocket;
            arguments[argument_count++] = (char *)"--gpu-optional";
            arguments[argument_count++] = (char *)"--gpu-only";
            arguments[argument_count++] = (char *)"SBRendererService";
        }
        arguments[argument_count++] = (char *)ArgLaunchd;
        arguments[argument_count] = 0;
        char *const environment[] = {
            (char *)EnvPath, (char *)EnvHome, (char *)EnvTerm,
            (char *)EnvTmp, 0
        };
        (void)sys_call3(SYS_execve, (long)IkernelPath,
                        (long)arguments, (long)environment);
        (void)fail("exec ikernel failed");
        (void)sys_call(SYS_exit, 127);
        for (;;) { }
    }
    int panel = (int)open_named_console(
        "moe.n4tsu.droidmony.ctl", "/dev/vport0p1");
    if (panel < 0) {
        (void)fail("cannot open the ctl virtio-console");
        stop_battery_bridge();
        return stop_panel_child(child);
    }
    return relay_panel(panel, child);
}

'''
    source = _replace_c_section(
        source,
        "static int exec_ikernel(void) {",
        "static int classify_partition(int *fresh) {",
        relay,
    )

    partition = r'''static int raw_disk_is_empty(int device) {
    long end = sys_call3(SYS_lseek, device, 0, SEEK_END);
    if (end < 0) return 0;
    u64 bytes = (u64)end;
    if (bytes != COMPACT_RAW_DISK_BYTES && bytes != COMPACT_DISK_BYTES)
        return 0;
    if (read_at(device, Buffer, SEED_BLOCK, 0) != 0 ||
        !bytes_zero(Buffer, SEED_BLOCK)) return 0;
    return read_at(device, Buffer, SEED_BLOCK,
                   bytes - SEED_BLOCK) == 0 &&
           bytes_zero(Buffer, SEED_BLOCK);
}

static int select_data_device(void) {
    static const char *const candidates[2] = {DataDevice, RawDataDevice};
    for (unsigned index = 0; index < 2; ++index) {
        long device = sys_call4(SYS_openat, AT_FDCWD,
                                (long)candidates[index],
                                O_RDWR | O_CLOEXEC, 0);
        if (device < 0) continue;
        int valid = marker_matches((int)device) ||
                    ext4_layout_matches((int)device) ||
                    (candidates[index] == RawDataDevice &&
                     raw_disk_is_empty((int)device));
        (void)sys_call(SYS_close, device);
        if (valid) {
            ActiveDataDevice = candidates[index];
            return 0;
        }
    }
    return -1;
}

static int classify_partition(int *fresh) {
    if (select_data_device() != 0) return -1;
    long device = sys_call4(SYS_openat, AT_FDCWD, (long)ActiveDataDevice,
                            O_RDWR | O_CLOEXEC, 0);
    if (device < 0) return -1;
    if (marker_matches((int)device)) {
        (void)sys_call(SYS_close, device);
        if (restore_data_seed() != 0) return -1;
        *fresh = 1;
        return 0;
    }
    int formatted = ext4_layout_matches((int)device);
    if (!formatted && ActiveDataDevice == RawDataDevice &&
        raw_disk_is_empty((int)device)) {
        (void)sys_call(SYS_close, device);
        if (restore_data_seed() != 0) return -1;
        *fresh = 1;
        return 0;
    }
    (void)sys_call(SYS_close, device);
    if (!formatted) return -1;
    *fresh = 0;
    return 0;
}

'''
    source = _replace_c_section(
        source,
        "static int classify_partition(int *fresh) {",
        "int kernarium_init_main(void) {",
        partition,
    )
    source = source.replace(
        "mount_filesystem(DataDevice, DisksDir, Ext4Type,",
        "mount_filesystem(ActiveDataDevice, DisksDir, Ext4Type,",
        1,
    )
    source = source.replace(
        '    (void)ensure_directory(SysDir);\n'
        '    if (mount_filesystem(SysfsSource, SysDir, SysfsType,\n'
        '                         MS_NOSUID | MS_NODEV, 0) != 0) {\n'
        '        (void)fail("cannot mount sysfs");\n'
        '        return 8;\n'
        '    }\n',
        '    (void)ensure_directory(SysDir);\n'
        '    if (mount_filesystem(SysfsSource, SysDir, SysfsType,\n'
        '                         MS_NOSUID | MS_NODEV, 0) != 0) {\n'
        '        (void)fail("cannot mount sysfs");\n'
        '        return 8;\n'
        '    }\n'
        '    (void)ensure_directory(RunDir);\n'
        '    if (mount_filesystem(TmpfsSource, RunDir, TmpfsType,\n'
        '                         MS_NOSUID | MS_NODEV, "mode=0755") != 0) {\n'
        '        (void)fail("cannot mount tmpfs /run");\n'
        '        return 8;\n'
        '    }\n',
        1,
    )
    source = source.replace(
        '"cannot accept firmware on vsock 27043"',
        '"cannot open firmware upload virtio-console snd"',
        1,
    )
    return source


IDROIDMONY_INIT_SOURCE = _build_idroidmony_init_source()

IDROIDMONY_INITRAMFS_INIT_SOURCE = r"""typedef unsigned char u8;
typedef long long s64;

void *memcpy(void *destination, const void *source, unsigned long count) {
    u8 *target = (u8 *)destination;
    const u8 *input = (const u8 *)source;
    for (unsigned long index = 0; index < count; ++index)
        target[index] = input[index];
    return destination;
}

#define SYS_mkdirat 34
#define SYS_mount   40
#define SYS_chdir   49
#define SYS_chroot  51
#define SYS_write   64
#define SYS_statx   291
#define SYS_exit    93
#define SYS_execve  221
#define AT_FDCWD    (-100)
#define AT_SYMLINK_NOFOLLOW 0x100
#define STATX_TYPE  0x00000001U
#define STATX_MODE  0x00000002U
#define S_IFMT      0170000
#define S_IFDIR     0040000
#define EEXIST      17
#define MS_RDONLY   1
#define MS_NOSUID   2
#define MS_NODEV    4
#define MS_NOATIME  1024

static const char DevDir[] = "/dev";
static const char NewRoot[] = "/newroot";
static const char NewRootDev[] = "/newroot/dev";
static const char RootSource[] = "/dev/vda";
static const char RootType[] = "erofs";
static const char DevTmpfsType[] = "devtmpfs";
static const char DevTmpfsSource[] = "devtmpfs";
static const char DevTmpfsData[] = "mode=0755";
static const char InitPath[] = "/sbin/init";
static const char EnvPath[] =
    "PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin";
static const char EnvHome[] = "HOME=/";

static inline long syscall6(long number, long a1, long a2, long a3,
                            long a4, long a5, long a6) {
    register long x0 __asm__("x0") = a1;
    register long x1 __asm__("x1") = a2;
    register long x2 __asm__("x2") = a3;
    register long x3 __asm__("x3") = a4;
    register long x4 __asm__("x4") = a5;
    register long x5 __asm__("x5") = a6;
    register long x8 __asm__("x8") = number;
    __asm__ volatile("svc #0"
                     : "+r"(x0)
                     : "r"(x8), "r"(x1), "r"(x2), "r"(x3), "r"(x4), "r"(x5)
                     : "memory");
    return x0;
}
static long sys_call(long number, long a1) {
    return syscall6(number, a1, 0, 0, 0, 0, 0);
}
static long sys_call3(long number, long a1, long a2, long a3) {
    return syscall6(number, a1, a2, a3, 0, 0, 0);
}
static long sys_call5(long number, long a1, long a2, long a3,
                      long a4, long a5) {
    return syscall6(number, a1, a2, a3, a4, a5, 0);
}
static void fail(const char *message) {
    unsigned long length = 0;
    while (message[length]) ++length;
    (void)sys_call3(SYS_write, 2, (long)message, length);
}
static unsigned short load_u16(const u8 *input) {
    return (unsigned short)(input[0] | ((unsigned short)input[1] << 8));
}
static int inspect_mode(const char *path, unsigned short *mode_out) {
    u8 metadata[256];
    long inspected = sys_call5(SYS_statx, AT_FDCWD, (long)path,
                               AT_SYMLINK_NOFOLLOW,
                               STATX_TYPE | STATX_MODE, (long)metadata);
    if (inspected != 0) return -1;
    *mode_out = load_u16(metadata + 28);
    return 0;
}
static int ensure_directory(const char *path) {
    unsigned short mode = 0;
    if (inspect_mode(path, &mode) == 0)
        return (mode & S_IFMT) == S_IFDIR ? 0 : -1;
    long result = sys_call3(SYS_mkdirat, AT_FDCWD, (long)path, 0755);
    if (result == 0) return 0;
    if (result != -EEXIST) return -1;
    if (inspect_mode(path, &mode) != 0) return -1;
    return (mode & S_IFMT) == S_IFDIR ? 0 : -1;
}
static int confirm_directory_mode(const char *path, unsigned short expected) {
    unsigned short mode = 0;
    if (inspect_mode(path, &mode) != 0) return -1;
    return (mode & S_IFMT) == S_IFDIR && (mode & 07777) == expected ? 0 : -1;
}

int kernarium_init_main(void) {
    if (ensure_directory(DevDir) != 0 ||
        sys_call5(SYS_mount, (long)DevTmpfsSource, (long)DevDir,
                  (long)DevTmpfsType, MS_NOSUID,
                  (long)DevTmpfsData) != 0 ||
        confirm_directory_mode(DevDir, 0755) != 0) {
        fail("idroidmony initramfs: cannot mount devtmpfs at /dev\n");
        return 1;
    }
    if (ensure_directory(NewRoot) != 0) {
        fail("idroidmony initramfs: cannot create /newroot\n");
        return 1;
    }
    long mounted = sys_call5(SYS_mount, (long)RootSource, (long)NewRoot,
                             (long)RootType, MS_RDONLY | MS_NOATIME, 0);
    if (mounted != 0) {
        fail("idroidmony initramfs: cannot mount EROFS rootfs from /dev/vda\n");
        return 1;
    }
    if (ensure_directory(NewRootDev) != 0 ||
        sys_call5(SYS_mount, (long)DevTmpfsSource, (long)NewRootDev,
                  (long)DevTmpfsType, MS_NOSUID,
                  (long)DevTmpfsData) != 0 ||
        confirm_directory_mode(NewRootDev, 0755) != 0) {
        fail("idroidmony initramfs: cannot mount devtmpfs at /newroot/dev\n");
        return 1;
    }
    if (sys_call(SYS_chroot, (long)NewRoot) != 0 ||
        sys_call(SYS_chdir, (long)"/") != 0) {
        fail("idroidmony initramfs: cannot enter EROFS rootfs\n");
        return 1;
    }
    char *const arguments[] = {(char *)InitPath, 0};
    char *const environment[] = {
        (char *)EnvPath, (char *)EnvHome, 0
    };
    (void)sys_call3(SYS_execve, (long)InitPath,
                    (long)arguments, (long)environment);
    fail("idroidmony initramfs: cannot exec /sbin/init\n");
    return 1;
}
"""


def _read_exact_bytes(stream: Any, count: int) -> bytes:
    output = bytearray()
    while len(output) < count:
        chunk = stream.read(count - len(output))
        if not chunk:
            raise PackageError("sparse seed ended unexpectedly")
        output.extend(chunk)
    return bytes(output)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(4 * MIB), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_static_aarch64_elf(data: bytes, *, label: str) -> dict[str, Any]:
    """Check enough ELF structure to safely stage a static Linux AArch64 file."""
    if len(data) < 64 or data[:4] != b"\x7fELF":
        raise PackageError(f"{label} is not an ELF file")
    if data[4] != 2 or data[5] != 1 or data[6] != 1:
        raise PackageError(f"{label} must be ELF64 little-endian version 1")
    elf_type = int.from_bytes(data[16:18], "little")
    machine = int.from_bytes(data[18:20], "little")
    if machine != 183 or elf_type not in (2, 3):
        raise PackageError(f"{label} must be an executable/shared-position-independent AArch64 ELF")
    program_offset = int.from_bytes(data[32:40], "little")
    program_entry_size = int.from_bytes(data[54:56], "little")
    program_count = int.from_bytes(data[56:58], "little")
    if program_entry_size < 56 or not 1 <= program_count <= 4096:
        raise PackageError(f"{label} has an invalid ELF64 program-header table")
    table_size = program_entry_size * program_count
    if program_offset > len(data) or table_size > len(data) - program_offset:
        raise PackageError(f"{label} program-header table is out of bounds")

    dynamic_ranges: list[tuple[int, int]] = []
    loadable = False
    for index in range(program_count):
        offset = program_offset + index * program_entry_size
        kind = int.from_bytes(data[offset:offset + 4], "little")
        if kind == 1:
            loadable = True
        if kind == 3:
            raise PackageError(f"{label} has PT_INTERP and depends on a guest dynamic loader")
        if kind == 2:
            file_offset = int.from_bytes(data[offset + 8:offset + 16], "little")
            file_size = int.from_bytes(data[offset + 32:offset + 40], "little")
            if file_offset > len(data) or file_size > len(data) - file_offset:
                raise PackageError(f"{label} dynamic table is out of bounds")
            dynamic_ranges.append((file_offset, file_size))
    if not loadable:
        raise PackageError(f"{label} has no PT_LOAD segment")
    needed: list[int] = []
    for offset, size in dynamic_ranges:
        if size % 16:
            raise PackageError(f"{label} dynamic table has malformed entries")
        for position in range(offset, offset + size, 16):
            tag = int.from_bytes(data[position:position + 8], "little", signed=True)
            if tag == 0:
                break
            if tag == 1:
                needed.append(int.from_bytes(data[position + 8:position + 16], "little"))
    if needed:
        raise PackageError(f"{label} has DT_NEEDED entries and is not self-contained")
    return {
        "class": "ELF64",
        "endian": "little",
        "type": "ET_EXEC" if elf_type == 2 else "ET_DYN",
        "machine": "EM_AARCH64",
        "pt_interp": False,
        "dt_needed": [],
    }


def _resolve_zig(explicit: Path | None) -> tuple[Path, str]:
    candidates = [explicit] if explicit else []
    for variable in ("ZIG",):
        value = os.environ.get(variable, "").strip()
        if value:
            candidates.append(Path(value))
    located = shutil.which("zig")
    if located:
        candidates.append(Path(located))
    for candidate in candidates:
        if candidate is None:
            continue
        path = candidate.expanduser()
        if path.is_dir():
            path = path / "zig"
        if not path.is_file():
            continue
        path = path.resolve()
        result = subprocess.run(
            [str(path), "version"], check=False, text=True,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        version = (result.stdout or "").strip()
        if result.returncode != 0:
            raise PackageError(f"Zig version check failed: {version or result.returncode}")
        if version != ZIG_VERSION:
            raise PackageError(f"Zig version mismatch: expected {ZIG_VERSION}, got {version or 'unknown'}")
        return path, version
    raise PackageError(f"Zig {ZIG_VERSION} was not found; set ZIG or pass --zig")


def build_init_elf(work: Path, *, zig: Path | None = None) -> tuple[Path, dict[str, Any]]:
    """Compile the static Linux/musl PID-1 initializer with pinned Zig."""
    zig_path, zig_version = _resolve_zig(zig)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    assembly = work / "kernarium-init.S"
    source = work / "kernarium-init.c"
    binary = work / "kernarium-init"
    assembly.write_text(INIT_ASSEMBLY, encoding="utf-8", newline="\n")
    source.write_text(INIT_SOURCE, encoding="utf-8", newline="\n")
    command = [
        str(zig_path), "cc", "-target", "aarch64-linux-musl", "-O2",
        "-std=gnu11", "-nostdlib", "-static",
        "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
        "-Wl,-e,_start", "-Wl,-z,noexecstack",
        str(assembly), str(source), "-o", str(binary),
    ]
    result = subprocess.run(command, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if result.returncode:
        raise PackageError(f"could not compile the static Linux init: {result.stdout[-5000:]}")
    if not binary.is_file():
        raise PackageError("Zig linker did not produce the Linux init")
    data = binary.read_bytes()
    elf = inspect_static_aarch64_elf(data, label="Linux init")
    source_digest = hashlib.sha256(
        (INIT_ASSEMBLY + "\n" + INIT_SOURCE).encode("utf-8")
    ).hexdigest()
    return binary, {
        "source_sha256": source_digest,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "elf": elf,
        "zig_version": zig_version,
        "target": "aarch64-linux-musl",
        "disk_materialization": {
            "delivery_path": DISK_GUEST_PATH,
            "seed_path": SEED_GUEST_PATH,
            "filesystem": "tmpfs",
            "avoids_overlay_copy_up": True,
            "persistent": False,
        },
    }


def build_compact_init_elf(work: Path, *, zig: Path | None = None
                           ) -> tuple[Path, dict[str, Any]]:
    """Compile the compact image-boot PID 1 as a static AArch64 Linux/musl ELF."""
    zig_path, zig_version = _resolve_zig(zig)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    assembly = work / "kernarium-compact-init.S"
    source = work / "kernarium-compact-init.c"
    binary = work / "kernarium-compact-init"
    assembly.write_text(INIT_ASSEMBLY, encoding="utf-8", newline="\n")
    source.write_text(COMPACT_INIT_SOURCE, encoding="utf-8", newline="\n")
    command = [
        str(zig_path), "cc", "-target", "aarch64-linux-musl", "-O2",
        "-std=gnu11", "-nostdlib", "-static",
        "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
        "-Wl,-e,_start", "-Wl,-z,noexecstack",
        str(assembly), str(source), "-o", str(binary),
    ]
    result = subprocess.run(
        command, check=False, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.returncode:
        raise PackageError(
            f"could not compile the compact Linux init: "
            f"{(result.stdout or '')[-5000:]}"
        )
    if not binary.is_file():
        raise PackageError("Zig linker did not produce the compact Linux init")
    data = binary.read_bytes()
    elf = inspect_static_aarch64_elf(data, label="compact Linux init")
    source_digest = hashlib.sha256(
        (INIT_ASSEMBLY + "\n" + COMPACT_INIT_SOURCE).encode("utf-8")
    ).hexdigest()
    return binary, {
        "source_sha256": source_digest,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "elf": elf,
        "zig_version": zig_version,
        "target": "aarch64-linux-musl",
        "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
        "data_materialization": {
            "filesystem": "ext4",
            "mount_path": "/disks",
            "seed_path": COMPACT_EXT4_SEED_GUEST_PATH,
            "upload_directory": PROTOCOL_TEMP_DIRECTORY,
            "persistent": True,
            "avoids_tmpfs_upload": True,
        },
    }


def _build_static_init_variant(work: Path, *, stem: str, source_text: str,
                               label: str, zig: Path | None = None
                               ) -> tuple[Path, dict[str, Any]]:
    zig_path, zig_version = _resolve_zig(zig)
    work = work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    assembly = work / f"{stem}.S"
    source = work / f"{stem}.c"
    binary = work / stem
    assembly.write_text(INIT_ASSEMBLY, encoding="utf-8", newline="\n")
    source.write_text(source_text, encoding="utf-8", newline="\n")
    command = [
        str(zig_path), "cc", "-target", "aarch64-linux-musl", "-O2",
        "-std=gnu11", "-nostdlib", "-static",
        "-ffreestanding", "-fno-builtin", "-fno-stack-protector",
        "-fno-asynchronous-unwind-tables", "-fno-unwind-tables",
        "-Wl,-e,_start", "-Wl,-z,noexecstack",
        str(assembly), str(source), "-o", str(binary),
    ]
    result = subprocess.run(
        command, check=False, text=True, stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
    )
    if result.returncode:
        raise PackageError(
            f"could not compile the {label}: {(result.stdout or '')[-5000:]}"
        )
    if not binary.is_file():
        raise PackageError(f"Zig linker did not produce the {label}")
    data = binary.read_bytes()
    elf = inspect_static_aarch64_elf(data, label=label)
    source_digest = hashlib.sha256(
        (INIT_ASSEMBLY + "\n" + source_text).encode("utf-8")
    ).hexdigest()
    return binary, {
        "source_sha256": source_digest,
        "size_bytes": len(data),
        "sha256": hashlib.sha256(data).hexdigest(),
        "elf": elf,
        "zig_version": zig_version,
        "target": "aarch64-linux-musl",
    }


def build_idroidmony_init_elf(work: Path, *, zig: Path | None = None
                              ) -> tuple[Path, dict[str, Any]]:
    """Compile the EROFS PID 1 that provisions data and relays the panel."""
    binary, report = _build_static_init_variant(
        work,
        stem="idroidmony-init",
        source_text=IDROIDMONY_INIT_SOURCE,
        label="iDroidmony compact Linux init",
        zig=zig,
    )
    return binary, {
        **report,
        "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
        "runtime": COMPACT_RUNTIME_IDROIDMONY_JIT,
        "data_materialization": {
            "filesystem": "ext4",
            "mount_path": "/disks",
            "seed_path": COMPACT_EXT4_SEED_GUEST_PATH,
            "upload_directory": PROTOCOL_TEMP_DIRECTORY,
            "persistent": True,
            "avoids_tmpfs_upload": True,
            "device_candidates": ["/dev/vdb1", "/dev/vdb"],
        },
    }


def build_idroidmony_initramfs_init_elf(
        work: Path, *, zig: Path | None = None
) -> tuple[Path, dict[str, Any]]:
    """Compile the initramfs /init that mounts EROFS and enters /sbin/init."""
    binary, report = _build_static_init_variant(
        work,
        stem="idroidmony-initramfs-init",
        source_text=IDROIDMONY_INITRAMFS_INIT_SOURCE,
        label="iDroidmony initramfs mount init",
        zig=zig,
    )
    return binary, {
        **report,
        "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
        "rootfs_source": "/dev/vda",
        "rootfs_mount": "/newroot",
        "rootfs_format": COMPACT_ROOTFS_FORMAT,
        "execs": COMPACT_IMAGE_INIT,
    }


def _newc_cpio_archive(entries: list[tuple[str, int, bytes]]) -> bytes:
    archive = bytearray()
    for inode, (name, mode, data) in enumerate(entries, 1):
        encoded_name = name.encode("ascii") + b"\0"
        fields = (
            inode, mode, 0, 0, 1, 0, len(data), 0, 0, 0, 0,
            len(encoded_name), 0,
        )
        header = b"070701" + b"".join(f"{value:08X}".encode("ascii")
                                      for value in fields)
        if len(header) != 110:
            raise PackageError("newc CPIO header has an unexpected size")
        archive.extend(header)
        archive.extend(encoded_name)
        archive.extend(b"\0" * (-len(archive) % 4))
        archive.extend(data)
        archive.extend(b"\0" * (-len(archive) % 4))
    trailer = b"TRAILER!!!\0"
    header = b"070701" + b"".join(
        f"{value:08X}".encode("ascii")
        for value in (0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, len(trailer), 0)
    )
    archive.extend(header)
    archive.extend(trailer)
    archive.extend(b"\0" * (-len(archive) % 4))
    archive.extend(b"\0" * (-len(archive) % 512))
    return bytes(archive)


def build_idroidmony_initramfs(init_binary: Path, output: Path) -> dict[str, Any]:
    """Wrap the static initramfs /init in a deterministic gzip-newc archive."""
    init_data = init_binary.read_bytes()
    inspect_static_aarch64_elf(init_data, label="iDroidmony initramfs init")
    archive = _newc_cpio_archive([
        (".", 0o040755, b""),
        ("dev", 0o040755, b""),
        ("newroot", 0o040755, b""),
        ("init", 0o100755, init_data),
    ])
    if len(archive) > COMPACT_MAX_INITRD_UNCOMPRESSED_BYTES:
        raise PackageError("iDroidmony initramfs exceeds the 512 MiB unpacked limit")
    compressed_buffer = io.BytesIO()
    with gzip.GzipFile(
            filename="", mode="wb", fileobj=compressed_buffer,
            compresslevel=9, mtime=0) as stream:
        stream.write(archive)
    compressed = compressed_buffer.getvalue()
    if not compressed or len(compressed) > COMPACT_MAX_GUEST_INPUT_BYTES:
        raise PackageError("iDroidmony initramfs exceeds the 512 MiB input limit")
    output.write_bytes(compressed)
    os.chmod(output, 0o444)
    return inspect_idroidmony_initramfs(output)


def inspect_idroidmony_initramfs(path: Path) -> dict[str, Any]:
    """Validate a gzip-newc initramfs and return digest-bound evidence."""
    current = _regular_file(path, label="iDroidmony initrd")
    if current.st_size > COMPACT_MAX_GUEST_INPUT_BYTES:
        raise PackageError("iDroidmony initrd exceeds the 512 MiB input limit")
    compressed = path.read_bytes()
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(compressed), mode="rb") as stream:
            archive = stream.read(COMPACT_MAX_INITRD_UNCOMPRESSED_BYTES + 1)
    except (OSError, EOFError) as error:
        raise PackageError("iDroidmony initrd is not valid gzip data") from error
    if len(archive) > COMPACT_MAX_INITRD_UNCOMPRESSED_BYTES:
        raise PackageError("iDroidmony initrd exceeds the 512 MiB unpacked limit")

    position = 0
    entries: list[dict[str, Any]] = []
    init_sha256: str | None = None
    init_size: int | None = None
    trailer_seen = False
    while position + 110 <= len(archive):
        header = archive[position:position + 110]
        if header[:6] != b"070701":
            raise PackageError("iDroidmony initrd contains an invalid newc header")
        try:
            values = [int(header[6 + index * 8:14 + index * 8], 16)
                      for index in range(13)]
        except ValueError as error:
            raise PackageError("iDroidmony initrd contains non-hex newc fields") from error
        inode, mode, _uid, _gid, _links, _mtime, size = values[:7]
        name_size = values[11]
        if name_size < 2 or position + 110 + name_size > len(archive):
            raise PackageError("iDroidmony initrd has a truncated entry name")
        raw_name = archive[position + 110:position + 110 + name_size]
        if raw_name[-1:] != b"\0":
            raise PackageError("iDroidmony initrd entry name is not terminated")
        try:
            name = raw_name[:-1].decode("ascii")
        except UnicodeDecodeError as error:
            raise PackageError("iDroidmony initrd entry name is not ASCII") from error
        data_start = position + 110 + name_size
        data_start += -data_start % 4
        data_end = data_start + size
        if data_end > len(archive):
            raise PackageError("iDroidmony initrd entry data is truncated")
        data = archive[data_start:data_end]
        next_position = data_end + (-data_end % 4)
        if name == "TRAILER!!!":
            if size != 0 or any(archive[next_position:]):
                raise PackageError("iDroidmony initrd has data after TRAILER!!!")
            trailer_seen = True
            position = len(archive)
            break
        if not name or name.startswith("/") or ".." in name.split("/"):
            raise PackageError("iDroidmony initrd contains an unsafe path")
        file_type = stat.S_IFMT(mode)
        if file_type not in (stat.S_IFREG, stat.S_IFDIR):
            raise PackageError("iDroidmony initrd may contain only regular files and directories")
        if file_type == stat.S_IFREG:
            entry = {
                "name": name,
                "size_bytes": size,
                "mode": f"{stat.S_IMODE(mode):04o}",
                "sha256": hashlib.sha256(data).hexdigest(),
                "inode": inode,
            }
            entries.append(entry)
            if name == "init":
                if stat.S_IMODE(mode) & 0o111 == 0:
                    raise PackageError("iDroidmony initrd /init is not executable")
                init_sha256 = entry["sha256"]
                init_size = size
        position = next_position
    if not trailer_seen or position != len(archive):
        raise PackageError("iDroidmony initrd is missing a valid TRAILER!!!")
    if init_sha256 is None or init_size is None:
        raise PackageError("iDroidmony initrd does not contain /init")
    return {
        "format": "gzip-newc-cpio",
        "size_bytes": len(compressed),
        "sha256": hashlib.sha256(compressed).hexdigest(),
        "uncompressed_bytes": len(archive),
        "entries": entries,
        "init_sha256": init_sha256,
        "init_size_bytes": init_size,
    }


def inspect_arm64_linux_image(path: Path) -> dict[str, Any]:
    """Validate the raw Linux arm64 Image consumed by the iDroidmony engine."""
    current = _regular_file(path, label="iDroidmony Linux kernel")
    if not 64 <= current.st_size <= COMPACT_MAX_GUEST_INPUT_BYTES:
        raise PackageError("iDroidmony Linux kernel size is outside 64 bytes..512 MiB")
    with path.open("rb") as stream:
        header = stream.read(64)
    if header[56:60] != b"ARM\x64":
        raise PackageError("iDroidmony Linux kernel is not a raw arm64 Image")
    image_size = int.from_bytes(header[16:24], "little")
    text_offset = int.from_bytes(header[8:16], "little")
    return {
        "format": "arm64-linux-Image",
        "magic": "ARMd",
        "size_bytes": current.st_size,
        "sha256": sha256_file(path),
        "declared_image_size_bytes": image_size,
        "text_offset": text_offset,
    }


def resolve_mke2fs(explicit: Path | None) -> Path:
    """Find e2fsprogs' mke2fs on the xcode-27 macOS runner."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit.expanduser())
    found = shutil.which("mke2fs")
    if found:
        candidates.append(Path(found))
    candidates.extend((
        Path("/opt/homebrew/opt/e2fsprogs/sbin/mke2fs"),
        Path("/usr/local/opt/e2fsprogs/sbin/mke2fs"),
        Path("/opt/homebrew/sbin/mke2fs"),
        Path("/usr/local/sbin/mke2fs"),
    ))
    for candidate in candidates:
        path = candidate.resolve()
        if path.is_file() and os.access(path, os.X_OK):
            return path
    raise PackageError("e2fsprogs mke2fs is required on xcode-27; install it with Homebrew")


def _ext4_magic_present(image: Path) -> bool:
    with image.open("rb") as stream:
        stream.seek(1024)
        header = stream.read(64)
    return len(header) >= 58 and header[56:58] == b"\x53\xef"


def format_ext4_image(source_tree: Path, image: Path, size_bytes: int, *,
                      mke2fs: Path | None = None) -> dict[str, Any]:
    """Create a fixed-size, read-only ext4 image populated from a directory."""
    raw_tree = source_tree.expanduser().absolute()
    raw_stat = os.lstat(raw_tree)
    if stat.S_ISLNK(raw_stat.st_mode) or not stat.S_ISDIR(raw_stat.st_mode):
        raise PackageError("Linux rootfs source tree must be a real directory")
    source_tree = raw_tree.resolve(strict=True)
    if size_bytes < MIN_ROOTFS_BYTES or size_bytes > MAX_ROOTFS_BYTES:
        raise PackageError("Linux ext4 image size must be between 512 MiB and 64 GiB")
    if size_bytes % EXT4_BLOCK_BYTES:
        raise PackageError("Linux ext4 image size must be 4 KiB aligned")
    tool = resolve_mke2fs(mke2fs)
    image.parent.mkdir(parents=True, exist_ok=True)
    created = False
    try:
        with image.open("xb") as stream:
            stream.truncate(size_bytes)
        created = True
        command = [
            str(tool), "-F", "-t", "ext4", "-b", str(EXT4_BLOCK_BYTES), "-m", "0",
            "-d", str(source_tree), str(image), str(size_bytes // EXT4_BLOCK_BYTES),
        ]
        result = subprocess.run(command, check=False, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        if result.returncode:
            raise PackageError(f"mke2fs failed to populate the Linux root image: {(result.stdout or '')[-5000:]}")
        current = os.lstat(image)
        if not stat.S_ISREG(current.st_mode) or stat.S_ISLNK(current.st_mode) or current.st_size != size_bytes:
            raise PackageError("mke2fs did not produce an ext4 image at the requested size")
        if not _ext4_magic_present(image):
            raise PackageError("mke2fs produced an image without an ext4 superblock")
        os.chmod(image, 0o444)
        read_only_stat = os.lstat(image)
        if read_only_stat.st_mode & 0o222:
            raise PackageError("Linux rootfs image could not be made read-only")
    except BaseException:
        if created:
            image.unlink(missing_ok=True)
        raise
    return {
        "format": "ext4",
        "block_size": EXT4_BLOCK_BYTES,
        "blocks": size_bytes // EXT4_BLOCK_BYTES,
        "size_bytes": size_bytes,
        "permissions": "0444",
        "read_only": True,
        "regular_file": True,
        "mke2fs": str(tool),
    }


def resolve_mkfs_erofs(explicit: Path | None) -> Path:
    """Find erofs-utils' mkfs.erofs on the xcode-27 macOS runner."""
    candidates: list[Path] = []
    if explicit is not None:
        candidates.append(explicit.expanduser())
    found = shutil.which("mkfs.erofs")
    if found:
        candidates.append(Path(found))
    candidates.extend((
        Path("/opt/homebrew/bin/mkfs.erofs"),
        Path("/usr/local/bin/mkfs.erofs"),
        Path("/opt/homebrew/opt/erofs-utils/sbin/mkfs.erofs"),
        Path("/usr/local/opt/erofs-utils/sbin/mkfs.erofs"),
    ))
    for candidate in candidates:
        path = candidate.resolve()
        if path.is_file() and os.access(path, os.X_OK):
            return path
    raise PackageError(
        "erofs-utils mkfs.erofs is required on xcode-27; install it with Homebrew"
    )


def _erofs_magic_present(image: Path) -> bool:
    with image.open("rb") as stream:
        stream.seek(1024)
        magic = stream.read(4)
    return magic == b"\xe2\xe1\xf5\xe0"


def _validate_compact_rootfs_image_size(size_bytes: int) -> None:
    if not COMPACT_MIN_ROOTFS_BYTES <= size_bytes <= COMPACT_MAX_ROOTFS_BYTES:
        raise PackageError(
            "compact EROFS image size must be between 32 MiB and 128 MiB"
        )
    if size_bytes % COMPACT_ROOTFS_PLAN_ALIGNMENT:
        raise PackageError("compact EROFS image size must be 16 MiB aligned")


def format_erofs_image(source_tree: Path, image: Path, *,
                       mkfs_erofs: Path | None = None) -> dict[str, Any]:
    """Create a deterministic uncompressed EROFS image from a directory."""
    raw_tree = source_tree.expanduser().absolute()
    raw_stat = os.lstat(raw_tree)
    if stat.S_ISLNK(raw_stat.st_mode) or not stat.S_ISDIR(raw_stat.st_mode):
        raise PackageError("compact Linux rootfs source tree must be a real directory")
    source_tree = raw_tree.resolve(strict=True)
    tool = resolve_mkfs_erofs(mkfs_erofs)
    image = image.expanduser().absolute()
    if os.path.lexists(image):
        raise PackageError(f"EROFS output already exists: {image}")
    image.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(tool), "-T", "0", "-U", "clear", "-b", str(EXT4_BLOCK_BYTES),
        f"--fsalignblks={COMPACT_ROOTFS_PLAN_ALIGNMENT // EXT4_BLOCK_BYTES}",
        "-L", COMPACT_EROFS_LABEL, str(image), str(source_tree),
    ]
    created = False
    try:
        result = subprocess.run(
            command, check=False, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        created = os.path.lexists(image)
        if result.returncode:
            raise PackageError(
                f"mkfs.erofs failed to build the compact Linux root image: "
                f"{(result.stdout or '')[-5000:]}"
            )
        current = os.lstat(image)
        if stat.S_ISLNK(current.st_mode) or not stat.S_ISREG(current.st_mode):
            raise PackageError("mkfs.erofs did not produce a regular image")
        if not _erofs_magic_present(image):
            raise PackageError("mkfs.erofs produced an image without an EROFS superblock")
        if current.st_size > COMPACT_MAX_ROOTFS_BYTES:
            raise PackageError(
                "compact EROFS image size must be between 32 MiB and 128 MiB"
            )
        if current.st_size % COMPACT_ROOTFS_PLAN_ALIGNMENT:
            raise PackageError(
                "mkfs.erofs produced an image whose size is not 16 MiB aligned"
            )
        if current.st_size < COMPACT_MIN_ROOTFS_BYTES:
            with image.open("r+b") as stream:
                stream.truncate(COMPACT_MIN_ROOTFS_BYTES)
                stream.flush()
                os.fsync(stream.fileno())
        _validate_compact_rootfs_image_size(os.lstat(image).st_size)
        os.chmod(image, 0o444)
        read_only = os.lstat(image)
        if read_only.st_mode & 0o222:
            raise PackageError("compact EROFS image could not be made read-only")
    except BaseException:
        if created or os.path.lexists(image):
            image.unlink(missing_ok=True)
        raise
    return {
        "format": COMPACT_ROOTFS_FORMAT,
        "label": COMPACT_EROFS_LABEL,
        "block_size": EXT4_BLOCK_BYTES,
        "size_bytes": read_only.st_size,
        "permissions": "0444",
        "read_only": True,
        "regular_file": True,
        "reproducible_timestamp": 0,
        "uuid": "cleared",
        "compression": "none",
        "mkfs_erofs": str(tool),
    }


def _encoded_name(name: str) -> bytes:
    return name.encode("utf-8", "surrogateescape")


def _tree_entries(root: Path) -> Iterator[tuple[Path, str, os.stat_result]]:
    """Walk without following symlinks and reject non-file tree objects."""
    for directory, dirnames, filenames in os.walk(root, topdown=True, followlinks=False):
        dirnames.sort(key=_encoded_name)
        filenames.sort(key=_encoded_name)
        top = Path(directory)
        for name in sorted(dirnames + filenames, key=lambda item: item.encode("utf-8", "surrogateescape")):
            path = top / name
            relative = path.relative_to(root).as_posix()
            yield path, relative, os.lstat(path)


def _tree_usage(root: Path) -> dict[str, int]:
    raw = root.expanduser().absolute()
    root_stat = os.lstat(raw)
    if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("rootfs planning input must be a real directory")
    resolved = raw.resolve(strict=True)
    files = directories = symlinks = 0
    logical_file_bytes = rounded_file_bytes = symlink_bytes = 0
    entry_bytes = 0
    directories = 1
    for _path, relative, current in _tree_entries(resolved):
        name_bytes = relative.rsplit("/", 1)[-1].encode("utf-8", "surrogateescape")
        entry_bytes += 16 + ((len(name_bytes) + 3) & ~3)
        mode = current.st_mode
        if stat.S_ISLNK(mode):
            symlinks += 1
            symlink_bytes += len(os.readlink(_path).encode("utf-8", "surrogateescape"))
        elif stat.S_ISDIR(mode):
            directories += 1
        elif stat.S_ISREG(mode):
            files += 1
            size = current.st_size
            logical_file_bytes += size
            rounded_file_bytes += ((size + EXT4_BLOCK_BYTES - 1) // EXT4_BLOCK_BYTES) * EXT4_BLOCK_BYTES
        else:
            raise PackageError(f"guest root contains an unsupported filesystem object: {relative}")
    return {
        "files": files,
        "directories": directories,
        "symlinks": symlinks,
        "logical_file_bytes": logical_file_bytes,
        "rounded_file_bytes": rounded_file_bytes,
        "symlink_bytes": symlink_bytes,
        "entry_bytes": entry_bytes,
    }


def plan_rootfs(root: Path) -> dict[str, Any]:
    """Plan ext4 capacity from the staged tree rather than a fixed default."""
    usage = _tree_usage(root)
    payload_bytes = (
        usage["rounded_file_bytes"] +
        usage["directories"] * EXT4_BLOCK_BYTES +
        usage["symlink_bytes"] +
        usage["entry_bytes"]
    )
    object_count = usage["files"] + usage["directories"] + usage["symlinks"]
    metadata_reserve = max(64 * MIB, (payload_bytes * 15 + 99) // 100) + object_count * 512
    estimated_required = payload_bytes + metadata_reserve
    minimum_bytes = max(MIN_ROOTFS_BYTES, estimated_required)
    recommended_bytes = (
        (minimum_bytes + ROOTFS_PLAN_ALIGNMENT - 1) // ROOTFS_PLAN_ALIGNMENT
    ) * ROOTFS_PLAN_ALIGNMENT
    if recommended_bytes > MAX_ROOTFS_BYTES:
        raise PackageError(
            f"staged rootfs requires {recommended_bytes} bytes, above the 64 GiB limit"
        )
    return {
        "algorithm": "staged-tree-v1",
        "usage": usage,
        "payload_bytes": payload_bytes,
        "metadata_reserve_bytes": metadata_reserve,
        "estimated_required_bytes": estimated_required,
        "minimum_bytes": minimum_bytes,
        "recommended_bytes": recommended_bytes,
        "alignment_bytes": ROOTFS_PLAN_ALIGNMENT,
        "selected_bytes": recommended_bytes,
    }


def _tree_digest(root: Path) -> tuple[str, int, int]:
    """Hash a directory tree deterministically without following symlinks."""
    root = root.resolve(strict=True)
    digest = hashlib.sha256()
    files = directories = 0
    for path, relative, current in _tree_entries(root):
        encoded = relative.encode("utf-8")
        mode = current.st_mode
        if stat.S_ISLNK(mode):
            target = os.readlink(path).encode("utf-8", "surrogateescape")
            digest.update(
                b"L\0" + len(encoded).to_bytes(8, "big") + encoded +
                len(target).to_bytes(8, "big") + target
            )
            continue
        if stat.S_ISDIR(mode):
            directories += 1
            digest.update(
                b"D\0" + len(encoded).to_bytes(8, "big") + encoded +
                (mode & 0o7777).to_bytes(4, "big")
            )
            continue
        if not stat.S_ISREG(mode):
            raise PackageError(f"guest root contains an unsupported filesystem object: {relative}")
        files += 1
        data_digest = hashlib.sha256()
        size = 0
        with path.open("rb") as stream:
            for block in iter(lambda: stream.read(4 * MIB), b""):
                size += len(block)
                data_digest.update(block)
        digest.update(
            b"F\0" + len(encoded).to_bytes(8, "big") + encoded +
            (mode & 0o7777).to_bytes(4, "big") + size.to_bytes(8, "big") +
            data_digest.digest()
        )
    return digest.hexdigest(), files, directories


def _regular_file(path: Path, *, label: str) -> os.stat_result:
    try:
        current = os.lstat(path)
    except FileNotFoundError as error:
        raise PackageError(f"{label} does not exist: {path}") from error
    if stat.S_ISLNK(current.st_mode) or not stat.S_ISREG(current.st_mode):
        raise PackageError(f"{label} must be a regular file, not a symlink: {path}")
    return current


def _reject_symlink_directory(path: Path, *, label: str) -> Path:
    raw = path.expanduser().absolute()
    current = os.lstat(raw)
    if stat.S_ISLNK(current.st_mode) or not stat.S_ISDIR(current.st_mode):
        raise PackageError(f"{label} must be a real directory: {raw}")
    return raw.resolve(strict=True)


def resolve_prepared_inputs(ios_root: Path, disk0s1: Path | None = None) -> tuple[Path, Path]:
    """Resolve either ``prepared/root`` or the enclosing prepared package."""
    supplied = _reject_symlink_directory(ios_root, label="prepared iOS input")
    package_parent = supplied
    if not _path_is_regular(supplied / "sbin/launchd") and \
            _path_is_regular(supplied / "root/sbin/launchd"):
        package_parent = supplied
        root_candidate = supplied / "root"
        root_stat = os.lstat(root_candidate)
        if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
            raise PackageError("prepared package root/ must be a real directory")
        supplied = root_candidate.resolve(strict=True)
    else:
        package_parent = supplied.parent

    if disk0s1 is None:
        disk_path = package_parent / DISK_RELATIVE_PATH
    else:
        disk_path = disk0s1.expanduser().absolute()
    disk_parent = disk_path.parent
    parent_stat = os.lstat(disk_parent)
    if stat.S_ISLNK(parent_stat.st_mode) or not stat.S_ISDIR(parent_stat.st_mode):
        raise PackageError(f"prepared disk directory must be real: {disk_parent}")
    disk_stat = _regular_file(disk_path, label="prepared APFS disk0s1 image")
    if disk_stat.st_size <= 0 or disk_stat.st_size > MAX_DISK_BYTES:
        raise PackageError("prepared APFS disk0s1 image size is outside the supported range")
    resolved_disk = disk_path.resolve(strict=True)
    _validate_apfs_image(resolved_disk)
    return supplied, resolved_disk


def _path_is_regular(path: Path) -> bool:
    try:
        return stat.S_ISREG(os.lstat(path).st_mode)
    except OSError:
        return False


def _validate_apfs_image(path: Path) -> dict[str, Any]:
    current = _regular_file(path, label="prepared APFS disk0s1 image")
    if current.st_size < 4096 or current.st_size % SEED_BLOCK_BYTES:
        raise PackageError("prepared APFS disk0s1 image is too small")
    with path.open("rb") as stream:
        stream.seek(32)
        magic = stream.read(4)
    if magic != b"NXSB":
        raise PackageError("prepared disk0s1 does not contain an APFS container (missing NXSB)")
    allocated = getattr(current, "st_blocks", None)
    return {
        "logical_size_bytes": current.st_size,
        "inode_allocated_bytes": allocated * 512 if allocated is not None else None,
    }


def _sparse_ranges(stream: Any, size_bytes: int) -> list[tuple[int, int]]:
    seek_data = getattr(os, "SEEK_DATA", None)
    seek_hole = getattr(os, "SEEK_HOLE", None)
    ranges: list[tuple[int, int]] = []
    if seek_data is not None and seek_hole is not None:
        position = 0
        try:
            descriptor = stream.fileno()
            while position < size_bytes:
                data = os.lseek(descriptor, position, seek_data)
                if data >= size_bytes:
                    break
                hole = os.lseek(descriptor, data, seek_hole)
                if hole <= data:
                    raise OSError(errno.EIO, "sparse extent did not advance")
                start = (data // SEED_BLOCK_BYTES) * SEED_BLOCK_BYTES
                end = min(size_bytes, ((min(hole, size_bytes) + SEED_BLOCK_BYTES - 1) // SEED_BLOCK_BYTES) * SEED_BLOCK_BYTES)
                if ranges and start <= ranges[-1][1]:
                    ranges[-1] = (ranges[-1][0], max(ranges[-1][1], end))
                else:
                    ranges.append((start, end))
                position = end
            return ranges
        except OSError as error:
            if error.errno not in (errno.EINVAL, errno.ENOTSUP, errno.EOPNOTSUPP):
                if error.errno != errno.ENXIO:
                    raise
        if size_bytes > FULL_SCAN_LIMIT_BYTES:
            raise PackageError("host filesystem cannot report sparse extents for a large disk0s1 image")
        ranges.clear()
    elif size_bytes > FULL_SCAN_LIMIT_BYTES:
        raise PackageError("host cannot sparsely scan the large prepared disk0s1 image")
    return [(0, size_bytes)]


def write_sparse_seed(source: Path, seed: Path) -> dict[str, Any]:
    """Encode all nonzero 4 KiB blocks of an APFS image into a small seed."""
    source_info = _validate_apfs_image(source)
    size_bytes = source_info["logical_size_bytes"]
    content_digest = hashlib.sha256()
    content_digest.update(size_bytes.to_bytes(8, "big"))
    record_count = 0
    nonzero_bytes = 0
    pending_offset = -1
    pending = bytearray()

    def flush_pending(file: Any) -> None:
        nonlocal record_count, pending_offset, pending
        if pending_offset < 0 or not pending:
            return
        file.write(SEED_RECORD.pack(pending_offset, len(pending)))
        file.write(pending)
        record_count += 1
        pending_offset = -1
        pending = bytearray()

    with source.open("rb") as input_stream:
        ranges = _sparse_ranges(input_stream, size_bytes)
        if not ranges:
            ranges = []
        with seed.open("wb") as output_stream:
            output_stream.write(b"\0" * SEED_HEADER.size)
            for start, end in ranges:
                input_stream.seek(start)
                position = start
                while position < end:
                    block = _read_exact_bytes(input_stream, SEED_BLOCK_BYTES)
                    position += SEED_BLOCK_BYTES
                    if block == b"\0" * SEED_BLOCK_BYTES:
                        flush_pending(output_stream)
                        continue
                    content_digest.update((position - SEED_BLOCK_BYTES).to_bytes(8, "big"))
                    content_digest.update(block)
                    if pending_offset < 0 or position - SEED_BLOCK_BYTES != pending_offset + len(pending) or \
                            len(pending) + SEED_BLOCK_BYTES > MAX_SEED_RECORD_BYTES:
                        flush_pending(output_stream)
                        pending_offset = position - SEED_BLOCK_BYTES
                    pending.extend(block)
                    nonzero_bytes += len(block)
            flush_pending(output_stream)
            header = SEED_HEADER.pack(
                SEED_MAGIC, SEED_VERSION, SEED_HEADER.size,
                size_bytes, record_count, nonzero_bytes, 0,
            )
            output_stream.seek(0)
            output_stream.write(header)
            output_stream.flush()
            os.fsync(output_stream.fileno())
    if record_count == 0 or nonzero_bytes == 0:
        raise PackageError("prepared APFS disk0s1 image has no nonzero data")
    os.chmod(seed, 0o444)
    seed_info = _verify_sparse_seed(
        seed,
        expected_logical_size=size_bytes,
        expected_record_count=record_count,
        expected_nonzero_bytes=nonzero_bytes,
        expected_digest=content_digest.hexdigest(),
    )
    return {
        **source_info,
        **seed_info,
        "apfs_magic": "NXSB",
        "delivery_path": DISK_GUEST_PATH,
        "seed_path": SEED_GUEST_PATH,
        "materialization": "tmpfs-sparse-restore",
        "avoids_overlay_copy_up": True,
        "persistent": False,
    }


def _verify_sparse_seed(seed: Path, *, expected_logical_size: int,
                        expected_record_count: int, expected_nonzero_bytes: int,
                        expected_digest: str) -> dict[str, Any]:
    seed_stat = _regular_file(seed, label="disk0s1 sparse seed")
    file_size = seed_stat.st_size
    expected_size = SEED_HEADER.size + expected_record_count * SEED_RECORD.size + expected_nonzero_bytes
    if file_size != expected_size:
        raise PackageError("disk0s1 sparse seed has an unexpected encoded size")
    digest = hashlib.sha256()
    digest.update(expected_logical_size.to_bytes(8, "big"))
    restored_bytes = 0
    last_end = 0
    with seed.open("rb") as stream:
        header = stream.read(SEED_HEADER.size)
        if len(header) != SEED_HEADER.size:
            raise PackageError("disk0s1 sparse seed header is truncated")
        magic, version, header_size, logical_size, record_count, nonzero_bytes, flags = SEED_HEADER.unpack(header)
        if magic != SEED_MAGIC or version != SEED_VERSION or header_size != SEED_HEADER.size or \
                flags != 0 or logical_size != expected_logical_size or \
                record_count != expected_record_count or nonzero_bytes != expected_nonzero_bytes:
            raise PackageError("disk0s1 sparse seed header mismatch")
        for _index in range(record_count):
            encoded = stream.read(SEED_RECORD.size)
            if len(encoded) != SEED_RECORD.size:
                raise PackageError("disk0s1 sparse seed record header is truncated")
            offset, length = SEED_RECORD.unpack(encoded)
            if not length or length % SEED_BLOCK_BYTES or offset % SEED_BLOCK_BYTES or \
                    offset < last_end or offset + length > logical_size:
                raise PackageError("disk0s1 sparse seed contains an invalid extent")
            remaining = length
            while remaining:
                chunk = stream.read(min(SEED_BLOCK_BYTES, remaining))
                if len(chunk) != min(SEED_BLOCK_BYTES, remaining):
                    raise PackageError("disk0s1 sparse seed extent is truncated")
                if chunk == b"\0" * SEED_BLOCK_BYTES:
                    raise PackageError("disk0s1 sparse seed contains an explicit zero block")
                digest.update((offset + (length - remaining)).to_bytes(8, "big"))
                digest.update(chunk)
                remaining -= len(chunk)
            restored_bytes += length
            last_end = offset + length
        if restored_bytes != nonzero_bytes or stream.read(1):
            raise PackageError("disk0s1 sparse seed byte count mismatch")
    encoded_digest = digest.hexdigest()
    if encoded_digest != expected_digest:
        raise PackageError("disk0s1 sparse seed content digest mismatch")
    return {
        "seed_size_bytes": file_size,
        "seed_sha256": sha256_file(seed),
        "record_count": expected_record_count,
        "nonzero_bytes": expected_nonzero_bytes,
        "sparse_content_sha256": encoded_digest,
        "seed_permissions": "0444",
    }


def compact_disk_layout(data_gib: int) -> dict[str, Any]:
    """Return the exact API-65 GPT layout for a framework-created data disk."""
    if isinstance(data_gib, bool) or not isinstance(data_gib, int) or \
            not COMPACT_MIN_OVERLAY_BYTES <= data_gib * GIB <= COMPACT_MAX_OVERLAY_BYTES:
        raise PackageError("compact data disk size must be 32-64 whole GiB")
    disk_bytes = data_gib * GIB
    disk_sectors = disk_bytes // COMPACT_SECTOR_BYTES
    first_usable_lba = COMPACT_PARTITION_FIRST_LBA
    last_usable_lba = disk_sectors - COMPACT_PARTITION_TABLE_SECTORS - 2
    partition_sectors = last_usable_lba - first_usable_lba + 1
    if partition_sectors <= 0:
        raise PackageError("compact GPT layout has no usable partition sectors")
    partition_bytes = partition_sectors * COMPACT_SECTOR_BYTES
    ext4_blocks = partition_bytes // EXT4_BLOCK_BYTES
    ext4_bytes = ext4_blocks * EXT4_BLOCK_BYTES
    return {
        "data_gib": data_gib,
        "disk_bytes": disk_bytes,
        "disk_sectors": disk_sectors,
        "sector_bytes": COMPACT_SECTOR_BYTES,
        "table_sectors": COMPACT_PARTITION_TABLE_SECTORS,
        "first_usable_lba": first_usable_lba,
        "last_usable_lba": last_usable_lba,
        "partition_start_lba": first_usable_lba,
        "partition_sectors": partition_sectors,
        "partition_bytes": partition_bytes,
        "ext4_block_size": EXT4_BLOCK_BYTES,
        "ext4_blocks": ext4_blocks,
        "ext4_bytes": ext4_bytes,
        "partition_trailing_bytes": partition_bytes - ext4_bytes,
        "marker_partition_offset": 1024,
        "marker_disk_offset": first_usable_lba * COMPACT_SECTOR_BYTES + 1024,
    }


def compact_partition_bytes(data_gib: int) -> int:
    """Return the exact byte length of the data partition created by framework."""
    return int(compact_disk_layout(data_gib)["partition_bytes"])


def _logical_file_size(path: Path) -> int:
    return os.lstat(path).st_size


def _create_sparse_file(path: Path, size_bytes: int) -> None:
    with path.open("xb") as stream:
        stream.truncate(size_bytes)
        stream.flush()
        os.fsync(stream.fileno())


def _ext4_label_matches(path: Path) -> bool:
    with path.open("rb") as stream:
        stream.seek(1144)
        label = stream.read(16)
    expected = COMPACT_EXT4_LABEL.ljust(COMPACT_EXT4_LABEL_BYTES, b"\0")
    return label == expected


def _ext4_nonzero_ranges(stream: Any, size_bytes: int,
                         candidate_ranges: list[tuple[int, int]] | None = None
                         ) -> list[tuple[int, int]]:
    ranges = candidate_ranges if candidate_ranges is not None else _sparse_ranges(
        stream, size_bytes,
    )
    nonzero: list[tuple[int, int]] = []
    for start, end in ranges:
        if start % SEED_BLOCK_BYTES or end % SEED_BLOCK_BYTES or \
                start < 0 or end < start or end > size_bytes:
            raise PackageError("compact ext4 scan range is not block aligned")
        stream.seek(start)
        position = start
        while position < end:
            block = _read_exact_bytes(stream, SEED_BLOCK_BYTES)
            if block != b"\0" * SEED_BLOCK_BYTES:
                if nonzero and nonzero[-1][1] == position:
                    nonzero[-1] = (nonzero[-1][0], position + SEED_BLOCK_BYTES)
                else:
                    nonzero.append((position, position + SEED_BLOCK_BYTES))
            position += SEED_BLOCK_BYTES
    return nonzero


def write_compact_ext4_seed(source: Path, seed: Path, *, data_gib: int,
                            candidate_ranges: list[tuple[int, int]] | None = None
                            ) -> dict[str, Any]:
    """Encode nonzero 4 KiB blocks of the preformatted data partition image."""
    layout = compact_disk_layout(data_gib)
    _regular_file(source, label="compact ext4 seed source image")
    if _logical_file_size(source) != layout["ext4_bytes"]:
        raise PackageError("compact ext4 source image size does not match the GPT partition")
    if not _ext4_magic_present(source) or not _ext4_label_matches(source):
        raise PackageError("compact ext4 source image lacks the kernarium-data signature")
    size_bytes = layout["partition_bytes"]
    content_digest = hashlib.sha256()
    content_digest.update(size_bytes.to_bytes(8, "big"))
    record_count = 0
    nonzero_bytes = 0
    pending_offset = -1
    pending = bytearray()

    def flush_pending(file: Any) -> None:
        nonlocal record_count, pending_offset, pending
        if pending_offset < 0 or not pending:
            return
        file.write(SEED_RECORD.pack(pending_offset, len(pending)))
        file.write(pending)
        record_count += 1
        pending_offset = -1
        pending = bytearray()

    with source.open("rb") as input_stream:
        ranges = _ext4_nonzero_ranges(
            input_stream, layout["ext4_bytes"], candidate_ranges,
        )
        if not ranges:
            raise PackageError("compact ext4 seed source has no nonzero data")
        with seed.open("wb") as output_stream:
            output_stream.write(b"\0" * SEED_HEADER.size)
            for start, end in ranges:
                input_stream.seek(start)
                position = start
                while position < end:
                    block = _read_exact_bytes(input_stream, SEED_BLOCK_BYTES)
                    content_digest.update(position.to_bytes(8, "big"))
                    content_digest.update(block)
                    if pending_offset < 0 or \
                            position != pending_offset + len(pending) or \
                            len(pending) + SEED_BLOCK_BYTES > MAX_SEED_RECORD_BYTES:
                        flush_pending(output_stream)
                        pending_offset = position
                    pending.extend(block)
                    nonzero_bytes += len(block)
                    position += SEED_BLOCK_BYTES
            flush_pending(output_stream)
            output_stream.seek(0)
            output_stream.write(SEED_HEADER.pack(
                COMPACT_EXT4_SEED_MAGIC, COMPACT_EXT4_SEED_VERSION,
                SEED_HEADER.size, size_bytes, record_count,
                nonzero_bytes, 0,
            ))
            output_stream.flush()
            os.fsync(output_stream.fileno())
    os.chmod(seed, 0o444)
    seed_info = _verify_compact_ext4_seed(
        seed,
        expected_logical_size=size_bytes,
        expected_record_count=record_count,
        expected_nonzero_bytes=nonzero_bytes,
        expected_digest=content_digest.hexdigest(),
    )
    return {
        **layout,
        **seed_info,
        "ext4_label": COMPACT_EXT4_LABEL.decode("ascii"),
        "seed_path": COMPACT_EXT4_SEED_GUEST_PATH,
        "restore_target": "/dev/ubdb1",
    }


def _verify_compact_ext4_seed(seed: Path, *, expected_logical_size: int,
                              expected_record_count: int,
                              expected_nonzero_bytes: int,
                              expected_digest: str) -> dict[str, Any]:
    seed_stat = _regular_file(seed, label="compact ext4 sparse seed")
    file_size = seed_stat.st_size
    expected_size = (
        SEED_HEADER.size
        + expected_record_count * SEED_RECORD.size
        + expected_nonzero_bytes
    )
    if file_size != expected_size:
        raise PackageError("compact ext4 sparse seed has an unexpected encoded size")
    digest = hashlib.sha256()
    digest.update(expected_logical_size.to_bytes(8, "big"))
    restored = 0
    last_end = 0
    with seed.open("rb") as stream:
        header = stream.read(SEED_HEADER.size)
        if len(header) != SEED_HEADER.size:
            raise PackageError("compact ext4 sparse seed header is truncated")
        magic, version, header_size, logical, count, nonzero, flags = \
            SEED_HEADER.unpack(header)
        if magic != COMPACT_EXT4_SEED_MAGIC or \
                version != COMPACT_EXT4_SEED_VERSION or \
                header_size != SEED_HEADER.size or flags != 0 or \
                logical != expected_logical_size or \
                count != expected_record_count or \
                nonzero != expected_nonzero_bytes:
            raise PackageError("compact ext4 sparse seed header mismatch")
        for _index in range(count):
            encoded = stream.read(SEED_RECORD.size)
            if len(encoded) != SEED_RECORD.size:
                raise PackageError("compact ext4 sparse seed record is truncated")
            offset, length = SEED_RECORD.unpack(encoded)
            if not length or length % SEED_BLOCK_BYTES or \
                    offset % SEED_BLOCK_BYTES or offset < last_end or \
                    offset + length > logical or length > nonzero - restored:
                raise PackageError("compact ext4 sparse seed contains an invalid extent")
            remaining = length
            while remaining:
                chunk = stream.read(min(SEED_BLOCK_BYTES, remaining))
                if len(chunk) != min(SEED_BLOCK_BYTES, remaining):
                    raise PackageError("compact ext4 sparse seed extent is truncated")
                if chunk == b"\0" * SEED_BLOCK_BYTES:
                    raise PackageError("compact ext4 sparse seed stores a zero block")
                digest.update((offset + (length - remaining)).to_bytes(8, "big"))
                digest.update(chunk)
                remaining -= len(chunk)
            restored += length
            last_end = offset + length
        if restored != nonzero or stream.read(1):
            raise PackageError("compact ext4 sparse seed byte count mismatch")
    encoded_digest = digest.hexdigest()
    if encoded_digest != expected_digest:
        raise PackageError("compact ext4 sparse seed content digest mismatch")
    return {
        "seed_size_bytes": file_size,
        "seed_sha256": sha256_file(seed),
        "record_count": expected_record_count,
        "nonzero_bytes": expected_nonzero_bytes,
        "sparse_content_sha256": encoded_digest,
        "seed_permissions": "0444",
    }


def format_compact_ext4_seed(data_gib: int, work: Path, *,
                             mke2fs: Path | None = None
                             ) -> tuple[Path, dict[str, Any]]:
    """Create a mke2fs preformatted sparse ext4 image and encode its seed."""
    layout = compact_disk_layout(data_gib)
    work = _reject_symlink_directory(work, label="compact ext4 seed work directory") \
        if work.exists() else work.expanduser().absolute()
    work.mkdir(parents=True, exist_ok=True)
    image = work / "data-ext4.img"
    seed = work / "data-ext4.seed"
    if os.path.lexists(image) or os.path.lexists(seed):
        raise PackageError("compact ext4 seed work directory is not empty")
    tool = resolve_mke2fs(mke2fs)
    created_image = False
    created_seed = False
    try:
        _create_sparse_file(image, layout["ext4_bytes"])
        created_image = True
        command = [
            str(tool), "-F", "-t", "ext4", "-b", str(EXT4_BLOCK_BYTES),
            "-m", "0", "-L", COMPACT_EXT4_LABEL.decode("ascii"),
            "-E", "lazy_itable_init=1,lazy_journal_init=1",
            str(image), str(layout["ext4_blocks"]),
        ]
        result = subprocess.run(
            command, check=False, text=True, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        if result.returncode:
            raise PackageError(
                f"mke2fs failed to build the compact ext4 data seed: "
                f"{(result.stdout or '')[-5000:]}"
            )
        current = os.lstat(image)
        if stat.S_ISLNK(current.st_mode) or not stat.S_ISREG(current.st_mode) or \
                _logical_file_size(image) != layout["ext4_bytes"]:
            raise PackageError(
                "mke2fs did not produce the compact ext4 image at the requested size"
            )
        if not _ext4_magic_present(image) or not _ext4_label_matches(image):
            raise PackageError("mke2fs did not produce the kernarium-data ext4 layout")
        report = write_compact_ext4_seed(image, seed, data_gib=data_gib)
        created_seed = seed.exists()
        os.chmod(seed, 0o444)
        return seed, report
    except BaseException:
        if created_seed or seed.exists():
            seed.unlink(missing_ok=True)
        raise
    finally:
        if created_image or image.exists():
            image.unlink(missing_ok=True)


def _required_guest_contents(root: Path) -> list[dict[str, Any]]:
    """Return digest-bound proof for files and sparse seed the boot chain needs."""
    paths = (
        "sbin/init",
        "usr/local/bin/ikernel",
        "ios-root/sbin/launchd",
        SEED_RELATIVE_PATH,
    )
    records: list[dict[str, Any]] = []
    for relative in paths:
        path = root / relative
        current = _regular_file(path, label=f"staged Linux root /{relative}")
        records.append({
            "path": "/" + relative,
            "size_bytes": current.st_size,
            "sha256": sha256_file(path),
            "executable": bool(current.st_mode & 0o111),
        })
    return records


class CompactProtocolError(PackageError):
    """A protocol decode failure paired with the guest completion status."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.status = status


def _status_name(status: int) -> str:
    for name, value in PROTOCOL_STATUSES.items():
        if value == status:
            return name
    return "unknown"


def _validate_transfer_digest(member: dict[str, Any], supplied: bytes) -> bytes:
    manifest = bytes.fromhex(member["manifest_sha384"])
    policy = member["transfer_digest_policy"]
    if policy == "pinned-manifest-sha384":
        if supplied != manifest:
            raise CompactProtocolError(
                "upload member pinned transfer digest mismatch", 5,
            )
        return manifest
    if policy == "aea1-container-sha384":
        if not any(supplied) or supplied == manifest:
            raise CompactProtocolError(
                "upload member AEA1 transfer digest policy mismatch", 5,
            )
        return supplied
    raise PackageError(f"unsupported upload transfer digest policy: {policy}")


def encode_upload_header(member: dict[str, Any], *, magic: bytes = PROTOCOL_UPLOAD_MAGIC,
                         version: int = PROTOCOL_VERSION,
                         header_size: int = PROTOCOL_HEADER_SIZE,
                         index: int | None = None, flags: int = 0,
                         name: str | None = None,
                         name_length: int | None = None,
                         payload_size: int | None = None,
                         sha384: str | bytes | None = None,
                         reserved0: int = 0,
                         reserved1: int = 0) -> bytes:
    """Encode one exact KFPROV01 header followed by its ASCII basename."""
    chosen_name = member["name"] if name is None else name
    name_bytes = chosen_name.encode("ascii")
    chosen_index = int(member["index"] if index is None else index)
    chosen_size = int(member["payload_size"] if payload_size is None else payload_size)
    if sha384 is None:
        if member["transfer_digest_policy"] == "pinned-manifest-sha384":
            digest = member["manifest_sha384"]
        else:
            digest = member.get("transfer_sha384")
            if digest is None:
                raise ValueError(
                    "AEA1 upload requires a host-verified transfer SHA-384",
                )
    else:
        digest = sha384
    digest_bytes = digest if isinstance(digest, bytes) else bytes.fromhex(digest)
    if len(digest_bytes) != 48:
        raise ValueError("upload transfer digest must be 48 bytes")
    chosen_name_length = len(name_bytes) if name_length is None else int(name_length)
    encoded = PROTOCOL_HEADER.pack(
        magic, int(version), int(header_size), chosen_index, int(flags),
        chosen_name_length, int(reserved0), chosen_size, digest_bytes,
        int(reserved1),
    )
    return encoded + name_bytes


def _decode_upload_header_fields(data: bytes, *,
                                 expected_member: dict[str, Any] | None = None,
                                 expected_index: int | None = None) -> dict[str, Any]:
    if len(data) < PROTOCOL_HEADER_SIZE:
        raise CompactProtocolError("upload header is truncated", 8)
    fields = PROTOCOL_HEADER.unpack_from(data)
    (magic, version, header_size, index, flags, name_length,
     reserved0, payload_size, digest, reserved1) = fields
    if magic != PROTOCOL_UPLOAD_MAGIC or version != PROTOCOL_VERSION or \
            header_size != PROTOCOL_HEADER_SIZE or flags != 0 or \
            reserved0 != 0 or reserved1 != 0:
        raise CompactProtocolError("upload header fields are invalid", 1)
    if expected_index is not None and index != expected_index:
        raise CompactProtocolError("upload member order mismatch", 2)
    if expected_member is not None and index != expected_member["index"]:
        raise CompactProtocolError("upload member order mismatch", 2)
    if name_length == 0 or name_length > 255:
        raise CompactProtocolError("upload member name length mismatch", 3)
    if len(data) < PROTOCOL_HEADER_SIZE + name_length:
        raise CompactProtocolError("upload member name is truncated", 8)
    if len(data) != PROTOCOL_HEADER_SIZE + name_length:
        raise CompactProtocolError("upload header has trailing bytes", 8)
    try:
        name = data[PROTOCOL_HEADER_SIZE:].decode("ascii")
    except UnicodeDecodeError as error:
        raise CompactProtocolError("upload member name is not ASCII", 3) from error
    if not name or "/" in name or "\\" in name or "\0" in name or name in (".", ".."):
        raise CompactProtocolError("upload member name is not a safe basename", 3)
    if expected_member is not None:
        expected_name_bytes = expected_member["name"].encode("ascii")
        if name_length != len(expected_name_bytes) or \
                data[PROTOCOL_HEADER_SIZE:] != expected_name_bytes:
            raise CompactProtocolError("upload member name mismatch", 3)
        if payload_size != expected_member["payload_size"]:
            raise CompactProtocolError("upload member payload size mismatch", 4)
        _validate_transfer_digest(expected_member, digest)
    return {
        "magic": magic,
        "version": version,
        "header_size": header_size,
        "index": index,
        "flags": flags,
        "name_length": name_length,
        "reserved0": reserved0,
        "payload_size": payload_size,
        "transfer_sha384": digest,
        "transfer_sha384_hex": digest.hex(),
        "reserved1": reserved1,
        "name": name,
        "name_bytes": data[PROTOCOL_HEADER_SIZE:],
    }


def decode_upload_header(data: bytes) -> dict[str, Any]:
    """Decode and validate one standalone KFPROV01 header and basename."""
    return _decode_upload_header_fields(data)


def _stream_read_exact(stream: Any, count: int) -> bytes:
    output = bytearray()
    while len(output) < count:
        try:
            chunk = stream.read(count - len(output))
        except (OSError, EOFError) as error:
            raise CompactProtocolError(f"vsock read failed: {error}", 8) from error
        if not chunk:
            raise CompactProtocolError("vsock stream ended early", 8)
        output.extend(chunk)
    return bytes(output)


def verify_compact_upload(stream: Any, members: tuple[dict[str, Any], ...] = COMPACT_MEMBERS,
                          staging_dir: Path | None = None, *,
                          chunk_size: int = 4 * MIB) -> dict[str, Any]:
    """Verify the exact three-member KFPROV01 stream and optional staging writes."""
    if not members or chunk_size <= 0:
        raise PackageError("compact upload verifier configuration is invalid")
    stage: Path | None = None
    if staging_dir is not None:
        raw_stage = Path(staging_dir).expanduser().absolute()
        try:
            if os.path.lexists(raw_stage):
                stage = _reject_symlink_directory(
                    raw_stage, label="compact upload staging directory",
                )
            else:
                raw_stage.mkdir(parents=True)
                stage = raw_stage.resolve(strict=True)
        except OSError as error:
            return {
                "status": PROTOCOL_STATUSES["upload_io_error"],
                "status_name": _status_name(PROTOCOL_STATUSES["upload_io_error"]),
                "error": f"cannot prepare upload staging directory: {error}",
                "staged": [],
            }
    staged: list[str] = []
    consumed = 0
    try:
        for loop_index, member in enumerate(members):
            expected_index = int(member["index"])
            if expected_index != loop_index:
                raise CompactProtocolError("configured member order mismatch", 2)
            raw = _stream_read_exact(stream, PROTOCOL_HEADER_SIZE)
            header = PROTOCOL_HEADER.unpack(raw)
            (magic, version, header_size, index, flags, name_length,
             reserved0, payload_size, digest, reserved1) = header
            if magic != PROTOCOL_UPLOAD_MAGIC or version != PROTOCOL_VERSION or \
                    header_size != PROTOCOL_HEADER_SIZE or flags != 0 or \
                    reserved0 != 0 or reserved1 != 0:
                raise CompactProtocolError("upload header fields are invalid", 1)
            if index != expected_index:
                raise CompactProtocolError("upload member order mismatch", 2)
            expected_name_bytes = member["name"].encode("ascii")
            if name_length != len(expected_name_bytes):
                raise CompactProtocolError("upload member name mismatch", 3)
            name_bytes = _stream_read_exact(stream, name_length)
            if name_bytes != expected_name_bytes:
                raise CompactProtocolError("upload member name mismatch", 3)
            if payload_size != member["payload_size"]:
                raise CompactProtocolError("upload member payload size mismatch", 4)
            expected_digest = _validate_transfer_digest(member, digest)
            partial: Path | None = None
            destination: Path | None = None
            output: Any = None
            try:
                if stage is not None:
                    destination = stage / member["name"]
                    partial = stage / f".{member['name']}.partial"
                    if os.path.lexists(destination) or os.path.lexists(partial):
                        raise OSError(errno.EEXIST, "staging destination already exists")
                    output = partial.open("xb")
            except OSError as error:
                raise CompactProtocolError(f"cannot create staged upload file: {error}", 7) \
                    from error
            received_digest = hashlib.sha384()
            remaining = int(payload_size)
            try:
                try:
                    while remaining:
                        chunk = _stream_read_exact(
                            stream, min(chunk_size, remaining),
                        )
                        received_digest.update(chunk)
                        consumed += len(chunk)
                        remaining -= len(chunk)
                        if output is not None:
                            output.write(chunk)
                except OSError as error:
                    raise CompactProtocolError(f"staging write failed: {error}", 7) \
                        from error
                if output is not None:
                    try:
                        output.flush()
                        os.fsync(output.fileno())
                        output.close()
                        output = None
                        assert partial is not None and destination is not None
                        os.replace(partial, destination)
                    except OSError as error:
                        raise CompactProtocolError(
                            f"staging finalize failed: {error}", 7,
                        ) from error
            finally:
                if output is not None:
                    try:
                        output.close()
                    except OSError:
                        pass
                if partial is not None and partial.exists():
                    try:
                        partial.unlink()
                    except OSError:
                        pass
            if received_digest.digest() != expected_digest:
                if destination is not None and destination.exists():
                    try:
                        destination.unlink()
                    except OSError:
                        pass
                raise CompactProtocolError("upload member actual SHA-384 mismatch", 6)
            if destination is not None:
                staged.append(str(destination))
        try:
            trailing = stream.read(1)
        except (OSError, EOFError) as error:
            raise CompactProtocolError(f"vsock trailing check failed: {error}", 8) from error
        if trailing:
            raise CompactProtocolError("upload stream contains trailing bytes", 8)
        return {
            "status": PROTOCOL_STATUSES["ok"],
            "status_name": "ok",
            "members": len(members),
            "payload_bytes": consumed,
            "staged": staged,
        }
    except CompactProtocolError as error:
        return {
            "status": error.status,
            "status_name": _status_name(error.status),
            "error": str(error),
            "staged": staged,
        }


def encode_completion(status: int, *, magic: bytes = PROTOCOL_COMPLETION_MAGIC,
                      reserved: int = 0) -> bytes:
    """Encode the single KFPACK01 completion frame."""
    if isinstance(status, bool) or not isinstance(status, int) or \
            not 0 <= status <= max(PROTOCOL_STATUSES.values()):
        raise ValueError("completion status is outside the protocol table")
    return PROTOCOL_COMPLETION.pack(magic, status, reserved)


def encode_provisioning_ready(state: int) -> bytes:
    if type(state) is not int or state not in (0, 1, 2):
        raise ValueError("guest provisioning ready state must be 0, 1, or 2")
    return PROTOCOL_READY.pack(PROTOCOL_READY_MAGIC, state, 0)


def decode_provisioning_ready(data: bytes) -> int:
    if len(data) != PROTOCOL_READY.size:
        raise CompactProtocolError("guest provisioning ready frame is truncated", 8)
    magic, state, reserved = PROTOCOL_READY.unpack(data)
    if magic != PROTOCOL_READY_MAGIC or state not in (0, 1, 2) or reserved != 0:
        raise CompactProtocolError("guest provisioning ready frame is invalid", 8)
    return state


def encode_provisioning_ack(state: int) -> bytes:
    if type(state) is not int or state not in (0, 1, 2):
        raise ValueError("provisioning acknowledgement state must be 0, 1, or 2")
    return PROTOCOL_READY.pack(PROTOCOL_READY_ACK_MAGIC, state, 0)


def decode_provisioning_ack(data: bytes, *, expected_state: int) -> None:
    if type(expected_state) is not int or expected_state not in (0, 1, 2):
        raise ValueError("expected provisioning state must be 0, 1, or 2")
    if len(data) != PROTOCOL_READY.size:
        raise CompactProtocolError("provisioning acknowledgement is truncated", 8)
    magic, state, reserved = PROTOCOL_READY.unpack(data)
    if magic != PROTOCOL_READY_ACK_MAGIC or state != expected_state or reserved != 0:
        raise CompactProtocolError("provisioning acknowledgement is invalid", 8)


def decode_completion(data: bytes) -> dict[str, Any]:
    """Strictly decode a KFPACK01 completion frame."""
    if len(data) != PROTOCOL_COMPLETION_SIZE:
        raise PackageError("completion frame must be exactly 16 bytes")
    magic, status, reserved = PROTOCOL_COMPLETION.unpack(data)
    if magic != PROTOCOL_COMPLETION_MAGIC or reserved != 0 or \
            status not in PROTOCOL_STATUSES.values():
        raise PackageError("completion frame fields are invalid")
    return {
        "magic": magic,
        "status": status,
        "status_name": _status_name(status),
        "reserved": reserved,
    }


def inspect_package_budget(root: Path, *,
                           limit_bytes: int = COMPACT_PACKAGE_LIMIT_BYTES,
                           enforce: bool = True) -> dict[str, Any]:
    """Measure package regular files exactly and reject links/oversize trees."""
    raw = root.expanduser().absolute()
    root_stat = os.lstat(raw)
    if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("package budget root must be a real directory")
    resolved = raw.resolve(strict=True)
    files = directories = 0
    total_bytes = 0
    file_records: list[dict[str, Any]] = []
    for path, relative, current in _tree_entries(resolved):
        mode = current.st_mode
        if stat.S_ISLNK(mode):
            raise PackageError(f"compact package contains a symlink: {relative}")
        if stat.S_ISDIR(mode):
            directories += 1
            continue
        if not stat.S_ISREG(mode):
            raise PackageError(
                f"compact package contains an unsupported object: {relative}"
            )
        files += 1
        total_bytes += current.st_size
        file_records.append({"path": relative, "size_bytes": current.st_size})
    report = {
        "root": str(resolved),
        "files": files,
        "directories": directories,
        "total_bytes": total_bytes,
        "limit_bytes": int(limit_bytes),
        "within_limit": total_bytes <= int(limit_bytes),
        "file_records": file_records,
    }
    if enforce and total_bytes > limit_bytes:
        raise PackageError(
            f"compact package is {total_bytes} bytes, above the "
            f"{int(limit_bytes)}-byte embedding limit"
        )
    return report


def _validate_inputs(ios_root: Path, ikernel_path: Path, output: Path,
                     disk0s1: Path | None) -> tuple[Path, Path, Path, Path]:
    ios_root, disk_path = resolve_prepared_inputs(ios_root, disk0s1)
    raw_ikernel = ikernel_path.expanduser().absolute()
    _regular_file(raw_ikernel, label="ikernel input")
    ikernel_path = raw_ikernel.resolve(strict=True)
    output = output.expanduser().absolute()
    if os.path.lexists(output):
        raise PackageError(f"output already exists: {output}")
    output_resolved = output.resolve(strict=False)
    for label, protected in (("prepared iOS root", ios_root), ("prepared disk0s1", disk_path)):
        try:
            output_resolved.relative_to(protected)
        except ValueError:
            pass
        else:
            raise PackageError(f"output must not be inside the {label}")
        try:
            protected.relative_to(output_resolved)
        except ValueError:
            pass
        else:
            raise PackageError(f"output must not contain the {label}")
    return ios_root, ikernel_path, output_resolved, disk_path


def _remove_tree(path: Path) -> None:
    if not os.path.lexists(path):
        return
    if os.path.islink(path) or not os.path.isdir(path):
        os.unlink(path)
        return

    def make_directory_writable(directory: Path) -> None:
        try:
            current = os.lstat(directory)
        except FileNotFoundError:
            return
        if stat.S_ISDIR(current.st_mode):
            os.chmod(directory, stat.S_IMODE(current.st_mode) | 0o700)

    make_directory_writable(path)
    for root, directories, _files in os.walk(path, topdown=True, followlinks=False):
        for name in directories:
            make_directory_writable(Path(root) / name)

    def retry(function: Any, failed: str, _error: Any) -> None:
        try:
            os.chmod(failed, 0o700)
        except OSError:
            pass
        function(failed)

    shutil.rmtree(path, onerror=retry)


def _allocated_bytes(path: Path, current: os.stat_result | None = None) -> int:
    current = current or os.lstat(path)
    blocks = getattr(current, "st_blocks", None)
    if blocks is None:
        raise PackageError("host does not report allocated blocks for sparse overlay verification")
    return blocks * 512


def _verify_rootfs_image(path: Path, *, size_bytes: int, expected_sha256: str) -> dict[str, Any]:
    current = _regular_file(path, label="Linux rootfs image")
    if current.st_size != size_bytes:
        raise PackageError("Linux rootfs image size does not match the manifest")
    if current.st_mode & 0o222:
        raise PackageError("Linux rootfs image must be read-only")
    if not _ext4_magic_present(path):
        raise PackageError("Linux rootfs image does not contain an ext4 superblock")
    with path.open("rb") as stream:
        stream.read(1)
    actual_sha256 = sha256_file(path)
    if actual_sha256 != expected_sha256:
        raise PackageError("Linux rootfs image SHA-256 mismatch")
    return {
        "size_bytes": current.st_size,
        "sha256": actual_sha256,
        "permissions": f"{stat.S_IMODE(current.st_mode):04o}",
        "read_only": True,
        "regular_file": True,
    }


def _verify_overlay(path: Path, *, size_bytes: int,
                    expected_sha256: str | None = None) -> dict[str, Any]:
    current = _regular_file(path, label="Linux overlay image")
    if current.st_size != size_bytes:
        raise PackageError("Linux overlay image size does not match the manifest")
    if not current.st_mode & 0o222 or not os.access(path, os.W_OK):
        raise PackageError("Linux overlay image must be writable")
    allocated = _allocated_bytes(path, current)
    if allocated >= size_bytes:
        raise PackageError("Linux overlay image is not sparse")
    actual_sha256 = sha256_file(path)
    if expected_sha256 is not None and actual_sha256 != expected_sha256:
        raise PackageError("Linux overlay image SHA-256 mismatch")
    return {
        "size_bytes": current.st_size,
        "sha256": actual_sha256,
        "permissions": f"{stat.S_IMODE(current.st_mode):04o}",
        "writable": True,
        "regular_file": True,
        "sparse": True,
        "allocated_bytes": allocated,
    }


def _verify_package(output: Path, receipt: dict[str, Any],
                    manifest_bytes: bytes) -> None:
    root_stat = os.lstat(output)
    if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("finished package root is not a directory")
    firmware_path = output / "firmware.json"
    manifest_path = output / "manifest.json"
    for path in (firmware_path, manifest_path):
        _regular_file(path, label="package manifest")
        if path.read_bytes() != manifest_bytes:
            raise PackageError("firmware.json and manifest.json do not contain identical bytes")
    receipt_path = output / "receipt.json"
    linux_receipt_path = output / "linux-rootfs-receipt.json"
    for path in (receipt_path, linux_receipt_path):
        _regular_file(path, label="package receipt")
    receipt_bytes = receipt_path.read_bytes()
    if receipt_bytes != linux_receipt_path.read_bytes():
        raise PackageError("the two package receipt files are not identical")
    if json.loads(receipt_bytes) != receipt:
        raise PackageError("written package receipt does not match the build receipt")
    manifest = json.loads(manifest_bytes)
    if manifest["format"] != 4 or manifest["linuxRootfs"] != "linux-rootfs.ext4" or \
            manifest["overlay"] != "linux-overlay.ext4" or \
            manifest["linuxRootfsReceipt"] != "linux-rootfs-receipt.json":
        raise PackageError("format-4 manifest paths are inconsistent")
    if manifest.get("externalPackage") is not True:
        raise PackageError("format-4 package must declare external delivery")
    if not isinstance(manifest.get("name"), str) or not manifest["name"].strip():
        raise PackageError("format-4 manifest must provide a display name")
    overlay_gib = manifest.get("overlayGiB")
    if not isinstance(overlay_gib, int) or isinstance(overlay_gib, bool) or not 1 <= overlay_gib <= 32:
        raise PackageError("format-4 manifest overlayGiB is invalid")
    overlay_included = manifest.get("overlayIncluded")
    artifacts_overlay_included = manifest["artifacts"].get("overlayIncluded")
    if manifest["artifacts"]["overlayBytes"] != overlay_gib * GIB or \
            manifest["artifacts"].get("overlayGiB") != overlay_gib or \
            not isinstance(overlay_included, bool) or \
            not isinstance(artifacts_overlay_included, bool) or \
            overlay_included != artifacts_overlay_included:
        raise PackageError("format-4 overlay declaration is inconsistent")
    if manifest.get("rootfsSHA256") != manifest["artifacts"]["linuxRootfsSha256"] or \
            manifest.get("overlaySHA256") != manifest["artifacts"]["overlaySha256"]:
        raise PackageError("top-level format-4 hashes do not match artifacts")
    rootfs_verification = _verify_rootfs_image(
        output / manifest["linuxRootfs"],
        size_bytes=manifest["artifacts"]["rootfsBytes"],
        expected_sha256=manifest["artifacts"]["linuxRootfsSha256"],
    )
    if rootfs_verification["sha256"] != manifest["rootfsSHA256"]:
        raise PackageError("top-level Linux rootfs SHA-256 mismatch")
    overlay_path = output / manifest["overlay"]
    if manifest["overlayIncluded"]:
        overlay_verification = _verify_overlay(
            overlay_path,
            size_bytes=manifest["artifacts"]["overlayBytes"],
            expected_sha256=manifest["artifacts"]["overlaySha256"],
        )
        if overlay_verification["sha256"] != manifest["overlaySHA256"]:
            raise PackageError("top-level Linux overlay SHA-256 mismatch")
    elif os.path.lexists(overlay_path):
        raise PackageError("external package must not embed its declared app-created overlay")
    ikernel = output / manifest["ikernelArtifact"]
    ikernel_stat = _regular_file(ikernel, label="staged ikernel artifact")
    if sha256_file(ikernel) != manifest["artifacts"]["ikernelSha256"] or \
            ikernel_stat.st_size != receipt["ikernel"]["size_bytes"]:
        raise PackageError("staged ikernel artifact does not match the manifest")


def build_package(ios_root: Path, ikernel_path: Path, output: Path, *,
                  init_binary: Path | None = None, zig: Path | None = None,
                  mke2fs: Path | None = None, disk0s1: Path | None = None,
                  overlay_bytes: int = DEFAULT_OVERLAY_BYTES,
                  rootfs_bytes: int | None = None,
                  include_overlay: bool = False) -> dict[str, Any]:
    """Stage an external format-4 package with readonly rootfs and overlay plan."""
    signature_policy = signature_policy_report()
    if overlay_bytes < MIN_OVERLAY_BYTES or overlay_bytes > MAX_OVERLAY_BYTES or \
            overlay_bytes % GIB:
        raise PackageError("overlay size must be a whole number between 1 and 32 GiB")
    overlay_gib = overlay_bytes // GIB
    if rootfs_bytes is not None and (
            rootfs_bytes < MIN_ROOTFS_BYTES or rootfs_bytes > MAX_ROOTFS_BYTES or
            rootfs_bytes % EXT4_BLOCK_BYTES):
        raise PackageError("Linux rootfs size must be between 512 MiB and 64 GiB and 4 KiB aligned")
    ios_root, ikernel_path, output, disk0s1 = _validate_inputs(ios_root, ikernel_path, output, disk0s1)
    disk_info = _validate_apfs_image(disk0s1)
    ikernel_bytes = ikernel_path.read_bytes()
    ikernel_elf = inspect_static_aarch64_elf(ikernel_bytes, label="ikernel")
    launchd = _regular_file(ios_root / "sbin/launchd", label="prepared iOS /sbin/launchd")
    if launchd.st_size == 0:
        raise PackageError("prepared iOS /sbin/launchd is empty")
    _tree_usage(ios_root)

    if init_binary is not None:
        raw_init = init_binary.expanduser().absolute()
        _regular_file(raw_init, label="init input")
        init_binary = raw_init.resolve(strict=True)

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(tempfile.mkdtemp(prefix=f".{output.name}.stage-", dir=output.parent))
    stage = temporary / "package"
    stage.mkdir()
    try:
        if init_binary is None:
            init_binary, init_report = build_init_elf(temporary / "init-build", zig=zig)
        else:
            init_data = init_binary.read_bytes()
            init_elf = inspect_static_aarch64_elf(init_data, label="Linux init")
            init_report = {
                "source": str(init_binary),
                "size_bytes": len(init_data),
                "sha256": hashlib.sha256(init_data).hexdigest(),
                "elf": init_elf,
                "externally_built": True,
                "disk_materialization": {
                    "delivery_path": DISK_GUEST_PATH,
                    "seed_path": SEED_GUEST_PATH,
                    "filesystem": "tmpfs",
                    "avoids_overlay_copy_up": True,
                    "persistent": False,
                },
            }

        linux_root = temporary / "linux-rootfs-tree"
        linux_root.mkdir()
        for name in (
            "dev", "disks", "etc", "home", "proc", "root", "run", "sys", "tmp",
            "usr/local/bin", "usr/local/share/kernarium", "var",
        ):
            (linux_root / name).mkdir(parents=True, exist_ok=True)
        (linux_root / "tmp").chmod(0o1777)
        shutil.copytree(ios_root, linux_root / "ios-root", symlinks=True)
        (linux_root / "sbin").mkdir(parents=True, exist_ok=True)
        copied_init = linux_root / "sbin/init"
        shutil.copy2(init_binary, copied_init)
        copied_init.chmod(0o755)
        copied_ikernel = linux_root / "usr/local/bin/ikernel"
        shutil.copy2(ikernel_path, copied_ikernel)
        copied_ikernel.chmod(0o755)
        seed_path = linux_root / SEED_RELATIVE_PATH
        disk_report = write_sparse_seed(disk0s1, seed_path)

        external_ikernel = stage / "ikernel"
        shutil.copy2(ikernel_path, external_ikernel)
        external_ikernel.chmod(0o755)
        ikernel_digest = hashlib.sha256(ikernel_bytes).hexdigest()
        if sha256_file(external_ikernel) != ikernel_digest:
            raise PackageError("separately staged ikernel artifact does not match the in-image ELF")

        required_contents = _required_guest_contents(linux_root)
        guest_tree_hash, guest_files, guest_dirs = _tree_digest(linux_root)
        ios_root_hash = _tree_digest(linux_root / "ios-root")[0]
        plan = plan_rootfs(linux_root)
        if rootfs_bytes is None:
            selected_rootfs_bytes = plan["recommended_bytes"]
        else:
            if rootfs_bytes < plan["minimum_bytes"]:
                raise PackageError(
                    f"requested rootfs size {rootfs_bytes} is below the staged-tree requirement "
                    f"{plan['minimum_bytes']}"
                )
            selected_rootfs_bytes = rootfs_bytes
        plan["selected_bytes"] = selected_rootfs_bytes
        plan["disk0s1_logical_size_bytes"] = disk_info["logical_size_bytes"]
        plan["disk0s1_seed_bytes"] = disk_report["seed_size_bytes"]
        plan["disk0s1_sparse_savings_bytes"] = (
            disk_info["logical_size_bytes"] - disk_report["seed_size_bytes"]
        )

        linux_root_image = stage / "linux-rootfs.ext4"
        rootfs_format = format_ext4_image(
            linux_root, linux_root_image, selected_rootfs_bytes, mke2fs=mke2fs,
        )
        _remove_tree(linux_root)

        overlay = stage / "linux-overlay.ext4"
        with overlay.open("xb") as stream:
            stream.truncate(overlay_bytes)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(overlay, 0o644)

        guest_hash = sha256_file(linux_root_image)
        overlay_verification = _verify_overlay(overlay, size_bytes=overlay_bytes)
        overlay_hash = overlay_verification["sha256"]
        if not include_overlay:
            overlay.unlink()
        manifest = {
            "format": 4,
            "backend": "kernarium-linux-ikernel",
            "name": "iPhone XR · iOS 18.7.13 (22H401)",
            "device": DEVICE_ID,
            "board": BOARD,
            "osVersion": DEVICE["os_version"],
            "build": DEVICE["build"],
            "externalPackage": True,
            "linuxRootfs": "linux-rootfs.ext4",
            "rootfsSHA256": guest_hash,
            "linuxRootfsReceipt": "linux-rootfs-receipt.json",
            "receipt": "receipt.json",
            "overlay": "linux-overlay.ext4",
            "overlaySHA256": overlay_hash,
            "overlayGiB": overlay_gib,
            "overlayIncluded": include_overlay,
            "ikernelArtifact": "ikernel",
            "memoryMiB": 4096,
            "vcpuCount": 4,
            "display": {"width": 828, "height": 1792, "dotsPerInch": 326},
            "hostlink": {"transport": "vsock", "guestPort": 27042, "tcpPort": 0},
            "artifacts": {
                "linuxRootfsSha256": guest_hash,
                "overlaySha256": overlay_hash,
                "overlayBytes": overlay_bytes,
                "overlayGiB": overlay_gib,
                "overlayIncluded": include_overlay,
                "rootfsBytes": selected_rootfs_bytes,
                "rootfsFormat": "ext4",
                "ikernelSha256": ikernel_digest,
                "initSha256": init_report["sha256"],
                "iosRootSha256": ios_root_hash,
                "disk0s1SeedPath": SEED_GUEST_PATH,
                "disk0s1SeedSha256": disk_report["seed_sha256"],
                "disk0s1LogicalBytes": disk_info["logical_size_bytes"],
                "disk0s1DeliveryPath": DISK_GUEST_PATH,
            },
            "execution": {
                "androidGuestBuilt": False,
                "linuxInitExecutionProven": False,
                "ikernelExecutionProven": False,
                "iosLaunchdExecutionProven": False,
                "springboardVisible": False,
            },
        }
        manifest_bytes = (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("utf-8")
        (stage / "firmware.json").write_bytes(manifest_bytes)
        (stage / "manifest.json").write_bytes(manifest_bytes)

        rootfs_allocated = getattr(os.lstat(linux_root_image), "st_blocks", None)
        receipt = {
            "schema": 1,
            "scope": "external format-4 package with readonly ext4 Linux rootfs, complete prepared iOS root, lossless sparse APFS disk0s1 seed, and declared app-created sparse overlay; no guest code executed",
            "delivery": {
                "kind": "external-format4-folder",
                "importable_folder": True,
                "ipa_embedded": False,
                "ipa_embed_limit_bytes": IPA_EMBED_LIMIT_BYTES,
                "overlay_included": include_overlay,
                "overlay_created_by": "packager" if include_overlay else "app-on-import",
            },
            "target": {
                "device": DEVICE_ID,
                "board": BOARD,
                "os_version": DEVICE["os_version"],
                "build": DEVICE["build"],
            },
            "source_pins": {
                "kernarium": {"repository": KERNARIUM["repository"], "commit": KERNARIUM["commit"]},
                "ikernel": {"repository": IKERNEL["repository"], "commit": IKERNEL["commit"]},
            },
            "rootfs_plan": plan,
            "linux_rootfs_image": {
                "path": "linux-rootfs.ext4",
                "format": rootfs_format["format"],
                "size_bytes": rootfs_format["size_bytes"],
                "sha256": guest_hash,
                "permissions": "0444",
                "read_only": True,
                "regular_file": True,
                "allocated_bytes": rootfs_allocated * 512 if rootfs_allocated is not None else None,
            },
            "guest_tree": {
                "sha256": guest_tree_hash,
                "files": guest_files,
                "directories": guest_dirs,
                "required_contents": required_contents,
            },
            "ios_root": {
                "source": str(ios_root),
                "path": "/ios-root inside linux-rootfs.ext4",
                "sha256": ios_root_hash,
            },
            "disk0s1": {
                "source_path": str(disk0s1),
                "delivery_path": DISK_GUEST_PATH,
                **disk_report,
            },
            "ikernel": {
                "source_path": str(ikernel_path),
                "source_commit": IKERNEL["commit"],
                "artifact_path": "ikernel",
                "in_image_path": "/usr/local/bin/ikernel",
                "size_bytes": len(ikernel_bytes),
                "sha256": ikernel_digest,
                "elf": ikernel_elf,
            },
            "linux_init": {
                **init_report,
                "in_image_path": "/sbin/init",
                "uses_direct_linux_syscalls": True,
                "panel_arguments": ["--panel-port", "0", "--panel-vsock-port", "27042"],
            },
            "overlay": {
                "path": "linux-overlay.ext4",
                "size_bytes": overlay_bytes,
                "size_gib": overlay_gib,
                "sha256": overlay_hash,
                "permissions": "0644",
                "writable": True,
                "sparse": True,
                "allocated_bytes": overlay_verification["allocated_bytes"],
                "disposable": True,
                "included": include_overlay,
                "created_by": "packager" if include_overlay else "app-on-import",
            },
            "manifest": {
                "path": "firmware.json",
                "sha256": hashlib.sha256(manifest_bytes).hexdigest(),
                "compatibility_path": "manifest.json",
                "compatibility_sha256": hashlib.sha256(manifest_bytes).hexdigest(),
            },
            "guest_execution_proven": False,
            "ios_userspace_boot_proven": False,
            "springboard_visible": False,
            "touch_verified": False,
            **signature_policy,
        }
        receipt_text = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
        (stage / "linux-rootfs-receipt.json").write_text(receipt_text, encoding="utf-8")
        (stage / "receipt.json").write_text(receipt_text, encoding="utf-8")
        stage.rename(output)
        _verify_package(output, receipt, manifest_bytes)
        return receipt
    finally:
        if temporary.exists():
            _remove_tree(temporary)


def fcs_key_report(fcs_key_path: Path) -> dict[str, Any]:
    """Verify the pinned public 22H401 FCS key embedded for offline fwprep."""
    raw = fcs_key_path.expanduser().absolute()
    _regular_file(raw, label="pinned 22H401 FCS key")
    path = raw.resolve(strict=True)
    data = path.read_bytes()
    digest = hashlib.sha256(data).hexdigest()
    if len(data) != FCS_KEY_BYTES or digest != FCS_KEY_SHA256:
        raise PackageError("pinned 22H401 FCS key does not match firmware/sources.json")
    if not data.startswith(b"-----BEGIN PRIVATE KEY-----\n") or \
            not data.endswith(b"-----END PRIVATE KEY-----\n"):
        raise PackageError("pinned 22H401 FCS key is not a PEM private key")
    aea_names = tuple(
        member["name"] for member in COMPACT_MEMBERS
        if member["name"].endswith(".aea")
    )
    if tuple(FCS_KEY["applicable_files"]) != aea_names:
        raise PackageError("pinned 22H401 FCS key AEA coverage is inconsistent")
    return {
        "source_path": str(path),
        "source_url": FCS_KEY["source_url"],
        "sha256": digest,
        "size_bytes": len(data),
        "applicable_files": list(FCS_KEY["applicable_files"]),
        "in_image_path": COMPACT_FCS_KEY_GUEST_PATH,
        "cache_paths": list(COMPACT_FCS_KEY_CACHE_PATHS),
        "cache_mode": "0600",
    }


def _required_compact_guest_contents(root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for relative in (
        "sbin/init",
        "usr/local/bin/ikernel",
        "usr/local/bin/fwprep",
        COMPACT_EXT4_SEED_RELATIVE_PATH,
        COMPACT_FCS_KEY_RELATIVE_PATH,
    ):
        path = root / relative
        current = _regular_file(path, label=f"staged compact Linux root /{relative}")
        records.append({
            "path": "/" + relative,
            "size_bytes": current.st_size,
            "sha256": sha256_file(path),
            "executable": bool(current.st_mode & 0o111),
        })
    return records


def _verify_compact_rootfs_image(path: Path, *, size_bytes: int,
                                 expected_sha256: str) -> dict[str, Any]:
    current = _regular_file(path, label="compact Linux EROFS image")
    _validate_compact_rootfs_image_size(current.st_size)
    if current.st_size != size_bytes:
        raise PackageError("compact Linux EROFS image size does not match the manifest")
    if current.st_mode & 0o222:
        raise PackageError("compact Linux EROFS image must be read-only")
    if not _erofs_magic_present(path):
        raise PackageError("compact Linux rootfs does not contain an EROFS superblock")
    actual_sha256 = sha256_file(path)
    if actual_sha256 != expected_sha256:
        raise PackageError("compact Linux EROFS image SHA-256 mismatch")
    return {
        "size_bytes": current.st_size,
        "sha256": actual_sha256,
        "permissions": f"{stat.S_IMODE(current.st_mode):04o}",
        "read_only": True,
        "regular_file": True,
    }


def _verify_compact_package(output: Path, receipt: dict[str, Any],
                            manifest_bytes: bytes) -> None:
    root_stat = os.lstat(output)
    if stat.S_ISLNK(root_stat.st_mode) or not stat.S_ISDIR(root_stat.st_mode):
        raise PackageError("finished compact package root is not a directory")
    firmware_path = output / "firmware.json"
    manifest_path = output / "manifest.json"
    for path in (firmware_path, manifest_path):
        _regular_file(path, label="compact package manifest")
        if path.read_bytes() != manifest_bytes:
            raise PackageError(
                "compact firmware.json and manifest.json do not contain identical bytes"
            )
    receipt_path = output / "receipt.json"
    linux_receipt_path = output / "linux-rootfs-receipt.json"
    for path in (receipt_path, linux_receipt_path):
        _regular_file(path, label="compact package receipt")
    receipt_bytes = receipt_path.read_bytes()
    if receipt_bytes != linux_receipt_path.read_bytes():
        raise PackageError("the two compact package receipt files are not identical")
    try:
        written_receipt = json.loads(receipt_bytes)
    except json.JSONDecodeError as error:
        raise PackageError("compact package receipt is not valid JSON") from error
    if written_receipt != receipt:
        raise PackageError("written compact package receipt does not match the build receipt")
    try:
        manifest = json.loads(manifest_bytes)
    except json.JSONDecodeError as error:
        raise PackageError("compact package manifest is not valid JSON") from error
    runtime = manifest.get("linuxRuntime")
    idroidmony_runtime = runtime == COMPACT_RUNTIME_IDROIDMONY_JIT
    expected_backend = (
        COMPACT_BACKEND_IDROIDMONY_JIT
        if idroidmony_runtime else COMPACT_BACKEND_KERNARIUM
    )
    if manifest.get("format") != 4 or \
            manifest.get("packageMode") != "compact-image-boot" or \
            manifest.get("backend") != expected_backend or \
            (not idroidmony_runtime and runtime is not None) or \
            manifest.get("externalPackage") is not True:
        raise PackageError("compact manifest identity or delivery mode is inconsistent")
    if manifest.get("linuxRootfs") != COMPACT_ROOTFS_FILENAME or \
            manifest.get("rootfsFormat") != COMPACT_ROOTFS_FORMAT or \
            manifest.get("linuxRootfsReceipt") != "linux-rootfs-receipt.json" or \
            manifest.get("receipt") != "receipt.json":
        raise PackageError("compact manifest rootfs paths are inconsistent")
    if manifest.get("imageInit") != COMPACT_IMAGE_INIT or \
            manifest.get("dataDisk") != COMPACT_DATA_FILENAME or \
            manifest.get("dataDiskGiB") != COMPACT_DATA_GIB or \
            manifest.get("dataLayout") != COMPACT_DATA_LAYOUT or \
            manifest.get("overlayGiB") != COMPACT_DATA_GIB or \
            manifest.get("overlayIncluded") is not False:
        raise PackageError("compact manifest API-65 data disk declaration is invalid")
    if idroidmony_runtime:
        if manifest.get("kernelArtifact") != COMPACT_KERNEL_ARTIFACT or \
                manifest.get("initrdArtifact") != COMPACT_INITRD_ARTIFACT or \
                manifest.get("hostlink") != COMPACT_IDROIDMONY_HOSTLINK or \
                manifest.get("hostBattery") != {
                    "transport": "named-virtio-console",
                    "console": COMPACT_IDROIDMONY_DEV_CONSOLE,
                    "consoleFallback": COMPACT_IDROIDMONY_DEV_FALLBACK,
                    "ikernelSocket": "/run/battery.sock",
                    "wireMagic": "IDBT",
                    "wireBytes": 40,
                    "reportBytes": 36,
                    "firstReportBeforeLaunchd": True,
                    "refreshSeconds": 15,
                    "temperatureVoltageCurrentAndCharge": "unavailable",
                }:
            raise PackageError(
                "iDroidmony compact manifest kernel/initrd/hostlink/battery declaration is invalid"
            )
    elif manifest.get("hostlink") != {
            "transport": "vsock", "guestPort": 27042, "tcpPort": 0}:
        raise PackageError("compact manifest hostlink declaration is invalid")
    for forbidden in ("overlay", "overlaySHA256"):
        if forbidden in manifest:
            raise PackageError(f"compact manifest must omit top-level {forbidden}")
    artifacts = manifest.get("artifacts")
    if not isinstance(artifacts, dict):
        raise PackageError("compact manifest artifacts are missing")
    if "overlaySha256" in artifacts or artifacts.get("overlayIncluded") is not False:
        raise PackageError("compact manifest artifacts must omit embedded overlay hashes")
    expected_disk_bytes = COMPACT_DATA_GIB * GIB
    if artifacts.get("dataDiskGiB") != COMPACT_DATA_GIB or \
            artifacts.get("dataLayout") != COMPACT_DATA_LAYOUT or \
            artifacts.get("dataDiskBytes") != expected_disk_bytes or \
            artifacts.get("overlayGiB") != COMPACT_DATA_GIB or \
            artifacts.get("overlayBytes") != expected_disk_bytes or \
            artifacts.get("imageBootApiVersion") != COMPACT_IMAGE_BOOT_API_VERSION or \
            artifacts.get("rootfsFormat") != COMPACT_ROOTFS_FORMAT:
        raise PackageError("compact manifest artifact metadata is inconsistent")
    if manifest.get("rootfsSHA256") != artifacts.get("linuxRootfsSha256"):
        raise PackageError("compact top-level rootfs SHA-256 does not match artifacts")
    rootfs_bytes = artifacts.get("rootfsBytes")
    if isinstance(rootfs_bytes, bool) or not isinstance(rootfs_bytes, int):
        raise PackageError("compact rootfsBytes must be an integer")
    rootfs = _verify_compact_rootfs_image(
        output / COMPACT_ROOTFS_FILENAME,
        size_bytes=rootfs_bytes,
        expected_sha256=artifacts["linuxRootfsSha256"],
    )
    if rootfs["sha256"] != manifest["rootfsSHA256"]:
        raise PackageError("compact top-level rootfs SHA-256 mismatch")
    if idroidmony_runtime:
        kernel = output / COMPACT_KERNEL_ARTIFACT
        initrd = output / COMPACT_INITRD_ARTIFACT
        kernel_report = inspect_arm64_linux_image(kernel)
        initrd_report = inspect_idroidmony_initramfs(initrd)
        if artifacts.get("kernelBytes") != kernel_report["size_bytes"] or \
                artifacts.get("kernelSha256") != kernel_report["sha256"] or \
                artifacts.get("initrdBytes") != initrd_report["size_bytes"] or \
                artifacts.get("initrdSha256") != initrd_report["sha256"]:
            raise PackageError("iDroidmony kernel or initrd metadata does not match staged files")
        if receipt.get("linux_runtime") != COMPACT_RUNTIME_IDROIDMONY_JIT or \
                receipt.get("kernel", {}).get("sha256") != kernel_report["sha256"] or \
                receipt.get("kernel", {}).get("size_bytes") != kernel_report["size_bytes"] or \
                receipt.get("initrd", {}).get("sha256") != initrd_report["sha256"] or \
                receipt.get("initrd", {}).get("size_bytes") != initrd_report["size_bytes"] or \
                receipt.get("initrd", {}).get("mount_init", {}).get("sha256") != \
                    initrd_report["init_sha256"] or \
                receipt.get("initrd", {}).get("mount_init", {}).get("size_bytes") != \
                    initrd_report["init_size_bytes"]:
            raise PackageError("iDroidmony kernel/initrd receipt metadata is inconsistent")
        battery = receipt.get("linux_init", {}).get("host_battery")
        if battery != {
                "transport": "host-dev-virtio-console-to-ikernel-unix-socket",
                "console": COMPACT_IDROIDMONY_DEV_CONSOLE,
                "console_fallback": COMPACT_IDROIDMONY_DEV_FALLBACK,
                "socket_path": "/run/battery.sock",
                "magic": "IDBT",
                "wire_record_bytes": 40,
                "report_bytes": 36,
                "first_report_before_launchd": True,
                "refresh_seconds": 15,
                "readings": ["percent", "status", "plugged", "present"],
                "unavailable_fields": ["temperature", "voltage", "current", "charge", "cycles"],
        }:
            raise PackageError("iDroidmony host battery ABI receipt is inconsistent")
        launchd_arguments = receipt.get("linux_init", {}).get("launchd_arguments")
        if not isinstance(launchd_arguments, list) or \
                "--battery-socket" not in launchd_arguments or \
                "/run/battery.sock" not in launchd_arguments or \
                launchd_arguments.index("--battery-socket") + 1 >= len(launchd_arguments) or \
                launchd_arguments[launchd_arguments.index("--battery-socket") + 1] != "/run/battery.sock":
            raise PackageError("iDroidmony ikernel battery socket argument is missing or invalid")
    for absent in (COMPACT_DATA_FILENAME, "linux-overlay.ext4"):
        if os.path.lexists(output / absent):
            raise PackageError(f"compact package must not embed data disk artifact {absent}")
    ikernel = output / "ikernel"
    fwprep = output / "fwprep"
    for path, label, expected_size, expected_sha in (
        (ikernel, "staged compact ikernel artifact",
         receipt.get("ikernel", {}).get("size_bytes"),
         artifacts.get("ikernelSha256")),
        (fwprep, "staged compact fwprep artifact",
         receipt.get("fwprep", {}).get("size_bytes"),
         artifacts.get("fwprepSha256")),
    ):
        current = _regular_file(path, label=label)
        if not isinstance(expected_sha, str) or \
                sha256_file(path) != expected_sha or \
                current.st_size != expected_size or \
                (os.name == "posix" and (current.st_mode & 0o111) == 0):
            raise PackageError(f"{label} does not match the manifest")
    digest_names = [
        "initSha256", "fwprepSha256", "ikernelSha256", "fcsKeySha256",
    ]
    if idroidmony_runtime:
        digest_names.extend(("kernelSha256", "initrdSha256"))
    for value_name in digest_names:
        value = artifacts.get(value_name)
        if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
            raise PackageError(f"compact artifact {value_name} is not a SHA-256 digest")
    fcs_key = receipt.get("fcs_key", {})
    if artifacts.get("fcsKeySha256") != fcs_key.get("sha256") or \
            artifacts.get("fcsKeyBytes") != fcs_key.get("size_bytes") or \
            fcs_key.get("sha256") != FCS_KEY_SHA256 or \
            fcs_key.get("size_bytes") != FCS_KEY_BYTES or \
            fcs_key.get("in_image_path") != COMPACT_FCS_KEY_GUEST_PATH or \
            fcs_key.get("cache_paths") != list(COMPACT_FCS_KEY_CACHE_PATHS) or \
            fcs_key.get("cache_mode") != "0600":
        raise PackageError("compact offline FCS key metadata is inconsistent")
    seed_bytes = artifacts.get("compactDataSeedBytes")
    seed_sha = artifacts.get("compactDataSeedSha256")
    data_partition = receipt.get("data_partition", {})
    layout = compact_disk_layout(COMPACT_DATA_GIB)
    if isinstance(seed_bytes, bool) or not isinstance(seed_bytes, int) or \
            seed_bytes <= 0 or seed_sha != data_partition.get("seed_sha256") or \
            seed_bytes != data_partition.get("seed_size_bytes") or \
            data_partition.get("partition_bytes") != layout["partition_bytes"] or \
            data_partition.get("disk_bytes") != layout["disk_bytes"]:
        raise PackageError("compact data seed metadata is inconsistent")
    manifest_report = receipt.get("manifest", {})
    manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
    if manifest_report.get("sha256") != manifest_hash or \
            manifest_report.get("compatibility_sha256") != manifest_hash:
        raise PackageError("compact manifest receipt digest mismatch")
    budget = inspect_package_budget(output)
    recorded_budget = receipt.get("package_budget", {})
    if recorded_budget.get("transfer_bytes") != budget["total_bytes"] or \
            recorded_budget.get("limit_bytes") != COMPACT_PACKAGE_LIMIT_BYTES or \
            budget["total_bytes"] > COMPACT_PACKAGE_LIMIT_BYTES:
        raise PackageError("compact package embedding budget does not match measured files")
    if idroidmony_runtime and (
            recorded_budget.get("files") != budget["files"] or
            recorded_budget.get("file_records") != budget["file_records"]):
        raise PackageError(
            "iDroidmony package budget file records do not match measured files"
        )
    if receipt.get("linux_init", {}).get("sha256") != artifacts.get("initSha256"):
        raise PackageError("compact init receipt digest mismatch")
    if receipt.get("linux_init", {}).get("in_image_path") != COMPACT_IMAGE_INIT:
        raise PackageError("compact init receipt path mismatch")
    if idroidmony_runtime:
        if receipt.get("linux_init", {}).get("runtime") != COMPACT_RUNTIME_IDROIDMONY_JIT or \
                receipt.get("linux_init", {}).get("upload_transport") != "virtio-console" or \
                receipt.get("linux_init", {}).get("panel_arguments") != [
                    "--panel-port", "0", "--panel-socket", COMPACT_IDROIDMONY_PANEL_SOCKET]:
            raise PackageError("iDroidmony compact init transport metadata is inconsistent")
    if receipt.get("guest_execution_proven") is not False or \
            receipt.get("ios_userspace_boot_proven") is not False:
        raise PackageError("compact builder must not claim guest execution proof")


def verify_compact_package_directory(output: Path) -> dict[str, Any]:
    """Revalidate a compact package before embedding or importing it."""
    output = output.expanduser().absolute()
    _reject_symlink_directory(output, label="compact package")
    manifest_path = output / "firmware.json"
    receipt_path = output / "receipt.json"
    manifest_file = _regular_file(manifest_path, label="compact package manifest")
    receipt_file = _regular_file(receipt_path, label="compact package receipt")
    if manifest_file.st_size > 1 * MIB or receipt_file.st_size > 8 * MIB:
        raise PackageError("compact package metadata exceeds the verifier bounds")
    manifest_bytes = manifest_path.read_bytes()
    try:
        manifest = json.loads(manifest_bytes)
        receipt = json.loads(receipt_path.read_bytes())
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise PackageError("compact package metadata is not valid UTF-8 JSON") from error
    if not isinstance(manifest, dict) or not isinstance(receipt, dict):
        raise PackageError("compact package metadata must contain JSON objects")
    _verify_compact_package(output.resolve(strict=True), receipt, manifest_bytes)
    budget = inspect_package_budget(output)
    return {"manifest": manifest, "receipt": receipt, "package_budget": budget}


def build_compact_package(ikernel_path: Path, fwprep_path: Path, output: Path, *,
                          fcs_key_path: Path | None = None,
                          init_binary: Path | None = None,
                          zig: Path | None = None,
                          mke2fs: Path | None = None,
                          mkfs_erofs: Path | None = None,
                          vgpu_runtime: Path | None = None,
                          runtime: str = COMPACT_RUNTIME_KERNARIUM,
                          kernel_path: Path | None = None,
                          data_gib: int = COMPACT_DATA_GIB) -> dict[str, Any]:
    """Stage the compact API-65 EROFS image, data seed, and PIN-backed inputs."""
    signature_policy = signature_policy_report()
    if runtime not in COMPACT_RUNTIMES:
        raise PackageError(f"unsupported compact Linux runtime: {runtime}")
    idroidmony_runtime = runtime == COMPACT_RUNTIME_IDROIDMONY_JIT
    if data_gib != COMPACT_DATA_GIB:
        raise PackageError("compact image-boot package requires a 48 GiB data disk")
    layout = compact_disk_layout(data_gib)
    raw_ikernel = ikernel_path.expanduser().absolute()
    _regular_file(raw_ikernel, label="compact ikernel input")
    ikernel_path = raw_ikernel.resolve(strict=True)
    raw_fwprep = fwprep_path.expanduser().absolute()
    _regular_file(raw_fwprep, label="compact fwprep input")
    fwprep_path = raw_fwprep.resolve(strict=True)
    if idroidmony_runtime:
        if kernel_path is None:
            raise PackageError("iDroidmony JIT compact package requires --kernel")
        raw_kernel = kernel_path.expanduser().absolute()
        _regular_file(raw_kernel, label="iDroidmony Linux kernel input")
        kernel_path = raw_kernel.resolve(strict=True)
    else:
        if kernel_path is not None:
            raise PackageError("--kernel is only valid with --runtime idroidmony-jit")
        kernel_path = None
    raw_output = output.expanduser().absolute()
    if os.path.lexists(raw_output):
        raise PackageError(f"output already exists: {raw_output}")
    output = raw_output.resolve(strict=False)
    compact_inputs = [
        ("compact ikernel input", ikernel_path),
        ("compact fwprep input", fwprep_path),
    ]
    if kernel_path is not None:
        compact_inputs.append(("iDroidmony Linux kernel input", kernel_path))
    for label, input_path in compact_inputs:
        try:
            input_path.relative_to(output)
        except ValueError:
            pass
        else:
            raise PackageError(f"output must not contain the {label}")
    ikernel_bytes = ikernel_path.read_bytes()
    ikernel_elf = inspect_static_aarch64_elf(ikernel_bytes, label="compact ikernel")
    if vgpu_runtime is not None:
        if init_binary is not None:
            raise PackageError("optional vGPU requires the built-in compact initializer")
        if b"--gpu-optional\x00" not in ikernel_bytes:
            raise PackageError("optional vGPU requires an ikernel built with optional GPU attach")
    fwprep_bytes = fwprep_path.read_bytes()
    fwprep_elf = inspect_static_aarch64_elf(fwprep_bytes, label="compact fwprep")
    kernel_bytes = kernel_path.read_bytes() if kernel_path is not None else None
    kernel_report = (
        inspect_arm64_linux_image(kernel_path)
        if kernel_path is not None else None
    )
    if fcs_key_path is None:
        raise PackageError("compact image-boot package requires a pinned FCS key input")
    fcs_key = fcs_key_report(fcs_key_path)
    if init_binary is not None:
        raw_init = init_binary.expanduser().absolute()
        _regular_file(raw_init, label="compact init input")
        init_binary = raw_init.resolve(strict=True)

    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(
        tempfile.mkdtemp(prefix=f".{output.name}.compact-stage-", dir=output.parent)
    )
    stage = temporary / "package"
    stage.mkdir()
    try:
        if init_binary is None:
            if idroidmony_runtime:
                init_binary, init_report = build_idroidmony_init_elf(
                    temporary / "init-build", zig=zig,
                )
            else:
                init_binary, init_report = build_compact_init_elf(
                    temporary / "init-build", zig=zig,
                )
        else:
            init_data = init_binary.read_bytes()
            init_elf = inspect_static_aarch64_elf(init_data, label="compact Linux init")
            init_report = {
                "source": str(init_binary),
                "size_bytes": len(init_data),
                "sha256": hashlib.sha256(init_data).hexdigest(),
                "elf": init_elf,
                "externally_built": True,
                "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
                "data_materialization": {
                    "filesystem": "ext4",
                    "mount_path": "/disks",
                    "seed_path": COMPACT_EXT4_SEED_GUEST_PATH,
                    "upload_directory": PROTOCOL_TEMP_DIRECTORY,
                    "persistent": True,
                    "avoids_tmpfs_upload": True,
                },
            }
        initramfs_init_binary: Path | None = None
        initramfs_init_report: dict[str, Any] | None = None
        if idroidmony_runtime:
            initramfs_init_binary, initramfs_init_report = \
                build_idroidmony_initramfs_init_elf(
                    temporary / "initramfs-init-build", zig=zig,
                )

        linux_root = temporary / "compact-linux-root"
        linux_root.mkdir()
        root_directories = [
            "dev", "disks", "proc", "sys", "sbin",
            "usr/local/bin", "usr/local/share/kernarium",
        ]
        if idroidmony_runtime:
            root_directories.append("run")
        for name in root_directories:
            (linux_root / name).mkdir(parents=True, exist_ok=True)
        copied_init = linux_root / "sbin/init"
        shutil.copy2(init_binary, copied_init)
        copied_init.chmod(0o755)
        copied_ikernel = linux_root / "usr/local/bin/ikernel"
        shutil.copy2(ikernel_path, copied_ikernel)
        copied_ikernel.chmod(0o755)
        copied_fwprep = linux_root / "usr/local/bin/fwprep"
        shutil.copy2(fwprep_path, copied_fwprep)
        copied_fwprep.chmod(0o755)
        copied_fcs_key = linux_root / COMPACT_FCS_KEY_RELATIVE_PATH
        shutil.copy2(Path(fcs_key["source_path"]), copied_fcs_key)
        copied_fcs_key.chmod(0o444)
        vgpu_report = None
        if vgpu_runtime is not None:
            vgpu_report = stage_vgpu_payload(vgpu_runtime, linux_root)
        seed_path, seed_report = format_compact_ext4_seed(
            data_gib, temporary / "seed-build", mke2fs=mke2fs,
        )
        embedded_seed = linux_root / COMPACT_EXT4_SEED_RELATIVE_PATH
        shutil.copy2(seed_path, embedded_seed)
        embedded_seed.chmod(0o444)

        required_contents = _required_compact_guest_contents(linux_root)
        guest_tree_hash, guest_files, guest_dirs = _tree_digest(linux_root)
        root_image = stage / COMPACT_ROOTFS_FILENAME
        rootfs_format = format_erofs_image(
            linux_root, root_image, mkfs_erofs=mkfs_erofs,
        )
        _remove_tree(linux_root)
        rootfs_sha = sha256_file(root_image)

        external_ikernel = stage / "ikernel"
        shutil.copy2(ikernel_path, external_ikernel)
        external_ikernel.chmod(0o755)
        external_fwprep = stage / "fwprep"
        shutil.copy2(fwprep_path, external_fwprep)
        external_fwprep.chmod(0o755)
        ikernel_sha = hashlib.sha256(ikernel_bytes).hexdigest()
        fwprep_sha = hashlib.sha256(fwprep_bytes).hexdigest()
        if sha256_file(external_ikernel) != ikernel_sha or \
                sha256_file(external_fwprep) != fwprep_sha:
            raise PackageError("separately staged compact artifacts do not match inputs")
        external_kernel: Path | None = None
        initrd_report: dict[str, Any] | None = None
        if idroidmony_runtime:
            if kernel_path is None or kernel_bytes is None or kernel_report is None:
                raise PackageError("iDroidmony kernel input was not prepared")
            external_kernel = stage / COMPACT_KERNEL_ARTIFACT
            shutil.copy2(kernel_path, external_kernel)
            external_kernel.chmod(0o444)
            staged_kernel_report = inspect_arm64_linux_image(external_kernel)
            if staged_kernel_report["sha256"] != kernel_report["sha256"] or \
                    staged_kernel_report["size_bytes"] != len(kernel_bytes):
                raise PackageError("staged iDroidmony Linux kernel does not match its input")
            if initramfs_init_binary is None or initramfs_init_report is None:
                raise PackageError("iDroidmony initramfs mount init was not prepared")
            initrd_report = build_idroidmony_initramfs(
                initramfs_init_binary,
                stage / COMPACT_INITRD_ARTIFACT,
            )
            if initrd_report["init_sha256"] != initramfs_init_report["sha256"]:
                raise PackageError("iDroidmony initrd does not contain the compiled mount init")
        if _logical_file_size(seed_path) != seed_report["seed_size_bytes"]:
            raise PackageError("compact data seed size does not match its report")

        backend_name = (
            COMPACT_BACKEND_IDROIDMONY_JIT
            if idroidmony_runtime else COMPACT_BACKEND_KERNARIUM
        )
        hostlink = (
            dict(COMPACT_IDROIDMONY_HOSTLINK)
            if idroidmony_runtime else {
                "transport": "vsock", "guestPort": 27042, "tcpPort": 0,
            }
        )
        manifest = {
            "format": 4,
            "packageMode": "compact-image-boot",
            "backend": backend_name,
            "name": "iPhone XR · iOS 18.7.13 (22H401)",
            "device": DEVICE_ID,
            "board": BOARD,
            "osVersion": DEVICE["os_version"],
            "build": DEVICE["build"],
            "externalPackage": True,
            "linuxRootfs": COMPACT_ROOTFS_FILENAME,
            "rootfsFormat": COMPACT_ROOTFS_FORMAT,
            "rootfsSHA256": rootfs_sha,
            "linuxRootfsReceipt": "linux-rootfs-receipt.json",
            "receipt": "receipt.json",
            "imageInit": COMPACT_IMAGE_INIT,
            "dataDisk": COMPACT_DATA_FILENAME,
            "dataDiskGiB": COMPACT_DATA_GIB,
            "dataLayout": COMPACT_DATA_LAYOUT,
            "overlayGiB": COMPACT_DATA_GIB,
            "overlayIncluded": False,
            "ikernelArtifact": "ikernel",
            "memoryMiB": 4096,
            "vcpuCount": 4,
            "display": {"width": 828, "height": 1792, "dotsPerInch": 326},
            "hostlink": hostlink,
            "artifacts": {
                "linuxRootfsSha256": rootfs_sha,
                "rootfsBytes": rootfs_format["size_bytes"],
                "rootfsFormat": COMPACT_ROOTFS_FORMAT,
                "dataDiskGiB": COMPACT_DATA_GIB,
                "dataLayout": COMPACT_DATA_LAYOUT,
                "dataDiskBytes": layout["disk_bytes"],
                "overlayGiB": COMPACT_DATA_GIB,
                "overlayBytes": layout["disk_bytes"],
                "overlayIncluded": False,
                "imageBootApiVersion": COMPACT_IMAGE_BOOT_API_VERSION,
                "compactDataSeedBytes": seed_report["seed_size_bytes"],
                "compactDataSeedSha256": seed_report["seed_sha256"],
                "ikernelSha256": ikernel_sha,
                "initSha256": init_report["sha256"],
                "fwprepSha256": fwprep_sha,
                "fcsKeySha256": fcs_key["sha256"],
                "fcsKeyBytes": fcs_key["size_bytes"],
            },
            "execution": {
                "androidGuestBuilt": False,
                "linuxInitExecutionProven": False,
                "ikernelExecutionProven": False,
                "iosLaunchdExecutionProven": False,
                "springboardVisible": False,
            },
        }
        if idroidmony_runtime:
            if kernel_report is None or initrd_report is None:
                raise PackageError("iDroidmony kernel/initrd reports are missing")
            manifest.update({
                "linuxRuntime": COMPACT_RUNTIME_IDROIDMONY_JIT,
                "kernelArtifact": COMPACT_KERNEL_ARTIFACT,
                "initrdArtifact": COMPACT_INITRD_ARTIFACT,
            })
            manifest["artifacts"].update({
                "kernelSha256": kernel_report["sha256"],
                "kernelBytes": kernel_report["size_bytes"],
                "initrdSha256": initrd_report["sha256"],
                "initrdBytes": initrd_report["size_bytes"],
            })
            manifest["hostBattery"] = {
                "transport": "named-virtio-console",
                "console": COMPACT_IDROIDMONY_DEV_CONSOLE,
                "consoleFallback": COMPACT_IDROIDMONY_DEV_FALLBACK,
                "ikernelSocket": "/run/battery.sock",
                "wireMagic": "IDBT",
                "wireBytes": 40,
                "reportBytes": 36,
                "firstReportBeforeLaunchd": True,
                "refreshSeconds": 15,
                "temperatureVoltageCurrentAndCharge": "unavailable",
            }
        manifest_bytes = (
            json.dumps(manifest, indent=2, sort_keys=True) + "\n"
        ).encode("utf-8")
        (stage / "firmware.json").write_bytes(manifest_bytes)
        (stage / "manifest.json").write_bytes(manifest_bytes)
        manifest_hash = hashlib.sha256(manifest_bytes).hexdigest()
        rootfs_allocated = getattr(os.lstat(root_image), "st_blocks", None)
        linux_init_report: dict[str, Any] = {
            **init_report,
            "in_image_path": COMPACT_IMAGE_INIT,
            "uses_direct_linux_syscalls": True,
            "upload_vsock_port": PROTOCOL_UPLOAD_VSOCK_PORT,
            "upload_member_order": [
                member["name"] for member in COMPACT_MEMBERS
            ],
            "prepared_marker_path": PREPARED_MARKER_PATH,
            "fwprep_install_arguments": [
                "install", "-firmware", PROTOCOL_TEMP_DIRECTORY,
                "-root", COMPACT_IOS_ROOT_PATH,
                "-ikernel", "/usr/local/bin/ikernel",
                "-device", FWPREP_DEVICE_KEY,
            ],
            "fwprep_data_arguments": [
                "data", "-root", COMPACT_IOS_ROOT_PATH,
                "-ikernel", "/usr/local/bin/ikernel",
            ],
            "panel_arguments": [
                "--panel-port", "0", "--panel-vsock-port", "27042",
            ],
            "launchd_arguments": [
                "--root", COMPACT_IOS_ROOT_PATH,
                "--panel-port", "0", "--panel-vsock-port", "27042",
                "/sbin/launchd",
            ],
        }
        if idroidmony_runtime:
            linux_init_report.pop("upload_vsock_port", None)
            linux_init_report.update({
                "runtime": COMPACT_RUNTIME_IDROIDMONY_JIT,
                "upload_transport": "virtio-console",
                "upload_console": COMPACT_IDROIDMONY_UPLOAD_CONSOLE,
                "upload_fallback": COMPACT_IDROIDMONY_UPLOAD_FALLBACK,
                "panel_console": COMPACT_IDROIDMONY_PANEL_CONSOLE,
                "panel_fallback": COMPACT_IDROIDMONY_PANEL_FALLBACK,
                "panel_socket": COMPACT_IDROIDMONY_PANEL_SOCKET,
                "panel_arguments": [
                    "--panel-port", "0",
                    "--panel-socket", COMPACT_IDROIDMONY_PANEL_SOCKET,
                ],
                "launchd_arguments": [
                    "--root", COMPACT_IOS_ROOT_PATH,
                    "--panel-port", "0",
                    "--panel-socket", COMPACT_IDROIDMONY_PANEL_SOCKET,
                    "--battery-socket", "/run/battery.sock",
                    "/sbin/launchd",
                ],
                "host_battery": {
                    "transport": "host-dev-virtio-console-to-ikernel-unix-socket",
                    "console": COMPACT_IDROIDMONY_DEV_CONSOLE,
                    "console_fallback": COMPACT_IDROIDMONY_DEV_FALLBACK,
                    "socket_path": "/run/battery.sock",
                    "magic": "IDBT",
                    "wire_record_bytes": 40,
                    "report_bytes": 36,
                    "first_report_before_launchd": True,
                    "refresh_seconds": 15,
                    "readings": ["percent", "status", "plugged", "present"],
                    "unavailable_fields": ["temperature", "voltage", "current", "charge", "cycles"],
                },
            })
        scope = (
            "compact external format-4 package with readonly EROFS rootfs, "
            "preformatted ext4 data seed, pinned fwprep/ikernel, Linux arm64 "
            "Image, gzip-newc initramfs, and virtio-console ctl/snd/dev "
            "transport; no guest code executed"
            if idroidmony_runtime else
            "compact external format-4 package with readonly EROFS rootfs, "
            "preformatted ext4 data seed, pinned fwprep/ikernel, and three-member "
            "vsock upload contract; no guest code executed"
        )
        receipt: dict[str, Any] = {
            "schema": 1,
            "scope": scope,
            "package_mode": "compact-image-boot",
            "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
            "delivery": {
                "kind": "compact-external-format4-folder",
                "importable_folder": True,
                "ipa_embedded": False,
                "ipa_embed_limit_bytes": IPA_EMBED_LIMIT_BYTES,
                "overlay_included": False,
                "data_disk_created_by": "kernarium-framework",
                "data_disk_precreated_by_package": False,
                "upload_directory": PROTOCOL_TEMP_DIRECTORY,
                "upload_storage": "/disks ext4",
                "upload_uses_tmpfs": False,
            },
            "target": {
                "device": DEVICE_ID,
                "board": BOARD,
                "os_version": DEVICE["os_version"],
                "build": DEVICE["build"],
            },
            "source_pins": {
                "kernarium": {
                    "repository": KERNARIUM["repository"],
                    "commit": KERNARIUM["commit"],
                    "image_boot_api_version": COMPACT_IMAGE_BOOT_API_VERSION,
                },
                "ikernel_and_fwprep": {
                    "repository": IKERNEL["repository"],
                    "commit": IKERNEL["commit"],
                },
            },
            "linux_rootfs_image": {
                "path": COMPACT_ROOTFS_FILENAME,
                "format": rootfs_format["format"],
                "size_bytes": rootfs_format["size_bytes"],
                "sha256": rootfs_sha,
                "permissions": "0444",
                "read_only": True,
                "regular_file": True,
                "allocated_bytes": (
                    rootfs_allocated * 512 if rootfs_allocated is not None else None
                ),
                **rootfs_format,
            },
            "guest_tree": {
                "sha256": guest_tree_hash,
                "files": guest_files,
                "directories": guest_dirs,
                "required_contents": required_contents,
            },
            "data_partition": {
                "framework_marker": COMPACT_PARTITION_MARKER.decode("ascii"),
                "ext4_mount_path": "/disks",
                "ext4_mount_options": COMPACT_EXT4_MOUNT_OPTIONS,
                "ios_root_path": COMPACT_IOS_ROOT_PATH,
                "persistent_sparse_disk_gib": COMPACT_DATA_DISK_GIB,
                "fwprep_data_disk_path": COMPACT_FWPREP_DATA_DISK_PATH,
                "fwprep_scratch_path": COMPACT_FWPREP_SCRATCH_PATH,
                "prepared_marker_path": PREPARED_MARKER_PATH,
                "prepared_marker_content": PREPARED_MARKER_CONTENT,
                "guest_mkfs_executed": False,
                "already_ext4_is_overwritten": False,
                "restores_only_when_marker_matches": not idroidmony_runtime,
                "restores_when_framework_marker_matches": True,
                "raw_empty_disk_initialization": idroidmony_runtime,
                **seed_report,
            },
            "ikernel": {
                "source_path": str(ikernel_path),
                "source_commit": IKERNEL["commit"],
                "artifact_path": "ikernel",
                "in_image_path": "/usr/local/bin/ikernel",
                "size_bytes": len(ikernel_bytes),
                "sha256": ikernel_sha,
                "elf": ikernel_elf,
            },
            "fwprep": {
                "source_path": str(fwprep_path),
                "source_commit": IKERNEL["commit"],
                "artifact_path": "fwprep",
                "in_image_path": "/usr/local/bin/fwprep",
                "size_bytes": len(fwprep_bytes),
                "sha256": fwprep_sha,
                "elf": fwprep_elf,
            },
            "fcs_key": fcs_key,
            "linux_init": linux_init_report,
            "manifest": {
                "path": "firmware.json",
                "sha256": manifest_hash,
                "compatibility_path": "manifest.json",
                "compatibility_sha256": manifest_hash,
            },
            "guest_execution_proven": False,
            "ios_userspace_boot_proven": False,
            "springboard_visible": False,
            "touch_verified": False,
            **signature_policy,
        }
        if idroidmony_runtime:
            if kernel_report is None or initrd_report is None or \
                    initramfs_init_report is None:
                raise PackageError("iDroidmony artifact reports are incomplete")
            receipt.update({
                "linux_runtime": COMPACT_RUNTIME_IDROIDMONY_JIT,
                "kernel": {
                    "source_path": str(kernel_path),
                    "artifact_path": COMPACT_KERNEL_ARTIFACT,
                    **kernel_report,
                },
                "initrd": {
                    "artifact_path": COMPACT_INITRD_ARTIFACT,
                    "mount_init": initramfs_init_report,
                    **initrd_report,
                },
            })
            receipt["data_partition"]["device_candidates"] = [
                "/dev/vdb1", "/dev/vdb",
            ]
            receipt["data_partition"]["restore_target"] = \
                "first-valid-of:/dev/vdb1,/dev/vdb"
            idroidmony_lock = LOCK["ios_userspace"].get("idroidmony")
            if isinstance(idroidmony_lock, dict):
                receipt["source_pins"]["idroidmony"] = {
                    "repository": idroidmony_lock.get("repository"),
                    "commit": idroidmony_lock.get("commit"),
                    "license": idroidmony_lock.get("license"),
                    "framework": idroidmony_lock.get("framework"),
                    "engine_tree_git_sha1": idroidmony_lock.get(
                        "engine_tree_git_sha1"),
                }
                linux_lock = idroidmony_lock.get("linux")
                if isinstance(linux_lock, dict):
                    receipt["source_pins"]["linux_kernel"] = {
                        "repository": idroidmony_lock.get("repository"),
                        "commit": idroidmony_lock.get("commit"),
                        "version": linux_lock.get("version"),
                        "url": linux_lock.get("url"),
                        "sha256": linux_lock.get("sha256"),
                        "kernel_patch_sha256": linux_lock.get(
                            "kernel_patch_sha256"),
                        "kernel_config_sha256": linux_lock.get(
                            "kernel_config_sha256"),
                        "slow_clock_sha256": linux_lock.get(
                            "slow_clock_sha256"),
                    }
        if vgpu_report is not None:
            receipt["idroid_vgpu"] = {
                **vgpu_report,
                "mode": "headless-metal-optional",
                "allowed_processes": ["SBRendererService"],
                "desktop_compositor": "cpu",
                "device_execution_proven": False,
            }
        recorded_bytes = -1
        if idroidmony_runtime:
            receipt["package_budget"] = {
                "limit_bytes": COMPACT_PACKAGE_LIMIT_BYTES,
                "transfer_bytes": 0,
                "files": 0,
                "file_records": [],
            }
        for _attempt in range(12 if idroidmony_runtime else 6):
            if not idroidmony_runtime:
                receipt["package_budget"] = {
                    "limit_bytes": COMPACT_PACKAGE_LIMIT_BYTES,
                    "transfer_bytes": max(recorded_bytes, 0),
                }
            receipt_text = json.dumps(receipt, indent=2, sort_keys=True) + "\n"
            (stage / "linux-rootfs-receipt.json").write_text(
                receipt_text, encoding="utf-8",
            )
            (stage / "receipt.json").write_text(receipt_text, encoding="utf-8")
            measured_report = inspect_package_budget(stage)
            measured = measured_report["total_bytes"]
            if idroidmony_runtime:
                measured_budget = {
                    "limit_bytes": COMPACT_PACKAGE_LIMIT_BYTES,
                    "transfer_bytes": measured,
                    "files": measured_report["files"],
                    "file_records": measured_report["file_records"],
                }
                if measured_budget == receipt["package_budget"]:
                    break
                receipt["package_budget"] = measured_budget
            elif measured == recorded_bytes:
                break
            recorded_bytes = measured
        else:
            raise PackageError("compact package receipt size did not reach a fixed point")
        stage.rename(output)
        try:
            _verify_compact_package(output, receipt, manifest_bytes)
        except BaseException:
            _remove_tree(output)
            raise
        return receipt
    finally:
        if temporary.exists():
            _remove_tree(temporary)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compact", action="store_true",
                        help="build the compact API-65 EROFS image-boot package")
    parser.add_argument("--ios-root", type=Path,
                        help="legacy mode: prepared root/ directory, or its enclosing package directory")
    parser.add_argument("--disk0s1", type=Path,
                        help="optional explicit path to prepared disks/disk0s1; defaults beside root/")
    parser.add_argument("--ikernel", required=True, type=Path, help="static AArch64 Linux ikernel ELF")
    parser.add_argument("--runtime", choices=COMPACT_RUNTIMES,
                        default=COMPACT_RUNTIME_KERNARIUM,
                        help="compact mode: Linux runtime backend")
    parser.add_argument("--kernel", type=Path,
                        help="compact iDroidmony mode: raw arm64 Linux Image")
    parser.add_argument("--fwprep", type=Path,
                        help="compact mode: static AArch64 Linux fwprep ELF")
    parser.add_argument("--fcs-key", type=Path,
                        help="compact mode: pinned Apple public FCS key PEM")
    parser.add_argument("--output", required=True, type=Path, help="new format-4 package directory")
    parser.add_argument("--init-elf", type=Path, help="optional prebuilt static AArch64 Linux PID-1 initializer")
    parser.add_argument("--zig", type=Path, help="Zig 0.14.1 executable used to cross-compile the Linux init")
    parser.add_argument("--mke2fs", type=Path, help="e2fsprogs mke2fs executable")
    parser.add_argument("--erofs", "--mkfs-erofs", dest="mkfs_erofs", type=Path,
                        help="compact mode: erofs-utils mkfs.erofs executable")
    parser.add_argument("--vgpu-runtime", type=Path,
                        help="compact mode: optional Linux GPU service and iOS 18 Metal bundle directory")
    parser.add_argument("--data-gib", type=int, default=COMPACT_DATA_GIB,
                        help="compact mode: data disk size in whole GiB (default: 48)")
    parser.add_argument("--overlay-gib", type=int, default=DEFAULT_OVERLAY_GIB,
                        help="declared complete-GiB sparse overlay size (default: 4 GiB)")
    parser.add_argument("--include-overlay", action="store_true",
                        help="diagnostic: also write the empty sparse overlay instead of app creation")
    parser.add_argument("--rootfs-mib", type=int,
                        help="optional explicit rootfs MiB override; defaults to staged-tree planning")
    args = parser.parse_args(argv)
    try:
        if args.compact:
            if args.fwprep is None:
                raise PackageError("--compact requires --fwprep")
            if args.fcs_key is None:
                raise PackageError("--compact requires --fcs-key")
            if args.runtime == COMPACT_RUNTIME_IDROIDMONY_JIT and args.kernel is None:
                raise PackageError("--runtime idroidmony-jit requires --kernel")
            if args.runtime != COMPACT_RUNTIME_IDROIDMONY_JIT and args.kernel is not None:
                raise PackageError("--kernel requires --runtime idroidmony-jit")
            receipt = build_compact_package(
                args.ikernel,
                args.fwprep,
                args.output,
                fcs_key_path=args.fcs_key,
                init_binary=args.init_elf,
                zig=args.zig,
                mke2fs=args.mke2fs,
                mkfs_erofs=args.mkfs_erofs,
                vgpu_runtime=args.vgpu_runtime,
                runtime=args.runtime,
                kernel_path=args.kernel,
                data_gib=args.data_gib,
            )
        else:
            if args.vgpu_runtime is not None:
                raise PackageError("--vgpu-runtime requires --compact")
            if args.runtime != COMPACT_RUNTIME_KERNARIUM or args.kernel is not None:
                raise PackageError("--runtime and --kernel require --compact")
            if args.ios_root is None:
                raise PackageError("legacy mode requires --ios-root")
            receipt = build_package(
                args.ios_root,
                args.ikernel,
                args.output,
                init_binary=args.init_elf,
                zig=args.zig,
                mke2fs=args.mke2fs,
                disk0s1=args.disk0s1,
                overlay_bytes=args.overlay_gib * GIB,
                rootfs_bytes=None if args.rootfs_mib is None else args.rootfs_mib * MIB,
                include_overlay=args.include_overlay,
            )
    except (OSError, PackageError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f"Linux guest package failed: {error}\n")
    print(json.dumps(receipt, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
