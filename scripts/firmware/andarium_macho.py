"""Read the device platform and dyld load commands of a local framework."""

import struct

MH_MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
MH_DYLIB = 6
LC_ID_DYLIB = 0xD
LC_LOADS = {0xC, 0x80000018, 0x8000001F, 0x20, 0x80000023}
LC_RPATH = 0x8000001C
LC_BUILD_VERSION = 0x32
PLATFORM_IOS = 2
HEADER_BYTES = 32
MAX_COMMAND_BYTES = 1 << 20
MAX_METADATA_BYTES = HEADER_BYTES + MAX_COMMAND_BYTES


def inspect_framework(data: bytes, name: str) -> dict:
    if len(data) < HEADER_BYTES:
        raise ValueError(f"short Mach-O header: {name}")
    magic, cpu, subtype, kind, ncmds, cmdsize, _, _ = struct.unpack_from("<8I", data)
    if (magic, cpu, kind) != (MH_MAGIC_64, CPU_TYPE_ARM64, MH_DYLIB) or subtype & 0xFFFFFF not in (0, 1):
        raise ValueError(f"expected thin non-arm64e ARM64 Mach-O dylib: {name}")
    if not 0 < ncmds <= 4096 or not 8 * ncmds <= cmdsize <= MAX_COMMAND_BYTES:
        raise ValueError(f"invalid load command counts: {name}")
    commands = data[HEADER_BYTES:HEADER_BYTES + cmdsize]
    if len(commands) != cmdsize:
        raise ValueError(f"truncated load commands: {name}")

    cursor = 0
    builds, ids, loads, rpaths = [], [], [], []
    for _ in range(ncmds):
        if cursor + 8 > cmdsize:
            raise ValueError(f"truncated load command: {name}")
        command, size = struct.unpack_from("<II", commands, cursor)
        end = cursor + size
        if size < 8 or size % 8 or end > cmdsize:
            raise ValueError(f"invalid load command size: {name}")
        if command == LC_BUILD_VERSION:
            if size < 24:
                raise ValueError(f"short LC_BUILD_VERSION: {name}")
            platform, minos, sdk, ntools = struct.unpack_from("<4I", commands, cursor + 8)
            if size != 24 + ntools * 8:
                raise ValueError(f"invalid build tool records: {name}")
            builds.append((platform, minos, sdk))
        elif command in LC_LOADS | {LC_ID_DYLIB, LC_RPATH}:
            minimum = 12 if command == LC_RPATH else 24
            if size <= minimum:
                raise ValueError(f"short dyld path command: {name}")
            offset, = struct.unpack_from("<I", commands, cursor + 8)
            if not minimum <= offset < size:
                raise ValueError(f"invalid dyld path offset: {name}")
            data = commands[cursor + offset:end]
            raw, terminated, _ = data.partition(b"\0")
            if not raw or not terminated:
                raise ValueError(f"missing dyld path: {name}")
            load = raw.decode("ascii")
            if command == LC_ID_DYLIB:
                ids.append(load)
            elif command == LC_RPATH:
                rpaths.append(load)
            else:
                loads.append(load)
        cursor = end
    if cursor != cmdsize or len(builds) != 1 or len(ids) != 1:
        raise ValueError(f"incomplete or ambiguous dylib metadata: {name}")
    platform, minos, sdk = builds[0]
    if platform != PLATFORM_IOS or sdk >> 16 != 27 or not 0 < minos <= sdk:
        raise ValueError(f"expected an iPhoneOS SDK 27 device dylib: {name}")
    return {"platform": platform, "sdk": sdk, "minos": minos, "install_name": ids[0],
            "loads": loads, "rpaths": rpaths}
