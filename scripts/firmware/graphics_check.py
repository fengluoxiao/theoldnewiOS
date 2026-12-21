#!/usr/bin/env python3
"""Compile the production EAGL C adapter into a minimal iOS 27 Simulator app.

The Simulator app calls only onios_eagl_selftest. This is host graphics evidence;
it is not a physical-device test or an Apple firmware/guest application run.
"""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import time

ROOT = Path(__file__).resolve().parents[2]
SIM_BUNDLE = 'com.fengluoxiao.oldnewios.eagl-host-probe'
APP_NAME = 'FirmwareEAGLHost.app'
OSDEP = '''/* Narrow standalone compatibility prelude for eagl-context.c.
 * QEMU osdep.h normally supplies these standard headers and GLib alloc macros;
 * the production source has exactly two GLib calls (g_new0/g_free). No engine,
 * QEMU implementation, GLib library, or guest code is part of this probe. */
#ifndef EAGL_HOST_PROBE_QEMU_OSDEP_H
#define EAGL_HOST_PROBE_QEMU_OSDEP_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define g_new0(Type, Count) ((Type *)calloc((Count), sizeof(Type)))
#define g_free(Pointer) free(Pointer)
#endif
'''


def command(args, *, timeout, env=None, capture=True, check=True):
    proc = subprocess.run(list(map(str, args)), stdout=subprocess.PIPE if capture else None,
                          stderr=subprocess.STDOUT if capture else None, text=True, env=env,
                          timeout=timeout)
    output = (proc.stdout or '') if capture else ''
    if check and proc.returncode:
        raise RuntimeError('Command failed (%d): %s\n%s' %
                           (proc.returncode, ' '.join(map(str, args)), output[-5000:]))
    return proc.returncode, output


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')


def available_simulator():
    _, runtime_json = command(['xcrun', 'simctl', 'list', 'runtimes', '--json'],
                              timeout=30)
    runtimes = json.loads(runtime_json).get('runtimes', [])
    runtime = next((item for item in runtimes if item.get('isAvailable') and
                    re.search(r'iOS[- ]27(?:[.-]|$)', item.get('identifier', '') + ' ' +
                              item.get('version', ''))), None)
    if runtime is None:
        raise RuntimeError('Xcode 27 has no available iOS 27 Simulator runtime.')
    _, device_json = command(['xcrun', 'simctl', 'list', 'devicetypes', '--json'], timeout=30)
    device_types = json.loads(device_json).get('devicetypes', [])
    iphone = next((item for item in device_types if item.get('name', '').startswith('iPhone') and
                   item.get('productFamily') == 'iPhone'), None)
    if iphone is None:
        iphone = next((item for item in device_types if item.get('name', '').startswith('iPhone')), None)
    if iphone is None:
        raise RuntimeError('Xcode has no available iPhone Simulator device type.')
    return runtime, iphone


def build_app(work, evidence):
    ios_sdk = command(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], timeout=30)[1].strip()
    clang = command(['xcrun', '--sdk', 'iphonesimulator', '-f', 'clang'], timeout=30)[1].strip()
    app = work / APP_NAME
    app.mkdir(parents=True, exist_ok=True)
    shim = work / 'qemu/osdep.h'
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text(OSDEP, encoding='utf-8')
    (evidence / 'qemu-osdep-standalone-adaptation.h').write_text(OSDEP, encoding='utf-8')
    adapter = ROOT / 'firmware/engine/eagl-context.c'
    platform_header = ROOT / 'firmware/engine/eagl-platform.h'
    test = ROOT / 'tests/firmware-eagl-host.m'
    adapter_text = adapter.read_text(encoding='utf-8')
    if adapter_text.count('g_new0(') != 1 or adapter_text.count('g_free(') != 1:
        raise RuntimeError('Production EAGL allocator dependency audit no longer matches the shim.')
    sources = (
        ('firmware/engine/eagl-context.c', adapter),
        ('firmware/engine/eagl-platform.h', platform_header),
        ('tests/firmware-eagl-host.m', test),
    )
    hashes = {name: sha256(path) for name, path in sources}
    executable = app / 'FirmwareEAGLHost'
    flags = ['-target', 'arm64-apple-ios27.0-simulator', '-isysroot', ios_sdk,
             '-O2', '-fmodules', '-I', work, '-I', ROOT / 'firmware/engine']
    production_object = work / 'eagl-context.o'
    host_object = work / 'firmware-eagl-host.o'
    compile_adapter = [clang, *flags, '-std=gnu11', '-x', 'c', '-c', adapter,
                       '-o', production_object]
    compile_host = [clang, *flags, '-fobjc-arc', '-x', 'objective-c', '-c', test,
                    '-o', host_object]
    code, output = command(compile_adapter, timeout=180, capture=True, check=False)
    (evidence / 'compile-adapter.log').write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('Production EAGL C adapter compile failed:\n' + output[-10000:])
    code, output = command(compile_host, timeout=180, capture=True, check=False)
    (evidence / 'compile-host.log').write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('EAGL Simulator host compile failed:\n' + output[-10000:])
    args = [clang, *flags, production_object, host_object,
            '-framework', 'UIKit', '-framework', 'Foundation',
            '-framework', 'OpenGLES', '-framework', 'IOSurface', '-framework', 'CoreFoundation',
            '-o', executable]
    code, output = command(args, timeout=120, capture=True, check=False)
    (evidence / 'link.log').write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('iOS 27 Simulator EAGL host compile failed:\n' + output[-10000:])
    info = {
        'CFBundleDevelopmentRegion': 'en',
        'CFBundleExecutable': executable.name,
        'CFBundleIdentifier': SIM_BUNDLE,
        'CFBundleInfoDictionaryVersion': '6.0',
        'CFBundleName': 'FirmwareEAGLHost',
        'CFBundlePackageType': 'APPL',
        'CFBundleShortVersionString': '1.0',
        'CFBundleVersion': '1',
        'MinimumOSVersion': '27.0',
        'LSRequiresIPhoneOS': True,
        'UIDeviceFamily': [1],
        'DTPlatformName': 'iphonesimulator',
        'DTSDKName': 'iphonesimulator27.0',
        'CFBundleSupportedPlatforms': ['iPhoneSimulator'],
    }
    with (app / 'Info.plist').open('wb') as stream:
        plistlib.dump(info, stream, fmt=plistlib.FMT_BINARY, sort_keys=True)
    command(['codesign', '--force', '--sign', '-', app], timeout=60)
    command(['codesign', '--verify', '--strict', app], timeout=30)
    shutil.copyfile(app / 'Info.plist', evidence / 'Info.plist')
    payload = {
        'xcode_sdk': ios_sdk,
        'bundle_identifier': SIM_BUNDLE,
        'binary_sha256': sha256(executable),
        'source_sha256': hashes,
        'allocator_shim_sha256': sha256(shim),
        'allocator_shim': 'g_new0/g_free map to calloc/free; only two allocator call sites',
        'production_graphics_source_modified': False,
        'guest_code_executed': False,
        'apple_firmware_executed': False,
    }
    return app, payload


def run_simulator(app, runtime, device_type, work, evidence, report):
    _, udid = command(['xcrun', 'simctl', 'create', 'OldNewiOS EAGL host check',
                       device_type['identifier'], runtime['identifier']], timeout=60)
    udid = udid.strip()
    report['simulator'] = {'udid': udid, 'device_type': device_type['name'],
                           'runtime': runtime['identifier'], 'runtime_version': runtime.get('version'),
                           'physical_device': False}
    stage = 'boot'
    try:
        command(['xcrun', 'simctl', 'boot', udid], timeout=90)
        stage = 'bootstatus'
        command(['xcrun', 'simctl', 'bootstatus', udid, '-b'], timeout=180)
        stage = 'install'
        command(['xcrun', 'simctl', 'install', udid, app], timeout=120)
        stage = 'get-app-container'
        _, app_container_text = command(['xcrun', 'simctl', 'get_app_container', udid, SIM_BUNDLE, 'data'],
                                        timeout=30)
        log_path = Path(app_container_text.strip()) / 'Documents' / 'eagl-host-selftest.log'
        try:
            log_path.unlink()
        except FileNotFoundError:
            pass
        stage = 'launch'
        returncode, launch_output = command(['xcrun', 'simctl', 'launch', udid, SIM_BUNDLE],
                                            timeout=45, check=False)
        (evidence / 'simctl-launch.log').write_text(launch_output, encoding='utf-8')
        if returncode:
            raise RuntimeError('simctl launch failed: ' + launch_output[-5000:])
        stage = 'selftest'
        started = time.monotonic()
        while time.monotonic() - started < 60:
            if log_path.is_file():
                text = log_path.read_text(encoding='utf-8', errors='replace')
                if '[EAGL-HOST] result=' in text:
                    break
            time.sleep(0.2)
        else:
            text = log_path.read_text(encoding='utf-8', errors='replace') if log_path.is_file() else ''
            raise RuntimeError('Simulator did not produce the EAGL self-test completion record.\n' + text[-10000:])
        shutil.copyfile(log_path, evidence / 'eagl-host-selftest.log')
        required = ('native-api=1', 'native-api=2', 'native-es1 ', 'native-es2 ',
                    'result=pass', 'surface-ready-mask=0x')
        missing = [token for token in required if token not in text]
        surfaces = re.findall(r'native-es([12]) IOSurface BGRA/origin/stride/resize result=([^\s]+)', text)
        if len(surfaces) != 2 or any(status not in ('pass', 'fallback-readback') for _, status in surfaces):
            missing.append('one explicit IOSurface pass/fallback record for ES1 and ES2')
        if missing:
            raise RuntimeError('EAGL native test evidence is incomplete: ' + repr(missing) + '\n' + text[-10000:])
        surface_result = {('es' + api): status for api, status in surfaces}
        report['selftest'] = {
            'result': 'pass',
            'native_context_tests': ['ES1', 'ES2'],
            'checks': ['sharegroup visibility', 'sharegroup isolation', 'context state',
                       'FBO pixels', 'ES2 shader compile/link/draw'],
            'iosurface': surface_result,
            'iosurface_all_apis_passed': all(status == 'pass' for status in surface_result.values()),
            'fallback_readback_used': any(status == 'fallback-readback' for status in surface_result.values()),
            'iosurface_limitation': ('Simulator rejected the production IOSurface bind on one or more APIs; '
                                     'self-test exercised and recorded the shared pixel-readback fallback.'
                                     if any(status != 'pass' for status in surface_result.values()) else None),
            'execution': 'iOS 27 Simulator host only; no physical device, guest, firmware, or IPA',
            'log_sha256': sha256(evidence / 'eagl-host-selftest.log'),
        }
    except BaseException as error:
        # Preserve the operation that actually failed. In particular, a stuck
        # simctl install must not be reported as a later cleanup timeout.
        report['simulator']['failure'] = {
            'stage': stage,
            'type': type(error).__name__,
            'error': str(error),
        }
        raise
    finally:
        cleanup_errors = []
        for operation, args, timeout in (
                ('terminate', ['xcrun', 'simctl', 'terminate', udid, SIM_BUNDLE], 10),
                ('shutdown', ['xcrun', 'simctl', 'shutdown', udid], 20),
                ('delete', ['xcrun', 'simctl', 'delete', udid], 20)):
            try:
                command(args, timeout=timeout, check=False)
            except Exception as error:
                cleanup_errors.append({
                    'operation': operation,
                    'type': type(error).__name__,
                    'error': str(error),
                })
        if cleanup_errors:
            report['simulator']['cleanup_errors'] = cleanup_errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path,
                        default=Path('D:/OldNewiOS/outputs/firmware-research/tcti-graphics-check'))
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        raise SystemExit('This host graphics probe only builds/runs on Xcode 27 Apple arm64 runners.')
    xcode = command(['xcodebuild', '-version'], timeout=30)[1].strip()
    sdk_version = command(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'],
                          timeout=30)[1].strip()
    if not xcode.startswith('Xcode 27.') or not sdk_version.startswith('27.'):
        raise SystemExit('Xcode 27 and the iPhone Simulator 27 SDK are required.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence = work / 'evidence'
    evidence.mkdir(exist_ok=True)
    report = {
        'result': 'not-run',
        'xcode': xcode,
        'iphonesimulator_sdk': sdk_version,
        'physical_device': False,
        'guest_boot_tested': False,
        'guest_code_executed': False,
        'apple_firmware_executed': False,
    }
    try:
        runtime, device_type = available_simulator()
        app, build_report = build_app(work, evidence)
        report['build'] = build_report
        run_simulator(app, runtime, device_type, work, evidence, report)
        report['result'] = 'pass'
    except BaseException as error:
        report['result'] = 'fail'
        report['error'] = str(error)
        raise
    finally:
        save_json(evidence / 'graphics-check.json', report)
        shutil.copyfile(evidence / 'graphics-check.json', work / 'graphics-check.json')
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
