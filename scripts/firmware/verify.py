#!/usr/bin/env python3
"""Offline IPA structure/provenance checks. Not evidence of guest boot."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
import stat
import struct
import sys
import zipfile
import zlib

REQUIRED_AARCH64_EXPORTS = (
    'qemu_ios_main', 'qemu_ios_bind_host_bridge',
    'qemu_ios_jit_regions_ready', 'qemu_ios_cancel_jit_start',
    'qemu_ios_guest_started_cpu', 'qemu_ios_guest_console_cpu',
    'qemu_ios_guest_serial', 'qemu_ios_guest_exit_cpu',
    'onios_aarch64_host_create', 'onios_aarch64_host_destroy',
    'onios_aarch64_host_load_elf', 'onios_aarch64_host_prepare',
    'onios_aarch64_host_set_jit_ready', 'onios_aarch64_host_guest_started',
    'onios_aarch64_host_semihost_writec', 'onios_aarch64_host_guest_exit',
    'onios_aarch64_host_fail', 'onios_aarch64_host_state',
    'onios_aarch64_host_entry', 'onios_aarch64_host_exit_status',
    'onios_aarch64_host_error', 'onios_aarch64_host_full_system',
    'qemu_ios_ui_attach', 'qemu_ios_ui_detach',
    'qemu_ios_ui_display_info', 'qemu_ios_ui_copy_frame',
    'qemu_ios_ui_touch', 'qemu_ios_ui_tablet_touch',
    'qemu_ios_ui_home', 'qemu_ios_ui_pause', 'qemu_ios_ui_resume',
    'qemu_ios_ui_shutdown',
)
REQUIRED_HOST_ENTITLEMENTS = {
    'get-task-allow': True,
    'com.apple.developer.kernel.increased-memory-limit': True,
    'com.apple.developer.kernel.extended-virtual-addressing': True,
}
REQUIRED_KERNARIUM_EXPORTS = ('_kernarium_runtime_get_api_v28',)
IDROIDMONTY_FRAMEWORK_NAME = 'machine'
IDROIDMONTY_FRAMEWORK_IDENTIFIER = 'moe.n4tsu.droidmony.machine'
IDROIDMONTY_INSTALL_NAME = '@rpath/machine.framework/machine'
REQUIRED_IDROIDMONTY_EXPORTS = (
    '_dm_create', '_dm_run', '_dm_stop', '_dm_hold', '_dm_heat',
    '_dm_shown', '_dm_shared', '_dm_jit', '_dm_apart',
)
IDROIDMONTY_RUNTIME = 'iDroidmony JIT Linux + iDroid ikernel'
IDROIDMONTY_PACKAGE_RUNTIME = 'idroidmony-jit'
IDROIDMONTY_PACKAGE_BACKEND = 'idroidmony-jit-ikernel'
IDROIDMONTY_HOSTLINK = {
    'transport': 'virtio-console',
    'panelPort': 'ctl',
    'provisioningPort': 'snd',
    'devicePort': 'dev',
    'tcpPort': 0,
}
IDROIDMONTY_KERNEL_ARTIFACT = 'linux-Image'
IDROIDMONTY_INITRD_ARTIFACT = 'linux-initrd.gz'
IDROIDMONTY_IMAGE_BOOT_API_VERSION = 65
IDROIDMONTY_DATA_GIB = 48
IDROIDMONTY_DATA_LAYOUT = 2
IDROIDMONTY_MAX_KERNEL_BYTES = 256 * 1024 * 1024
IDROIDMONTY_MIN_KERNEL_BYTES = 1024 * 1024
IDROIDMONTY_MAX_INITRD_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
IDROIDMONTY_SOURCE_LOCK = {
    'repository': 'https://github.com/ZONGRUICHD-Rd/iDroidmony.git',
    'commit': '62febf8785e284c35c9a34c37574fe19164ed7cd',
    'license': 'AGPL-3.0-or-later',
    'runtime': 'IDROIDMONTY_ARM64_JIT',
    'framework': 'machine.framework',
    'framework_identifier': IDROIDMONTY_FRAMEWORK_IDENTIFIER,
    'engine_tree_git_sha1': '8696256a6d764024f93af6ef9f8ec7d9cf37f331',
    'framework_exports': list(REQUIRED_IDROIDMONTY_EXPORTS),
    'engine': {
        'script': 'ios/engine/engine.sh',
        'script_sha256': '27bd1639ee3bd1837958e237f77853daf3b775106fa327faf4f4d72c109387eb',
        'patch': 'ios/engine/engine.patch',
        'patch_sha256': 'c32c0b7f5ce3b71d1879aa645f246286d0ea7da853c4eb934ee50792cba32a86',
        'local_patch': 'scripts/firmware/idroidmony-low-jit.patch',
        'local_patch_sha256': 'd512a110b748536be9cc7ae39d7fb9ce3f372a9d2bbc0d7c156a4a0b11f5b94a',
        'local_patch_changed_files': ['ios/engine/apple.c'],
        'board_header': 'ios/engine/board.h',
        'board_header_sha256': '590fbf013492f61f1454b7af1bbf31a0e1c1e30dd75e186ac363066225a57ee0',
        'venus_patch': 'ios/engine/venus.patch',
        'venus_patch_sha256': '91401d8219743e30d22a05925f535c3571fe15f9dd0e6864a7b727b35187141c',
        'venus_config': 'ios/engine/venus_config.h',
        'venus_config_sha256': 'b19994326dd3aad3b9a2544297538fcbdef24fdf3501a378ff302d2ae8d5f864',
        'windowsios_commit': '0071d6975287fd720b9046dfd3bd80b6f2aa765e',
        'virglrenderer_commit': 'dd0652b13e589c4c124ea79123a3adcd85173f4f',
    },
    'linux': {
        'version': '6.12.123',
        'url': 'https://cdn.kernel.org/pub/linux/kernel/v6.x/linux-6.12.123.tar.xz',
        'sha256': '392e4f76ff9c70efabf4dc6d35ed340934b8b8c58e1c02fe8e19c53d842d37d5',
        'kernel_patch': 'ios/guest/kernel.patch',
        'kernel_patch_sha256': 'e206d23afbb09a7a4de023edee2cfd40b03a267f027f97e9dc3dfe09335a926f',
        'kernel_config': 'ios/guest/kernel.config',
        'kernel_config_sha256': '92d17f40de568dd191747da11114cc076f1618ec168996ccf6a2025f14723a53',
        'slow_clock': 'ios/guest/slow.c',
        'slow_clock_sha256': '8f5ee03ef4509e0ab09010ca743eaca6645c3b159850d3a843ac9968ff2acd6a',
    },
}
IDROIDMONTY_ENGINE_SOURCE_FILES = {
    path: IDROIDMONTY_SOURCE_LOCK['engine'][field]
    for path, field in (
        ('ios/engine/engine.sh', 'script_sha256'),
        ('ios/engine/engine.patch', 'patch_sha256'),
        ('ios/engine/board.h', 'board_header_sha256'),
        ('ios/engine/venus.patch', 'venus_patch_sha256'),
        ('ios/engine/venus_config.h', 'venus_config_sha256'),
    )
}
KERNARIUM_FRAMEWORK_IDENTIFIERS = {
    'KRuntime_6_18_4K': 'com.imxieyi.KRuntime-6-18-4K',
    'MesaEGL': 'org.linux-um-darwin.mesa.EGL',
    'MesaGallium': 'org.linux-um-darwin.mesa.Gallium',
    'KosmicKrisp': 'org.linux-um-darwin.KosmicKrisp',
}
KERNARIUM_PACKAGE_LIMIT_BYTES = 150 * 1024 * 1024


def inspect_aarch64_dylib(data, require_signature=True):
    """Validate an AArch64 dylib's structure, platform and complete host ABI.

    The IPA packager also uses this before it applies the final ad-hoc
    signature. In that stage only the LC_CODE_SIGNATURE absence is allowed;
    IPA verification keeps the strict default after codesign has run. This
    checks signature-command structure/range, not cryptographic authenticity;
    the native build's `codesign --verify --deep --strict` is the signature
    verification step.
    """
    if len(data) < 32:
        raise ValueError('Truncated AArch64 Mach-O header')
    magic, cpu, subtype, kind, count, command_size, flags, reserved = struct.unpack_from('<8I', data)
    if magic != 0xfeedfacf or cpu != 0x100000c or kind != 6:
        raise ValueError('Expected an arm64 MH_DYLIB')
    if command_size > len(data) - 32:
        raise ValueError('Invalid AArch64 Mach-O load-command size')
    platform = minimum = sdk = None
    code_signature = None
    symbol_table = None
    position = 32
    for _ in range(count):
        if position + 8 > 32 + command_size:
            raise ValueError('Truncated AArch64 Mach-O load command')
        command, length = struct.unpack_from('<II', data, position)
        if length < 8 or position + length > 32 + command_size:
            raise ValueError('Invalid AArch64 Mach-O load command')
        if command == 0x32:  # LC_BUILD_VERSION
            if length < 24:
                raise ValueError('Truncated AArch64 LC_BUILD_VERSION')
            platform, minimum, sdk = struct.unpack_from('<III', data, position + 8)
        elif command == 0x1d:  # LC_CODE_SIGNATURE
            if length < 16:
                raise ValueError('Truncated AArch64 LC_CODE_SIGNATURE')
            code_signature = struct.unpack_from('<II', data, position + 8)
        elif command == 0x2:  # LC_SYMTAB
            if length < 24:
                raise ValueError('Truncated AArch64 LC_SYMTAB')
            symbol_table = struct.unpack_from('<IIII', data, position + 8)
        position += length
    if platform != 2 or minimum is None or sdk is None:
        raise ValueError('AArch64 dylib must target the iOS device platform (platform 2)')
    minimum_major, sdk_major = minimum >> 16, sdk >> 16
    if not 16 <= minimum_major <= 27 or sdk_major != 27:
        raise ValueError('AArch64 dylib requires iOS 16..27 and the iOS 27 SDK')
    signature_offset = signature_size = 0
    if code_signature:
        signature_offset, signature_size = code_signature
        if signature_offset > len(data) or signature_size > len(data) - signature_offset:
            raise ValueError('Invalid AArch64 code-signature range')
    elif require_signature:
        raise ValueError('AArch64 dylib is not signed')
    if not symbol_table:
        raise ValueError('AArch64 dylib has no exported symbol table')
    symbol_offset, symbol_count, string_offset, string_size = symbol_table
    if symbol_count > (len(data) - symbol_offset) // 16 or symbol_offset > len(data) or \
            string_offset > len(data) or string_size > len(data) - string_offset:
        raise ValueError('Invalid AArch64 symbol-table ranges')
    strings = data[string_offset:string_offset + string_size]
    defined = set()
    for index in range(symbol_count):
        name_offset, symbol_type = struct.unpack_from('<IB', data, symbol_offset + index * 16)
        # N_EXT and a defined N_TYPE are the Mach-O equivalent of nm -gU.
        if not symbol_type & 0x01 or symbol_type & 0x0e == 0:
            continue
        if name_offset >= len(strings):
            raise ValueError('Invalid AArch64 symbol string-table offset')
        end = strings.find(b'\0', name_offset)
        if end < 0:
            raise ValueError('Unterminated AArch64 symbol name')
        defined.add(strings[name_offset:end].decode('utf-8', 'strict'))
    missing = ['_' + name for name in REQUIRED_AARCH64_EXPORTS if '_' + name not in defined]
    if missing:
        raise ValueError('AArch64 dylib is missing mandatory host exports: ' + ', '.join(missing))
    return dict(architecture='arm64', filetype='MH_DYLIB', platform=platform,
                minimum_ios_major=minimum_major, sdk_major=sdk_major,
                code_signature_command_present=bool(code_signature),
                code_signature_offset=signature_offset, code_signature_size=signature_size,
                exports=list(REQUIRED_AARCH64_EXPORTS))


def inspect_macho(data):
    magic, cpu, subtype, kind, count, size, flags, reserved = struct.unpack_from('<8I', data)
    if magic != 0xfeedfacf or cpu != 0x100000c:
        raise ValueError('Expected a thin arm64 Mach-O')
    position = 32
    platform = None
    imports = []
    signed = False
    code_signature = None
    for _ in range(count):
        command, length = struct.unpack_from('<II', data, position)
        if length < 8 or position + length > 32 + size:
            raise ValueError('Invalid Mach-O load command')
        if command == 0x32:
            platform, minimum, sdk = struct.unpack_from('<III', data, position + 8)
            if platform != 2 or minimum >> 16 != 27 or sdk >> 16 != 27:
                raise ValueError('Expected device iOS27 SDK and deployment target')
        if command == 0x1d:
            signed = True
            code_signature = struct.unpack_from('<II', data, position + 8)
        if command in (0xc, 0x80000018, 0x8000001f, 0x80000023):
            offset = struct.unpack_from('<I', data, position + 8)[0]
            name = data[position + offset:position + length].split(b'\0')[0].decode()
            if not name.startswith(('/usr/lib/', '/System/Library/')) and not re.fullmatch(r'@rpath/libOldFirmware-[0-9a-f]{7}\.dylib',name):
                raise ValueError('Unexpected device dependency: ' + name)
            imports.append(name)
        position += length
    if platform is None or not signed:
        raise ValueError('Missing build version or code signature')
    if not code_signature or code_signature[0] > len(data) or code_signature[1] > len(data) - code_signature[0]:
        raise ValueError('Invalid Mach-O code-signature range')
    return dict(architecture='arm64', platform='iphoneos', sdk_major=27, imports=imports,
                code_signature_offset=code_signature[0], code_signature_size=code_signature[1])


def embedded_entitlements(data, image):
    """Read the XML entitlements slot from a thin Mach-O embedded signature."""
    base = image['code_signature_offset']
    limit = base + image['code_signature_size']
    if limit - base < 12:
        raise ValueError('Truncated Mach-O code signature')
    magic, length, count = struct.unpack_from('>III', data, base)
    if magic != 0xfade0cc0 or length < 12 or length > limit - base or count > (length - 12) // 8:
        raise ValueError('Invalid embedded code-signature superblob')
    for index in range(count):
        slot, offset = struct.unpack_from('>II', data, base + 12 + index * 8)
        if slot != 5:  # CSSLOT_ENTITLEMENTS
            continue
        if offset > length - 8:
            raise ValueError('Invalid embedded entitlements offset')
        blob_magic, blob_length = struct.unpack_from('>II', data, base + offset)
        if blob_magic != 0xfade7171 or blob_length < 8 or blob_length > length - offset:
            raise ValueError('Invalid embedded XML entitlements blob')
        value = plistlib.loads(data[base + offset + 8:base + offset + blob_length])
        if not isinstance(value, dict):
            raise ValueError('Signed entitlements are not a dictionary')
        return value
    raise ValueError('Missing CSSLOT_ENTITLEMENTS in the host code signature')


def inspect_kernarium_framework(data, required_exports=REQUIRED_KERNARIUM_EXPORTS,
                                expected_install_name=None):
    """Validate a packaged arm64 iOS framework binary and its optional API exports."""
    if len(data) < 32:
        raise ValueError('Truncated Kernarium framework Mach-O header')
    magic, cpu, subtype, kind, count, command_size, flags, reserved = struct.unpack_from('<8I', data)
    if magic != 0xfeedfacf or cpu != 0x100000c or kind != 6:
        raise ValueError('Expected an arm64 MH_DYLIB Kernarium framework')
    if command_size > len(data) - 32:
        raise ValueError('Invalid Kernarium framework load-command size')
    platform = minimum = sdk = None
    code_signature = None
    symbol_table = None
    install_name = None
    dependencies = []
    position = 32
    for _ in range(count):
        if position + 8 > 32 + command_size:
            raise ValueError('Truncated Kernarium framework load command')
        command, length = struct.unpack_from('<II', data, position)
        if length < 8 or position + length > 32 + command_size:
            raise ValueError('Invalid Kernarium framework load command')
        if command == 0x32:  # LC_BUILD_VERSION
            if length < 24:
                raise ValueError('Truncated Kernarium framework LC_BUILD_VERSION')
            platform, minimum, sdk = struct.unpack_from('<III', data, position + 8)
        elif command == 0x1d:  # LC_CODE_SIGNATURE
            if length < 16:
                raise ValueError('Truncated Kernarium framework LC_CODE_SIGNATURE')
            code_signature = struct.unpack_from('<II', data, position + 8)
        elif command == 0x2:  # LC_SYMTAB
            if length < 24:
                raise ValueError('Truncated Kernarium framework LC_SYMTAB')
            symbol_table = struct.unpack_from('<IIII', data, position + 8)
        elif command == 0x0d:  # LC_ID_DYLIB
            if length < 24:
                raise ValueError('Truncated Kernarium framework LC_ID_DYLIB')
            name_offset = struct.unpack_from('<I', data, position + 8)[0]
            if name_offset < 24 or name_offset >= length:
                raise ValueError('Invalid Kernarium framework install name offset')
            end = data.find(b'\0', position + name_offset, position + length)
            if end < 0:
                raise ValueError('Unterminated Kernarium framework install name')
            install_name = data[position + name_offset:end].decode('utf-8', 'strict')
        elif command in (0x0c, 0x18, 0x1f, 0x20, 0x23,
                         0x80000018, 0x8000001f, 0x80000023):
            if length < 24:
                raise ValueError('Truncated Kernarium framework dylib load command')
            name_offset = struct.unpack_from('<I', data, position + 8)[0]
            if name_offset < 24 or name_offset >= length:
                raise ValueError('Invalid Kernarium framework dylib name offset')
            end = data.find(b'\0', position + name_offset, position + length)
            if end < 0:
                raise ValueError('Unterminated Kernarium framework dylib dependency')
            dependencies.append(data[position + name_offset:end].decode('utf-8', 'strict'))
        position += length
    if platform != 2 or minimum is None or sdk is None:
        raise ValueError('Kernarium framework must target the iOS device platform (platform 2)')
    minimum_major, sdk_major = minimum >> 16, sdk >> 16
    if not 16 <= minimum_major <= 27 or sdk_major != 27:
        raise ValueError('Kernarium framework requires iOS 16..27 and the iOS 27 SDK')
    if not code_signature:
        raise ValueError('Kernarium framework binary is not signed')
    signature_offset, signature_size = code_signature
    if signature_offset > len(data) or signature_size < 12 or \
            signature_size > len(data) - signature_offset:
        raise ValueError('Invalid Kernarium framework code-signature range')
    if struct.unpack_from('>I', data, signature_offset)[0] != 0xfade0cc0:
        raise ValueError('Invalid Kernarium framework code-signature superblob')
    if required_exports and not symbol_table:
        raise ValueError('Kernarium framework binary has no exported symbol table')
    defined = set()
    if symbol_table:
        symbol_offset, symbol_count, string_offset, string_size = symbol_table
        if symbol_offset > len(data) or symbol_count > (len(data) - symbol_offset) // 16 or \
                string_offset > len(data) or string_size > len(data) - string_offset:
            raise ValueError('Invalid Kernarium framework symbol-table ranges')
        strings = data[string_offset:string_offset + string_size]
        for index in range(symbol_count):
            name_offset, symbol_type = struct.unpack_from('<IB', data, symbol_offset + index * 16)
            if not symbol_type & 0x01 or symbol_type & 0x0e == 0:
                continue
            if name_offset >= len(strings):
                raise ValueError('Invalid Kernarium framework symbol string-table offset')
            end = strings.find(b'\0', name_offset)
            if end < 0:
                raise ValueError('Unterminated Kernarium framework symbol name')
            defined.add(strings[name_offset:end].decode('utf-8', 'strict'))
    missing = [name for name in required_exports if name not in defined]
    if missing:
        raise ValueError('Kernarium framework is missing mandatory host exports: ' + ', '.join(missing))
    if expected_install_name is not None and install_name != expected_install_name:
        raise ValueError(
            'Kernarium framework install name is invalid: ' + repr(install_name))
    return dict(architecture='arm64', filetype='MH_DYLIB', platform=platform,
                minimum_ios_major=minimum_major, sdk_major=sdk_major,
                code_signature_offset=signature_offset,
                code_signature_size=signature_size,
                exports=list(required_exports), found_exports=sorted(defined),
                install_name=install_name, dependencies=dependencies)


def _require_sha256(value, label):
    if not isinstance(value, str) or not re.fullmatch(r'[0-9a-f]{64}', value):
        raise ValueError(label + ' is not a lowercase SHA-256 digest')


def inspect_static_aarch64_elf(data, label='Linux init'):
    """Validate the small static-AArch64 ELF contract used by the initramfs."""
    if len(data) < 64 or data[:4] != b'\x7fELF':
        raise ValueError(label + ' is not an ELF file')
    if data[4] != 2 or data[5] != 1 or data[6] != 1:
        raise ValueError(label + ' must be ELF64 little-endian version 1')
    elf_type = int.from_bytes(data[16:18], 'little')
    machine = int.from_bytes(data[18:20], 'little')
    if machine != 183 or elf_type not in (2, 3):
        raise ValueError(label + ' must be an AArch64 executable or PIE')
    program_offset = int.from_bytes(data[32:40], 'little')
    program_entry_size = int.from_bytes(data[54:56], 'little')
    program_count = int.from_bytes(data[56:58], 'little')
    if program_entry_size < 56 or not 1 <= program_count <= 4096:
        raise ValueError(label + ' has an invalid ELF64 program-header table')
    table_size = program_entry_size * program_count
    if program_offset > len(data) or table_size > len(data) - program_offset:
        raise ValueError(label + ' program-header table is out of bounds')
    dynamic_ranges = []
    loadable = False
    for index in range(program_count):
        offset = program_offset + index * program_entry_size
        kind = int.from_bytes(data[offset:offset + 4], 'little')
        if kind == 1:
            loadable = True
        if kind == 3:
            raise ValueError(label + ' has PT_INTERP and depends on a guest dynamic loader')
        if kind == 2:
            file_offset = int.from_bytes(data[offset + 8:offset + 16], 'little')
            file_size = int.from_bytes(data[offset + 32:offset + 40], 'little')
            if file_offset > len(data) or file_size > len(data) - file_offset:
                raise ValueError(label + ' dynamic table is out of bounds')
            dynamic_ranges.append((file_offset, file_size))
    if not loadable:
        raise ValueError(label + ' has no PT_LOAD segment')
    for offset, size in dynamic_ranges:
        if size % 16:
            raise ValueError(label + ' dynamic table has malformed entries')
        for position in range(offset, offset + size, 16):
            tag = int.from_bytes(data[position:position + 8], 'little', signed=True)
            if tag == 0:
                break
            if tag == 1:
                raise ValueError(label + ' has DT_NEEDED entries and is not self-contained')
    return {
        'class': 'ELF64',
        'endian': 'little',
        'type': 'ET_EXEC' if elf_type == 2 else 'ET_DYN',
        'machine': 'EM_AARCH64',
        'pt_interp': False,
        'dt_needed': [],
    }


def inspect_idroidmony_initramfs(data):
    """Validate the gzip-newc initramfs and return its digest-bound init record."""
    maximum = IDROIDMONTY_MAX_INITRD_UNCOMPRESSED_BYTES
    try:
        inflater = zlib.decompressobj(16 + zlib.MAX_WBITS)
        archive = inflater.decompress(data, maximum + 1)
    except zlib.error as error:
        raise ValueError('iDroidmony initrd is not valid gzip data') from error
    if len(archive) > maximum or inflater.unconsumed_tail:
        raise ValueError('iDroidmony initrd exceeds the 512 MiB unpacked limit')
    if not inflater.eof:
        raise ValueError('iDroidmony initrd is truncated or has no gzip trailer')
    if inflater.unused_data:
        raise ValueError('iDroidmony initrd has trailing data after the gzip stream')

    position = 0
    entries = []
    names_seen = set()
    modes = {}
    init_data = None
    trailer_seen = False
    while position + 110 <= len(archive):
        header = archive[position:position + 110]
        if header[:6] != b'070701':
            raise ValueError('iDroidmony initrd contains an invalid newc header')
        try:
            values = [int(header[6 + index * 8:14 + index * 8], 16)
                      for index in range(13)]
        except ValueError as error:
            raise ValueError('iDroidmony initrd contains non-hex newc fields') from error
        inode, mode, _uid, _gid, _links, _mtime, size = values[:7]
        name_size = values[11]
        if name_size < 2 or position + 110 + name_size > len(archive):
            raise ValueError('iDroidmony initrd has a truncated entry name')
        raw_name = archive[position + 110:position + 110 + name_size]
        if raw_name[-1:] != b'\0':
            raise ValueError('iDroidmony initrd entry name is not terminated')
        try:
            name = raw_name[:-1].decode('ascii')
        except UnicodeDecodeError as error:
            raise ValueError('iDroidmony initrd entry name is not ASCII') from error
        data_start = position + 110 + name_size
        data_start += -data_start % 4
        data_end = data_start + size
        if data_end > len(archive):
            raise ValueError('iDroidmony initrd entry data is truncated')
        entry_data = archive[data_start:data_end]
        next_position = data_end + (-data_end % 4)
        if name == 'TRAILER!!!':
            if size != 0 or any(archive[next_position:]):
                raise ValueError('iDroidmony initrd has data after TRAILER!!!')
            trailer_seen = True
            position = len(archive)
            break
        if not name or name.startswith('/') or '..' in name.split('/') or name in names_seen:
            raise ValueError('iDroidmony initrd contains an unsafe or duplicate path')
        names_seen.add(name)
        file_type = stat.S_IFMT(mode)
        if file_type not in (stat.S_IFREG, stat.S_IFDIR):
            raise ValueError('iDroidmony initrd may contain only regular files and directories')
        modes[name] = file_type
        if file_type == stat.S_IFREG:
            entry = {
                'name': name,
                'size_bytes': size,
                'mode': f'{stat.S_IMODE(mode):04o}',
                'sha256': hashlib.sha256(entry_data).hexdigest(),
                'inode': inode,
            }
            entries.append(entry)
            if name == 'init':
                if stat.S_IMODE(mode) & 0o111 == 0:
                    raise ValueError('iDroidmony initrd /init is not executable')
                init_data = entry_data
        position = next_position
    if not trailer_seen or position != len(archive):
        raise ValueError('iDroidmony initrd is missing a valid TRAILER!!!')
    if names_seen != {'.', 'dev', 'newroot', 'init'} or \
            any(modes[name] != stat.S_IFDIR for name in ('.', 'dev', 'newroot')) or \
            modes.get('init') != stat.S_IFREG or init_data is None:
        raise ValueError('iDroidmony initrd does not contain the exact mount-init tree')
    elf = inspect_static_aarch64_elf(init_data, 'iDroidmony initrd /init')
    return {
        'format': 'gzip-newc-cpio',
        'size_bytes': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'uncompressed_bytes': len(archive),
        'entries': entries,
        'init_sha256': hashlib.sha256(init_data).hexdigest(),
        'init_size_bytes': len(init_data),
        'init_elf': elf,
    }


def inspect_arm64_linux_image(data):
    """Validate the raw arm64 Linux Image header consumed by the JIT engine."""
    if not IDROIDMONTY_MIN_KERNEL_BYTES <= len(data) <= IDROIDMONTY_MAX_KERNEL_BYTES:
        raise ValueError('iDroidmony Linux Image size is outside 1 MiB..256 MiB')
    if data[56:60] != b'ARM\x64':
        raise ValueError('iDroidmony Linux Image does not have the ARM64 Image magic')
    declared = int.from_bytes(data[16:24], 'little')
    if not IDROIDMONTY_MIN_KERNEL_BYTES <= declared <= IDROIDMONTY_MAX_KERNEL_BYTES:
        raise ValueError('iDroidmony Linux Image declares an implausible image size')
    return {
        'format': 'arm64-linux-Image',
        'magic': 'ARMd',
        'size_bytes': len(data),
        'sha256': hashlib.sha256(data).hexdigest(),
        'declared_image_size_bytes': declared,
        'text_offset': int.from_bytes(data[8:16], 'little'),
    }


def validate_idroidmony_source_lock(source_lock):
    """Require the reviewed iDroidmony and Linux source pins verbatim."""
    ios_lock = source_lock.get('ios_userspace', {}) if isinstance(source_lock, dict) else {}
    if ios_lock.get('idroidmony') != IDROIDMONTY_SOURCE_LOCK:
        raise ValueError('iDroidmony source lock does not match the reviewed engine and Linux pins')
    return ios_lock['idroidmony']


def validate_idroidmony_framework(backend, names, read_member, root):
    """Bind machine.framework members, identity, install name, and complete ABI."""
    declaration = 'Frameworks/machine.framework'
    prefix = root + declaration + '/'
    binary_member = prefix + IDROIDMONTY_FRAMEWORK_NAME
    info_member = prefix + 'Info.plist'
    signature_member = prefix + '_CodeSignature/CodeResources'
    files = {
        name for name in names
        if name.startswith(prefix) and not name.endswith('/')
    }
    directories = {
        name for name in names
        if name.startswith(prefix) and name.endswith('/')
    }
    if files != {binary_member, info_member, signature_member} or \
            directories - {prefix, prefix + '_CodeSignature/'}:
        raise ValueError(
            'machine.framework must contain exactly machine, Info.plist and '
            '_CodeSignature/CodeResources'
        )
    receipt = backend.get('idroidmony')
    if not isinstance(receipt, dict):
        raise ValueError('iDroidmony backend receipt is missing')
    expected_receipt_keys = {
        'source_commit', 'source_files', 'framework', 'binary_sha256',
        'framework_receipt_sha256', 'kernel_receipt_sha256',
        'kernel_image_sha256', 'kernel_image_bytes', 'exports',
    }
    if set(receipt) != expected_receipt_keys:
        raise ValueError('iDroidmony backend receipt has unexpected or missing fields')
    if receipt.get('source_commit') != IDROIDMONTY_SOURCE_LOCK['commit'] or \
            receipt.get('source_files') != IDROIDMONTY_ENGINE_SOURCE_FILES or \
            receipt.get('framework') != declaration or \
            receipt.get('exports') != list(REQUIRED_IDROIDMONTY_EXPORTS):
        raise ValueError('iDroidmony backend source, framework, or ABI receipt is inconsistent')
    _require_sha256(receipt.get('framework_receipt_sha256'),
                    'iDroidmony framework build receipt')
    _require_sha256(receipt.get('kernel_receipt_sha256'),
                    'iDroidmony kernel build receipt')
    binary_bytes = read_member(binary_member)
    binary_digest = hashlib.sha256(binary_bytes).hexdigest()
    if receipt.get('binary_sha256') != binary_digest:
        raise ValueError('machine.framework SHA-256 does not match the build receipt')
    info = plistlib.loads(read_member(info_member))
    expected_info = {
        'CFBundleExecutable': IDROIDMONTY_FRAMEWORK_NAME,
        'CFBundleIdentifier': IDROIDMONTY_FRAMEWORK_IDENTIFIER,
        'CFBundleName': IDROIDMONTY_FRAMEWORK_NAME,
        'CFBundlePackageType': 'FMWK',
        'CFBundleShortVersionString': '1.0',
        'CFBundleVersion': '1',
        'MinimumOSVersion': '16.0',
        'CFBundleSupportedPlatforms': ['iPhoneOS'],
    }
    if not isinstance(info, dict) or any(
            info.get(key) != value for key, value in expected_info.items()):
        raise ValueError('machine.framework Info.plist identity is invalid')
    report = inspect_kernarium_framework(
        binary_bytes,
        required_exports=REQUIRED_IDROIDMONTY_EXPORTS,
        expected_install_name=IDROIDMONTY_INSTALL_NAME,
    )
    return declaration, binary_member, binary_digest, receipt, report


def validate_idroidmony_package(manifest, package_receipt, files, package_data,
                                backend_receipt, package_bytes, manifest_hash):
    """Validate the iDroidmony manifest, kernel/initrd, pins, and 150 MiB budget."""
    if manifest.get('linuxRuntime') != IDROIDMONTY_PACKAGE_RUNTIME or \
            manifest.get('backend') != IDROIDMONTY_PACKAGE_BACKEND or \
            manifest.get('kernelArtifact') != IDROIDMONTY_KERNEL_ARTIFACT or \
            manifest.get('initrdArtifact') != IDROIDMONTY_INITRD_ARTIFACT or \
            manifest.get('hostlink') != IDROIDMONTY_HOSTLINK:
        raise ValueError('iDroidmony manifest runtime, kernel, initrd, or hostlink is invalid')
    if manifest.get('rootfsFormat') != 'erofs' or \
            manifest.get('linuxRootfsReceipt') != 'linux-rootfs-receipt.json' or \
            manifest.get('receipt') != 'receipt.json' or \
            manifest.get('imageInit') != '/sbin/init' or \
            manifest.get('dataDiskGiB') != IDROIDMONTY_DATA_GIB or \
            manifest.get('dataLayout') != IDROIDMONTY_DATA_LAYOUT or \
            manifest.get('overlayGiB') != IDROIDMONTY_DATA_GIB or \
            manifest.get('memoryMiB') != 4096 or manifest.get('vcpuCount') != 4:
        raise ValueError('iDroidmony manifest resource or data-disk contract is invalid')
    if any(key in manifest for key in ('overlay', 'overlaySHA256')):
        raise ValueError('iDroidmony manifest embeds a forbidden overlay declaration')
    if manifest.get('execution') != {
            'androidGuestBuilt': False,
            'linuxInitExecutionProven': False,
            'ikernelExecutionProven': False,
            'iosLaunchdExecutionProven': False,
            'springboardVisible': False}:
        raise ValueError('iDroidmony manifest carries invalid execution claims')

    artifacts = manifest.get('artifacts')
    required_files = {
        'linux-rootfs.erofs', 'ikernel', 'fwprep',
        IDROIDMONTY_KERNEL_ARTIFACT, IDROIDMONTY_INITRD_ARTIFACT,
        'firmware.json', 'manifest.json', 'receipt.json',
        'linux-rootfs-receipt.json',
    }
    if not isinstance(artifacts, dict) or not required_files.issubset(files):
        raise ValueError('iDroidmony compact package is missing required artifacts')
    data_disk_bytes = IDROIDMONTY_DATA_GIB * 1024 * 1024 * 1024
    fixed_artifacts = {
        'rootfsFormat': 'erofs',
        'dataDiskGiB': IDROIDMONTY_DATA_GIB,
        'dataLayout': IDROIDMONTY_DATA_LAYOUT,
        'dataDiskBytes': data_disk_bytes,
        'overlayGiB': IDROIDMONTY_DATA_GIB,
        'overlayBytes': data_disk_bytes,
        'overlayIncluded': False,
        'imageBootApiVersion': IDROIDMONTY_IMAGE_BOOT_API_VERSION,
    }
    if any(artifacts.get(key) != value for key, value in fixed_artifacts.items()) or \
            'overlaySha256' in artifacts:
        raise ValueError('iDroidmony manifest artifact metadata is inconsistent')
    rootfs_data = package_data['linux-rootfs.erofs']
    kernel_data = package_data[IDROIDMONTY_KERNEL_ARTIFACT]
    initrd_data = package_data[IDROIDMONTY_INITRD_ARTIFACT]
    kernel_report = inspect_arm64_linux_image(kernel_data)
    initrd_report = inspect_idroidmony_initramfs(initrd_data)
    expected_artifacts = {
        'linuxRootfsSha256': files['linux-rootfs.erofs'],
        'rootfsBytes': len(rootfs_data),
        'ikernelSha256': files['ikernel'],
        'fwprepSha256': files['fwprep'],
        'kernelSha256': kernel_report['sha256'],
        'kernelBytes': kernel_report['size_bytes'],
        'initrdSha256': initrd_report['sha256'],
        'initrdBytes': initrd_report['size_bytes'],
    }
    if any(artifacts.get(key) != value for key, value in expected_artifacts.items()) or \
            manifest.get('rootfsSHA256') != files['linux-rootfs.erofs']:
        raise ValueError('iDroidmony manifest kernel, initrd, or rootfs digest is invalid')
    for name in ('initSha256', 'fwprepSha256', 'ikernelSha256', 'fcsKeySha256',
                 'compactDataSeedSha256', 'kernelSha256', 'initrdSha256'):
        _require_sha256(artifacts.get(name), 'iDroidmony manifest ' + name)
    for name in ('compactDataSeedBytes', 'fcsKeyBytes'):
        value = artifacts.get(name)
        if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
            raise ValueError('iDroidmony manifest ' + name + ' is invalid')
    if backend_receipt.get('kernel_image_sha256') != kernel_report['sha256'] or \
            backend_receipt.get('kernel_image_bytes') != kernel_report['size_bytes']:
        raise ValueError('iDroidmony host receipt kernel binding does not match linux-Image')

    if package_receipt.get('linux_runtime') != IDROIDMONTY_PACKAGE_RUNTIME or \
            package_receipt.get('image_boot_api_version') != IDROIDMONTY_IMAGE_BOOT_API_VERSION:
        raise ValueError('iDroidmony package receipt runtime or API version is invalid')
    delivery = package_receipt.get('delivery')
    if not isinstance(delivery, dict) or delivery != {
            'kind': 'compact-external-format4-folder',
            'importable_folder': True,
            'ipa_embedded': False,
            'ipa_embed_limit_bytes': KERNARIUM_PACKAGE_LIMIT_BYTES,
            'overlay_included': False,
            'data_disk_created_by': 'kernarium-framework',
            'data_disk_precreated_by_package': False,
            'upload_directory': '/disks/kernarium-fwprep-upload',
            'upload_storage': '/disks ext4',
            'upload_uses_tmpfs': False}:
        raise ValueError('iDroidmony package delivery receipt is invalid')

    pins = package_receipt.get('source_pins')
    lock = IDROIDMONTY_SOURCE_LOCK
    expected_idroidmony_pin = {
        'repository': lock['repository'],
        'commit': lock['commit'],
        'license': lock['license'],
        'framework': lock['framework'],
        'engine_tree_git_sha1': lock['engine_tree_git_sha1'],
    }
    expected_linux_pin = {
        'repository': lock['repository'],
        'commit': lock['commit'],
        'version': lock['linux']['version'],
        'url': lock['linux']['url'],
        'sha256': lock['linux']['sha256'],
        'kernel_patch_sha256': lock['linux']['kernel_patch_sha256'],
        'kernel_config_sha256': lock['linux']['kernel_config_sha256'],
        'slow_clock_sha256': lock['linux']['slow_clock_sha256'],
    }
    if not isinstance(pins, dict) or \
            pins.get('idroidmony') != expected_idroidmony_pin or \
            pins.get('linux_kernel') != expected_linux_pin or \
            pins.get('kernarium', {}).get('image_boot_api_version') != \
                IDROIDMONTY_IMAGE_BOOT_API_VERSION:
        raise ValueError('iDroidmony package source pins do not match the reviewed locks')

    rootfs_receipt = package_receipt.get('linux_rootfs_image')
    if not isinstance(rootfs_receipt, dict) or \
            rootfs_receipt.get('path') != 'linux-rootfs.erofs' or \
            rootfs_receipt.get('format') != 'erofs' or \
            rootfs_receipt.get('label') != 'kernarium-root' or \
            rootfs_receipt.get('size_bytes') != len(rootfs_data) or \
            rootfs_receipt.get('sha256') != files['linux-rootfs.erofs'] or \
            rootfs_receipt.get('permissions') != '0444' or \
            rootfs_receipt.get('read_only') is not True or \
            rootfs_receipt.get('regular_file') is not True:
        raise ValueError('iDroidmony EROFS receipt does not match the packaged image')
    for name, path in (('ikernel', 'ikernel'), ('fwprep', 'fwprep')):
        record = package_receipt.get(name)
        if not isinstance(record, dict) or record.get('artifact_path') != path or \
                record.get('size_bytes') != len(package_data[path]) or \
                record.get('sha256') != files[path]:
            raise ValueError('iDroidmony ' + name + ' receipt does not match the package')

    kernel_receipt = package_receipt.get('kernel')
    if not isinstance(kernel_receipt, dict) or \
            kernel_receipt.get('artifact_path') != IDROIDMONTY_KERNEL_ARTIFACT or \
            any(kernel_receipt.get(key) != value for key, value in kernel_report.items()):
        raise ValueError('iDroidmony kernel receipt does not match linux-Image')
    initrd_receipt = package_receipt.get('initrd')
    if not isinstance(initrd_receipt, dict) or \
            initrd_receipt.get('artifact_path') != IDROIDMONTY_INITRD_ARTIFACT or \
            any(initrd_receipt.get(key) != value for key, value in initrd_report.items()
                if key != 'init_elf'):
        raise ValueError('iDroidmony initrd receipt does not match linux-initrd.gz')
    mount_init = initrd_receipt.get('mount_init')
    if not isinstance(mount_init, dict) or \
            mount_init.get('sha256') != initrd_report['init_sha256'] or \
            mount_init.get('size_bytes') != initrd_report['init_size_bytes'] or \
            mount_init.get('elf') != initrd_report['init_elf'] or \
            mount_init.get('target') != 'aarch64-linux-musl' or \
            mount_init.get('image_boot_api_version') != IDROIDMONTY_IMAGE_BOOT_API_VERSION or \
            mount_init.get('rootfs_source') != '/dev/vda' or \
            mount_init.get('rootfs_mount') != '/newroot' or \
            mount_init.get('rootfs_format') != 'erofs' or \
            mount_init.get('execs') != '/sbin/init':
        raise ValueError('iDroidmony initramfs mount-init receipt is invalid')

    linux_init = package_receipt.get('linux_init')
    if not isinstance(linux_init, dict) or \
            linux_init.get('runtime') != IDROIDMONTY_PACKAGE_RUNTIME or \
            linux_init.get('upload_transport') != 'virtio-console' or \
            linux_init.get('upload_console') != 'moe.n4tsu.droidmony.snd' or \
            linux_init.get('upload_fallback') != '/dev/vport0p2' or \
            linux_init.get('panel_console') != 'moe.n4tsu.droidmony.ctl' or \
            linux_init.get('panel_fallback') != '/dev/vport0p1' or \
            linux_init.get('panel_socket') != '/run/panel.sock' or \
            linux_init.get('panel_arguments') != [
                '--panel-port', '0', '--panel-socket', '/run/panel.sock'] or \
            linux_init.get('upload_member_order') != [
                'DeviceTree.n841ap.im4p', '094-32062-048.dmg.aea',
                '094-31934-048.dmg.aea']:
        raise ValueError('iDroidmony init transport receipt is invalid')
    data_partition = package_receipt.get('data_partition')
    if not isinstance(data_partition, dict) or \
            data_partition.get('device_candidates') != ['/dev/vdb1', '/dev/vdb'] or \
            data_partition.get('restore_target') != 'first-valid-of:/dev/vdb1,/dev/vdb' or \
            data_partition.get('guest_mkfs_executed') is not False or \
            data_partition.get('already_ext4_is_overwritten') is not False or \
            data_partition.get('restores_only_when_marker_matches') is not False or \
            data_partition.get('restores_when_framework_marker_matches') is not True or \
            data_partition.get('raw_empty_disk_initialization') is not True:
        raise ValueError('iDroidmony persistent data-partition receipt is invalid')

    manifest_receipt = package_receipt.get('manifest')
    if not isinstance(manifest_receipt, dict) or \
            manifest_receipt.get('path') != 'firmware.json' or \
            manifest_receipt.get('compatibility_path') != 'manifest.json' or \
            manifest_receipt.get('sha256') != manifest_hash or \
            manifest_receipt.get('compatibility_sha256') != manifest_hash:
        raise ValueError('iDroidmony manifest receipt digest mismatch')
    recorded_budget = package_receipt.get('package_budget')
    if not isinstance(recorded_budget, dict) or \
            set(recorded_budget) != {'limit_bytes', 'transfer_bytes', 'files', 'file_records'} or \
            recorded_budget.get('limit_bytes') != KERNARIUM_PACKAGE_LIMIT_BYTES or \
            recorded_budget.get('transfer_bytes') != package_bytes or \
            recorded_budget.get('files') != len(files):
        raise ValueError('iDroidmony package budget summary is invalid')
    records = recorded_budget.get('file_records')
    if not isinstance(records, list) or len(records) != len(files) or any(
            not isinstance(record, dict) or set(record) != {'path', 'size_bytes'} or
            record.get('path') not in files or
            isinstance(record.get('size_bytes'), bool) or
            record.get('size_bytes') != len(package_data[record.get('path')])
            for record in records):
        raise ValueError('iDroidmony package budget file records do not match the package')
    expected_records = sorted((path, len(data)) for path, data in package_data.items())
    actual_records = sorted(
        (record['path'], record['size_bytes']) for record in records)
    if actual_records != expected_records:
        raise ValueError('iDroidmony package budget file records are incomplete')
    return kernel_report, initrd_report


def validate_ios_userspace_backend(backend, names, read_member, root, source_lock):
    """Bind the complete Kernarium framework set and compact Linux package to IPA members."""
    if not isinstance(backend, dict):
        raise ValueError('Missing ios_userspace_backend receipt')
    ios_lock = source_lock.get('ios_userspace', {})
    kernarium_lock = ios_lock.get('kernarium', {})
    ikernel_lock = ios_lock.get('ikernel', {})
    guest_lock = ios_lock.get('guest', {})
    expected_name = kernarium_lock.get('framework')
    if expected_name != 'KRuntime_6_18_4K.framework' or \
            kernarium_lock.get('commit') != '68f954512524ad797966eaffb8b9eb6517384f74' or \
            ikernel_lock.get('commit') != 'b534aa4ff51ad004a20562465ad694f84eb6ae03' or \
            guest_lock.get('guest_signature_verification') is not False or \
            guest_lock.get('apple_boot_authorization_required') is not False or \
            guest_lock.get('signature_policy') != 'skipped-idroid-parity':
        raise ValueError('Kernarium/ikernel source lock or skipped-signature policy is invalid')
    expected_frameworks = tuple(KERNARIUM_FRAMEWORK_IDENTIFIERS)
    framework_resources = {
        'Frameworks/' + name + '.framework' for name in expected_frameworks
    }
    package_resource = 'KernariumLinux'
    declaration = 'Frameworks/' + expected_name
    package_prefix = root + package_resource + '/'
    framework_prefixes = {root + resource + '/' for resource in framework_resources}
    idroidmony_enabled = backend.get('runtime') == IDROIDMONTY_RUNTIME
    if idroidmony_enabled:
        validate_idroidmony_source_lock(source_lock)
        framework_prefixes.add(root + 'Frameworks/machine.framework/')
    all_runtime_frameworks = [
        name for name in names
        if name.startswith(root + 'Frameworks/') and
        any(token in name for token in (
            'KRuntime_', 'MesaEGL', 'MesaGallium', 'KosmicKrisp', 'machine.framework'))
    ]
    if any(not any(name.startswith(prefix) for prefix in framework_prefixes)
           for name in all_runtime_frameworks):
        raise ValueError('Undeclared Kernarium framework data is present in the IPA')

    enabled = backend.get('runtime') is not None
    proof_fields = ('guest_execution_proven', 'ios_launchd_proven', 'springboard_proven')
    if not enabled:
        for field in ('runtime', 'framework', 'framework_sha256', 'kernarium_commit', 'ikernel_commit',
                      'frameworks', 'compact_package', 'guest_signature_verification',
                      'apple_boot_authorization_required', 'signature_policy'):
            if backend.get(field) is not None:
                raise ValueError('Disabled ios_userspace_backend declares unexpected ' + field)
        if backend.get('idroidmony') is not None:
            raise ValueError('Disabled ios_userspace_backend declares unexpected idroidmony')
        if backend.get('android_guest') is not False or any(backend.get(field) is not False for field in proof_fields):
            raise ValueError('Disabled ios_userspace_backend carries unexpected guest claims')
        if all_runtime_frameworks or any(name.startswith(package_prefix) for name in names):
            raise ValueError('Undeclared Kernarium framework or Linux package data is present in the IPA')
        return None

    if backend.get('runtime') not in ('Kernarium Linux + iDroid ikernel', IDROIDMONTY_RUNTIME) or \
            backend.get('kernarium_commit') != kernarium_lock.get('commit') or \
            backend.get('ikernel_commit') != ikernel_lock.get('commit') or \
            backend.get('android_guest') is not False or \
            backend.get('guest_signature_verification') is not False or \
            backend.get('apple_boot_authorization_required') is not False or \
            backend.get('signature_policy') != 'skipped-idroid-parity' or \
            any(backend.get(field) is not False for field in proof_fields):
        raise ValueError('Kernarium Linux backend receipt is inconsistent or overclaims guest execution')
    if not idroidmony_enabled:
        if backend.get('framework') != declaration or backend.get('idroidmony') is not None:
            raise ValueError('Kernarium Linux backend receipt is inconsistent or overclaims guest execution')
    declared_sha = backend.get('framework_sha256')
    if not isinstance(declared_sha, str) or len(declared_sha) != 64 or \
            any(character not in '0123456789abcdef' for character in declared_sha):
        raise ValueError('Kernarium framework receipt is missing a valid SHA-256')
    frameworks = backend.get('frameworks')
    if not isinstance(frameworks, dict) or set(frameworks) != set(expected_frameworks):
        raise ValueError('Kernarium framework receipt does not contain the exact four-framework set')
    framework_reports = {}
    for framework_name in expected_frameworks:
        resource = 'Frameworks/' + framework_name + '.framework'
        expected_framework = frameworks[framework_name]
        binary_member = root + resource + '/' + framework_name
        info_member = root + resource + '/Info.plist'
        if not isinstance(expected_framework, dict) or expected_framework.get('resource') != resource or \
                binary_member not in names or info_member not in names:
            raise ValueError('Packaged Kernarium framework binary or Info.plist is missing: ' + framework_name)
        digest = expected_framework.get('binary_sha256')
        if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError('Kernarium framework receipt is missing a valid SHA-256: ' + framework_name)
        binary_bytes = read_member(binary_member)
        actual_digest = hashlib.sha256(binary_bytes).hexdigest()
        if actual_digest != digest:
            raise ValueError('Kernarium framework SHA-256 does not match the build receipt: ' + framework_name)
        info = plistlib.loads(read_member(info_member))
        expected_identifier = KERNARIUM_FRAMEWORK_IDENTIFIERS[framework_name]
        if not isinstance(info, dict) or info.get('CFBundleExecutable') != framework_name or \
                info.get('CFBundleIdentifier') != expected_identifier:
            raise ValueError('Kernarium framework Info.plist identity is invalid: ' + framework_name)
        framework_reports[framework_name] = inspect_kernarium_framework(
            binary_bytes,
            required_exports=(REQUIRED_KERNARIUM_EXPORTS if framework_name == 'KRuntime_6_18_4K' else ()),
        )
    runtime_report = framework_reports['KRuntime_6_18_4K']
    required_dependencies = {
        '@rpath/MesaEGL.framework/MesaEGL',
        '@rpath/MesaGallium.framework/MesaGallium',
        '@rpath/KosmicKrisp.framework/KosmicKrisp',
    }
    if not required_dependencies.issubset(set(runtime_report['dependencies'])) or \
            (not idroidmony_enabled and
             declared_sha != frameworks['KRuntime_6_18_4K']['binary_sha256']):
        raise ValueError('Kernarium runtime framework receipt or dependency set is invalid')
    idroidmony_framework = None
    if idroidmony_enabled:
        idroidmony_framework = validate_idroidmony_framework(
            backend, names, read_member, root)
        idroidmony_declaration, idroidmony_member, idroidmony_digest, \
            idroidmony_receipt, idroidmony_report = idroidmony_framework
        if backend.get('framework') != idroidmony_declaration or \
                declared_sha != idroidmony_digest:
            raise ValueError('iDroidmony framework receipt is inconsistent with machine.framework')

    compact = backend.get('compact_package')
    if not isinstance(compact, dict) or compact.get('resource') != package_resource or \
            compact.get('limit_bytes') != KERNARIUM_PACKAGE_LIMIT_BYTES:
        raise ValueError('Compact Linux package receipt is missing its exact resource and 150 MiB limit')
    files = compact.get('files')
    if not isinstance(files, dict) or not files:
        raise ValueError('Compact Linux package receipt does not enumerate files')
    package_members = {
        name for name in names
        if name.startswith(package_prefix) and not name.endswith('/')
    }
    expected_package_members = set()
    package_data = {}
    package_bytes = 0
    for relative, expected_digest in files.items():
        relative_path = PurePosixPath(relative) if isinstance(relative, str) else None
        if relative_path is None or relative_path.is_absolute() or \
                any(part in ('', '.', '..') for part in relative_path.parts) or \
                relative_path.as_posix() != relative or '\\' in relative or \
                not isinstance(expected_digest, str) or not re.fullmatch(r'[0-9a-f]{64}', expected_digest):
            raise ValueError('Compact Linux package receipt contains an unsafe path or invalid hash')
        member = package_prefix + relative_path.as_posix()
        expected_package_members.add(member)
        if member not in names:
            raise ValueError('Compact Linux package member is missing: ' + relative_path.as_posix())
        data = read_member(member)
        package_data[relative_path.as_posix()] = data
        package_bytes += len(data)
        if hashlib.sha256(data).hexdigest() != expected_digest:
            raise ValueError('Compact Linux package member SHA-256 mismatch: ' + relative_path.as_posix())
    if package_members != expected_package_members:
        raise ValueError('Compact Linux package contains unreceipted or missing IPA members')
    package_sha = hashlib.sha256(
        ''.join(f'{path} {digest}\n' for path, digest in sorted(files.items())).encode()
    ).hexdigest()
    if compact.get('bytes') != package_bytes or package_bytes > KERNARIUM_PACKAGE_LIMIT_BYTES or \
            compact.get('sha256') != package_sha:
        raise ValueError('Compact Linux package exceeds or mismatches the 150 MiB package receipt')
    manifest_member = package_prefix + 'firmware.json'
    alias_manifest_member = package_prefix + 'manifest.json'
    receipt_member = package_prefix + 'receipt.json'
    alias_receipt_member = package_prefix + 'linux-rootfs-receipt.json'
    if not all(member in package_members for member in (
            manifest_member, alias_manifest_member, receipt_member, alias_receipt_member)):
        raise ValueError('Compact Linux package metadata members are incomplete')
    manifest_bytes = read_member(manifest_member)
    receipt_bytes = read_member(receipt_member)
    if manifest_bytes != read_member(alias_manifest_member) or receipt_bytes != read_member(alias_receipt_member):
        raise ValueError('Compact Linux package compatibility metadata does not match')
    try:
        manifest = json.loads(manifest_bytes)
        package_receipt = json.loads(receipt_bytes)
    except (UnicodeDecodeError, json.JSONDecodeError) as error:
        raise ValueError('Compact Linux package metadata is not valid UTF-8 JSON') from error
    if not isinstance(manifest, dict) or manifest.get('format') != 4 or \
            manifest.get('packageMode') != 'compact-image-boot' or \
            manifest.get('externalPackage') is not True or \
            manifest.get('linuxRootfs') != 'linux-rootfs.erofs' or \
            manifest.get('dataDisk') != 'linux-data.img' or manifest.get('overlayIncluded') is not False or \
            'linux-data.img' in files or 'linux-overlay.ext4' in files:
        raise ValueError('Compact Linux manifest identity or no-precreated-disk contract is invalid')
    if not idroidmony_enabled and manifest.get('backend') != 'kernarium-linux-ikernel':
        raise ValueError('Compact Linux manifest identity or no-precreated-disk contract is invalid')
    if not isinstance(package_receipt, dict):
        raise ValueError('Compact Linux package receipt is not a JSON object')
    delivery = package_receipt.get('delivery')
    recorded_budget = package_receipt.get('package_budget')
    artifacts = manifest.get('artifacts')
    pins = package_receipt.get('source_pins')
    if not isinstance(delivery, dict) or not isinstance(recorded_budget, dict) or \
            not isinstance(artifacts, dict) or not isinstance(pins, dict) or \
            package_receipt.get('schema') != 1 or \
            package_receipt.get('package_mode') != 'compact-image-boot' or \
            delivery.get('ipa_embed_limit_bytes') != KERNARIUM_PACKAGE_LIMIT_BYTES or \
            delivery.get('data_disk_precreated_by_package') is not False or \
            recorded_budget.get('transfer_bytes') != package_bytes or \
            recorded_budget.get('limit_bytes') != KERNARIUM_PACKAGE_LIMIT_BYTES or \
            package_receipt.get('guest_execution_proven') is not False or \
            package_receipt.get('ios_userspace_boot_proven') is not False or \
            package_receipt.get('guest_signature_verification') is not False or \
            package_receipt.get('apple_boot_authorization_required') is not False or \
            package_receipt.get('springboard_visible') is not False or \
            package_receipt.get('signature_policy') != 'skipped-idroid-parity':
        raise ValueError('Compact Linux package receipt is invalid or carries guest-boot claims')
    kernarium_pin = pins.get('kernarium')
    ikernel_pin = pins.get('ikernel_and_fwprep')
    if not isinstance(kernarium_pin, dict) or not isinstance(ikernel_pin, dict):
        raise ValueError('Compact Linux source pin receipt is malformed')
    if manifest.get('rootfsSHA256') != files.get('linux-rootfs.erofs') or \
            artifacts.get('linuxRootfsSha256') != files.get('linux-rootfs.erofs') or \
            artifacts.get('ikernelSha256') != files.get('ikernel') or \
            artifacts.get('fwprepSha256') != files.get('fwprep') or \
            kernarium_pin.get('commit') != kernarium_lock.get('commit') or \
            ikernel_pin.get('commit') != ikernel_lock.get('commit'):
        raise ValueError('Compact Linux package artifacts or source pins do not match their receipt')
    if hashlib.sha256(manifest_bytes).hexdigest() != compact.get('manifest_sha256') or \
            hashlib.sha256(receipt_bytes).hexdigest() != compact.get('receipt_sha256'):
        raise ValueError('Compact Linux package metadata does not match the host build receipt')
    kernel_report = initrd_report = None
    if idroidmony_enabled:
        kernel_report, initrd_report = validate_idroidmony_package(
            manifest, package_receipt, files, package_data, idroidmony_receipt,
            package_bytes, compact['manifest_sha256'])
        declared_resource = idroidmony_declaration
        declared_member = idroidmony_member
        declared_report = idroidmony_report
    else:
        declared_resource = declaration
        declared_member = root + declaration + '/KRuntime_6_18_4K'
        declared_report = runtime_report
    report = dict(resource=declared_resource, binary_member=declared_member,
                binary_sha256=declared_sha, binary=declared_report,
                frameworks=framework_reports, compact_package={
                    'resource': package_resource, 'sha256': package_sha, 'bytes': package_bytes,
                    'limit_bytes': KERNARIUM_PACKAGE_LIMIT_BYTES,
                    'manifest_sha256': compact['manifest_sha256'],
                    'receipt_sha256': compact['receipt_sha256'],
                }, guest_signature_verification=False, apple_boot_authorization_required=False,
                signature_policy='skipped-idroid-parity', guest_execution_proven=False,
                ios_launchd_proven=False, springboard_proven=False)
    if idroidmony_enabled:
        report['runtime'] = IDROIDMONTY_RUNTIME
        report['idroidmony'] = {
            'framework': idroidmony_declaration,
            'binary_sha256': idroidmony_digest,
            'exports': list(REQUIRED_IDROIDMONTY_EXPORTS),
            'source_commit': idroidmony_receipt['source_commit'],
            'kernel_image_sha256': kernel_report['sha256'],
            'kernel_image_bytes': kernel_report['size_bytes'],
            'initrd_sha256': initrd_report['sha256'],
            'initrd_bytes': initrd_report['size_bytes'],
        }
    return report


def verify(path, expected_commit=None):
    with zipfile.ZipFile(path) as package:
        root = 'Payload/OldNewFirmware.app/'
        names = package.namelist()
        if any(not n.startswith(root) and n != 'Payload/' for n in names):
            raise ValueError('Unexpected IPA member')
        info = plistlib.loads(package.read(root + 'Info.plist'))
        if info.get('CFBundleIdentifier') != 'com.fengluoxiao.oldnewios.firmware' or \
                info.get('MinimumOSVersion') != '27.0' or info.get('CFBundleExecutable') != 'OldNewFirmware':
            raise ValueError('Invalid firmware host identity')
        if info.get('UIBackgroundModes') != ['processing'] or set(info.get('BGTaskSchedulerPermittedIdentifiers', [])) != {
                'com.fengluoxiao.oldnewios.firmware.ipsw-processing', 'com.fengluoxiao.oldnewios.firmware.ipsw-continued'}:
            raise ValueError('Missing IPSW background processing declarations')
        receipt = json.loads(package.read(root + 'build.json'))
        preparer=receipt.get('preparer',{})
        if preparer.get('library') != 'linked:oldnew-preparer' or preparer.get('catalog') != 'PreparationCatalog.json' or \
                not isinstance(preparer.get('entries'),int) or preparer.get('entries',0) <= 0 or \
                root+'PreparationCatalog.json' not in names or not any(n.startswith(root+'GuestTools/') for n in names):
            raise ValueError('Missing embedded phone IPSW preparer and catalog')
        if expected_commit and receipt['source_commit'] != expected_commit:
            raise ValueError('The IPA does not match the requested source commit')
        if not receipt['interpreter'] or receipt['guest_boot_tested'] or receipt['guest_firmware_bundled']:
            raise ValueError('Unexpected build/test claims')
        host_debugging = receipt.get('host_debugging', {})
        if any(host_debugging.get(key) is not value for key, value in REQUIRED_HOST_ENTITLEMENTS.items()) or \
                host_debugging.get('entitlement_source') != 'ios/Config/OldNewiOS.entitlements' or \
                host_debugging.get('signed_entitlement_check') != 'performed before IPA archive' or \
                host_debugging.get('provisioning_profile_authorization_verified') is not False or \
                host_debugging.get('live_device_grant_verified') is not False:
            raise ValueError('Missing exact host entitlement request and explicit unverified device-grant receipt')
        if receipt.get('upstream_boot_environment') != {
                'IT_LCD_READY': '1', 'IT_TVOUT_READY': '1',
                'semantics': 'unknown LCD/TV-out readiness reads; not full hardware modeling'}:
            raise ValueError('Missing or mismatched generic iPod LCD/TV-out boot compatibility contract')
        keys = json.loads(package.read(root + 'FirmwareKeysN42.json'))
        key_receipt = receipt.get('public_firmware_keys', {})
        key_resource_sha256 = hashlib.sha256(package.read(root + 'FirmwareKeysN42.json')).hexdigest()
        if keys.get('source', {}).get('commit') != '74fd468affa2b522f3b69b04a9c34ba6b998fabe' or \
                keys.get('source', {}).get('sha256') != 'ba9fe027cda8e3c7fe35081778ca7e7bb0e851955e3652a2b25dbc840cf60ce1' or \
                key_resource_sha256 != 'f5367035ba32c57182200176848d029860b6817cff87c09097ddb2faf98ab4b7' or \
                key_receipt.get('resource_sha256') != key_resource_sha256 or \
                key_receipt.get('source', {}).get('commit') != keys['source']['commit'] or \
                [x.get('build') for x in key_receipt.get('builds', [])] != ['11D257', '12H321', '13G36']:
            raise ValueError('Missing or mismatched public N42 firmware key receipt')
        expected_manifests = {'11D257': '8954448abc537c3a958c19f4a24f827fffc46125283d9e1255e9d71eb8b17d2a',
                              '12H321': 'b89d57d025e380799e609b6e3345617a817bcc7ad2c3a7892ec822dc84a4d652',
                              '13G36': '49530abb4bdc39d231d4696f7df1fa41552dfa9bda71deda621cd91d9b363ce0'}
        manifests = key_receipt.get('apple_manifests', [])
        if key_receipt.get('apple_manifest_fixture_sha256') != '51964d416d698a2fde825b34b262e78a58681e84f15b1c5a86593a93956b74eb' or \
                len(manifests) != 3 or \
                {x.get('build'): x.get('manifest_sha256') for x in manifests} != expected_manifests or \
                any(x.get('raw_identity_components') != 20 or x.get('unique_ap_img3_components') != 15 or \
                    x.get('same_file_restore_aliases') != 3 for x in manifests):
            raise ValueError('Missing or mismatched pinned Apple N42 BuildManifest evidence')
        host_patches = receipt.get('host_patches', {})
        for source_path in ('firmware/ios/FirmwareKeyCoverage.inc', 'firmware/ios/IPSWPrepareInspect.inc',
                            'tests/firmware-key-coverage.m', 'tests/fixtures/n42-buildmanifest-contract.json'):
            digest = host_patches.get(source_path, '')
            if len(digest) != 64 or any(char not in '0123456789abcdef' for char in digest):
                raise ValueError('Missing source hash in build receipt: ' + source_path)
        for build in ('11D257', '12H321', '13G36'):
            entry = keys.get('entries', {}).get('iPhone5,2 ' + build, {}).get('keys', {})
            if len(entry) != 17 or len(entry.get('rootfs', {}).get('iv', '')) != 72:
                raise ValueError('Invalid public N42 key resource for ' + build)
        cpu_backend = receipt['engine'].get('cpu_backend')
        if cpu_backend not in ('tcg-interpreter', 'tcg-threaded-interpreter'):
            raise ValueError('Not a supported no-JIT interpreter build')
        source_lock = json.loads((Path(__file__).resolve().parents[2]/'firmware/sources.json').read_text(encoding='utf-8'))
        graphics = receipt.get('graphics_backend', {})
        if graphics.get('executor') != 'chestnut-native-es' or graphics.get('platform') != 'EAGL' or graphics.get('api_versions') != [1, 2]:
            raise ValueError('Missing the shared native ES1/ES2 backend receipt')
        if receipt.get('performance', {}).get('guest_frame_pixel_format') != \
                'QEMU x8r8g8b8/BGRX; CoreGraphics byteOrder32Little + alphaNoneSkipFirst ignores X':
            raise ValueError('Missing the guest LCD BGRX/CoreGraphics alpha contract')
        if receipt.get('guest_profile') != {
                'enabled_by_default': False, 'tb_sampling_interval': 128,
                'dump_interval_sample_batches': 1000,
                'maximum_dumps': 8, 'dump_top': 8, 'offline_contract': True}:
            raise ValueError('Missing bounded guest-PC profile receipt')
        if cpu_backend == 'tcg-interpreter':
            layout = receipt.get('tci_layout', {})
            if layout.get('metadata') != 'adjacent' or layout.get('relative_offset_bits') != 20 or not layout.get('offline_actual_allocator_encoder_contract'):
                raise ValueError('Missing TCI layout range contract')
            if not receipt.get('performance', {}).get('offline_dispatch_contract'):
                raise ValueError('Missing TCI dispatch differential contract')
        else:
            tcti = receipt.get('tcti_backend', {})
            performance = receipt.get('performance', {})
            if performance.get('tcti_frame') != {
                    'base': 'start-of-allocation',
                    'bytes': 'TCG_STATIC_CALL_ARGS_SIZE + TCG_STATIC_FRAME_SIZE',
                    'alignment': 16, 'offsets': 'QEMU 11 positive offsets',
                    'actual_allocator_contract': True,
                    'sanitizers': ['address', 'undefined'], 'guest_boot_tested': False}:
                raise ValueError('Missing QEMU 11 TCTI execution-frame allocation contract')
            if tcti.get('qemu11_scalar_coverage') != {
                    'tcg_conditions': 14,
                    'typed_op_descriptors': 62,
                    'supported_typed_op_descriptors': 42,
                    'intentionally_unavailable_typed_op_descriptors': [
                        'outop_addci', 'outop_addcio', 'outop_addco', 'outop_ctpop',
                        'outop_deposit', 'outop_divs2', 'outop_divu2', 'outop_extract',
                        'outop_extract2', 'outop_movcond', 'outop_muls2', 'outop_mulsh',
                        'outop_mulu2', 'outop_muluh', 'outop_qemu_ld2', 'outop_qemu_st2',
                        'outop_sextract', 'outop_subbi', 'outop_subbio', 'outop_subbo'],
                    'bitfield_extract': 'all legal 32/64-bit position and length combinations',
                    'bitfield_semantic_cases': 18942,
                    'canonical_ext_fast_path': 'single static gadget for 8/16-bit sign/zero and 32-bit i64 sign/zero extension',
                    'addi_ptr': 'generic 64-bit pointer arithmetic',
                    'goto_ptr': 'dynamic TCTI stream pointer; null returns 0'}:
                raise ValueError('Missing QEMU 11 generic scalar TCTI coverage receipt')
            if receipt['engine'].get('tcti') != source_lock.get('tcti') or \
                    tcti.get('gadgets') != 1143351 or \
                    tcti.get('host_instructions') != 6563599 or \
                    tcti.get('compiled_units') != 27 or \
                    performance.get('runtime_executable_code') is not False or \
                    performance.get('guest_aot') is not False or \
                    performance.get('tcti_chaining') != 'TCTI mutable goto_tb/goto_ptr chaining enabled; CPU-loop round trip only at explicit exit_tb' or \
                    performance.get('tcti_static_gadgets') != tcti:
                raise ValueError('Missing or mismatched no-JIT TCTI static gadget receipt')
            call = performance.get('tcti_call_contract', {})
            if call.get('registers') != ['x' + str(index) for index in range(8)] or \
                    call.get('qemu_max_helper_args') != 7 or \
                    call.get('qemu_build_bug_gate') is not True or \
                    call.get('i128_argument_abi') != 'TCG_CALL_ARG_NORMAL' or \
                    call.get('i128_return_abi') != 'TCG_CALL_RET_NORMAL' or \
                    call.get('i128_high_return_register') != 'x1-preserved-by-gadget' or \
                    call.get('host_native_probe') != 'passed' or \
                    call.get('xcode_host_arch') != 'arm64' or \
                    call.get('sanitizers') != ['address', 'undefined'] or \
                    call.get('guest_code_executed') is not False:
                raise ValueError('Missing native TCTI helper argument/return ABI evidence')
            scalar = performance.get('tcti_scalar_contract', {})
            if scalar.get('scalar_variants') != 144 or \
                    scalar.get('scalar_native_cases') != 61200 or \
                    scalar.get('chain_native_cases') != 4 or \
                    scalar.get('operand_widths') != [32, 64] or \
                    scalar.get('register_overlap_variants') != 4 or \
                    scalar.get('mutable_tb_chain') is not True or \
                    scalar.get('dynamic_goto_pointer') is not True or \
                    scalar.get('extract_emitters') != ['tcg_out_extract', 'tcg_out_sextract'] or \
                    scalar.get('extract_oracle') != 'execute exact production emitter output' or \
                    scalar.get('extract_native_cases') != 281424 or \
                    scalar.get('host_native_probe') != 'passed' or \
                    scalar.get('address_undefined_sanitizers') is not True or \
                    scalar.get('guest_code_executed') is not False or \
                    scalar.get('guest_boot_tested') is not False:
                raise ValueError('Missing native generated TCTI scalar/extract/chain evidence')
            memory = performance.get('tcti_memory_contract', {})
            if memory.get('memory_variants') != 1040 or \
                    memory.get('memory_native_cases') != 18720 or \
                    memory.get('synthetic_tlb_mmu_indices') != 6 or \
                    memory.get('operand_widths') != [32, 64] or \
                    memory.get('register_overlap_variants') != 4 or \
                    memory.get('access_sizes') != [1, 2, 4, 8] or \
                    memory.get('native_address_cases_per_variant') != 9 or \
                    memory.get('native_tlb_validity_cases_per_address') != 2 or \
                    memory.get('signed_32bit_load_i32') != 'ldr W; zero-extended host result' or \
                    memory.get('signed_32bit_load_i64') != 'ldrsw X; sign-extended host result' or \
                    memory.get('tlb_layout') != 'synthetic compiler offsets; production uses QEMU compiler offsets' or \
                    memory.get('host_native_probe') != 'passed' or \
                    memory.get('address_undefined_sanitizers') is not True or \
                    memory.get('guest_code_executed') is not False:
                raise ValueError('Missing native TCTI memory/TLB/alignment/helper evidence')
            address = performance.get('tcti_address_contract', {})
            if address.get('address_types') != ['I32', 'I64'] or \
                    address.get('i32_address') != 'zero-extended before 64-bit fast/slow memory paths' or \
                    address.get('i64_address') != 'unchanged' or \
                    address.get('upper_half_poisoning') is not True or \
                    address.get('address_native_cases') != 8192 or \
                    address.get('host_native_probe') != 'passed' or \
                    address.get('address_undefined_sanitizers') is not True or \
                    address.get('guest_code_executed') is not False:
                raise ValueError('Missing TCTI 32-bit guest-address widening evidence')
            selector = performance.get('tcti_selector_contract', {})
            if selector != {
                    'register_pairs': 256,
                    'declared_memory_tables': 458,
                    'selector_table_variants': 302,
                    'covered_selector_tables': 274,
                    'generated_leaf_entries_verified': 117248,
                    'generated_mmu_entries_verified': 408,
                    'selector_native_cases': 99090432,
                    'mmu_indices': 32, 'target_page_bits': [10, 12, 14],
                    'operand_widths': [32, 64],
                    'endianness': ['little', 'big'],
                    'atomicity_variants': 6,
                    'split_ul_combinations': 'independent flag for 64-bit operations',
                    'selected_leaf_emitted_once': True,
                    'stream_words': 2, 'memopidx_preserved': True,
                    'source': 'production selector + alignment + memory emission',
                    'host_native_probe': 'passed',
                    'pre_fix_negative_control': 'rejected',
                    'pre_fix_negative_control_exit': 2,
                    'address_undefined_sanitizers': True,
                    'source_hashes': {
                        'selector_body_sha256': '62493b7784b11666a157b82918f05245c04ea765cd4e43b42782d99dc0d2c3e9',
                        'emitter_body_sha256': '7fa6e30da0bae0416f3982768af3bed6b451921b07f39ad405397376f397e94b',
                        'include/exec/memop.h': 'ea2f57dd65129137281774b657c8d4dd80d60f3ba0eb1bc81500b3a1fc77339e',
                        'include/exec/memopidx.h': 'a1cc840ff85e0bf59aaeb16e68e7a1f3dac8b0df38e205250e175c013c01b3aa',
                    },
                    'guest_code_executed': False} or \
                    selector.get('selected_leaf_emitted_once') is not True or \
                    selector.get('memopidx_preserved') is not True or \
                    selector.get('address_undefined_sanitizers') is not True or \
                    selector.get('guest_code_executed') is not False:
                raise ValueError('Missing or stale native TCTI memory selector/emitter evidence')
            for source_path in (
                    'scripts/firmware/tcti_call_contract.py',
                    'scripts/firmware/tcti_scalar_contract.py',
                    'scripts/firmware/tcti_native_contracts.py',
                    'scripts/firmware/tcti_memory_contract.py',
                    'scripts/firmware/tcti_address_contract.py',
                    'scripts/firmware/tcti_selector_contract.py',
                    'scripts/firmware/tcti_frame_contract.py',
                    'tests/firmware-tcti-call.c', 'tests/firmware-tcti-scalar.c',
                    'tests/firmware-tcti-memory.c', 'tests/firmware-tcti-frame.c',
                    'tests/firmware-tcti-address.c',
                    'tests/firmware-tcti-selector.c',
                    'firmware/engine/tcti/aarch64-tcti/tcti_memory.py',
                    'firmware/engine/tcti/aarch64-tcti/tcti-layout.h'):
                expected_hash = hashlib.sha256(
                    (Path(__file__).resolve().parents[2] / source_path).read_bytes()
                    .replace(b'\r\n', b'\n')).hexdigest()
                if host_patches.get(source_path) != expected_hash:
                    raise ValueError('Missing or stale native CPU source evidence: ' + source_path)
        if not receipt.get('prepared_boot_profile', {}).get('offline_contract'):
            raise ValueError('Missing prepared boot profile contract')
        if not receipt.get('performance', {}).get('offline_frame_pool_contract'):
            raise ValueError('Missing immutable frame ownership contract')
        if not receipt.get('host_workflows', {}).get('ipsw_downloads'):
            raise ValueError('Missing app-owned IPSW transfer receipt')
        classes = receipt.get('objc_host_classes', {})
        if classes.get('FirmwareScene') != 'ONFW_'+receipt['source_commit'][:7]+'_FirmwareScene' or \
                info['UIApplicationSceneManifest']['UISceneConfigurations']['UIWindowSceneSessionRoleApplication'][0]['UISceneDelegateClassName'] != classes['FirmwareScene']:
            raise ValueError('The scene must use the exact packaged host class namespace')
        packed_helper = package.read(root+'GuestInstaller-armv6.bin.zlib')
        inflater=zlib.decompressobj()
        helper=inflater.decompress(packed_helper,512*1024+1)
        if len(helper)>512*1024 or not inflater.eof or inflater.unused_data:
            raise ValueError('Invalid bounded guest helper resource')
        if struct.unpack_from('<4I',helper) != (0xfeedface,12,6,2) or \
                hashlib.sha256(helper).hexdigest() != receipt.get('guest_installer', {}).get('sha256'):
            raise ValueError('Missing or mismatched ARMv6 guest-side installer helper')
        from guest_installer import verify_legacy_seal
        verify_legacy_seal(helper)
        dependencies = json.loads((Path(__file__).resolve().parents[2]/'firmware/engine/devices.json').read_text(encoding='utf-8'))
        if receipt.get('shared_device_dependencies') != dependencies:
            raise ValueError('Missing or mismatched shared device dependency audit')
        engine_resource = 'Frameworks/libOldFirmware-'+receipt['source_commit'][:7]+'.dylib'
        if receipt.get('engine_resource') != engine_resource:
            raise ValueError('The embedded engine identity must match the exact source')
        images = {name: inspect_macho(package.read(root + name)) for name in ['OldNewFirmware',engine_resource]}
        host_binary = package.read(root + info['CFBundleExecutable'])
        host_signature_entitlements = embedded_entitlements(host_binary, images['OldNewFirmware'])
        if host_signature_entitlements != REQUIRED_HOST_ENTITLEMENTS:
            raise ValueError('The IPA host signature does not carry exactly the three reviewed entitlements')
        # The signature permits a debugger to attach and requests the two
        # memory capabilities; IPA inspection cannot prove the installed
        # provisioning profile or live process grant.
        images['OldNewFirmware']['host_debugger_attach_permitted'] = True
        if '@rpath/'+engine_resource.split('/')[-1] not in images['OldNewFirmware']['imports']:
            raise ValueError('Host is linked to a different engine version')
        aarch64 = receipt.get('aarch64_backend', {})
        aarch64_resource = 'Frameworks/libAArch64System.dylib'
        if aarch64.get('embedded') is True:
            if aarch64.get('resource') != aarch64_resource or root + aarch64_resource not in names or \
                    aarch64.get('embed_receipt') != 'AArch64EmbedReceipt.json' or \
                    root + 'AArch64EmbedReceipt.json' not in names:
                raise ValueError('Missing internal AArch64 device dylib and its embed receipt')
            aarch64_bytes = package.read(root + aarch64_resource)
            aarch64_image = inspect_aarch64_dylib(aarch64_bytes)
            embed_bytes = package.read(root + 'AArch64EmbedReceipt.json')
            embed = json.loads(embed_bytes)
            expected_qemu = source_lock.get('modern_aarch64_qemu', {}).get('commit')
            digest = hashlib.sha256(aarch64_bytes).hexdigest()
            embed_digest = hashlib.sha256(embed_bytes).hexdigest()
            if aarch64.get('artifact_sha256') != digest or \
                    aarch64.get('embed_receipt_sha256') != embed_digest or \
                    aarch64.get('qemu_commit') != expected_qemu or \
                    aarch64.get('platform') != 2 or aarch64.get('sdk_major') != 27 or \
                    aarch64.get('minimum_ios_major') != aarch64_image['minimum_ios_major'] or \
                    aarch64.get('exports') != list(REQUIRED_AARCH64_EXPORTS) or \
                    aarch64_image['exports'] != list(REQUIRED_AARCH64_EXPORTS) or \
                    embed.get('output', {}).get('sha256') != digest or \
                    embed.get('exports_verified') != list(REQUIRED_AARCH64_EXPORTS) or \
                    embed.get('macho', {}).get('platform') != 2 or \
                    embed.get('macho', {}).get('filetype') != 'MH_DYLIB' or \
                    embed.get('guest_execution') is not False or embed.get('ios_boot') is not False or \
                    aarch64.get('guest_execution_proven') is not False or \
                    aarch64.get('ios_boot_proven') is not False:
                raise ValueError('AArch64 IPA member, platform, exports, or non-boot proof boundary is invalid')
            images['aarch64_backend'] = aarch64_image
        else:
            if aarch64.get('embedded') is not False or aarch64.get('resource') is not None or \
                    aarch64.get('guest_execution_proven') is not False or \
                    aarch64.get('ios_boot_proven') is not False or \
                    root + aarch64_resource in names or root + 'AArch64EmbedReceipt.json' in names:
                raise ValueError('Unreceipted AArch64 backend data is present in the IPA')
        ios_userspace = validate_ios_userspace_backend(
            receipt.get('ios_userspace_backend'), names, package.read, root, source_lock)
        if ios_userspace:
            images['kernarium_linux_backend'] = ios_userspace
        if any(n.lower().endswith(('.ipsw', '.itbase', '.pages')) for n in names) or \
                any(n.lower().endswith('.itpack') and not n.startswith(root+'GuestTools/') for n in names):
            raise ValueError('Guest firmware must remain private')
    return dict(sha256=hashlib.file_digest(Path(path).open('rb'), 'sha256').hexdigest(),
                source_commit=receipt['source_commit'], images=images,
                shared_device_dependencies=dependencies, guest_boot_tested=False)


if __name__ == '__main__':
    print(json.dumps(verify(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else None), indent=2))
