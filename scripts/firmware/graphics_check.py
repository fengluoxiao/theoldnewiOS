#!/usr/bin/env python3
"""Compile the production EAGL C adapter into a minimal iOS 27 Simulator app.

The Simulator app calls only onios_eagl_selftest. This is host graphics evidence;
it is not a physical-device test or an Apple firmware/guest application run.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shutil
import subprocess
import tempfile
import time
import uuid

ROOT = Path(__file__).resolve().parents[2]
SIM_BUNDLE = 'com.fengluoxiao.oldnewios.eagl-host-probe'
APP_NAME = 'FirmwareEAGLHost.app'
COMMAND_ENV = None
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
    command = list(map(str, args))
    if capture:
        with tempfile.TemporaryFile() as sink:
            try:
                proc = subprocess.run(command, stdout=sink, stderr=subprocess.STDOUT,
                                      env=COMMAND_ENV if env is None else env,
                                      timeout=timeout)
            except subprocess.TimeoutExpired:
                sink.seek(0)
                output = sink.read().decode('utf-8', errors='replace')
                raise subprocess.TimeoutExpired(command, timeout, output=output)
            sink.seek(0)
            output = sink.read().decode('utf-8', errors='replace')
        code = proc.returncode
    else:
        proc = subprocess.run(command, env=COMMAND_ENV if env is None else env,
                              timeout=timeout)
        output = ''
        code = proc.returncode
    if check and code:
        raise RuntimeError('Command failed (%d): %s\n%s' %
                           (code, ' '.join(command), output[-5000:]))
    return code, output


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save_json(path, payload):
    Path(path).write_text(json.dumps(payload, indent=2) + '\n', encoding='utf-8')


def check_eagl_verdict(work, evidence, compiler=None):
    """Execute extracted production verdict control flow, with no GL/iOS calls."""
    work, evidence = Path(work), Path(evidence)
    source = ROOT / 'firmware/engine/eagl-context.c'
    fixture = ROOT / 'tests/firmware-eagl-verdict.c'
    functions = re.findall(r'(?ms)^int onios_eagl_selftest\(void\)\n\{.*?^\}',
                           source.read_text(encoding='utf-8'))
    if len(functions) != 1:
        raise RuntimeError('Expected one exact production EAGL self-test function.')
    include = work / 'production-eagl-verdict.inc'
    include.write_text(functions[0] + '\n', encoding='utf-8')
    executable = work / ('eagl-verdict-check.exe' if platform.system() == 'Windows' else 'eagl-verdict-check')
    args = list(compiler or ['xcrun', '--sdk', 'macosx', 'clang'])
    args += ['-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
             '-DONIOS_EAGL_VERDICT_FUNCTION="' + include.resolve().as_posix() + '"',
             str(fixture), '-o', str(executable)]
    code, output = command(args, timeout=120, check=False)
    (evidence / 'eagl-verdict-compile.log').write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('Production EAGL verdict fixture compilation failed:\n' + output[-5000:])
    code, output = command([executable], timeout=10, check=False)
    (evidence / 'eagl-verdict-check.log').write_text(output, encoding='utf-8')
    expected = 'PASS production EAGL verdict control flow: 16 cases; no GPU/iOS/guest executed'
    if code or output.strip() != expected:
        raise RuntimeError('Production EAGL success/failure contract failed:\n' + output[-5000:])
    report = {
        'passed': True, 'combinations': 16,
        'host_platform': platform.system(), 'host_machine': platform.machine(),
        'compile_command': args,
        'core_return_contract': 'ES1 and ES2 successful: 0; otherwise nonzero',
        'mapped_surface_results_do_not_change_core_verdict': True,
        'both_apis_always_executed': True,
        'source_sha256': sha256(source), 'fixture_sha256': sha256(fixture),
        'extracted_function_sha256': sha256(include),
        'gpu_tested': False, 'ios_application_tested': False,
        'guest_code_executed': False, 'apple_firmware_executed': False,
    }
    save_json(evidence / 'eagl-verdict.json', report)
    return report


def inspect_toolchain(developer_dir, source):
    """Inspect one local Xcode 27 toolchain without changing global selection."""
    developer_dir = Path(developer_dir).resolve()
    env = dict(os.environ)
    env['DEVELOPER_DIR'] = str(developer_dir)
    item = {'source': source, 'developer_dir': str(developer_dir),
            'simulator_app': str(developer_dir / 'Applications' / 'Simulator.app'),
            'simulator_gui_available': False}
    try:
        item['xcode'] = command(['xcodebuild', '-version'], timeout=20, env=env)[1].strip()
        item['sdk_version'] = command(
            ['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'], timeout=20, env=env)[1].strip()
        item['sdk_path'] = command(
            ['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], timeout=20, env=env)[1].strip()
        simulator = Path(item['simulator_app'])
        info_path = simulator / 'Contents' / 'Info.plist'
        item['simulator_app_exists'] = simulator.is_dir()
        item['simulator_info_exists'] = info_path.is_file()
        item['simulator_executable_valid'] = False
        try:
            if info_path.is_file():
                with info_path.open('rb') as stream:
                    info = plistlib.load(stream)
                executable = info.get('CFBundleExecutable')
                binary = simulator / 'Contents' / 'MacOS' / executable if executable else None
                item['simulator_bundle_identifier'] = info.get('CFBundleIdentifier')
                item['simulator_executable'] = str(binary) if binary else None
                item['simulator_executable_valid'] = bool(binary and binary.is_file() and
                                                          os.access(binary, os.X_OK))
        except Exception as error:
            item['simulator_validation_error'] = type(error).__name__ + ': ' + str(error)
        item['simulator_gui_available'] = bool(item['simulator_app_exists'] and
                                               item['simulator_info_exists'] and
                                               item['simulator_executable_valid'])
        item['sdk_available'] = Path(item['sdk_path']).is_dir()
        item['xcode27'] = item['xcode'].startswith('Xcode 27.') and item['sdk_version'].startswith('27.')
        item['usable'] = item['xcode27'] and item['sdk_available']
    except Exception as error:
        item['usable'] = False
        item['error'] = type(error).__name__ + ': ' + str(error)
    return item


def select_toolchain(evidence):
    """Keep the active complete Xcode27; otherwise find a local complete Xcode27.

    If only a valid selected command-line toolchain is installed, retain it in
    scoped headless mode and continue with Simulator.app as an optional UI aid.
    """
    global COMMAND_ENV
    selected_dir = Path(command(['xcode-select', '-p'], timeout=20)[1].strip()).resolve()
    candidate_dirs = [selected_dir]
    for bundle in sorted(Path('/Applications').glob('Xcode*.app')):
        if any(token in bundle.name.lower() for token in ('beta', 'rc')):
            continue
        candidate = (bundle / 'Contents' / 'Developer').resolve()
        if candidate not in candidate_dirs:
            candidate_dirs.append(candidate)
    candidates = [inspect_toolchain(path, 'active' if path == selected_dir else 'installed-candidate')
                  for path in candidate_dirs]
    selected = next((item for item in candidates if item['source'] == 'active' and
                     item.get('usable') and item.get('simulator_gui_available')), None)
    if selected is None:
        selected = next((item for item in candidates if item.get('usable') and
                         item.get('simulator_gui_available')), None)
    if selected is None:
        selected = next((item for item in candidates if item['source'] == 'active' and item.get('usable')), None)
    if selected is None:
        save_json(evidence / 'xcode-simulator-preflight.json', {
            'selected': None, 'mode': 'unavailable', 'gui_optional': True,
            'global_xcode_selection_changed': False, 'candidates': candidates,
        })
        raise RuntimeError('No usable local Xcode 27 command-line toolchain and iOS 27 SDK were found.')
    COMMAND_ENV = dict(os.environ)
    COMMAND_ENV['DEVELOPER_DIR'] = selected['developer_dir']
    receipt = {
        'selected': selected,
        'mode': 'gui' if selected['simulator_gui_available'] else 'headless',
        'gui_optional': True,
        'global_xcode_selection_changed': False,
        'candidates': candidates,
    }
    save_json(evidence / 'xcode-simulator-preflight.json', receipt)
    return receipt


def available_simulator(evidence=None):
    _, runtime_json = command(['xcrun', 'simctl', 'list', 'runtimes', '--json'],
                              timeout=30)
    runtimes = json.loads(runtime_json).get('runtimes', [])
    available_runtimes = [item for item in runtimes if item.get('isAvailable') and
                          re.search(r'iOS[- ]27(?:[.-]|$)', item.get('identifier', '') + ' ' +
                                    item.get('version', ''))]
    if not available_runtimes:
        raise RuntimeError('Xcode 27 has no available iOS 27 Simulator runtime.')
    _, device_json = command(['xcrun', 'simctl', 'list', 'devicetypes', '--json'], timeout=30)
    device_types = json.loads(device_json).get('devicetypes', [])
    _, devices_json = command(['xcrun', 'simctl', 'list', 'devices', 'available', '--json'],
                              timeout=30)
    devices = json.loads(devices_json).get('devices', {})
    if evidence is not None:
        save_json(evidence / 'simulator-runtimes.json', {'runtimes': runtimes})
        save_json(evidence / 'simulator-device-types.json', {'devicetypes': device_types})
        save_json(evidence / 'simulator-devices-before.json', {'devices': devices})
    def version_key(item):
        version = item.get('version', '')
        if not version:
            match = re.search(r'iOS[- ](\d+(?:[.-]\d+)*)', item.get('identifier', ''))
            version = match.group(1).replace('-', '.') if match else ''
        match = re.search(r'\d+(?:\.\d+)*', version)
        return tuple(int(part) for part in match.group().split('.')) if match else ()
    def runtime_key(item):
        parts = version_key(item)
        canonical = 'com.apple.CoreSimulator.SimRuntime.iOS-' + '-'.join(map(str, parts))
        return parts, item.get('identifier') == canonical
    runtime = max(available_runtimes, key=runtime_key)
    default_iphone = next((item for item in device_types if item.get('name', '').startswith('iPhone') and
                           item.get('productFamily') == 'iPhone'), None)
    observed_device_types = [device.get('deviceTypeIdentifier')
                             for device in devices.get(runtime['identifier'], [])
                             if device.get('deviceTypeIdentifier')]
    iphone = (default_iphone if default_iphone and
              default_iphone.get('identifier') in observed_device_types else None)
    if iphone is None:
        iphone = next((item for identifier in observed_device_types for item in device_types
                       if item.get('identifier') == identifier and
                       item.get('name', '').startswith('iPhone')), None)
    if iphone is None:
        iphone = default_iphone
    if iphone is None:
        iphone = next((item for item in device_types if item.get('name', '').startswith('iPhone')), None)
    if iphone is None:
        raise RuntimeError('Xcode has no available iPhone Simulator device type.')
    return runtime, iphone


def wait_until_responsive(udid, evidence, report, timeout=360):
    """Wait for this new simulator's own launchd IPC to answer, with a hard cap."""
    started = time.monotonic()
    deadline = started + timeout
    observations = []
    attempt = 0
    while time.monotonic() < deadline:
        attempt += 1
        record = {'attempt': attempt}
        remaining = max(0.1, deadline - time.monotonic())
        try:
            code, output, timed_out, _ = bounded_command(
                ['xcrun', 'simctl', 'list', 'devices', 'available', '--json'],
                timeout=min(15, remaining))
            if timed_out:
                raise TimeoutError('simctl list devices timed out')
            if code:
                raise RuntimeError(f'simctl list devices exited {code}')
            state = next((device.get('state') for group in json.loads(output).get('devices', {}).values()
                          for device in group if device.get('udid') == udid), None)
            record['device_state'] = state
        except Exception as error:
            record['device_state_error'] = type(error).__name__ + ': ' + str(error)
            state = None
        remaining = deadline - time.monotonic()
        if state == 'Booted' and remaining > 0:
            try:
                code, output, timed_out, _ = bounded_command(
                    ['xcrun', 'simctl', 'spawn', udid, 'launchctl', 'list'],
                    timeout=min(12, remaining))
                if timed_out:
                    raise TimeoutError('simctl launchctl probe timed out')
                record['launchctl_exit_code'] = code
                if code == 0:
                    record['responsive'] = True
                    observations.append(record)
                    report['simulator']['readiness'] = {
                        'passed': True, 'probe': 'simctl spawn <owned-udid> launchctl list',
                        'timeout_seconds': timeout,
                        'elapsed_seconds': round(time.monotonic() - started, 3),
                        'attempts': observations,
                    }
                    save_json(evidence / 'simulator-readiness.json', report['simulator']['readiness'])
                    return
            except Exception as error:
                record['launchctl_error'] = type(error).__name__ + ': ' + str(error)
        record.setdefault('responsive', False)
        observations.append(record)
        remaining = deadline - time.monotonic()
        if remaining > 0:
            time.sleep(min(3, remaining))
    readiness = {
        'passed': False, 'probe': 'simctl spawn <owned-udid> launchctl list',
        'timeout_seconds': timeout, 'elapsed_seconds': round(time.monotonic() - started, 3),
        'attempts': observations,
    }
    report['simulator']['readiness'] = readiness
    save_json(evidence / 'simulator-readiness.json', readiness)
    raise TimeoutError('Owned iOS 27 Simulator did not become responsive within 360 seconds.')


def collect_simulator_failure_diagnostics(udid, evidence, report):
    """Record bounded read-only service state for the owned simulator only."""
    commands = [
        ('failure-devices', ['xcrun', 'simctl', 'list', 'devices', 'available', '--json'], 12),
        ('failure-installd', ['xcrun', 'simctl', 'spawn', udid, 'launchctl', 'print',
                             'system/com.apple.mobile.installd'], 12),
        ('failure-host-log', ['log', 'show', '--style', 'compact', '--last', '3m', '--predicate',
                              'process == "CoreSimulatorService" OR process == "launchd_sim" OR '
                              'process == "simdiskimaged" OR process == "installd"'], 12),
    ]
    records = []
    for name, args, timeout in commands:
        record = {'name': name, 'command': list(map(str, args))}
        try:
            code, output, timed_out, total_bytes = bounded_command(args, timeout=timeout)
            record['exit_code'] = code
            record['timed_out'] = timed_out
            record['output_bytes'] = total_bytes
            record['truncated'] = total_bytes > len(output.encode('utf-8'))
        except Exception as error:
            record.update(exit_code=None, error=type(error).__name__ + ': ' + str(error))
            output = str(error)
        (evidence / (name + '.log')).write_text(output, encoding='utf-8')
        records.append(record)
        if name == 'failure-devices' and record.get('exit_code') == 0 and not record.get('truncated'):
            try:
                save_json(evidence / 'simulator-devices-after.json', json.loads(output))
            except (TypeError, ValueError):
                record['json_parse_failed'] = True
    report['simulator']['failure_diagnostics'] = records


def bounded_command(args, timeout, output_limit=65536, env=None):
    """Run a read-only service probe with bounded in-memory and retained output."""
    with tempfile.TemporaryFile() as sink:
        process = subprocess.Popen(list(map(str, args)), stdout=sink, stderr=subprocess.STDOUT,
                                   env=COMMAND_ENV if env is None else env)
        timed_out = False
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            process.kill()
            process.wait(timeout=5)
        sink.seek(0, 2)
        total_bytes = sink.tell()
        sink.seek(max(0, total_bytes - output_limit))
        output = sink.read(output_limit).decode('utf-8', errors='replace')
    return (None if timed_out else process.returncode), output, timed_out, total_bytes


def valid_host_summary(text):
    """Accept one complete final summary with internally consistent ES1/ES2 evidence."""
    lines = text.splitlines()
    summaries = [line for line in lines if line.startswith('[EAGL-HOST] result=')]
    if len(summaries) != 1 or not lines or lines[-1] != summaries[0]:
        return False
    summary = re.fullmatch(
        r'\[EAGL-HOST\] result=(pass|fail) core=(-?\d+) '
        r'surface-ready-mask=0x([0-9a-fA-F]+) '
        r'iosurface-success-mask=0x([0-9a-fA-F]+) '
        r'fallback-readback-mask=0x([0-9a-fA-F]+)', summaries[0])
    if not summary or summary.group(1) != 'pass' or summary.group(2) != '0':
        return False
    try:
        ready_mask, success_mask, fallback_mask = (int(summary.group(i), 16) for i in (3, 4, 5))
    except ValueError:
        return False
    if any(mask < 0 or mask > 0x3 for mask in (ready_mask, success_mask, fallback_mask)):
        return False
    if ready_mask != success_mask or fallback_mask != ((~success_mask) & 0x3):
        return False

    api_lines = re.findall(
        r'^\[FIRMWARE-GRAPHICS\] native-api=([12]) renderer=(.+) version=(.+)$', text, re.M)
    if len(api_lines) != 2 or {api for api, _, _ in api_lines} != {'1', '2'}:
        return False
    core_lines = re.findall(
        r'^\[FIRMWARE-GRAPHICS\] native-es([12]) shared=([01]) isolated=([01]) '
        r'state=([01]) pixels=([01]) shaders=([01]) result=(pass|fail)$', text, re.M)
    if len(core_lines) != 2 or {row[0] for row in core_lines} != {'1', '2'}:
        return False
    if any(row[1:6] != ('1', '1', '1', '1', '1') or row[6] != 'pass' for row in core_lines):
        return False

    surface_lines = re.findall(
        r'^\[FIRMWARE-GRAPHICS\] native-es([12]) IOSurface BGRA/origin/stride/resize '
        r'result=(pass|fallback-readback)$', text, re.M)
    if len(surface_lines) != 2 or {row[0] for row in surface_lines} != {'1', '2'}:
        return False
    observed_success = sum(1 << (int(api) - 1) for api, status in surface_lines if status == 'pass')
    observed_fallback = sum(1 << (int(api) - 1) for api, status in surface_lines
                            if status == 'fallback-readback')
    return observed_success == success_mask and observed_fallback == fallback_mask


def _sample_owned_process(pid):
    if not isinstance(pid, int) or pid <= 0:
        return {'available': False, 'reason': 'launch PID was not parsed'}
    try:
        code, output, timed_out, total_bytes = bounded_command(
            ['ps', '-p', str(pid), '-o', 'pid=,ppid=,stat=,%cpu=,%mem=,rss=,etime=,comm='],
            timeout=5, output_limit=4096)
        return {'available': code == 0, 'exit_code': code, 'timed_out': timed_out,
                'output_bytes': total_bytes, 'tail': output}
    except Exception as error:
        return {'available': False, 'error': type(error).__name__ + ': ' + str(error)}


def build_app(work, evidence):
    ios_sdk = command(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], timeout=30)[1].strip()
    sdk_match = re.search(r'iPhoneSimulator([0-9.]+)\.sdk$', ios_sdk)
    if not sdk_match:
        raise RuntimeError('Could not extract the selected iPhone Simulator SDK version.')
    ios_sdk_version = sdk_match.group(1)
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
        'DTSDKName': 'iphonesimulator' + ios_sdk_version,
        'CFBundleSupportedPlatforms': ['iPhoneSimulator'],
        'UIApplicationSceneManifest': {
            'UIApplicationSupportsMultipleScenes': False,
            'UISceneConfigurations': {
                'UIWindowSceneSessionRoleApplication': [{
                    'UISceneConfigurationName': 'EAGLHost',
                    'UISceneDelegateClassName': 'EAGLHostSceneDelegate',
                }],
            },
        },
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
        'info_plist_sha256': sha256(app / 'Info.plist'),
        'source_sha256': hashes,
        'allocator_shim_sha256': sha256(shim),
        'allocator_shim': 'g_new0/g_free map to calloc/free; only two allocator call sites',
        'production_graphics_source_modified': False,
        'guest_code_executed': False,
        'apple_firmware_executed': False,
    }
    return app, payload


def run_simulator(app, runtime, device_type, simulator_app, work, evidence, report):
    _, udid = command(['xcrun', 'simctl', 'create', 'OldNewiOS EAGL host check',
                       device_type['identifier'], runtime['identifier']], timeout=60)
    udid = udid.strip()
    try:
        uuid.UUID(udid)
    except (ValueError, AttributeError) as error:
        raise RuntimeError('simctl create did not return a valid owned UDID; refusing device operations.') from error
    report['simulator'] = {'udid': udid, 'device_type': device_type['name'],
                           'runtime': runtime['identifier'], 'runtime_version': runtime.get('version'),
                           'physical_device': False}
    lifecycle = {'udid': udid, 'runtime': runtime['identifier'],
                 'device_type': device_type['name'], 'events': []}
    lifecycle_started = time.monotonic()

    def lifecycle_event(name, **details):
        lifecycle['events'].append({
            'event': name,
            'elapsed_seconds': round(time.monotonic() - lifecycle_started, 3),
            **details,
        })
        save_json(evidence / 'eagl-host-lifecycle.json', lifecycle)

    lifecycle_event('simulator-created')
    stage = 'boot'
    try:
        command(['xcrun', 'simctl', 'boot', udid], timeout=90)
        lifecycle_event('simctl-boot-requested')
        if simulator_app:
            stage = 'open-simulator'
            try:
                command(['open', '-a', simulator_app, '--args', '-CurrentDeviceUDID', udid], timeout=30)
                lifecycle['simulator_app'] = str(simulator_app)
                lifecycle_event('simulator-gui-opened-for-owned-udid')
            except Exception as error:
                lifecycle['simulator_gui_open_error'] = type(error).__name__ + ': ' + str(error)
                lifecycle_event('simulator-gui-open-failed-headless-continuation')
        else:
            lifecycle['mode'] = 'headless'
            lifecycle_event('simulator-gui-unavailable-headless-continuation')
        stage = 'bootstatus'
        command(['xcrun', 'simctl', 'bootstatus', udid, '-b'], timeout=180)
        lifecycle_event('bootstatus-complete')
        stage = 'readiness'
        wait_until_responsive(udid, evidence, report, timeout=360)
        lifecycle_event('owned-device-responsive')
        stage = 'install'
        command(['xcrun', 'simctl', 'install', udid, app], timeout=120)
        lifecycle_event('app-install-complete')
        stage = 'get-app-container'
        _, app_container_text = command(['xcrun', 'simctl', 'get_app_container', udid, SIM_BUNDLE, 'data'],
                                        timeout=30)
        lifecycle_event('app-container-resolved')
        app_documents = Path(app_container_text.strip()) / 'Documents'
        log_path = app_documents / 'eagl-host-selftest.log'
        app_lifecycle_path = app_documents / 'eagl-host-lifecycle.json'
        try:
            log_path.unlink()
        except FileNotFoundError:
            pass
        stage = 'launch'
        returncode, launch_output = command(['xcrun', 'simctl', 'launch', udid, SIM_BUNDLE],
                                            timeout=45, check=False)
        (evidence / 'simctl-launch.log').write_text(launch_output, encoding='utf-8')
        pid_match = re.search(r':\s*(\d+)\s*$', launch_output.strip())
        if pid_match:
            lifecycle['launch_pid'] = int(pid_match.group(1))
        lifecycle_event('simctl-launch-returned', exit_code=returncode,
                        launch_output_tail=launch_output[-4096:])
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
            if log_path.is_file():
                shutil.copyfile(log_path, evidence / 'eagl-host-selftest.log')
            if app_lifecycle_path.is_file():
                shutil.copyfile(app_lifecycle_path, evidence / 'eagl-host-app-lifecycle.json')
                try:
                    lifecycle['app_lifecycle'] = json.loads(
                        app_lifecycle_path.read_text(encoding='utf-8', errors='replace'))
                except (OSError, ValueError):
                    lifecycle['app_lifecycle_parse_failed'] = True
            lifecycle['selftest'] = {
                'completed': False,
                'log_exists': log_path.is_file(),
                'log_bytes': log_path.stat().st_size if log_path.is_file() else 0,
            }
            if lifecycle.get('launch_pid'):
                lifecycle['process_sample'] = _sample_owned_process(lifecycle['launch_pid'])
            lifecycle_event('selftest-deadline-expired')
            raise RuntimeError('Simulator did not produce the EAGL self-test completion record.\n' + text[-10000:])
        shutil.copyfile(log_path, evidence / 'eagl-host-selftest.log')
        if app_lifecycle_path.is_file():
            shutil.copyfile(app_lifecycle_path, evidence / 'eagl-host-app-lifecycle.json')
            try:
                lifecycle['app_lifecycle'] = json.loads(
                    app_lifecycle_path.read_text(encoding='utf-8', errors='replace'))
            except (OSError, ValueError):
                lifecycle['app_lifecycle_parse_failed'] = True
        lifecycle['selftest'] = {
            'completed': True, 'log_exists': True, 'log_bytes': log_path.stat().st_size,
            'host_summary_passed': valid_host_summary(text),
        }
        lifecycle_event('selftest-summary-observed')
        required = ('native-api=1', 'native-api=2', 'native-es1 ', 'native-es2 ',
                    'surface-ready-mask=0x')
        missing = [token for token in required if token not in text]
        if not valid_host_summary(text):
            missing.append('one exact final [EAGL-HOST] result=pass core=0 summary')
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
        lifecycle['selftest']['accepted'] = True
        lifecycle_event('selftest-accepted')
    except BaseException as error:
        # Preserve the operation that actually failed. In particular, a stuck
        # simctl install must not be reported as a later cleanup timeout.
        report['simulator']['failure'] = {
            'stage': stage,
            'type': type(error).__name__,
            'error': str(error),
        }
        lifecycle['failure'] = {'stage': stage, 'type': type(error).__name__, 'error': str(error)}
        lifecycle_event('failure-recorded')
        try:
            collect_simulator_failure_diagnostics(udid, evidence, report)
        except Exception as diagnostic_error:
            report['simulator']['diagnostic_collection_error'] = (
                type(diagnostic_error).__name__ + ': ' + str(diagnostic_error))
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
            lifecycle['cleanup_errors'] = cleanup_errors
        lifecycle_event('owned-simulator-cleanup-finished')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path,
                        default=Path('D:/OldNewiOS/outputs/firmware-research/tcti-graphics-check'))
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        raise SystemExit('This host graphics probe only builds/runs on Xcode 27 Apple arm64 runners.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence = work / 'evidence'
    evidence.mkdir(exist_ok=True)
    report = {
        'result': 'not-run',
        'physical_device': False,
        'guest_boot_tested': False,
        'guest_code_executed': False,
        'apple_firmware_executed': False,
    }
    try:
        # Select and record a coherent Xcode/SDK before creating or booting any
        # Simulator. Simulator.app is optional; headless Xcode27 stays usable.
        toolchain = select_toolchain(evidence)
        report['toolchain'] = toolchain
        report['xcode'] = toolchain['selected']['xcode']
        report['iphonesimulator_sdk'] = toolchain['selected']['sdk_version']
        report['verdict_contract'] = check_eagl_verdict(work, evidence)
        runtime, device_type = available_simulator(evidence)
        app, build_report = build_app(work, evidence)
        report['build'] = build_report
        simulator_app = (toolchain['selected']['simulator_app']
                         if toolchain['selected']['simulator_gui_available'] else None)
        run_simulator(app, runtime, device_type, simulator_app, work, evidence, report)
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
