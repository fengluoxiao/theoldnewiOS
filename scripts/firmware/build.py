#!/usr/bin/env python3
"""Build the pinned interpreter with an iOS27 device SDK. Never execute guest code here."""
import importlib.util
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tarfile
import urllib.request
import zlib
import zipfile

ROOT = Path(__file__).resolve().parents[2]
WORK = ROOT / 'build/firmware'
PREFIX = WORK / 'prefix'
LOCK = json.loads((ROOT / 'firmware/sources.json').read_text())
DEVICES = json.loads((ROOT / 'firmware/engine/devices.json').read_text(encoding='utf-8'))
PUBLIC_KEYS = ROOT / 'firmware/ios/FirmwareKeysN42.json'
PUBLIC_KEYS_COMMIT = '74fd468affa2b522f3b69b04a9c34ba6b998fabe'
PUBLIC_KEYS_SOURCE_SHA256 = 'ba9fe027cda8e3c7fe35081778ca7e7bb0e851955e3652a2b25dbc840cf60ce1'
PUBLIC_KEYS_RESOURCE_SHA256 = 'f5367035ba32c57182200176848d029860b6817cff87c09097ddb2faf98ab4b7'
JIT_ENTITLEMENTS = ROOT / 'ios/Config/OldNewiOS.entitlements'
EXPECTED_HOST_ENTITLEMENTS = {
    'get-task-allow': True,
    'com.apple.developer.kernel.increased-memory-limit': True,
    'com.apple.developer.kernel.extended-virtual-addressing': True,
}
KERNARIUM_FRAMEWORK_NAMES = (
    'KRuntime_6_18_4K', 'MesaEGL', 'MesaGallium', 'KosmicKrisp',
)
KERNARIUM_FRAMEWORK_IDENTIFIERS = {
    'KRuntime_6_18_4K': 'com.imxieyi.KRuntime-6-18-4K',
    'MesaEGL': 'org.linux-um-darwin.mesa.EGL',
    'MesaGallium': 'org.linux-um-darwin.mesa.Gallium',
    'KosmicKrisp': 'org.linux-um-darwin.KosmicKrisp',
}
KERNARIUM_IMAGE_BOOT_PATCH_SHA256 = '2ba7a762f11bddb6808022ebd89ba0a9308fd698e628071dd12d6e7f54168d28'
IDROIDMONTY_FRAMEWORK_NAME = 'machine.framework'
IDROIDMONTY_EXECUTABLE_NAME = 'machine'
IDROIDMONTY_BUNDLE_IDENTIFIER = 'moe.n4tsu.droidmony.machine'
IDROIDMONTY_EXPORTS = (
    '_dm_create', '_dm_run', '_dm_stop', '_dm_hold', '_dm_heat',
    '_dm_shown', '_dm_shared', '_dm_jit', '_dm_apart',
)
KERNARIUM_PACKAGE_LIMIT_BYTES = 150 * 1024 * 1024
N42_MANIFEST_FIXTURE = ROOT / 'tests/fixtures/n42-buildmanifest-contract.json'
N42_MANIFEST_FIXTURE_SHA256 = '51964d416d698a2fde825b34b262e78a58681e84f15b1c5a86593a93956b74eb'
PUBLIC_KEYS_BUILDS = ('11D257', '12H321', '13G36')
PUBLIC_KEY_NAMES = {'applelogo', 'batterycharging0', 'batterycharging1', 'batteryfull', 'batterylow0',
                    'batterylow1', 'devicetree', 'glyphplugin', 'ibec', 'iboot', 'ibss', 'kernelcache',
                    'llb', 'recoverymode', 'restoreramdisk', 'rootfs', 'updateramdisk'}

def validate_public_firmware_keys():
    if not PUBLIC_KEYS.is_file():
        raise RuntimeError('Missing public N42 firmware key metadata: ' + str(PUBLIC_KEYS))
    payload = json.loads(PUBLIC_KEYS.read_text(encoding='utf-8'))
    # The Windows checkout may use CRLF for text=auto files. Verify the canonical Git bytes
    # so the same reviewed JSON has a stable digest on Windows and the xcode-27 macOS builder.
    resource_sha256 = hashlib.sha256(PUBLIC_KEYS.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
    if resource_sha256 != PUBLIC_KEYS_RESOURCE_SHA256:
        raise RuntimeError('Bundled N42 key metadata does not match its reviewed SHA-256')
    source = payload.get('source', {})
    if source.get('repository') != 'https://github.com/nobbele/FirmwareKeys' or source.get('commit') != PUBLIC_KEYS_COMMIT or \
            source.get('sha256') != PUBLIC_KEYS_SOURCE_SHA256:
        raise RuntimeError('Public firmware key metadata is not pinned to the reviewed source commit')
    if not N42_MANIFEST_FIXTURE.is_file() or hashlib.sha256(N42_MANIFEST_FIXTURE.read_bytes()).hexdigest() != N42_MANIFEST_FIXTURE_SHA256:
        raise RuntimeError('Pinned Apple N42 BuildManifest contract fixture is missing or changed')
    fixture = json.loads(N42_MANIFEST_FIXTURE.read_text(encoding='utf-8'))
    expected_components = {'AppleLogo', 'BasebandFirmware', 'BatteryCharging0', 'BatteryCharging1', 'BatteryFull',
                           'BatteryLow0', 'BatteryLow1', 'BatteryPlugin', 'DeviceTree', 'KernelCache', 'LLB', 'OS',
                           'RecoveryMode', 'RestoreDeviceTree', 'RestoreKernelCache', 'RestoreLogo', 'RestoreRamDisk',
                           'iBEC', 'iBSS', 'iBoot'}
    expected_versions = {'11D257': '7.1.2', '12H321': '8.4.1', '13G36': '9.3.5'}
    expected_manifest_digests = {'11D257': '8954448abc537c3a958c19f4a24f827fffc46125283d9e1255e9d71eb8b17d2a',
                                 '12H321': 'b89d57d025e380799e609b6e3345617a817bcc7ad2c3a7892ec822dc84a4d652',
                                 '13G36': '49530abb4bdc39d231d4696f7df1fa41552dfa9bda71deda621cd91d9b363ce0'}
    if fixture.get('schema') != 1 or set(fixture.get('fixtures', {})) != set(PUBLIC_KEYS_BUILDS):
        raise RuntimeError('Pinned Apple N42 BuildManifest contract has an unexpected build set')
    manifest_reports = []
    for build, expected_digest in expected_manifest_digests.items():
        record = fixture['fixtures'][build]
        identity = record.get('identity', {})
        manifest = identity.get('Manifest', {})
        if record.get('manifest_sha256') != expected_digest or record.get('product_version') != expected_versions[build] or record.get('product_build') != build or \
                record.get('supported_product_types') != ['iPhone5,2'] or \
                identity.get('Info') != {'DeviceClass': 'n42ap', 'RestoreBehavior': 'Erase'} or set(manifest) != expected_components or \
                any(not isinstance(value.get('Info', {}).get('Path'), str) or not value['Info']['Path'] for value in manifest.values()):
            raise RuntimeError('Pinned Apple N42 BuildManifest identity contract is invalid for ' + build)
        manifest_reports.append({'build': build, 'manifest_sha256': expected_digest, 'raw_identity_components': 20,
                                 'unique_ap_img3_components': 15, 'same_file_restore_aliases': 3})
    reports = []
    for build in PUBLIC_KEYS_BUILDS:
        name = 'iPhone5,2 ' + build
        keys = payload.get('entries', {}).get(name, {}).get('keys')
        if not isinstance(keys, dict) or set(keys) != PUBLIC_KEY_NAMES:
            raise RuntimeError(name + ' must contain exactly the reviewed 17 component entries')
        rootfs = keys['rootfs']
        if set(rootfs) != {'iv'} or not isinstance(rootfs.get('iv'), str) or not re.fullmatch(r'[0-9a-fA-F]{72}', rootfs['iv']):
            raise RuntimeError(name + ' rootfs must contain a 36-byte VFDecrypt key in iv')
        for component, value in keys.items():
            if component == 'rootfs': continue
            if set(value) != {'iv', 'key'} or not isinstance(value.get('iv'), str) or not isinstance(value.get('key'), str) or \
                    not re.fullmatch(r'[0-9a-fA-F]{32}', value['iv']) or not re.fullmatch(r'[0-9a-fA-F]{64}', value['key']):
                raise RuntimeError(name + ' has an invalid IMG3 key/IV for ' + component)
        reports.append({'build': build, 'entry': name, 'ap_key_count': 16, 'rootfs_vfdecrypt_bytes': 36,
                        'baseband': 'separate Mav5 component'})
    return {'source': source, 'resource_sha256': resource_sha256, 'builds': reports,
            'apple_manifest_fixture_sha256': N42_MANIFEST_FIXTURE_SHA256, 'apple_manifests': manifest_reports,
            'status': 'public keys only; IPSW decryption and NAND preparation are separate'}


def run(args, cwd=ROOT, env=None, capture=False):
    display = list(map(str, args))
    print('+', shlex.join(display[:12]) + (' ... (%d arguments)' % len(display) if len(display) > 12 else ''), flush=True)
    return subprocess.run(list(map(str, args)), cwd=cwd, env=env, check=True,
                          text=True, stdout=subprocess.PIPE if capture else None).stdout

def read_signed_entitlements(path):
    # Codesign diagnostics may be written to stderr while the entitlement plist
    # itself is written to stdout. Read both streams and extract the plist so a
    # successful ad-hoc signing command cannot silently drop get-task-allow.
    result = subprocess.run(['codesign', '--display', '--entitlements', ':-', '--xml', path],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
    if result.returncode:
        raise RuntimeError('Unable to inspect the signed host entitlements: ' +
                           result.stderr.decode('utf-8', 'replace')[-3000:])
    output = result.stdout + b'\n' + result.stderr
    start = output.find(b'<plist')
    if start < 0:
        start = output.find(b'<?xml')
    end = output.find(b'</plist>', start) if start >= 0 else -1
    if start < 0 or end < 0:
        raise RuntimeError('codesign did not return an entitlement plist for the host app')
    signed = plistlib.loads(output[start:end + len(b'</plist>')])
    if not isinstance(signed, dict):
        raise RuntimeError('codesign returned a non-dictionary entitlement plist for the host app')
    return signed

def validate_jit_entitlements(path=JIT_ENTITLEMENTS):
    if not path.is_file():
        raise RuntimeError('Missing the reviewed host JIT/debug entitlement file')
    try:
        declared = plistlib.loads(path.read_bytes())
    except Exception as error:
        raise RuntimeError('The host JIT/debug entitlement file is not a valid plist') from error
    if declared != EXPECTED_HOST_ENTITLEMENTS:
        raise RuntimeError(
            'The host entitlement file must grant exactly get-task-allow=true, '
            'increased-memory-limit=true and extended-virtual-addressing=true')
    return declared


def validate_internal_aarch64_backend(enabled):
    """Accept only the device dylib built in this checkout's current run.

    The package workflow does not accept an artifact path from a dispatch
    input or external download. It opts in to the fixed workspace output from
    aarch64_ios_device_build.py/aarch64_ios_embed.py, then validates both the
    generator receipt and the Mach-O bytes before copying them into the IPA.
    """
    injected = os.environ.get('OLDNEW_AARCH64_DYLIB', '').strip()
    if injected:
        raise RuntimeError('OLDNEW_AARCH64_DYLIB is not accepted; build the pinned device dylib in this workflow')
    if not enabled:
        return None
    from verify import inspect_aarch64_dylib
    directory = ROOT / 'build/aarch64-ios-device'
    dylib = directory / 'libAArch64System.dylib'
    embed_path = directory / 'aarch64-ios-embed.json'
    device_path = directory / 'evidence/aarch64-ios-device-build.json'
    if not all(path.is_file() for path in (dylib, embed_path, device_path)):
        raise RuntimeError('Internal AArch64 package input is incomplete; build it in this xcode-27 job first')
    data = dylib.read_bytes()
    # The build script signs embedded dylibs after copying them into the app.
    # Validate all structural/ABI properties now, and let the final IPA
    # verifier require the post-codesign signature range.
    image = inspect_aarch64_dylib(data, require_signature=False)
    embed = json.loads(embed_path.read_text(encoding='utf-8'))
    device = json.loads(device_path.read_text(encoding='utf-8'))
    expected_qemu = LOCK['modern_aarch64_qemu']['commit']
    if embed.get('schema') != 1 or embed.get('output', {}).get('sha256') != hashlib.sha256(data).hexdigest() or \
            embed.get('exports_verified') != list(image['exports']) or \
            embed.get('guest_execution') is not False or embed.get('ios_boot') is not False or \
            embed.get('macho', {}).get('platform') != 2 or embed.get('macho', {}).get('filetype') != 'MH_DYLIB' or \
            device.get('target_kind') != 'device' or device.get('target') != 'arm64-apple-ios16.0' or \
            device.get('qemu_commit') != expected_qemu or \
            device.get('acceleration_config', {}).get('backend') != 'tcg-jit' or \
            device.get('guest_execution') is not False or device.get('ios_boot') is not False or \
            image['platform'] != 2 or image['sdk_major'] != 27:
        raise RuntimeError('Internal AArch64 device dylib failed source, platform, ABI, or boot-boundary validation')
    return {'path': dylib, 'embed_report': embed, 'embed_report_sha256': hashlib.sha256(embed_path.read_bytes()).hexdigest(),
            'qemu_commit': expected_qemu, 'macho': image}


def validate_kernarium_signature_policy():
    guest = LOCK['ios_userspace']['guest']
    if guest.get('guest_signature_verification') is not False or \
            guest.get('apple_boot_authorization_required') is not False or \
            guest.get('signature_policy') != 'skipped-idroid-parity':
        raise RuntimeError('Kernarium userspace must retain the iDroid metadata-only signature policy')
    return {'guest_signature_verification': False,
            'apple_boot_authorization_required': False,
            'signature_policy': 'skipped-idroid-parity'}


def _load_firmware_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError('Could not load firmware build helper: ' + str(path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def validate_idroidmony_engine_inputs(source, framework, framework_receipt,
                                      kernel_receipt, manifest):
    """Validate the pinned iDroidmony JIT framework and guest kernel receipt."""
    expected = LOCK['ios_userspace']['idroidmony']
    paths = (source, framework, framework_receipt, kernel_receipt)
    if not source.is_dir() or not framework.is_dir() or \
            not framework_receipt.is_file() or not kernel_receipt.is_file():
        raise RuntimeError(
            'The pinned iDroidmony framework, source and kernel receipts must be '
            'built in this xcode-27 job')
    engine_builder = _load_firmware_module(
        'oldnew_idroidmony_engine_builder',
        ROOT / 'scripts/firmware/idroidmony_engine_build.py')
    kernel_builder = _load_firmware_module(
        'oldnew_idroidmony_guest_kernel_builder',
        ROOT / 'scripts/firmware/idroidmony_guest_kernel_build.py')
    source_info = engine_builder.verify_source(source)
    guest_source_info = kernel_builder.verify_source(source)
    if source_info.get('commit') != expected['commit'] or \
            run(['git', '-C', source, 'status', '--porcelain'], capture=True).strip():
        raise RuntimeError(
            'iDroidmony source checkout does not match the reviewed clean runtime pin')
    if framework.name != IDROIDMONTY_FRAMEWORK_NAME:
        raise RuntimeError(
            'iDroidmony input must be the complete machine.framework bundle')
    validated = engine_builder.validate_framework(framework)
    expected_local_patch = {
        'path': expected['engine']['local_patch'],
        'sha256': expected['engine']['local_patch_sha256'],
        'changed_files': sorted(expected['engine']['local_patch_changed_files']),
    }
    local_patch_path = ROOT / expected['engine']['local_patch']
    if not local_patch_path.is_file() or hashlib.sha256(
            local_patch_path.read_bytes()).hexdigest() != \
            expected['engine']['local_patch_sha256']:
        raise RuntimeError(
            'iDroidmony low-JIT patch is missing or does not match its reviewed pin')
    try:
        built = json.loads(framework_receipt.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError('iDroidmony framework build receipt is invalid') from error
    build = built.get('build', {}) if isinstance(built, dict) else {}
    if built.get('schema') != 1 or built.get('framework_built') is not True or \
            built.get('guest_executed') is not False or \
            built.get('guest_execution_proven') is not False or \
            built.get('ios_userspace_booted') is not False or \
            built.get('source_repository') != expected['repository'] or \
            built.get('source_commit') != expected['commit'] or \
            built.get('engine_tree_git_sha1') != expected['engine_tree_git_sha1'] or \
            built.get('local_patch') != expected_local_patch or \
            built.get('source_files') != source_info.get('files') or \
            source_info.get('files', {}).get('ios/engine/engine.sh') != \
                expected['engine']['script_sha256'] or \
            source_info.get('files', {}).get('ios/engine/engine.patch') != \
                expected['engine']['patch_sha256'] or \
            source_info.get('files', {}).get('ios/engine/board.h') != \
                expected['engine']['board_header_sha256'] or \
            built.get('framework') != validated or \
            built.get('upstream', {}).get('windowsios', {}).get('commit') != \
                expected['engine']['windowsios_commit'] or \
            built.get('upstream', {}).get('virglrenderer', {}).get('commit') != \
                expected['engine']['virglrenderer_commit'] or \
            build.get('runner') != 'xcode-27' or build.get('arch') != 'arm64' or \
            not str(build.get('xcode', '')).startswith('27.') or \
            not str(build.get('iphoneos_sdk', '')).startswith('27.'):
        raise RuntimeError(
            'iDroidmony framework receipt is incomplete or does not match its source pin')
    try:
        kernel = json.loads(kernel_receipt.read_text(encoding='utf-8'))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError('iDroidmony guest kernel build receipt is invalid') from error
    artifacts = manifest.get('artifacts', {}) if isinstance(manifest, dict) else {}
    linux = expected['linux']
    if kernel.get('schema') != 1 or kernel.get('kernel_built') is not True or \
            kernel.get('guest_executed') is not False or \
            kernel.get('guest_execution_proven') is not False or \
            kernel.get('source_commit') != expected['commit'] or \
            guest_source_info.get('commit') != expected['commit'] or \
            kernel.get('source_files') != guest_source_info.get('files') or \
            kernel.get('linux', {}).get('version') != linux['version'] or \
            kernel.get('linux', {}).get('url') != linux['url'] or \
            kernel.get('linux', {}).get('sha256') != linux['sha256'] or \
            kernel.get('kernel_patch', {}).get('sha256') != \
                linux['kernel_patch_sha256'] or \
            kernel.get('kernel_config', {}).get('sha256') != \
                linux['kernel_config_sha256'] or \
            kernel.get('slow_clock', {}).get('sha256') != \
                linux['slow_clock_sha256'] or \
            kernel.get('build', {}).get('runner') != 'xcode-27' or \
            kernel.get('build', {}).get('arch') != 'arm64' or \
            kernel.get('build', {}).get('llvm') != '1' or \
            kernel.get('image', {}).get('name') != 'Image' or \
            kernel.get('image', {}).get('magic') != '0x644d5241' or \
            artifacts.get('kernelSha256') != kernel.get('image', {}).get('sha256') or \
            artifacts.get('kernelBytes') != kernel.get('image', {}).get('size_bytes'):
        raise RuntimeError(
            'iDroidmony guest kernel receipt does not match the reviewed source, '
            'toolchain or package Image')
    return {
        'source': source,
        'source_commit': source_info['commit'],
        'source_files': source_info['files'],
        'framework': framework,
        'framework_name': framework.name,
        'binary': framework / IDROIDMONTY_EXECUTABLE_NAME,
        'binary_sha256': validated['binary_sha256'],
        'validated_framework': validated,
        'framework_receipt': framework_receipt,
        'framework_receipt_sha256': hashlib.sha256(
            framework_receipt.read_bytes()).hexdigest(),
        'kernel_receipt': kernel_receipt,
        'kernel_receipt_sha256': hashlib.sha256(
            kernel_receipt.read_bytes()).hexdigest(),
        'kernel_image_sha256': kernel['image']['sha256'],
        'kernel_image_bytes': kernel['image']['size_bytes'],
    }


def validate_kernarium_linux_backend(enabled):
    """Accept only pinned Linux frameworks and the compact EROFS package."""
    source = Path(os.environ.get('OLDNEW_KERNARIUM_SOURCE', '')).resolve()
    framework = Path(os.environ.get('OLDNEW_KERNARIUM_LINUX_FRAMEWORK', '')).resolve()
    framework_receipt = Path(os.environ.get('OLDNEW_KERNARIUM_LINUX_FRAMEWORK_RECEIPT', '')).resolve()
    package = Path(os.environ.get('OLDNEW_KERNARIUM_LINUX_PACKAGE', '')).resolve()
    idroidmony_source = Path(os.environ.get('OLDNEW_IDROIDMONTY_SOURCE', '')).resolve()
    idroidmony_framework = Path(os.environ.get('OLDNEW_IDROIDMONTY_FRAMEWORK', '')).resolve()
    idroidmony_framework_receipt = Path(
        os.environ.get('OLDNEW_IDROIDMONTY_FRAMEWORK_RECEIPT', '')).resolve()
    idroidmony_kernel_receipt = Path(
        os.environ.get('OLDNEW_IDROIDMONTY_KERNEL_RECEIPT', '')).resolve()
    runtime_environment = (
        'OLDNEW_IDROIDMONTY_SOURCE', 'OLDNEW_IDROIDMONTY_FRAMEWORK',
        'OLDNEW_IDROIDMONTY_FRAMEWORK_RECEIPT',
        'OLDNEW_IDROIDMONTY_KERNEL_RECEIPT',
    )
    if not enabled:
        if any(os.environ.get(name) for name in (
                'OLDNEW_KERNARIUM_SOURCE', 'OLDNEW_KERNARIUM_LINUX_FRAMEWORK',
                'OLDNEW_KERNARIUM_LINUX_FRAMEWORK_RECEIPT',
                'OLDNEW_KERNARIUM_LINUX_PACKAGE', *runtime_environment)):
            raise RuntimeError('Do not inject Kernarium runtime paths into an ordinary package build')
        return None
    if not source.is_dir() or not framework.is_dir() or not framework_receipt.is_file() or not package.is_dir():
        raise RuntimeError(
            'The pinned Kernarium framework set and compact Linux package must be built in this xcode-27 job')
    manifest_path = package / 'firmware.json'
    try:
        package_manifest = (
            json.loads(manifest_path.read_text(encoding='utf-8'))
            if manifest_path.exists() else {})
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise RuntimeError('Compact Linux package manifest is invalid') from error
    idroidmony_runtime = isinstance(package_manifest, dict) and \
        package_manifest.get('linuxRuntime') == 'idroidmony-jit'
    idroidmony_input = None
    if idroidmony_runtime:
        idroidmony_input = validate_idroidmony_engine_inputs(
            idroidmony_source, idroidmony_framework,
            idroidmony_framework_receipt, idroidmony_kernel_receipt,
            package_manifest)
    elif any(os.environ.get(name) for name in runtime_environment):
        raise RuntimeError(
            'An explicit iDroidmony runtime environment requires the new package manifest')
    signature_policy = validate_kernarium_signature_policy()
    expected = LOCK['ios_userspace']['kernarium']
    commit = run(['git', '-C', source, 'rev-parse', 'HEAD'], capture=True).strip()
    if commit != expected['commit']:
        raise RuntimeError('Kernarium source checkout does not match the reviewed runtime pin')
    if run(['git', '-C', source, 'status', '--porcelain'], capture=True).strip():
        raise RuntimeError('Kernarium source checkout is modified; refusing to embed an unreviewed runtime')
    expected_name = expected['framework']
    if framework.name != expected_name or framework.parent.name != 'ios-arm64':
        raise RuntimeError('Kernarium input must be the complete iOS device framework slice: ' + expected_name)
    try:
        built = json.loads(framework_receipt.read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError) as error:
        raise RuntimeError('Kernarium framework build receipt is invalid') from error
    built_source = built.get('source', {})
    patch = built_source.get('patch', {}) if isinstance(built_source, dict) else {}
    binaries = built.get('framework_binaries', {})
    checks = built.get('checks', {})
    if built.get('complete') is not True or built_source.get('commit') != expected['commit'] or \
            patch.get('sha256') != KERNARIUM_IMAGE_BOOT_PATCH_SHA256 or \
            built.get('android_guest_built') is not False or \
            built.get('android_runtime_packaged') is not False or \
            built.get('guest_execution_proven') is not False or \
            built.get('ios_userspace_boot_proven') is not False or \
            not isinstance(checks, dict) or any(
                not isinstance(checks.get(name), dict) or checks[name].get('passed') is not True
                for name in ('runtime_api_version', 'privacy_manifests', 'fexcore_absent',
                             'x86_engine_absent', 'aot_diagnostics_absent')):
        raise RuntimeError('Kernarium framework receipt is incomplete or does not prove the image-only policy')
    loader_header = source / 'GuestHost/Sources/KernariumRuntimeLoader.h'
    loader_source = source / 'GuestHost/Sources/KernariumRuntimeLoader.mm'
    runtime_header = source / 'Kernarium/Runtime/KernariumRuntime.h'
    binary = framework / framework.stem
    info_path = framework / 'Info.plist'
    if not all(path.is_file() for path in (loader_header, loader_source, runtime_header, binary, info_path)):
        raise RuntimeError('Pinned Kernarium Linux runtime source or framework is incomplete')
    if len(KERNARIUM_FRAMEWORK_NAMES) != len(binaries) or set(binaries) != set(KERNARIUM_FRAMEWORK_NAMES):
        raise RuntimeError('Kernarium framework receipt does not contain the exact four-framework set')
    framework_paths = {}
    binary_hashes = {}
    for name in KERNARIUM_FRAMEWORK_NAMES:
        directory = framework.parent / (name + '.framework')
        candidate = directory / name
        info_file = directory / 'Info.plist'
        record = binaries[name]
        if not directory.is_dir() or not candidate.is_file() or not info_file.is_file():
            raise RuntimeError('Kernarium Linux device slice is missing ' + name + '.framework')
        try:
            info = plistlib.loads(info_file.read_bytes())
        except (OSError, plistlib.InvalidFileException, ValueError) as error:
            raise RuntimeError(name + ' framework Info.plist is invalid') from error
        if not isinstance(info, dict) or info.get('CFBundleExecutable') != name or \
                info.get('CFBundleIdentifier') != KERNARIUM_FRAMEWORK_IDENTIFIERS[name]:
            raise RuntimeError(name + ' framework identity is invalid')
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        if record.get('binary_sha256') != digest or record.get('framework') != name + '.framework':
            raise RuntimeError(name + ' framework binary does not match its build receipt')
        framework_paths[name] = directory
        binary_hashes[name] = digest
    if framework_paths['KRuntime_6_18_4K'] != framework:
        raise RuntimeError('Kernarium runtime path does not match the framework receipt')
    runtime_api = re.search(r'^#define KERNARIUM_RUNTIME_API_VERSION\s+(\d+)U$',
                            runtime_header.read_text(encoding='utf-8'), re.MULTILINE)
    if not runtime_api or int(runtime_api.group(1)) != 65:
        raise RuntimeError('Pinned Kernarium runtime must support image-boot API 65')
    architectures = run(['xcrun', 'lipo', '-archs', binary], capture=True).strip().split()
    load_commands = run(['xcrun', 'otool', '-l', binary], capture=True)
    symbols = run(['xcrun', 'nm', '-gU', binary], capture=True)
    required_dependencies = (
        '@rpath/MesaEGL.framework/MesaEGL',
        '@rpath/MesaGallium.framework/MesaGallium',
        '@rpath/KosmicKrisp.framework/KosmicKrisp',
    )
    if architectures != ['arm64'] or not re.search(r'platform\s+(?:2|IOS)(?:\s|$)', load_commands) or \
            '_kernarium_runtime_get_api_v28' not in symbols or \
            '_kernarium_runtime_image_boot_only' not in symbols or \
            any(dependency not in load_commands for dependency in required_dependencies):
        raise RuntimeError('Kernarium framework is not the arm64 iPhoneOS API-65 image-only runtime')

    rootfs_script = ROOT / 'scripts/firmware/kernarium_linux_rootfs.py'
    spec = importlib.util.spec_from_file_location('oldnew_kernarium_linux_rootfs', rootfs_script)
    if spec is None or spec.loader is None:
        raise RuntimeError('Could not load the compact Linux package verifier')
    rootfs_builder = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rootfs_builder)
    compact = rootfs_builder.verify_compact_package_directory(package)
    package_receipt = compact['receipt']
    budget = compact['package_budget']
    if budget['total_bytes'] > KERNARIUM_PACKAGE_LIMIT_BYTES or \
            package_receipt.get('delivery', {}).get('ipa_embed_limit_bytes') != KERNARIUM_PACKAGE_LIMIT_BYTES or \
            package_receipt.get('guest_execution_proven') is not False or \
            package_receipt.get('ios_userspace_boot_proven') is not False or \
            package_receipt.get('signature_policy') != 'skipped-idroid-parity':
        raise RuntimeError('Compact Linux package exceeds 150 MiB or carries an invalid verification receipt')
    package_files = {
        record['path']: hashlib.sha256((package / record['path']).read_bytes()).hexdigest()
        for record in budget['file_records']
    }
    return {
        'source': source,
        'source_commit': commit,
        'framework': framework,
        'frameworks': framework_paths,
        'binary': binary,
        'binary_sha256': binary_hashes['KRuntime_6_18_4K'],
        'framework_binaries': binary_hashes,
        'framework_name': framework.name,
        'framework_receipt': framework_receipt,
        'package': package,
        'package_sha256': hashlib.sha256(
            ''.join(f'{path} {digest}\n' for path, digest in sorted(package_files.items())).encode()
        ).hexdigest(),
        'package_files': package_files,
        'package_bytes': budget['total_bytes'],
        'package_limit_bytes': KERNARIUM_PACKAGE_LIMIT_BYTES,
        'package_manifest_sha256': hashlib.sha256(
            (package / 'firmware.json').read_bytes()
        ).hexdigest(),
        'package_receipt_sha256': hashlib.sha256(
            (package / 'receipt.json').read_bytes()
        ).hexdigest(),
        'runtime_kind': 'idroidmony' if idroidmony_input else 'kernarium',
        'idroidmony': idroidmony_input,
        'guest_flavor': ('IDROIDMONTY_ARM64_JIT' if idroidmony_input
                         else 'KERNARIUM_RUNTIME_GUEST_LINUX'),
        'guest_execution_proven': False,
        'ios_userspace_boot_proven': False,
        **signature_policy,
    }


def fetch(name, spec):
    archive = WORK / 'downloads' / spec['archive']
    archive.parent.mkdir(parents=True, exist_ok=True)
    if not archive.exists():
        with urllib.request.urlopen(spec['url'], timeout=90) as response, archive.open('wb') as out:
            shutil.copyfileobj(response, out)
    if hashlib.file_digest(archive.open('rb'), 'sha256').hexdigest() != spec['sha256']:
        raise RuntimeError('Source digest mismatch: ' + name)
    source = WORK / 'sources' / (name + '-' + spec['version'])
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        with tarfile.open(archive) as package:
            package.extractall(source.parent, filter='data')
    return source


def main():
    if platform.system() != 'Darwin':
        raise SystemExit('Only an Xcode27 Apple host may build this target.')
    xcode = run(['xcodebuild', '-version'], capture=True).strip()
    sdk_version = run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'], capture=True).strip()
    if not xcode.startswith('Xcode 27.') or not sdk_version.startswith('27.'):
        raise SystemExit('Xcode27 and iPhoneOS27 SDK required')
    validate_jit_entitlements()
    include_aarch64 = os.environ.get('OLDNEW_INCLUDE_AARCH64', '').strip().lower() in ('1', 'true', 'yes')
    aarch64_input = validate_internal_aarch64_backend(include_aarch64)
    include_kernarium_linux = os.environ.get('OLDNEW_INCLUDE_KERNARIUM_LINUX', '').strip().lower() in ('1', 'true', 'yes')
    kernarium_linux_input = validate_kernarium_linux_backend(include_kernarium_linux)
    tcg_backend = os.environ.get('OLDNEW_FIRMWARE_TCG_BACKEND', 'tcti').strip().lower()
    if tcg_backend not in ('tci', 'tcti'):
        raise SystemExit('OLDNEW_FIRMWARE_TCG_BACKEND must be tci or tcti')
    WORK.mkdir(parents=True, exist_ok=True)
    public_key_report = validate_public_firmware_keys()
    commit = run(['git', 'rev-parse', 'HEAD'], capture=True).strip()
    engine_name = 'libOldFirmware-' + commit[:7] + '.dylib'
    aarch64_dylib = str(aarch64_input['path']) if aarch64_input else ''
    class_namespace = 'ONFW_' + commit[:7] + '_'
    host_classes = {}
    for leaf in (ROOT/'firmware/ios').iterdir():
        if leaf.suffix in ('.m', '.inc', '.h'):
            for name in re.findall(r'@interface\s+(\w+)', leaf.read_text(encoding='utf-8')):
                host_classes[name] = class_namespace + name
    class_flags = ['-D'+name+'='+mapped for name,mapped in sorted(host_classes.items())]
    sdk = run(['xcrun', '--sdk', 'iphoneos', '--show-sdk-path'], capture=True).strip()
    cc = run(['xcrun', '--sdk', 'iphoneos', '-f', 'clang'], capture=True).strip()
    cxx = run(['xcrun', '--sdk', 'iphoneos', '-f', 'clang++'], capture=True).strip()
    ar = run(['xcrun', '-f', 'ar'], capture=True).strip()
    flags = ['-target', 'arm64-apple-ios27.0', '-isysroot', sdk, '-O2', '-fPIC']
    # Optimize host-side TCG dispatch without changing the guest ISA or UIKit.
    engine_flags = ['-target', 'arm64-apple-ios27.0', '-isysroot', sdk, '-O3', '-fPIC']
    env = dict(os.environ, CC=cc, CXX=cxx, AR=ar,
               CFLAGS=shlex.join(flags), CXXFLAGS=shlex.join(flags),
               OBJCFLAGS=shlex.join(flags), LDFLAGS=shlex.join(flags[:4]),
               PKG_CONFIG_LIBDIR=str(PREFIX / 'lib/pkgconfig'), PKG_CONFIG_PATH='',
               MACOSX_DEPLOYMENT_TARGET='', IPHONEOS_DEPLOYMENT_TARGET='27.0')
    deps = json.loads((ROOT / 'firmware/dependencies.json').read_text())['sources']
    miniz = fetch('miniz', deps['miniz'])
    miniz_headers = WORK/'miniz-include'
    miniz_headers.mkdir(exist_ok=True)
    (miniz_headers/'miniz_export.h').write_text('#define MINIZ_EXPORT\n')
    # Keep zlib's public symbols isolated, but retain miniz's archive writer:
    # the IPA repair path copies original ZIP entries and adds its private seal.
    zip_flags = ['-DMINIZ_NO_ZLIB_APIS', '-DMINIZ_NO_ZLIB_COMPATIBLE_NAMES',
                 '-I', miniz_headers, '-I', miniz]
    cross = WORK / 'ios.ini'
    cross.write_text('\n'.join([
        '[binaries]', 'c = ' + repr([cc] + flags), 'cpp = ' + repr([cxx] + flags),
        'objc = ' + repr([cc] + flags), 'ar = ' + repr(ar),
        'strip = ' + repr(run(['xcrun', '-f', 'strip'], capture=True).strip()),
        "pkg-config = 'pkg-config'", '[host_machine]', "system = 'darwin'",
        "subsystem = 'ios'", "cpu_family = 'aarch64'", "cpu = 'arm64'", "endian = 'little'",
        '[properties]', 'needs_exe_wrapper = true',
        'pkg_config_libdir = ' + repr(str(PREFIX / 'lib/pkgconfig')), ''
    ]))
    source = WORK / 'qemu'
    if not (source / '.git').exists():
        run(['git', 'init', source])
        run(['git', '-C', source, 'remote', 'add', 'origin', LOCK['qemu']['repository']])
    else:
        run(['git', '-C', source, 'remote', 'set-url', 'origin', LOCK['qemu']['repository']])
    run(['git', '-C', source, 'fetch', '--depth=1', 'origin', LOCK['qemu']['commit']])
    run(['git', '-C', source, 'checkout', '--detach', LOCK['qemu']['commit']])
    # The Actions cache may contain a source tree patched by the previous run.
    # Restore the exact upstream pin before applying the version-checked TCI/TCTI
    # and renderer patches again; generated gadget C files are untracked.
    run(['git', '-C', source, 'reset', '--hard', LOCK['qemu']['commit']])
    run(['git', '-C', source, 'clean', '-fdx'])
    if run(['git', '-C', source, 'status', '--porcelain'], capture=True).strip():
        raise RuntimeError('Pinned QEMU source did not return to a clean state')
    # Guest-tools ABI is tied to exact QEMU inputs. Fetch only the public source
    # files the release manifest fingerprints; fail closed on any mismatch.
    from preparer import LOCK as PREPARER_LOCK, ensure_guest_inputs
    guest_archive=WORK/'downloads'/PREPARER_LOCK['guest_tools']['archive']
    guest_archive.parent.mkdir(parents=True,exist_ok=True)
    if not guest_archive.exists():
        with urllib.request.urlopen(PREPARER_LOCK['guest_tools']['url'],timeout=90) as response, guest_archive.open('wb') as out:
            shutil.copyfileobj(response,out)
    if hashlib.file_digest(guest_archive.open('rb'),'sha256').hexdigest()!=PREPARER_LOCK['guest_tools']['sha256']:
        raise RuntimeError('Guest-tools archive digest mismatch')
    with zipfile.ZipFile(guest_archive) as package:
        guest_manifest=json.loads(package.read(PREPARER_LOCK['guest_tools']['directory']+'manifest.json'))
    ensure_guest_inputs(source, guest_manifest, LOCK['qemu'])
    # Check the whole host source against the real device SDK before spending
    # time compiling the engine. Linking later reuses this exact object.
    host_object = WORK / 'host.o'
    kernarium_include_flags = []
    kernarium_link_objects = []
    if kernarium_linux_input:
        kernarium_root = kernarium_linux_input['source']
        guesthost_source = kernarium_root / 'GuestHost/Sources'
        kernarium_include_flags = ['-I', kernarium_root, '-I', guesthost_source, '-DONF_ENABLE_KERNARIUM_LINUX=1']
        for name, source_path in (
            ('kernarium-runtime-loader.o', guesthost_source / 'KernariumRuntimeLoader.mm'),
            ('ikernel-panel-bridge.o', ROOT / 'firmware/ios/IKernelPanelBridge.mm'),
            ('kernarium-linux-backend.o', ROOT / 'firmware/ios/KernariumLinuxRuntime.mm'),
            *((('idroidmony-linux-backend.o',
                ROOT / 'firmware/ios/IDroidmonyRuntime.mm'),)
              if kernarium_linux_input else ()),
        ):
            object_path = WORK / name
            run([cxx, *flags, '-std=gnu++20', *class_flags, *kernarium_include_flags, '-fobjc-arc', '-fmodules',
                 '-Werror=objc-method-access', '-Werror=implicit-function-declaration',
                 '-c', source_path, '-o', object_path], env=env)
            kernarium_link_objects.append(object_path)
    host_compile_flags = kernarium_include_flags
    run([cc, *flags, *class_flags, *host_compile_flags, '-fobjc-arc', '-fmodules', '-ferror-limit=0', '-Werror=implicit-function-declaration',
         *zip_flags,
         '-I', source/'contrib/ios-app', '-I', source/'contrib/macos-app',
         '-c', ROOT/'firmware/ios/main.m', '-o', host_object], env=env)
    zip_objects = []
    for filename in ('miniz.c', 'miniz_tdef.c', 'miniz_tinfl.c', 'miniz_zip.c'):
        obj = WORK/(filename + '.o')
        run([cc, *flags, *zip_flags, '-c', miniz/filename, '-o', obj], env=env)
        zip_objects.append(obj)
    # Real streaming ZIP implementation against synthetic archives, on the
    # Xcode host only. This is a file contract, not an iOS/guest boot test.
    native_env = dict(os.environ)
    for key in ('IPHONEOS_DEPLOYMENT_TARGET', 'MACOSX_DEPLOYMENT_TARGET', 'SDKROOT'):
        native_env.pop(key, None)
    from guest_installer import build as build_guest_installer
    guest_installer = build_guest_installer(ROOT, source, WORK, run, native_env)
    # Build the in-process IPSW preparer for the same arm64 iOS target. Its
    # FFI enters the already-linked interpreter; it never launches a CLI.
    from preparer import stage as stage_preparer, guest_tools as stage_guest_tools, build_catalog as build_preparation_catalog
    preparer_work = WORK/'phone-preparer'
    preparer_downloads = WORK/'downloads'
    preparer_source = stage_preparer(preparer_work, preparer_downloads)
    guest_tools_dir, guest_tools_receipt = stage_guest_tools(preparer_work, preparer_downloads, source)
    preparer_source.joinpath('PreparationCatalog.json').write_text(
        json.dumps(build_preparation_catalog(preparer_source), separators=(',', ':'), ensure_ascii=False)+'\n', encoding='utf-8')
    run(['rustup','target','add','aarch64-apple-ios'], env=native_env)
    cargo_env = dict(env, CARGO_TARGET_DIR=str(preparer_source/'target'))
    # rustc parses an empty macOS deployment target before it considers the
    # requested iOS target; the native compiler environment uses this key only
    # for C/ObjC probes, so remove it for Cargo and keep the iOS target set.
    cargo_env.pop('MACOSX_DEPLOYMENT_TARGET', None)
    run(['cargo','build','--locked','--release','--lib','-p','oldnew-preparer','--target','aarch64-apple-ios'],
        cwd=preparer_source, env=cargo_env)
    preparer_lib=preparer_source/'target/aarch64-apple-ios/release/liboldnew_preparer.a'
    if not preparer_lib.is_file(): raise RuntimeError('Embedded IPSW preparer library was not built')
    preparer_resource=WORK/'preparer-resources'; preparer_resource.mkdir(parents=True,exist_ok=True)
    shutil.copy2(preparer_source/'PreparationCatalog.json', preparer_resource/'PreparationCatalog.json')
    for path in guest_tools_dir.iterdir(): shutil.copy2(path, preparer_resource/path.name)
    run(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fsanitize=address,undefined',
         ROOT/'tests/firmware-scheduler.m','-framework','Foundation','-o',WORK/'scheduler-check'],env=native_env)
    run([WORK/'scheduler-check'],env=native_env)
    ipa_fixtures = WORK/'ipa-fixtures'
    run([sys.executable,ROOT/'tests/firmware-ipa-fixtures.py',ipa_fixtures,guest_installer],env=native_env)
    run(['xcrun','--sdk','macosx','clang','-fobjc-arc','-fsanitize=address,undefined',*zip_flags,
         ROOT/'tests/firmware-ipa.m',miniz/'miniz.c',miniz/'miniz_tdef.c',miniz/'miniz_tinfl.c',miniz/'miniz_zip.c',
         '-framework','Foundation','-o',WORK/'ipa-check'],env=native_env)
    run([WORK/'ipa-check',ipa_fixtures],env=native_env)
    if not preparer_lib.is_file() or not (preparer_resource/'PreparationCatalog.json').exists():
        raise RuntimeError('Phone preparer was not staged before IPA assembly')
    run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-fsanitize=address,undefined',
         ROOT/'tests/firmware-preparation-arguments.m', '-framework', 'Foundation',
         '-o', WORK/'preparation-arguments-check'], env=native_env)
    run([WORK/'preparation-arguments-check'], env=native_env)
    run(['xcrun','--sdk','macosx','clang','-std=c11','-fsanitize=address,undefined',
         ROOT/'tests/firmware-power-cycle.c','-o',WORK/'power-cycle-check'],env=native_env)
    run([WORK/'power-cycle-check'],env=native_env)
    from tci_contract import definition
    paths_contract = WORK/'firmware-component-contract.inc'
    paths_contract.write_text(definition((ROOT/'firmware/ios/main.m').read_text(),
                                        'static NSURL *Component('))
    run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-fsanitize=address,undefined',
         '-DFIRMWARE_COMPONENT_CONTRACT="' + str(paths_contract) + '"',
         ROOT/'tests/firmware-boot-profile.m', '-framework', 'Foundation',
         '-o', WORK/'boot-profile-check'], env=native_env)
    run([WORK/'boot-profile-check'], env=native_env)
    run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-fblocks', '-fsanitize=address,undefined',
         '-DPUBLIC_N42_KEYS_PATH="' + str(PUBLIC_KEYS) + '"',
         '-DPUBLIC_N42_MANIFEST_PATH="' + str(ROOT/'tests/fixtures/n42-buildmanifest-contract.json') + '"',
         ROOT/'tests/firmware-key-coverage.m', '-framework', 'Foundation',
         '-o', WORK/'firmware-key-coverage-check'], env=native_env)
    run([WORK/'firmware-key-coverage-check'], env=native_env)
    run(['xcrun', '--sdk', 'macosx', 'clang', '-std=gnu11', '-fsanitize=address,undefined',
         ROOT/'tests/firmware-frame-pool.m', '-framework', 'CoreGraphics', '-framework', 'CoreFoundation',
         '-o', WORK/'frame-pool-check'], env=native_env)
    run([WORK/'frame-pool-check'], env=native_env)
    print('Offline CoreGraphics immutable frame-pool ownership passed. No guest executed.', flush=True)
    fixtures = WORK/'zip-fixtures'
    run([sys.executable, ROOT/'tests/firmware-zip-fixtures.py', fixtures], env=native_env)
    run(['xcrun', '--sdk', 'macosx', 'clang', '-fobjc-arc', '-fblocks', '-g', '-O1',
         '-fsanitize=address', '-fno-omit-frame-pointer', *zip_flags,
         ROOT/'tests/firmware-zip.m', miniz/'miniz.c', miniz/'miniz_tdef.c', miniz/'miniz_tinfl.c', miniz/'miniz_zip.c',
         '-framework', 'Foundation', '-o', WORK/'zip-check'], env=native_env)
    run([WORK/'zip-check', fixtures, WORK/'zip-contract-output'], env=native_env)
    for name in ['libffi', 'pcre2', 'pixman', 'glib', 'openssl', 'ffmpeg']:
        spec = deps[name]
        dep_source = fetch(name, spec)
        stamp = PREFIX / ('.' + name + '-' + spec['sha256'])
        if stamp.exists():
            continue
        build = WORK / ('dep-' + name)
        build.mkdir(exist_ok=True)
        if name == 'ffmpeg':
            run([dep_source/'configure', '--prefix=' + str(PREFIX), '--libdir=' + str(PREFIX/'lib'),
                 '--enable-cross-compile', '--target-os=darwin', '--arch=aarch64', '--cc=' + cc, '--cxx=' + cxx,
                 '--ar=' + ar, '--sysroot=' + sdk, '--extra-cflags=' + shlex.join(flags),
                 '--extra-ldflags=' + shlex.join(flags[:4]), '--disable-autodetect', '--disable-everything',
                 '--disable-programs', '--disable-doc', '--disable-network', '--disable-shared', '--enable-static',
                 '--enable-pic', '--disable-avdevice', '--disable-avformat', '--disable-avfilter',
                 '--disable-swscale', '--disable-swresample', '--enable-avcodec', '--enable-avutil',
                 '--enable-decoder=aac,mp3,alac,h264', '--enable-encoder=aac', '--enable-parser=aac,mpegaudio,h264'], cwd=build, env=env)
            run(['make', '-j', str(os.cpu_count() or 2)], cwd=build, env=env)
            run(['make', 'install'], cwd=build, env=env)
            components = (build/'config_components.h').read_text()
            for symbol in ('AAC_DECODER', 'MP3_DECODER', 'ALAC_DECODER', 'H264_DECODER', 'AAC_ENCODER'):
                if not re.search(r'^#define CONFIG_' + symbol + r'\s+1\s*$', components, re.M):
                    raise RuntimeError('Required guest codec missing: ' + symbol)
        elif name == 'openssl':
            run(['perl', dep_source/'Configure', 'ios64-xcrun', 'no-shared', 'no-tests',
                 'no-dso', 'no-module', '--prefix=' + str(PREFIX), '--libdir=lib'], cwd=build, env=env)
            run(['make', '-j', str(os.cpu_count() or 2), 'build_libs'], cwd=build, env=env)
            run(['make', 'install_dev'], cwd=build, env=env)
        elif name in ('libffi', 'pcre2'):
            options = ['--host=aarch64-apple-darwin', '--prefix=' + str(PREFIX),
                       '--libdir=' + str(PREFIX / 'lib'), '--enable-static', '--disable-shared']
            options += (['--disable-exec-static-tramp'] if name == 'libffi' else
                        ['--disable-jit', '--disable-pcre2grep-libz', '--disable-pcre2grep-libbz2'])
            run([dep_source / 'configure', *options], cwd=build, env=env)
            run(['make', '-j', str(os.cpu_count() or 2)], cwd=build, env=env)
            run(['make', 'install'], cwd=build, env=env)
        else:
            if name == 'glib':
                # GLib still needs its gettext ABI when NLS is disabled. Use
                # its own explicitly pinned fallback for untranslated host logs.
                intl = dep_source / 'subprojects/proxy-libintl'
                spec_intl = LOCK['host_log_localization']
                if not (intl / '.git').exists():
                    run(['git', 'init', intl])
                    run(['git', '-C', intl, 'remote', 'add', 'origin', spec_intl['repository']])
                run(['git', '-C', intl, 'fetch', '--depth=1', 'origin', spec_intl['commit']])
                run(['git', '-C', intl, 'checkout', '--detach', spec_intl['commit']])
            options = (['-Dtests=disabled', '-Ddemos=disabled', '-Dgtk=disabled'] if name == 'pixman' else
                       ['-Dtests=false', '-Dinstalled_tests=false', '-Ddocumentation=false',
                        '-Dman-pages=disabled', '-Ddtrace=disabled', '-Dsystemtap=disabled',
                        '-Dsysprof=disabled', '-Dlibmount=disabled', '-Dselinux=disabled',
                        '-Dlibelf=disabled', '-Dintrospection=disabled', '-Dnls=disabled', '-Dxattr=false'])
            run(['meson', 'setup', build, dep_source, '--cross-file', cross,
                 '--prefix', PREFIX, '--libdir', 'lib', '--default-library=static',
                 '--wrap-mode=nodownload', *options], env=env)
            run(['ninja', '-C', build, 'install'], env=env)
        stamp.touch()
    # Build-time generators execute on the Xcode Mac, while every engine object
    # targets iOS27. The deployment environment must not turn the native tool
    # compiler into an iOS compiler (its sanity executable cannot run on macOS).
    env.pop('IPHONEOS_DEPLOYMENT_TARGET', None)
    env.pop('MACOSX_DEPLOYMENT_TARGET', None)
    from patch_engine import (patch_renderer, patch_initialization, patch_interpreter, patch_tcti,
                              patch_nand_raw_reads,
                              patch_n72_bcm4325_common_cis, validate_n72_bcm4325_common_cis,
                              patch_guest_profiler_dump_limit)
    tcti_report = None
    tcti_frame_report = None
    tcti_call_report = None
    tcti_scalar_report = None
    tcti_memory_report = None
    tcti_address_report = None
    tcti_selector_report = None
    baseline_contract = fixed_contract = dispatch_contract = None
    patch_n72_bcm4325_common_cis(source)
    validate_n72_bcm4325_common_cis(source)
    patch_guest_profiler_dump_limit(source)
    nand_read_report = patch_nand_raw_reads(source, ROOT)
    nand_direct_probe = WORK / 'nand-direct-read-contract'
    run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c11', '-D_DARWIN_C_SOURCE', '-Wall', '-Wextra',
         '-Werror', '-O2', ROOT/'tests/firmware-nand-direct.c', '-o', nand_direct_probe], env=native_env)
    run([nand_direct_probe], env=native_env)
    if tcg_backend == 'tcti':
        vendor = ROOT / 'firmware/engine/tcti/aarch64-tcti'
        expected_vendor_files = LOCK['tcti'].get('files_sha256', {})
        if set(expected_vendor_files) != {
                'tcg-target.c.inc', 'tcg-target.h', 'tcg-target-con-set.h',
                'tcg-target-con-str.h', 'tcg-target-opc.h.inc',
                'tcg-target-has.h', 'tcg-target-mo.h',
                'tcti_memory.py', 'tcti-layout.h',
                'tcti-gadget-gen.py', 'tcti-vector-ops.c', 'tcti-vector-ops.h',
                'tcg-target-vector.inc', 'tcg-vector-lowering.inc',
                'tcg-runtime-tcti.c'}:
            raise RuntimeError('Pinned TCTI source manifest is incomplete')
        for name, expected_digest in expected_vendor_files.items():
            path = vendor / name
            actual_digest = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
            if actual_digest != expected_digest:
                raise RuntimeError('Pinned TCTI source digest mismatch: ' + name)
        tcti_report = patch_tcti(source, ROOT)
        from tcti_native_contracts import run_tcti_native_contracts
        native_contracts = run_tcti_native_contracts(source, ROOT, WORK, native_env)
        tcti_call_report = native_contracts['call']
        tcti_scalar_report = native_contracts['scalar']
        tcti_memory_report = native_contracts['memory']
        tcti_address_report = native_contracts['address']
        tcti_selector_report = native_contracts['selector']
        tcti_frame_report = native_contracts['frame']
        target_contract = (source / 'tcg/aarch64-tcti/tcg-target.c.inc').read_text(encoding='utf-8')
        for obsolete in ('INDEX_op_tci_', 'ffi_cif', 'tcg_out_op_rrr(s, INDEX_op_tci'):
            if obsolete in target_contract:
                raise RuntimeError('TCTI target still contains TCI-only code: ' + obsolete)
        for required in ('TCGOutOp', 'tcg_out_tcti_qemu_ldst', 'tcg_qemu_tb_exec',
                         'tcg_target_call_iarg_regs', 'patch_reloc',
                         'gadget_br_indirect', 'gadget_goto_ptr',
                         'TCG_COND_TSTEQ', 'TCG_COND_TSTNE',
                         'tcg_out_tcti_shift', 'tcg_out_tcti_movi',
                         'gadget_ext8s_i32', 'gadget_ext16s_i64',
                         'gadget_ext32s_i64', 'gadget_ext32u_i64'):
            if required not in target_contract:
                raise RuntimeError('QEMU 11 TCTI target contract is incomplete: ' + required)
        print('QEMU 11 typed TCG target contract verified; no TCI bytecode or libffi backend selected.', flush=True)
        vector_lowering = (source / 'tcg/aarch64-tcti/tcg-vector-lowering.inc').read_text(encoding='utf-8')
        vector_target = (source / 'tcg/aarch64-tcti/tcg-target-vector.inc').read_text(encoding='utf-8')
        vector_ops = (source / 'tcg/aarch64-tcti/tcti-vector-ops.c').read_text(encoding='utf-8')
        builders = (source / 'tcg/tcg-op-vec.c').read_text(encoding='utf-8')
        required_vector_contract = (
                'helper_info_tcti_vec_op', 'tcg_gen_call6',
                'tcti_vector_opcode', 'tcti_vector_condition',
                'tcg_out_vec_op', 'TCG_TYPE_V64',
                'tcg_expand_vec_op(opc, type, vece, r, a')
        for item in required_vector_contract:
            haystack = (builders if item.startswith('tcg_expand_vec_op') else
                        vector_lowering + vector_target + vector_ops)
            if item not in haystack:
                raise RuntimeError('TCTI scalar-vector contract is incomplete: ' + item)
        target_caps = (source / 'tcg/aarch64-tcti/tcg-target-has.h').read_text(encoding='utf-8')
        if '#define TCG_TARGET_HAS_v64              1' not in target_caps:
            raise RuntimeError('TCTI V64 scalar alias is not enabled')
        for name in ('vec_gen_2', 'vec_gen_3', 'vec_gen_4', 'vec_gen_6'):
            start = builders.find('void ' + name + '(')
            end = builders.find('\n}', start)
            if start < 0 or end < 0 or 'CONFIG_TCG_THREADED_INTERPRETER' not in builders[start:end]:
                raise RuntimeError('TCTI vector builder is not intercepted: ' + name)
        print('TCTI scalar-vector ABI verified: all generic vector builder arities lower before codegen.', flush=True)
        movcond_source = (source / 'tcg/tcg-op.c').read_text(encoding='utf-8')
        for name in ('tcg_gen_movcond_i32', 'tcg_gen_movcond_i64'):
            start = movcond_source.find('void ' + name + '(')
            end = movcond_source.find('\n}', start)
            body = movcond_source[start:end]
            if start < 0 or end < 0 or 'CONFIG_TCG_THREADED_INTERPRETER' not in body or \
                    'tcg_gen_setcond_' not in body or 'tcg_gen_andc_' not in body:
                raise RuntimeError('TCTI scalar movcond lowering is incomplete: ' + name)
        print('TCTI scalar movcond lowering verified: no conditional-select emitter is required.', flush=True)
        cpu_exec_diagnostics = (source / 'accel/tcg/cpu-exec.c').read_text(encoding='utf-8')
        if 'onios_guest_tb_sample_this = (++onios_guest_tb_local_count & 127) == 0;' not in cpu_exec_diagnostics or \
                'qatomic_add(&onios_guest_tb_count, 128);' not in cpu_exec_diagnostics or \
                'qatomic_set(&onios_guest_tb_pc, log_pc(cpu, itb))' not in cpu_exec_diagnostics or \
                'qatomic_set(&onios_guest_tb_icount, itb->icount)' not in cpu_exec_diagnostics:
            raise RuntimeError('TCTI guest TB progress sampling is not connected to CPU execution')
        print('TCTI guest TB count and last PC are connected to every block entry.', flush=True)
        vector_probe = WORK / 'tcti-vector-semantics'
        run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c11', '-Wall', '-Wextra',
             '-Werror', '-O2', '-I', ROOT,
             ROOT/'tests/firmware-tcti-vector.c',
             ROOT/'firmware/engine/tcti/aarch64-tcti/tcti-vector-ops.c',
             '-o', vector_probe], env=native_env)
        run([vector_probe], env=native_env)
    else:
        from tci_contract import prepare as prepare_tci_contract
        from tci_dispatch import prepare_contract as prepare_dispatch_contract
        dispatch_contract = prepare_dispatch_contract(source, WORK)
        baseline_contract = prepare_tci_contract(source, WORK, 'baseline')
        patch_interpreter(source)
        fixed_contract = prepare_tci_contract(source, WORK, 'adjacent')
    patch_renderer(source, ROOT)
    patch_initialization(source, ROOT)
    progress_source = (ROOT/'firmware/engine/progress.c').read_text(encoding='utf-8')
    arm_machine_source = (source/'hw/arm/ipod_touch_2g.c').read_text(encoding='utf-8')
    if 'onios_arm_abort_snapshot(cpu);' not in progress_source or \
            'void onios_arm_abort_snapshot(CPUState *cs)' not in arm_machine_source or \
            '[FIRMWARE-ARM-ABORT]' not in arm_machine_source:
        raise RuntimeError('ARM abort vector diagnostics are not connected to the bounded progress sampler')
    if '[FIRMWARE-NAND] page-reads=' not in progress_source or \
            ' raw-direct-ops=' not in progress_source or ' raw-block-ops=' not in progress_source or \
            'raw_direct_bytes' not in progress_source or 'raw_block_bytes' not in progress_source:
        raise RuntimeError('Raw NAND direct/block interval counters are not connected to the runtime heartbeat')
    host_source = (ROOT/'firmware/ios/main.m').read_text(encoding='utf-8')
    fmss_trace_source = (source/'hw/arm/trace-events').read_text(encoding='utf-8')
    if '@"-trace", @"enable=ipod_touch_fmss_stats_log"' not in host_source or \
            'ipod_touch_fmss_stats_log(const char *msg)' not in fmss_trace_source:
        raise RuntimeError('The bounded FMSS NAND page statistics trace is not enabled')
    chaining_source = (source/'accel/tcg/cpu-exec-common.c').read_text(encoding='utf-8')
    cpu_exec_source = (source/'accel/tcg/cpu-exec.c').read_text(encoding='utf-8')
    required_runtime_diagnostics = ('IT_VCPU_ACCT', 'IT_GUEST_PROF', 'IT_GUEST_PROF_EVERY',
                                    'IT_GUEST_PROF_DUMP', 'IT_GUEST_PROF_MAX_DUMPS',
                                    'IT_GUEST_PROF_TOP', 'OLDNEW_FIRMWARE_PERF_ACCOUNTING')
    if not all(value in host_source for value in required_runtime_diagnostics) or \
            'if (profileEnabled)' not in host_source or \
            'unsetenv("IT_VCPU_ACCT")' not in host_source or \
            'unsetenv("IT_GUEST_PROF")' not in host_source or \
            'setenv("IT_GUEST_PROF_DUMP", "1000", 1)' not in host_source or \
            'setenv("IT_GUEST_PROF_MAX_DUMPS", "8", 1)' not in host_source or \
            'qemu_loglevel_mask(CPU_LOG_TB_NOCHAIN)' not in chaining_source or \
            'cflags |= CF_NO_GOTO_TB' not in chaining_source or \
            'guest_prof_dump_count < guest_prof_max_dumps' not in cpu_exec_source or \
            'guest_prof_dump_count++;' not in cpu_exec_source or \
            'IT_GUEST_PROF_MAX_DUMPS' not in cpu_exec_source or \
            'onios_guest_tb_active' not in cpu_exec_source or \
            'onios_guest_tb_exec_start_us' not in cpu_exec_source or \
            'onios_guest_tb_exec_stream' not in cpu_exec_source or \
            'if (onios_guest_prof_enabled) guest_prof_sample(cpu, itb);' not in cpu_exec_source or \
            'qemu_tcg_mttcg_enabled()' not in progress_source or '[HOST-ACCEL]' not in progress_source or \
            'last-tb-pc=' not in progress_source or 'last-tb-insns=' not in progress_source or \
            'tb-active=' not in progress_source or 'tb-age-ms=' not in progress_source or \
            'tb-stream=0x' not in progress_source or \
            '[HOST-TB-DISPATCH]' not in progress_source or \
            'onios_cpu_tb_stage' not in progress_source or \
            'onios_guest_tb_count' not in progress_source or 'onios_guest_tb_icount' not in progress_source:
        raise RuntimeError('Runtime MTTCG and guest-instruction stall diagnostics are incomplete')
    if '[FIRMWARE-ARM-FIQ]' not in arm_machine_source:
        raise RuntimeError('ARM FIQ-mode context diagnostics are incomplete')
    print('Runtime MTTCG state and bounded guest PC/work profiling are wired into the log.', flush=True)
    print('ARM abort diagnostics connected: low-frequency IFAR/IFSR, DFAR/DFSR, SCTLR/VBAR.', flush=True)
    if tcg_backend == 'tci':
        run(['xcrun', '--sdk', 'macosx', 'clang', '-std=gnu11', '-O2',
             '-Wno-initializer-overrides', '-ferror-limit=0', '-fsanitize=address,undefined',
             '-DTCI_DISPATCH_CONTRACT="' + str(dispatch_contract) + '"',
             ROOT/'tests/firmware-tci-dispatch.c', '-lffi', '-o', WORK/'tci-dispatch-check'], env=native_env)
        run([WORK/'tci-dispatch-check'], env=native_env)
        for name, contract in [('baseline', baseline_contract), ('adjacent', fixed_contract)]:
            probe = WORK / ('tci-layout-' + name)
            run(['xcrun', '--sdk', 'macosx', 'clang', '-std=gnu11', '-fsanitize=address,undefined',
                 '-DCONFIG_TCG_INTERPRETER=1', '-DTCI_CONTRACT="' + str(contract) + '"',
                 ROOT/'tests/firmware-tci-layout.c', '-o', probe], env=env)
            run([probe, name], env=dict(env, LT_TB_META_APART='on'))
    else:
        print('TCTI selected; skipping TCI-only dispatch and bytecode-layout contracts.', flush=True)
    arm_cpu_source = (source / 'target/arm/cpu.c').read_text(encoding='utf-8')
    if '.mttcg_supported = true' not in arm_cpu_source:
        raise RuntimeError('Pinned ARM target does not declare safe MTTCG execution')
    print('ARM guest declares MTTCG support; one-vCPU worker may run independently of the QEMU event loop.', flush=True)
    run(['xcrun', '--sdk', 'macosx', 'clang', ROOT/'tests/firmware-unpack.c', '-o', WORK/'unpack-check'], env=env)
    run([WORK/'unpack-check'], env=env)
    run(['xcrun', '--sdk', 'macosx', 'clang', '-std=c11',
         ROOT/'tests/firmware-init-guard.c', ROOT/'firmware/engine/init-guard.c',
         '-o', WORK/'init-guard-check'], env=env)
    for mode in ('1', '2'):
        run([WORK/'init-guard-check', mode], env=env)
    late_exit = subprocess.run([str(WORK/'init-guard-check'), '3'], env=env)
    if late_exit.returncode != 12:
        raise RuntimeError('The initialization guard intercepted an out-of-scope runtime exit')
    # Append host frame ownership to the checked patches applied after the clean
    # source reset above. Restoring upstream here would discard the NAND stats bridge.
    ui = source / 'contrib/ios-app/qemu-ios-ui.c'
    patched_ui = ui.read_text(encoding='utf-8')
    firmware_models = DEVICES.get('firmware_machines', [])
    catalog = json.loads((ROOT/'firmware/ios/FirmwareCatalog.json').read_text(encoding='utf-8'))['firmwares']
    product_routes = {}
    for model in firmware_models:
        if model['config'] not in DEVICES['boards']:
            raise RuntimeError('Firmware board profile uses an unbuilt QEMU config: ' + model['board'])
        pattern = r'\{\s*"' + re.escape(model['machine']) + r'"\s*,\s*"' + re.escape(model['board']) + r'"\s*,'
        if not re.search(pattern, patched_ui):
            raise RuntimeError('Pinned QEMU has no iOS device-info route for ' + model['board'])
        for product in model['products']:
            if product in product_routes:
                raise RuntimeError('Duplicate firmware product route: ' + product)
            product_routes[product] = model['board']
    # Legacy format-1 devices use named board emulation routes. Modern
    # format-2 iOS/iPadOS guests use the separate generic AArch64 virt backend
    # and must not be forced into an unrelated iPod/iPhone legacy board table.
    legacy_catalog = [item for item in catalog if not item.get('components')]
    missing_routes = sorted({item['device'] for item in legacy_catalog} - set(product_routes))
    if missing_routes:
        raise RuntimeError('Download catalog contains firmware without a board profile: ' + ', '.join(missing_routes))
    mismatched_boards = sorted(
        f"{item.get('device')} {item.get('version')}: catalog says {item.get('board')}, route says {product_routes.get(item.get('device'))}"
        for item in legacy_catalog
        if item.get('board') != product_routes.get(item.get('device'))
    )
    if mismatched_boards:
        raise RuntimeError('Download catalog board identities do not match QEMU routes: ' + '; '.join(mismatched_boards))
    print('Firmware board profiles verified against the pinned QEMU device table and catalog:',
          json.dumps(firmware_models, ensure_ascii=False), flush=True)
    ui.write_text(patched_ui + '\n' + (ROOT/'firmware/engine/frame-copy.inc').read_text(encoding='utf-8'),
                  encoding='utf-8')
    # Select actual Apple boards; avoid unrelated default ARM platforms.
    (source / 'configs/devices/arm-softmmu/oldnewios.mak').write_text(
        ''.join(symbol + '=y\n' for symbol in
                DEVICES['boards'] + [device['config'] for device in DEVICES['shared']]))
    build = WORK / 'qemu-build'
    build.mkdir(exist_ok=True)
    configure_args = [source / 'configure', '--target-list=arm-softmmu', '--cpu=aarch64', '--cross-prefix=',
         '--host-cc=xcrun --sdk macosx clang', '--cc=' + cc, '--cxx=' + cxx, '--objcc=' + cc,
         '--extra-cflags=' + shlex.join(engine_flags + ['-I' + str(PREFIX/'include'), '-ferror-limit=0']), '--extra-objcflags=' + shlex.join(flags),
         '--extra-ldflags=' + shlex.join(flags[:4] + ['-L' + str(PREFIX/'lib'), '-lcrypto']), '--enable-tcg',
         '--enable-pixman', '--without-default-devices', '--with-devices-arm=oldnewios',
         '--without-default-features', '--disable-docs', '--disable-tools', '--disable-guest-agent',
         '--disable-plugins', '--disable-hvf', '--disable-cocoa', '--disable-slirp',
         '--disable-rust', '--enable-fdt=internal', '--audio-drv-list=', '--disable-werror']
    if tcg_backend == 'tci':
        configure_args.append('--enable-tcg-interpreter')
    run(configure_args, cwd=build, env=env)
    # Meson appends its default -O2 after --extra-cflags. Set its actual
    # optimization option, then verify the final compiler command below.
    # Meson configure can update coredata while leaving generated config-host.h
    # stale until the next Ninja invocation. Regenerate the build files before
    # checking CONFIG_TCG_* or querying the actual target command closure.
    qemu_meson = build / 'pyvenv/bin/meson'
    if not qemu_meson.is_file():
        raise RuntimeError('QEMU configure did not install its pinned Meson executable: ' + str(qemu_meson))
    meson_args = [qemu_meson, 'configure', build, '-Doptimization=3']
    if tcg_backend == 'tcti':
        meson_args += ['-Dtcg_interpreter=false', '-Dtcg_threaded_interpreter=true']
    run(meson_args, env=env)
    run(['ninja', '-C', build, 'reconfigure'], env=env)
    build_options = json.loads(run([qemu_meson, 'introspect', '--buildoptions', build], capture=True, env=env))
    optimization = next((str(option.get('value')) for option in build_options
                         if option.get('name') == 'optimization'), None)
    if optimization != '3':
        raise RuntimeError('QEMU Meson did not accept optimization=3: ' + repr(optimization))
    if tcg_backend == 'tcti':
        threaded_enabled = next((option.get('value') for option in build_options
                                 if option.get('name') == 'tcg_threaded_interpreter'), None)
        tci_enabled = next((option.get('value') for option in build_options
                            if option.get('name') == 'tcg_interpreter'), None)
        if threaded_enabled is not True or tci_enabled is not False:
            raise RuntimeError('Meson did not select TCTI exclusively: ' + repr((threaded_enabled, tci_enabled)))
    config = (build / 'config-host.h').read_text()
    if tcg_backend == 'tci':
        backend_configured = '#define CONFIG_TCG_INTERPRETER' in config
    else:
        backend_configured = '#define CONFIG_TCG_THREADED_INTERPRETER' in config
        if '#define CONFIG_TCG_INTERPRETER' in config:
            raise RuntimeError('TCTI build must not also enable the TCI backend')
    if not backend_configured or re.search(r'^#define CONFIG_HVF\b', config, re.M):
        raise RuntimeError('Refusing a build without the selected no-JIT interpreter backend')
    devices = (build/'arm-softmmu-config-devices.h').read_text()
    for symbol in DEVICES['boards'] + [device['config'] for device in DEVICES['shared']]:
        if not re.search(r'^#define ' + symbol + r'\s+1\s*$', devices, re.M):
            raise RuntimeError('Missing Apple board dependency: ' + symbol)
    # Relink Ninja's real engine closure, not a hand-maintained list of objects.
    commands = run(['ninja', '-t', 'commands', 'qemu-system-arm-unsigned'], cwd=build, capture=True)
    backend_source = 'tcg/tci.c' if tcg_backend == 'tci' else 'tcg/tcg.c'
    tci_command = next((line for line in commands.splitlines()
                        if backend_source in line and ('clang ' in line or 'clang\t' in line)), None)
    tci_optimizations = re.findall(r'(?<!\S)-O([0-3sz])(?:\s|$)', tci_command or '')
    if not tci_optimizations or tci_optimizations[-1] != '3':
        raise RuntimeError('Selected TCG compiler command does not end in -O3: ' + repr(tci_command))
    print('Selected TCG compiler optimization verified: final=-O3 backend=' + tcg_backend, flush=True)
    if tcg_backend == 'tcti':
        gadget_commands = [line for line in commands.splitlines()
                           if 'aarch64-tcti/tcti_' in line and '_gadgets.c' in line]
        if len(gadget_commands) != 27:
            raise RuntimeError('Expected 27 compiled TCTI gadget units, found ' + str(len(gadget_commands)))
        print('TCTI static gadget compile closure verified: units=27 executable-memory=none', flush=True)
    # Inspect the real target closure as well as Kconfig: a defined flag alone
    # does not establish that its implementation reaches the embedded library.
    for device in DEVICES['shared']:
        obj = device['source'].replace('/', '_') + '.o'
        if obj not in commands:
            raise RuntimeError('Missing Apple board link input: ' + device['source'])
    print('Apple shared device closure verified:', json.dumps(DEVICES), flush=True)
    if '-DIT_HAVE_AVCODEC' not in commands:
        raise RuntimeError('Apple media devices were built without the required libavcodec backend')
    for name in ('hw_arm_gles-host.c.o', 'hw_arm_gles-host-eagl.c.o'):
        if name not in commands:
            raise RuntimeError('Missing shared native GLES link input: ' + name)
    link = shlex.split(commands.splitlines()[-1])
    main_object = next(a for a in link if a.endswith('system_main.c.o'))
    # Build every link input, without linking/running a CLI executable.
    targets = [a for a in link if (a.endswith('.a') or a.endswith('.o')) and not Path(a).is_absolute()]
    # TCTI has a few exceptionally large generated translation units (up to
    # about 51 MiB of C source each). Limit simultaneous compiler memory while
    # still allowing the broad QEMU object closure to build concurrently.
    run(['ninja', '-k0', '-j2', *targets], cwd=build, env=env)
    cflags = shlex.split(run(['pkg-config', '--cflags', 'glib-2.0', 'pixman-1'], env=env, capture=True))
    includes = [build, build/'qapi', build/'trace', build/'ui', source,
                source/'include', source/'contrib/ios-app', source/'contrib/macos-app',
                source/'host/include/aarch64', source/'host/include/generic', source/'tcg/tci']
    objects = []
    for path in [source/'contrib/ios-app/qemu-ios-entry.c', source/'contrib/ios-app/qemu-ios-ui.c',
                 source/'contrib/macos-app/qemu-macos-extras.c', ROOT/'firmware/engine/bridge.c',
                 ROOT/'firmware/engine/init-guard.c', ROOT/'firmware/engine/progress.c',
                 ROOT/'firmware/engine/scheduling.c', ROOT/'firmware/engine/preparation.c']:
        obj = build / (path.stem + '.o')
        run([cc, *engine_flags, '-std=gnu11', '-D_GNU_SOURCE', '-D_FILE_OFFSET_BITS=64',
             *sum((['-I', str(p)] for p in includes), []), *cflags, '-c', path, '-o', obj], cwd=build, env=env)
        objects.append(str(obj))
    args = []
    index = 0
    for arg in link:
        if index:
            index = 0
            continue
        if arg == '-o':
            index = 1
        elif arg == main_object:
            args.extend(objects)
        elif arg.startswith('@') or arg == '-pie':
            continue
        else:
            args.append(arg)
    # File preparation and its callbacks belong to the host executable. Only
    # the interpreter operations cross the dylib boundary; no circular imports.
    library = build / 'libOldFirmware.dylib'
    exports = build / 'exports.txt'
    api = ['qemu_ios_main', 'onios_run', 'onios_codec_mask', 'qemu_ios_ui_frame', 'qemu_ios_ui_touch', 'qemu_ios_ui_touch2',
           'qemu_ios_ui_button', 'qemu_ios_ui_ready', 'qemu_ios_ui_pause', 'qemu_ios_ui_resume',
           'qemu_ios_ui_quit', 'qemu_ios_set_foreground', 'qemu_ios_ui_input_later',
           'qemu_ios_ui_cancel_input', 'qemu_ios_ui_storage_failed', 'onios_copy_frame', 'onios_frame_changed',
           'onios_interpreter', 'onios_report_progress', 'qemu_ios_ui_frame_size',
           'qemu_ios_device_info', 'qemu_ios_ui_paused', 'qemu_ios_ui_shutdown', 'qemu_ios_ui_guest_shutdown_confirmed',
           'qemu_ios_ui_powerdown', 'qemu_ios_ui_quit']
    api += ['qemu_ios_agent_request','qemu_ios_agent_cancel','qemu_ios_agent_result','qemu_ios_agent_free_result','qemu_ios_agent_status']
    api += ['onios_power_on','onios_power_on_status','onios_set_host_foreground']
    api += ['qemu_ios_device_info_at', 'onios_preparation_request', 'onios_preparation_status']
    exports.write_text(''.join('_' + a + '\n' for a in api))
    run([*args, '-dynamiclib', '-o', library, '-install_name', '@rpath/'+engine_name,
         '-Wl,-exported_symbols_list,' + str(exports)], cwd=build, env=env)
    out = ROOT / 'dist/firmware'
    app = out / 'Payload/OldNewFirmware.app'
    (app / 'Frameworks').mkdir(parents=True, exist_ok=True)
    shutil.copy2(library, app / 'Frameworks'/engine_name)
    if aarch64_dylib:
        shutil.copy2(aarch64_dylib, app / 'Frameworks/libAArch64System.dylib')
        shutil.copy2(ROOT/'build/aarch64-ios-device/aarch64-ios-embed.json', app/'AArch64EmbedReceipt.json')
    if kernarium_linux_input:
        staged_frameworks = {}
        for name, source_framework in kernarium_linux_input['frameworks'].items():
            destination = app / 'Frameworks' / source_framework.name
            shutil.copytree(source_framework, destination)
            run(['codesign', '--force', '--sign', '-', destination])
            staged_binary = destination / name
            staged_frameworks[name] = {
                'resource': 'Frameworks/' + destination.name,
                'binary_sha256': hashlib.sha256(staged_binary.read_bytes()).hexdigest(),
            }
        kernarium_linux_input['staged_frameworks'] = staged_frameworks
        kernarium_linux_input['staged_binary_sha256'] = staged_frameworks['KRuntime_6_18_4K']['binary_sha256']
        if kernarium_linux_input.get('idroidmony'):
            idroidmony = kernarium_linux_input['idroidmony']
            destination = app / 'Frameworks' / IDROIDMONTY_FRAMEWORK_NAME
            shutil.copytree(idroidmony['framework'], destination)
            run(['codesign', '--force', '--sign', '-', destination])
            idroidmony['staged_framework'] = destination
            idroidmony['staged_binary_sha256'] = hashlib.sha256(
                (destination / IDROIDMONTY_EXECUTABLE_NAME).read_bytes()).hexdigest()
        package_destination = app / 'KernariumLinux'
        shutil.copytree(kernarium_linux_input['package'], package_destination)
    shutil.copy2(preparer_resource/'PreparationCatalog.json', app/'PreparationCatalog.json')
    shutil.copy2(ROOT/'firmware/ios/idroidmony-jit.js', app/'idroidmony-jit.js')
    (app/'GuestTools').mkdir(exist_ok=True)
    for path in preparer_resource.iterdir():
        if path.name != 'PreparationCatalog.json': shutil.copy2(path, app/'GuestTools'/path.name)
    (app/'GuestInstaller-armv6.bin.zlib').write_bytes(zlib.compress(guest_installer.read_bytes(),9))
    kernarium_frameworks = ['-framework', 'Metal', '-framework', 'MetalKit', '-framework', 'Security'] if kernarium_linux_input else []
    host_linker = cxx if kernarium_link_objects else cc
    run([host_linker, *flags, host_object, *kernarium_link_objects, *zip_objects, preparer_lib, '-L', build, '-lOldFirmware',
         '-framework', 'UIKit', '-framework', 'Foundation', '-framework', 'CoreGraphics', '-framework', 'QuartzCore',
         '-framework', 'Security', '-framework', 'CFNetwork', '-liconv', '-lresolv',
         '-framework', 'UniformTypeIdentifiers', '-framework', 'BackgroundTasks', *kernarium_frameworks,
         '-lz', '-Wl,-rpath,@executable_path/Frameworks',
         '-o', app/'OldNewFirmware'], env=env)
    info = {'CFBundleIdentifier': 'com.fengluoxiao.oldnewios.firmware',
            'CFBundleExecutable': 'OldNewFirmware', 'CFBundleName': 'OldNewFirmware',
            'CFBundleDisplayName': 'OldNew 固件 ' + os.environ.get('GITHUB_RUN_NUMBER', 'dev'), 'CFBundlePackageType': 'APPL',
            'CFBundleShortVersionString': '0.2.1', 'CFBundleVersion': os.environ.get('GITHUB_RUN_NUMBER', '1'),
            'MinimumOSVersion': '27.0', 'LSRequiresIPhoneOS': True, 'UIDeviceFamily': [1, 2],
            'UIFileSharingEnabled': True, 'LSSupportsOpeningDocumentsInPlace': True,
            'LSApplicationQueriesSchemes': ['stikdebug', 'stikjit'],
            'UIBackgroundModes': ['processing'],
            'BGTaskSchedulerPermittedIdentifiers': ['com.fengluoxiao.oldnewios.firmware.ipsw-processing',
                                                    'com.fengluoxiao.oldnewios.firmware.ipsw-continued'],
            'UIApplicationSceneManifest': {'UIApplicationSupportsMultipleScenes': False,
                'UISceneConfigurations': {'UIWindowSceneSessionRoleApplication': [
                    {'UISceneConfigurationName': 'Firmware', 'UISceneDelegateClassName': host_classes['FirmwareScene']}]}},
            'UILaunchScreen': {}, 'UISupportedInterfaceOrientations': ['UIInterfaceOrientationPortrait']}
    (app/'Info.plist').write_bytes(plistlib.dumps(info))
    engine_receipt = dict(LOCK['qemu'])
    engine_receipt['cpu_backend'] = 'tcg-threaded-interpreter' if tcg_backend == 'tcti' else 'tcg-interpreter'
    if tcg_backend == 'tcti':
        engine_receipt['tcti'] = LOCK['tcti']
    performance_receipt = {
        'host_frame_pool': '3 immutable CoreGraphics pixel leases; bounded, no per-frame zero fill',
        'host_compiler_optimization': 'Meson optimization=3 verified on the selected TCG unit',
        'host_workers': ['TCG vCPU', 'native GLES', 'event-loop', 'UIKit main thread'],
        'guest_frame_pixel_format': 'QEMU x8r8g8b8/BGRX; CoreGraphics byteOrder32Little + alphaNoneSkipFirst ignores X',
        'cpu_execution_threads': 1,
        'scheduling': 'TCG MTTCG: one worker per guest vCPU, independent QEMU event loop; vCPU requests user-interactive QoS; Darwin selects the physical core',
        'physical_core_selection': 'user-interactive QoS requests performance-class scheduling; no CPU affinity or performance-core guarantee',
        'runtime_diagnostics': 'light MTTCG and guest-TB progress heartbeat; detailed BQL/MMIO accounting and guest-PC profile are opt-in; TCTI guest TB counters and watchdog timestamps are sampled every 128 blocks; bounded FMSS page-read stats trace; mutable TCTI chain dispatch; no guest-state mutation',
        'raw_nand_read': nand_read_report,
        'raw_nand_contract_test': 'POSIX read completeness, shared-file write coherence, and short-read fallback signal passed on Xcode host',
        'guest_profile': {'enabled_by_default': False, 'tb_sampling_interval': 128,
                          'dump_interval_sample_batches': 1000, 'maximum_dumps': 8,
                          'dump_top': 8, 'offline_contract': True},
        'tcti_chaining': 'TCTI mutable goto_tb/goto_ptr chaining enabled; CPU-loop round trip only at explicit exit_tb',
        'offline_frame_pool_contract': True,
        'profiling': 'upstream GLES/queue plus host copy/image times; not an FPS assertion'}
    if tcg_backend == 'tci':
        performance_receipt.update(tci_dispatch='79 unchanged opcode bodies; static threaded or switch selected by device checksum/timing',
                                    offline_dispatch_contract=True)
    else:
        performance_receipt['tcti_static_gadgets'] = tcti_report
        performance_receipt['tcti_frame'] = tcti_frame_report
        performance_receipt['tcti_call_contract'] = tcti_call_report
        performance_receipt['tcti_scalar_contract'] = tcti_scalar_report
        performance_receipt['tcti_memory_contract'] = tcti_memory_report
        performance_receipt['tcti_address_contract'] = tcti_address_report
        performance_receipt['tcti_selector_contract'] = tcti_selector_report
        performance_receipt['runtime_executable_code'] = False
        performance_receipt['guest_aot'] = False
    idroidmony_backend = None
    if kernarium_linux_input and kernarium_linux_input.get('idroidmony'):
        idroidmony = kernarium_linux_input['idroidmony']
        idroidmony_backend = {
            'source_commit': idroidmony['source_commit'],
            'source_files': idroidmony['source_files'],
            'framework': 'Frameworks/' + IDROIDMONTY_FRAMEWORK_NAME,
            'binary_sha256': idroidmony['staged_binary_sha256'],
            'framework_receipt_sha256': idroidmony['framework_receipt_sha256'],
            'kernel_receipt_sha256': idroidmony['kernel_receipt_sha256'],
            'kernel_image_sha256': idroidmony['kernel_image_sha256'],
            'kernel_image_bytes': idroidmony['kernel_image_bytes'],
            'exports': list(IDROIDMONTY_EXPORTS),
        }
    idroidmony_selected = bool(idroidmony_backend)
    receipt = dict(source_commit=commit, objc_host_classes=host_classes, engine_resource='Frameworks/'+engine_name,
                   aarch64_backend={'resource': 'Frameworks/libAArch64System.dylib' if aarch64_dylib else None,
                                    'embedded': bool(aarch64_dylib),
                                    'artifact_sha256': hashlib.sha256(Path(aarch64_dylib).read_bytes()).hexdigest() if aarch64_dylib else None,
                                    'embed_receipt': 'AArch64EmbedReceipt.json' if aarch64_dylib else None,
                                    'embed_receipt_sha256': aarch64_input['embed_report_sha256'] if aarch64_input else None,
                                    'qemu_commit': aarch64_input['qemu_commit'] if aarch64_input else None,
                                    'platform': aarch64_input['macho']['platform'] if aarch64_input else None,
                                    'minimum_ios_major': aarch64_input['macho']['minimum_ios_major'] if aarch64_input else None,
                                    'sdk_major': aarch64_input['macho']['sdk_major'] if aarch64_input else None,
                                    'exports': list(aarch64_input['macho']['exports']) if aarch64_input else [],
                                    'guest_execution_proven': False, 'ios_boot_proven': False},
                   ios_userspace_backend={
                       'runtime': (('iDroidmony JIT Linux + iDroid ikernel'
                                    if idroidmony_selected else
                                    'Kernarium Linux + iDroid ikernel')
                                   if kernarium_linux_input else None),
                       'framework': (
                           ('Frameworks/' + IDROIDMONTY_FRAMEWORK_NAME)
                           if idroidmony_selected else
                           ('Frameworks/' + kernarium_linux_input['framework_name']
                            if kernarium_linux_input else None)),
                       'framework_sha256': (
                           idroidmony_backend['binary_sha256']
                           if idroidmony_selected else
                           (kernarium_linux_input['staged_binary_sha256']
                            if kernarium_linux_input else None)),
                       'frameworks': (kernarium_linux_input['staged_frameworks']
                                      if kernarium_linux_input else None),
                       'idroidmony': idroidmony_backend,
                       'compact_package': ({
                           'resource': 'KernariumLinux',
                           'sha256': kernarium_linux_input['package_sha256'],
                           'files': kernarium_linux_input['package_files'],
                           'bytes': kernarium_linux_input['package_bytes'],
                           'limit_bytes': kernarium_linux_input['package_limit_bytes'],
                           'manifest_sha256': kernarium_linux_input['package_manifest_sha256'],
                           'receipt_sha256': kernarium_linux_input['package_receipt_sha256'],
                       } if kernarium_linux_input else None),
                       'kernarium_commit': kernarium_linux_input['source_commit'] if kernarium_linux_input else None,
                       'ikernel_commit': LOCK['ios_userspace']['ikernel']['commit'] if kernarium_linux_input else None,
                       'android_guest': False,
                       'guest_signature_verification': False if kernarium_linux_input else None,
                       'apple_boot_authorization_required': False if kernarium_linux_input else None,
                       'signature_policy': 'skipped-idroid-parity' if kernarium_linux_input else None,
                       'guest_execution_proven': False,
                       'ios_launchd_proven': False,
                       'springboard_proven': False,
                   },
                   preparer={'library':'linked:oldnew-preparer','catalog':'PreparationCatalog.json',
                             'guest_tools':'GuestTools/','entries':len(build_preparation_catalog(preparer_source)['entries']),
                             'guest_boot_verified':False},
                   guest_installer={'architecture':'armv6', 'execution':'selected no-JIT TCG interpreter; self-authored MobileInstallation client',
                                    'sha256':hashlib.sha256(guest_installer.read_bytes()).hexdigest(),
                                    'resource':'GuestInstaller-armv6.bin.zlib','guest_install_tested':False},
                   engine=engine_receipt, xcode=xcode, sdk=sdk_version, host='iphoneos',
                   interpreter=True, guest_boot_tested=False, guest_firmware_bundled=False,
                   host_debugging={**EXPECTED_HOST_ENTITLEMENTS,
                                   'entitlement_source': 'ios/Config/OldNewiOS.entitlements',
                                   'signed_entitlement_check': 'performed before IPA archive',
                                   'provisioning_profile_authorization_verified': False,
                                   'live_device_grant_verified': False},
                   n72_wifi_cis={'device': 'Broadcom BCM4325 SDIO',
                                 'common_funce': 'omitted; guest parser logged a common tuple length error',
                                 'mac_funce': 'retained', 'function_funce': 'type-1 retained',
                                 'guest_boot_tested': False},
                   guest_profile={'enabled_by_default': False, 'tb_sampling_interval': 128,
                                  'dump_interval_sample_batches': 1000,
                                  'maximum_dumps': 8, 'dump_top': 8,
                                  'offline_contract': True},
                   tcti_backend=tcti_report if tcg_backend == 'tcti' else None,
                   required_codec_mask=31, codec_backend='FFmpeg ' + deps['ffmpeg']['version'],
                   shared_device_dependencies=DEVICES, public_firmware_keys=public_key_report,
                   upstream_boot_environment={'IT_LCD_READY': '1', 'IT_TVOUT_READY': '1',
                                              'semantics': 'unknown LCD/TV-out readiness reads; not full hardware modeling'},
                   prepared_boot_profile={'helper_arguments': 'from declared guest-package hooks/jobs',
                                          'console': 'serial=3 debug=0x8',
                                          'identity': 'prepared wifi-mac and bt-mac',
                                          'nor': 'persistent separate live copy; base and NAND preserved',
                                          'offline_contract': True},
                   tci_layout=({'metadata': 'adjacent', 'relative_offset_bits': 20,
                                'native_split_disabled': True,
                                'offline_actual_allocator_encoder_contract': True}
                               if tcg_backend == 'tci' else None),
                   graphics_backend={'executor': 'chestnut-native-es', 'platform': 'EAGL',
                                     'api_versions': [1, 2], 'es3_executor': False,
                                     'presentation': 'per-context IOSurface with transactional resize; readback fallback',
                                     'mapping_admission': 'device BGRA/origin/stride/resize pixel oracle per API',
                                     'native_selftests': 'on-first-graphics-use; execution not verified by build'},
                   performance=performance_receipt,
                   host_workflows={'ipsw_downloads': 'app-owned background NSURLSession with task restoration',
                                   'ipsw_processing': 'continued processing + scheduled recovery; explicit hash/extract progress',
                                   'ipsw_next_step': 'embedded Rust IPSW decryption, HFS and raw NAND generation; board recipes n72/n88/n90; guest boot unverified',
                                   'background_admission': 'exact identifiers; registration/refusal/exception gate; offline failure contracts',
                                   'guest_ipa': 'bounded original archive upload and guest MobileInstallation; no host app execution',
                                   'ipa_diagnostics': 'separate fopen/ZIP/init errors, original filename/size/header; guest callback and bounded installd ASL on failure',
                                   'ipa_resource_repair': 'only missing declared resource seal; private copy ad-hoc, original bytes/instructions retained; offline hash/permission contracts',
                                   'power_cycle': 'no-shutdown; retained same machine cold reset then resume, guarded and offline ordering contracts',
                                   'hardware_controls': 'guest button down/up; shutdown waits for guest PMU confirmation',
                                   'device_skin': 'vector enclosure chosen by guest device; original framebuffer retained',
                                   'ios_ui_background_behavior_tested': False},
                   limitations=['No audio/network/sensors yet', 'ES3 guest executor is not implemented',
                                'TV-out ready gates use upstream compatibility behavior, not a complete hardware model',
                                'Two touch contacts in initial engine API',
                                'Phone IPSW preparation and n88/n90 boot paths await iOS27 device validation'])
    receipt['host_patches'] = {str(path.relative_to(ROOT)).replace('\\', '/'):
        hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        for path in [ROOT/'firmware/engine/frame-copy.inc', ROOT/'firmware/engine/unpack.h', ROOT/'firmware/engine/init-guard.c',
                     ROOT/'firmware/engine/eagl-context.c', ROOT/'firmware/engine/eagl-platform.h',
                     ROOT/'firmware/engine/eagl-surface.inc', ROOT/'firmware/engine/scheduling.c',
                     ROOT/'firmware/ios/FramePool.h', ROOT/'tests/firmware-frame-pool.m',
                     ROOT/'scripts/firmware/patch_engine.py', ROOT/'firmware/engine/devices.json',
                     ROOT/'scripts/firmware/tci_contract.py', ROOT/'tests/firmware-tci-layout.c',
                     ROOT/'scripts/firmware/tci_dispatch.py', ROOT/'firmware/engine/tci-dispatch.inc',
                     ROOT/'tests/firmware-tci-dispatch.c',
                     ROOT/'firmware/engine/progress.c', ROOT/'firmware/ios/Diagnostics.inc',
                     ROOT/'scripts/firmware/build.py', ROOT/'scripts/firmware/verify.py',
                     ROOT/'firmware/engine/nand-direct-read.inc', ROOT/'tests/firmware-nand-direct.c',
                     ROOT/'firmware/engine/power-cycle.inc', ROOT/'tests/firmware-power-cycle.c',
                     ROOT/'firmware/ios/RuntimeLog.inc', ROOT/'firmware/ios/IPSWDownloads.inc',
                     ROOT/'firmware/ios/IPSWArchive.inc',
                     ROOT/'firmware/ios/IPSWTasks.inc', ROOT/'firmware/ios/IPSWRangeDownload.inc',
                     ROOT/'firmware/ios/IPSWLocalStage.inc',
                     ROOT/'firmware/ios/IPSWRequiredComponents.inc', ROOT/'firmware/ios/DeviceSkin.inc',
                     ROOT/'firmware/ios/IPSWTaskScheduler.inc', ROOT/'tests/firmware-scheduler.m',
                     ROOT/'tests/firmware-ipsw-range.m', ROOT/'tests/firmware-ipsw-range-fixtures.py',
                     ROOT/'firmware/ios/GuestIPAInstaller.inc', ROOT/'firmware/ios/GuestIPAArchive.inc',
                     ROOT/'firmware/ios/GuestIPASigning.inc',
                     ROOT/'firmware/guest/install.c', ROOT/'scripts/firmware/guest_installer.py',
                     ROOT/'tests/firmware-ipa.m', ROOT/'tests/firmware-ipa-fixtures.py',
                     ROOT/'tests/firmware-zip.m', ROOT/'tests/firmware-zip-fixtures.py',
                     ROOT/'firmware/ios/FirmwareProfiles.inc', ROOT/'firmware/ios/BootProfile.inc',
                     ROOT/'firmware/ios/FirmwareNANDValidation.inc', ROOT/'tests/firmware-boot-profile.m',
                     ROOT/'firmware/ios/FirmwareKeyCoverage.inc', ROOT/'tests/firmware-key-coverage.m',
                     ROOT/'tests/fixtures/n42-buildmanifest-contract.json',
                     ROOT/'firmware/ios/FirmwareHome.inc', ROOT/'firmware/ios/ZIPPath.h',
                     ROOT/'firmware/ios/IKernelPanelBridge.h', ROOT/'firmware/ios/IKernelPanelBridge.mm',
                     ROOT/'firmware/ios/KernariumLinuxAppleInputs.inc',
                     ROOT/'firmware/ios/KernariumLinuxPackage.inc',
                     ROOT/'firmware/ios/KernariumLinuxRuntime.h', ROOT/'firmware/ios/KernariumLinuxRuntime.mm',
                     ROOT/'firmware/ios/IDroidmonyRuntime.h', ROOT/'firmware/ios/IDroidmonyRuntime.mm',
                     ROOT/'firmware/ios/idroidmony-jit.js',
                     ROOT/'scripts/firmware/idroidmony_engine_build.py',
                     ROOT/'scripts/firmware/idroidmony-low-jit.patch',
                     ROOT/'scripts/firmware/idroidmony_guest_kernel_build.py',
                     ROOT/'firmware/ios/FirmwareCatalog.json', ROOT/'firmware/ios/FirmwareKeysN42.json',
                     ROOT/'firmware/ios/IPSWPrepareInspect.inc', ROOT/'firmware/ios/IPSWPreparationArguments.inc',
                     ROOT/'firmware/ios/IPSWPreparationRuntime.inc',
                     ROOT/'tests/firmware-preparation-arguments.m', ROOT/'scripts/firmware/preparer.py',
                     ROOT/'firmware/sources.json', ROOT/'firmware/engine/bridge.c',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target.c.inc',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-con-set.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-con-str.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-opc.h.inc',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-has.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-mo.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcti-gadget-gen.py',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcti-vector-ops.c',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcti-vector-ops.h',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-runtime-tcti.c',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-target-vector.inc',
                     ROOT/'firmware/engine/tcti/aarch64-tcti/tcg-vector-lowering.inc',
                      ROOT/'firmware/engine/tcti/aarch64-tcti/tcti_memory.py',
                      ROOT/'firmware/engine/tcti/aarch64-tcti/tcti-layout.h',
                     ROOT/'firmware/engine/aarch64_qemu_ui.c', ROOT/'firmware/engine/aarch64_qemu_ui.h',
                     ROOT/'firmware/engine/aarch64_qemu_entry.c', ROOT/'firmware/engine/aarch64_host_bridge.c',
                     ROOT/'scripts/firmware/aarch64_ios_embed.py',
                     ROOT/'scripts/firmware/aarch64_ios_device_build.py',
                     ROOT/'scripts/firmware/verify.py',
                      ROOT/'scripts/firmware/tcti_native_contracts.py',
                      ROOT/'scripts/firmware/tcti_call_contract.py',
                      ROOT/'tests/firmware-tcti-call.c',
                      ROOT/'scripts/firmware/tcti_scalar_contract.py',
                      ROOT/'tests/firmware-tcti-scalar.c',
                      ROOT/'scripts/firmware/tcti_memory_contract.py',
                      ROOT/'tests/firmware-tcti-memory.c',
                      ROOT/'scripts/firmware/tcti_address_contract.py',
                      ROOT/'tests/firmware-tcti-address.c',
                      ROOT/'scripts/firmware/tcti_selector_contract.py',
                      ROOT/'tests/firmware-tcti-selector.c',
                      ROOT/'scripts/firmware/tcti_frame_contract.py',
                      ROOT/'tests/firmware-tcti-frame.c',
                     ROOT/'firmware/ios/main.m']}
    (app/'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    (out/'build.json').write_text(json.dumps(receipt, indent=2) + '\n')
    shutil.copy2(ROOT/'firmware/README.md', app/'Firmware-README.md')
    shutil.copy2(ROOT/'firmware/ios/FirmwareCatalog.json', app/'FirmwareCatalog.json')
    shutil.copy2(PUBLIC_KEYS, app/'FirmwareKeysN42.json')
    shutil.copy2(source/'COPYING', app/'QEMU-COPYING.txt')
    licenses = app/'Licenses'
    licenses.mkdir(exist_ok=True)
    shutil.copy2(ROOT/'firmware/dependencies.json', licenses/'sources.json')
    if kernarium_linux_input and kernarium_linux_input.get('idroidmony'):
        idroidmony_source = kernarium_linux_input['idroidmony']['source']
        idroidmony_licenses = licenses/'idroidmony'
        idroidmony_licenses.mkdir(exist_ok=True)
        for relative in (
                'LICENSE', 'ios/engine/engine.sh', 'ios/engine/engine.patch',
                'ios/engine/board.h', 'ios/engine/venus.patch',
                'ios/engine/venus_config.h', 'ios/guest/kernel.patch',
                'ios/guest/kernel.config', 'ios/guest/slow.c'):
            source_file = idroidmony_source / relative
            if not source_file.is_file():
                raise RuntimeError(
                    'Pinned iDroidmony license/source file is missing: ' + relative)
            destination_file = idroidmony_licenses / relative
            destination_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source_file, destination_file)
        shutil.copy2(
            ROOT/'scripts/firmware/idroidmony-low-jit.patch',
            idroidmony_licenses/'idroidmony-low-jit.patch')
    for name, spec in deps.items():
        dep_path = WORK/'sources'/(name + '-' + spec['version'])
        for filename in ('COPYING', 'COPYING.LIB', 'COPYING.LGPLv2.1', 'COPYING.LGPLv3', 'LICENSE', 'LICENSE.txt', 'LICENCE', 'AUTHORS'):
            if (dep_path/filename).is_file():
                shutil.copy2(dep_path/filename, licenses/(name + '-' + filename))
    for filename in ('COPYING', 'LICENSE', 'README.md'):
        path = WORK/'sources'/('glib-' + deps['glib']['version'])/'subprojects/proxy-libintl'/filename
        if path.is_file():
            shutil.copy2(path, licenses/('proxy-libintl-' + filename))
    # Only the host executable receives the three reviewed process
    # entitlements: debugger attachment plus the two requested memory
    # capabilities. The QEMU dylibs stay ad-hoc signed without process-level
    # entitlements.
    run(['codesign', '--force', '--sign', '-', app/'Frameworks'/engine_name])
    if aarch64_dylib:
        run(['codesign', '--force', '--sign', '-', app/'Frameworks/libAArch64System.dylib'])
    run(['codesign', '--force', '--sign', '-', '--entitlements', JIT_ENTITLEMENTS, app])
    run(['codesign', '--verify', '--deep', '--strict', app])
    signed_entitlements = read_signed_entitlements(app)
    if signed_entitlements != EXPECTED_HOST_ENTITLEMENTS:
        raise RuntimeError(
            'Signed host app entitlements do not exactly match the three reviewed capabilities; '
            'refusing to archive an unreviewed IPA')
    run(['ditto', '-c', '-k', '--keepParent', 'Payload', 'OldNewFirmware.ipa'], cwd=out)
    ipa = out/'OldNewFirmware.ipa'
    run([sys.executable, ROOT/'scripts/firmware/verify.py', ipa, receipt['source_commit']])
    (out/'OldNewFirmware.ipa.sha256').write_text(hashlib.file_digest(ipa.open('rb'), 'sha256').hexdigest() + '  OldNewFirmware.ipa\n')


if __name__ == '__main__':
    try:
        main()
    except subprocess.CalledProcessError as error:
        print('Build command failed (exit %d): %s' % (error.returncode, shlex.join(map(str, error.cmd[:4]))), file=sys.stderr)
        raise SystemExit(error.returncode)
