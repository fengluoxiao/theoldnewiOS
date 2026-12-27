#!/usr/bin/env python3
"""Offline IPA structure/provenance checks. Not evidence of guest boot."""
import hashlib
import json
from pathlib import Path, PurePosixPath
import plistlib
import re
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


def inspect_kernarium_framework(data, required_exports=REQUIRED_KERNARIUM_EXPORTS):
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
    return dict(architecture='arm64', filetype='MH_DYLIB', platform=platform,
                minimum_ios_major=minimum_major, sdk_major=sdk_major,
                code_signature_offset=signature_offset,
                code_signature_size=signature_size,
                exports=list(required_exports), dependencies=dependencies)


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
    all_runtime_frameworks = [
        name for name in names
        if name.startswith(root + 'Frameworks/') and
        any(token in name for token in ('KRuntime_', 'MesaEGL', 'MesaGallium', 'KosmicKrisp'))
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
        if backend.get('android_guest') is not False or any(backend.get(field) is not False for field in proof_fields):
            raise ValueError('Disabled ios_userspace_backend carries unexpected guest claims')
        if all_runtime_frameworks or any(name.startswith(package_prefix) for name in names):
            raise ValueError('Undeclared Kernarium framework or Linux package data is present in the IPA')
        return None

    if backend.get('runtime') != 'Kernarium Linux + iDroid ikernel' or \
            backend.get('framework') != declaration or \
            backend.get('kernarium_commit') != kernarium_lock.get('commit') or \
            backend.get('ikernel_commit') != ikernel_lock.get('commit') or \
            backend.get('android_guest') is not False or \
            backend.get('guest_signature_verification') is not False or \
            backend.get('apple_boot_authorization_required') is not False or \
            backend.get('signature_policy') != 'skipped-idroid-parity' or \
            any(backend.get(field) is not False for field in proof_fields):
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
    if declared_sha != frameworks['KRuntime_6_18_4K']['binary_sha256'] or \
            not required_dependencies.issubset(set(runtime_report['dependencies'])):
        raise ValueError('Kernarium runtime framework receipt or dependency set is invalid')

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
            manifest.get('backend') != 'kernarium-linux-ikernel' or \
            manifest.get('externalPackage') is not True or \
            manifest.get('linuxRootfs') != 'linux-rootfs.erofs' or \
            manifest.get('dataDisk') != 'linux-data.img' or manifest.get('overlayIncluded') is not False or \
            'linux-data.img' in files or 'linux-overlay.ext4' in files:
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
    return dict(resource=declaration, binary_member=root + declaration + '/KRuntime_6_18_4K',
                binary_sha256=declared_sha, binary=runtime_report,
                frameworks=framework_reports, compact_package={
                    'resource': package_resource, 'sha256': package_sha, 'bytes': package_bytes,
                    'limit_bytes': KERNARIUM_PACKAGE_LIMIT_BYTES,
                    'manifest_sha256': compact['manifest_sha256'],
                    'receipt_sha256': compact['receipt_sha256'],
                }, guest_signature_verification=False, apple_boot_authorization_required=False,
                signature_policy='skipped-idroid-parity', guest_execution_proven=False,
                ios_launchd_proven=False, springboard_proven=False)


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
