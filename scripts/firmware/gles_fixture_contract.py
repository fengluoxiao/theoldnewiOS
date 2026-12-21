"""Compile the authored GLES fixture's ABI assertions against real headers.

This gate checks syntax/types with the engine report's selected iOS 27
Simulator compiler and SDK. It neither links nor executes an engine/ROM.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import platform
import re
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
TARGET = 'arm64-apple-ios27.0-simulator'
QEMU_COMMIT = 'caccc2bd009c066718695ef20ac83e3541c45fcb'
HEADERS = {
    'include/hw/arm/guest-services/general.h': 'fd30865c02b88247dde903de5a8bf8a36690af7b81938fdd2b67b0143d3fb894',
    'include/hw/arm/guest-services/gles.h': '7d3ba20da993e46d60351817f86189caefe41eb9a2069a5e05ebb6c3dd4ae855',
    'include/hw/arm/guest-services/gles-names.h': '3465ecd66eb2f1a252cc5eb632ce211062757f3618cf1577e291276df0649054',
    'include/hw/arm/guest-services/socket.h': '369d351ffcc26ef67dfffc5fbf70546053ab472ac2a0722c02762cbc86bc7054',
    'include/hw/arm/guest-services/fds.h': 'e1c7846124adc0ed7c9696969d48f98cd73fa83b6edaa77bc4bff618d5632b15',
    'include/hw/arm/guest-services/file.h': 'b2ce43e88cb74961541917d64ea47d1dc0a3c4a1ca41562df4a643cf9d00b62c',
    'include/hw/arm/guest-package.h': '72f1757a8e843a9175aea4462db3dfdd89fb3ce0af08ea340f22b41409f16210',
    'contrib/ios-app/qemu-ios-ui.h': 'b53c3e428ebb8ea16e73e657ced462ed3343b6665db93a76091015bab000a21f',
}
SOURCES = (
    'hw/arm/guest-services.c', 'hw/arm/guest-gles.c', 'hw/arm/guest-package.c',
    'hw/arm/gles-host.c', 'hw/arm/gles-host-eagl.c',
    'hw/arm/gles-host-pixels.c.inc', 'contrib/ios-app/qemu-ios-ui.c',
)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _save(path: Path, value: dict) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def verify(engine: dict, work: Path, evidence: Path) -> dict:
    """Fail before ROM construction if its real public wire ABI drifts."""
    if platform.system() != 'Darwin':
        raise RuntimeError('The GLES wire gate requires a selected Xcode 27 Apple host')
    tc = engine.get('toolchain', {})
    if (engine.get('target') != TARGET or tc.get('target') != TARGET or
            engine.get('qemu', {}).get('commit') != QEMU_COMMIT or
            not re.match(r'^Xcode 27(?:\.|\s)', tc.get('xcode', '')) or
            not tc.get('sdk_version', '').startswith('27.')):
        raise RuntimeError('The GLES wire gate requires the pinned iOS 27 Simulator engine report')
    source = Path(engine['source_dir']).resolve()
    clang, sdk = Path(tc['clang']), Path(tc['sdk_path'])
    work, evidence = Path(work).resolve(), Path(evidence).resolve()
    if not (clang.is_file() and sdk.is_dir() and work.is_dir() and evidence.is_dir()):
        raise RuntimeError('Selected compiler/SDK or caller-owned evidence/work directory is missing')
    fixture = ROOT / 'tests/firmware-gles-wire.c'
    headers = {}
    for name, expected in HEADERS.items():
        path = source / name
        data = path.read_bytes()
        canonical = hashlib.sha256(data.replace(b'\r\n', b'\n')).hexdigest()
        if canonical != expected:
            raise RuntimeError('Pinned public GLES header changed: ' + name)
        headers[name] = {'path': str(path), 'sha256': hashlib.sha256(data).hexdigest(),
                         'canonical_git_sha256': canonical}
    args = [str(clang), '-target', TARGET, '-isysroot', str(sdk),
            '-std=c11', '-fsyntax-only', '-Wall', '-Wextra',
            '-Werror=incompatible-pointer-types',
            '-I', str(source / 'include'), '-I', str(source / 'contrib/ios-app'),
            str(fixture)]
    log = evidence / 'gles-wire-syntax.log'
    receipt = evidence / 'gles-fixture-contract.json'
    report = {
        'schema': 1, 'status': 'running', 'target': TARGET, 'qemu_commit': QEMU_COMMIT,
        'scope': 'native Simulator-target C syntax/static ABI assertions; no link or execution',
        'toolchain': {name: tc.get(name) for name in
                      ('clang', 'clang_version', 'xcode', 'sdk_path', 'sdk_version', 'sdk_build')},
        'fixture': {'path': str(fixture), 'sha256': _sha(fixture)},
        'verifier': {'path': str(Path(__file__)), 'sha256': _sha(Path(__file__))},
        'headers': headers,
        'implementation_sources': {name: {'path': str(source / name), 'sha256': _sha(source / name)}
                                   for name in SOURCES},
        'command': args, 'cwd': str(work), 'log': str(log),
        'wire': {
            'request_bytes': 52, 'request_alignment': 1,
            'request_offsets': {'call_number': 0, 'args': 4, 'gles_slot': 4,
                                'gles_ctx': 8, 'gles_argc': 12, 'gles_spill': 16,
                                'gles_inline_args': 20, 'retval': 36, 'error': 44},
            'gles_args_bytes': 32, 'inline_count': 4,
            'spill': 'argc > 4: full argc-element uint32 array, not only trailing arguments',
            'present_surface_arguments': ['base_guest_va', 'stride_bytes', 'width', 'height', 'format_fourcc'],
            'call_numbers': {'QC_GLES': 0x140, 'QC_GLES_PING': 0x141, 'QC_GLES_HELLO': 0x142},
            'ping_retval': 0x6a17c0de, 'protocol': 1, 'names_version': 0xf31a2b68,
            'hello_request': {'args.ag.offset': 1, 'args.ag.token': 0xf31a2b68},
            'hello_reply_flags_mask': 0x300,
            'slot_ids': {'clear': 10, 'clear_color': 12, 'disable': 63, 'finish': 89,
                         'get_error': 102, 'read_pixels': 237, 'scissor': 251, 'viewport': 335},
            'ops': {'present': 0x1000, 'present_surface': 0x1001, 'log': 0x1002,
                    'bind_surface': 0x1003, 'new_sharegroup': 0x1004,
                    'delete_sharegroup': 0x1005, 'new_context': 0x1006,
                    'delete_context': 0x1007, 'drawable_storage': 0x1008,
                    'batch': 0x1009, 'capabilities': 0x100a, 'set_error': 0x100b, 'owners': 0x100c},
            'formats': {'BGRA32': 0x42475241, 'RGBA32': 0x52474241, 'RGB565': 0x4c353635},
            'response_contract': 'valid full request RAM: dispatcher writes all 52 bytes; retval/error are 64-bit',
            'ping_check': 'initialize both 64-bit response fields to sentinels; require retval magic/high32=0 and error=0',
            'foreground_signature': 'void qemu_ios_set_foreground(bool foreground)',
            'legacy_context': 0,
            'special_async_present_covered': False,
            'legacy_queue_limit': 'ctx0 is not a gles_contexts entry; async_prepare rejects !h. Default GL-worker configuration is preserved but native-context async present is not covered.',
            'success_retval_int64': {'clear_color': 0, 'clear': 0, 'viewport': 0,
                                     'drawable_storage': 0, 'present_surface': 0},
            'success_error_int64': 0,
            'status_limit': 'a queued present can return 0 before completion; verify guest pixels and GL error separately',
            'prelude_sequence': [
                'foreground(true) on host', 'PING and HELLO',
                'ctx=0 DRAWABLE_STORAGE [320,480] before any clear',
                'ctx=0 VIEWPORT [0,0,320,480]',
                'CLEAR_COLOR inline4, CLEAR mask=0x4000, PRESENT_SURFACE full5 spill',
            ],
        },
        'runtime_log_contract': {
            'host_gl_up_pattern': r'\[gles\] host GL up: (?P<version>.*?) / (?P<renderer>.*?), present by (?P<path>IOSurface|readback) \(guest-api=(?P<api>[12])\)',
            'copied_frame_pattern': r'\[gles\] copied frame=.*? path=(?P<path>surface-IOSurface|surface-readback) source=(?P<source>BGRA|RGBA|RGB565\(alpha-implicit\)) ',
            'copied_frame_enable': 'IT_GLES_FRAME_METRICS=1; logged on first frame and every 60th',
            'copied_frame_observer_effect': 'IT_GLES_FRAME_METRICS existence disables special async-present preparation; do not use it as ordinary async-path proof',
            'present_profile_enable': 'LT_GLES_PRESENT_PROF=1 (IT_GLES_PRESENT_PROF is not read)',
            'present_profile_observer_effect': 'does not disable the default GL worker or special async-present configuration',
            'present_profile_pattern': r'\[gles-present\] path=(?P<path>invalid|mapped|readback|test) begin-ns \d+ end-ns \d+ calls \d+ errors \d+ retries \d+ total-ns \d+',
            'present_profile_threshold': 'emits only at a present ending >=5 realtime seconds after the first; no final flush',
            'surface_target_prefix': '[gles] present target -> base=',
            'iosurface_rule': 'BGRA32 and !gles_swizzle may use mapped IOSurface; RGBA32 uses real readback',
            'selftest_only_prefix': '[FIRMWARE-GRAPHICS] native-es',
            'warning': 'context initialization/selftest logs do not prove this ROM presented through that path',
            'legacy_api_log': 'legacy copied-frame api can be 0 while host-GL-up guest-api is 1',
        },
        'apple_firmware_executed': False, 'guest_code_executed': False,
    }
    _save(receipt, report)
    started = time.monotonic()
    try:
        result = subprocess.run(args, cwd=work, stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, text=True, errors='replace',
                                timeout=120, check=False)
        log.write_text(result.stdout, encoding='utf-8')
        report['exit_code'] = result.returncode
        if result.returncode:
            raise RuntimeError(f'GLES real-header syntax/ABI gate failed ({result.returncode}); see {log}')
        report['status'] = 'passed-static-abi-only'
    except subprocess.TimeoutExpired as exc:
        output = exc.stdout or b''
        log.write_text(output.decode(errors='replace') if isinstance(output, bytes) else output, encoding='utf-8')
        report['status'] = 'failed'
        report['timeout_seconds'] = 120
        report['error'] = str(exc)
        raise
    except Exception as exc:
        report['status'] = 'failed'
        report['error'] = str(exc)
        raise
    finally:
        report['elapsed_seconds'] = round(time.monotonic() - started, 3)
        _save(receipt, report)
    return report
