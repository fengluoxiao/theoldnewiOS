#!/usr/bin/env python3
"""Execute an authored ARM LCD ROM through the iOS27 QEMU/frame/CGImage path.

This independent Simulator app uses no Apple firmware, keys, preparation tools,
guest applications or device archives. It cannot prove a firmware desktop boot.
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
import time
import uuid

import graphics_check as graphics

ROOT = Path(__file__).resolve().parents[2]
BUNDLE = 'com.fengluoxiao.oldnewios.frame-host-probe'
STAGES = (('A', (0, 255, 0)), ('B', (0, 0, 255)), ('C', (255, 0, 0)),
          ('D', (255, 255, 0)), ('E', (0, 255, 255)),
          ('F', (255, 0, 255)), ('G', (255, 255, 255)))
EXPECTED_STREAM = 'ABCDEFGZ'
FRAME_POOL_SLOTS = 3
RUNTIME_ENVIRONMENT = {'IT_LCD_READY': '1', 'IT_TVOUT_READY': '1'}
GLES_PROFILE_ENV = {'LT_GLES_PRESENT_PROF': '1'}
FIXTURES = {
    'lcd': {'source': 'tests/firmware-backend-display.S',
            'rom': 'display.rom', 'preamble': '', 'gles': False},
    'gles-surface': {'source': 'tests/firmware-gles-surface.S',
                     'rom': 'gles-surface.rom', 'preamble': 'PH', 'gles': True},
    'gles-mmu': {'source': 'tests/firmware-gles-mmu.S',
                 'rom': 'gles-mmu.rom', 'preamble': 'MPH', 'gles': True},
    'gles-mmu-fault': {'source': 'tests/firmware-gles-mmu-fault.S',
                       'includes': ['tests/firmware-gles-mmu.S'],
                       'rom': 'gles-mmu-fault.rom', 'preamble': 'MFTWPH', 'gles': True},
}


def fixture_spec(kind):
    try:
        return FIXTURES[kind]
    except (KeyError, TypeError):
        raise RuntimeError('Unknown authored frame fixture: ' + str(kind)) from None


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def included_source_hashes(fixture_kind):
    return {name: sha(ROOT / name) for name in fixture_spec(fixture_kind).get('includes', ())}


def logged(args, path, timeout, env=None):
    code, output = graphics.command(args, timeout=timeout, env=env, check=False)
    Path(path).write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('Command failed (%d), see %s:\n%s' % (code, path, output[-5000:]))
    return output


def capture_simulator_screenshot(udid, screenshot, log_path, internal_snapshot=None):
    """Capture a fresh PNG, accepting a completed file if simctl hangs on exit.

    CoreGraphics/frame evidence is checked by the separate PNG oracle immediately
    afterwards. A timeout is retained as evidence instead of turning an already
    written fresh PNG into a guest execution failure. Stale files are removed
    before invoking simctl, so this cannot reuse an earlier stage image.
    """
    screenshot = Path(screenshot)
    screenshot.unlink(missing_ok=True)
    args = ['xcrun', 'simctl', 'io', udid, 'screenshot', '--type=png', screenshot]
    try:
        output = logged(args, log_path, 45)
        return {'command_timed_out': False, 'file_after_command': screenshot.is_file(),
                'output': output}
    except subprocess.TimeoutExpired as error:
        if not screenshot.is_file() or screenshot.stat().st_size < 32:
            internal_snapshot = Path(internal_snapshot) if internal_snapshot else None
            if internal_snapshot and internal_snapshot.is_file() and internal_snapshot.stat().st_size >= 32:
                shutil.copyfile(internal_snapshot, screenshot)
                record = ('simctl screenshot command timed out after 45 seconds and wrote no '
                          'external PNG; using the fresh in-app layer snapshot for the '
                          'independent PNG oracle.\n'
                          'command: %s\n' % ' '.join(map(str, args)))
                Path(log_path).write_text(record, encoding='utf-8')
                return {'command_timed_out': True, 'file_after_command': True,
                        'source': 'internal-layer-fallback', 'output': record,
                        'timeout_seconds': 45}
            raise
        record = ('simctl screenshot command timed out after 45 seconds, but a fresh '
                  'PNG was already written; continuing to the independent PNG oracle.\n'
                  'command: %s\n' % ' '.join(map(str, args)))
        Path(log_path).write_text(record, encoding='utf-8')
        return {'command_timed_out': True, 'file_after_command': True,
                'source': 'simctl-fresh-file',
                'output': record, 'timeout_seconds': 45}


def preflight_rom(fixture_kind, work, evidence):
    """Reject authored assembler/layout errors before compiling the engine."""
    source = ROOT / fixture_spec(fixture_kind)['source']
    clang = graphics.command(['xcrun', '--sdk', 'iphonesimulator', '-f', 'clang'], timeout=30)[1].strip()
    obj = work / 'selected-rom-preflight.o'
    env = dict(graphics.COMMAND_ENV)
    for key in ('SDKROOT', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'IPHONEOS_DEPLOYMENT_TARGET'):
        env.pop(key, None)
    args = [clang, '--target=armv6k-none-eabi', '-c', '-DRAM=0x08000000',
            '-x', 'assembler-with-cpp', source, '-o', obj]
    logged(args, evidence / 'selected-rom-preflight.log', 30, env)
    return {'scope': 'authored ARM assembly and layout assertions only; no link or guest execution',
            'fixture_kind': fixture_kind, 'source_sha256': sha(source),
            'included_source_sha256': included_source_hashes(fixture_kind),
            'object_sha256': sha(obj), 'command': list(map(str, args))}


def compile_rom(source, fixture_kind, work, evidence, env):
    """Use only the pinned upstream image() assembler/ELF relocation packer."""
    packer = source / 'tests/ipod/bare-rom.sh'
    matches = re.findall(r'(?ms)^image\(\) \{.*?^\}', packer.read_text(encoding='utf-8'))
    if len(matches) != 1:
        raise RuntimeError('Pinned standalone ROM image() packer contract changed.')
    assembly = work / 'rom-assembly'
    assembly.mkdir(exist_ok=True)
    spec = fixture_spec(fixture_kind)
    fixture_source = ROOT / spec['source']
    rom_name = spec['rom']
    rom = work / rom_name
    script = ('set -euo pipefail\nSRC="$1"\nTMP="$2"\n' + matches[0] +
              '\nimage 0x08000000 131072 "$3"\n')
    compile_env = dict(env)
    for key in ('SDKROOT', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'IPHONEOS_DEPLOYMENT_TARGET'):
        compile_env.pop(key, None)
    coreutils = graphics.command(['brew', '--prefix', 'coreutils'], timeout=30)[1].strip()
    compile_env['PATH'] = str(Path(coreutils) / 'libexec/gnubin') + os.pathsep + compile_env['PATH']
    logged(['bash', '-c', script, 'frame-rom-packer', fixture_source,
            assembly, rom], evidence / 'compile-rom.log', 30, compile_env)
    if not rom.is_file() or rom.stat().st_size != 131072:
        raise RuntimeError('Authored LCD ROM must be exactly 128 KiB.')
    return rom, {'fixture_kind': fixture_kind, 'source_sha256': sha(fixture_source),
                 'included_source_sha256': included_source_hashes(fixture_kind),
                 'packer_sha256': sha(packer), 'rom_sha256': sha(rom),
                 'apple_firmware': False, 'expected_semihost_stream': EXPECTED_STREAM,
                 'expected_protocol_preamble': spec['preamble']}


def build_app(library, engine, rom, fixture_kind, work, evidence):
    sdk = engine['sdk_path']
    clang = graphics.command(['xcrun', '--sdk', 'iphonesimulator', '-f', 'clang'], timeout=30)[1].strip()
    app = work / 'FrameBridgeHost.app'
    frameworks = app / 'Frameworks'
    frameworks.mkdir(parents=True, exist_ok=True)
    embedded = frameworks / 'libFirmwareFrameProbe.dylib'
    shutil.copyfile(library, embedded)
    rom_name = fixture_spec(fixture_kind)['rom']
    bundled_rom = app / rom_name
    shutil.copyfile(rom, bundled_rom)
    binary = app / 'FrameBridgeHost'
    source = ROOT / 'tests/firmware-frame-host.m'
    flags = ['-target', 'arm64-apple-ios27.0-simulator', '-isysroot', sdk, '-O2',
             '-fobjc-arc', '-fmodules', '-I', Path(engine['source_dir']) / 'contrib/ios-app',
             '-I', ROOT / 'firmware/ios']
    compile_command = [clang, *flags, source, embedded, '-Wl,-rpath,@executable_path/Frameworks',
                       '-framework', 'UIKit', '-framework', 'QuartzCore', '-framework', 'Foundation',
                       '-framework', 'CoreGraphics', '-o', binary]
    logged(compile_command, evidence / 'compile-frame-host.log', 180)
    info = {
        'CFBundleDevelopmentRegion': 'en', 'CFBundleExecutable': binary.name,
        'CFBundleIdentifier': BUNDLE, 'CFBundleInfoDictionaryVersion': '6.0',
        'CFBundleName': 'FrameBridgeHost', 'CFBundlePackageType': 'APPL',
        'ONIOSFixtureKind': fixture_kind,
        'CFBundleShortVersionString': '1.0', 'CFBundleVersion': '1',
        'MinimumOSVersion': '27.0', 'LSRequiresIPhoneOS': True, 'UIDeviceFamily': [1],
        'DTPlatformName': 'iphonesimulator', 'DTSDKName': 'iphonesimulator' + engine['sdk_version'],
        'CFBundleSupportedPlatforms': ['iPhoneSimulator'],
        'UISupportedInterfaceOrientations': ['UIInterfaceOrientationPortrait'],
        'UIApplicationSceneManifest': {
            'UIApplicationSupportsMultipleScenes': False,
            'UISceneConfigurations': {'UIWindowSceneSessionRoleApplication': [{
                'UISceneConfigurationName': 'FrameHost',
                'UISceneDelegateClassName': 'FrameHostSceneDelegate'}]}}}
    with (app / 'Info.plist').open('wb') as stream:
        plistlib.dump(info, stream, fmt=plistlib.FMT_BINARY)
    graphics.command(['codesign', '--force', '--sign', '-', embedded], timeout=30)
    graphics.command(['codesign', '--force', '--sign', '-', app], timeout=60)
    graphics.command(['codesign', '--verify', '--deep', '--strict', app], timeout=30)
    return app, {'binary_sha256': sha(binary), 'engine_sha256': sha(embedded),
                 'source_sha256': sha(source), 'frame_pool_sha256': sha(ROOT / 'firmware/ios/FramePool.h'),
                 'compile_command': list(map(str, compile_command)),
                 'bundle_identifier': BUNDLE, 'rom_filename': rom_name,
                 'rom_sha256': sha(bundled_rom)}


def screenshot_verifier(work, evidence):
    env = dict(graphics.COMMAND_ENV)
    env['SDKROOT'] = graphics.command(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], timeout=30)[1].strip()
    executable = work / 'frame-screenshot-check'
    source = ROOT / 'tests/firmware-frame-screenshot.c'
    compile_command = ['xcrun', '--sdk', 'macosx', 'clang', '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                       source, '-framework', 'ImageIO', '-framework', 'CoreGraphics',
                       '-framework', 'CoreFoundation', '-o', executable]
    logged(compile_command, evidence / 'compile-screenshot-verifier.log', 120, env)
    return executable, {'source_sha256': sha(source), 'binary_sha256': sha(executable),
                        'compile_command': list(map(str, compile_command)), 'sdk_path': env['SDKROOT']}


def read_state(documents):
    path = documents / 'frame-host-state.json'
    if not path.is_file():
        return None
    data = path.read_bytes()
    if len(data) > 65536:
        raise RuntimeError('Frame host state unexpectedly exceeds 64 KiB.')
    value = json.loads(data)
    if not isinstance(value, dict):
        raise RuntimeError('Frame host state must be a JSON object.')
    if value.get('phase') == 'failed' or value.get('result') == 'fail':
        raise RuntimeError('Frame host failed: ' + json.dumps(value))
    return value


def wait_state(documents, predicate, deadline):
    while time.monotonic() < deadline:
        state = read_state(documents)
        if state and predicate(state):
            return state
        if state and state.get('phase') == 'completed':
            raise RuntimeError('Frame host completed before all expected stage evidence.')
        time.sleep(.1)
    raise TimeoutError('Frame host did not produce expected evidence before the fixed deadline.')


def validate_stage(state, expected_stage, leases, fixture_kind):
    """Require a real acquired slot and prior provider callback on every reuse."""
    spec = fixture_spec(fixture_kind)
    serial = leases[-1]['serial'] if leases else 0
    if (len(leases) >= len(STAGES) or STAGES[len(leases)][0] != expected_stage or
            state.get('phase') != 'presented' or state.get('stage') != expected_stage or
            state.get('width') != 320 or state.get('height') != 480 or
            state.get('pixelMatches') != 153600 or state.get('CGImage') is not True or
            state.get('runtimeEnvironment') != RUNTIME_ENVIRONMENT or
            state.get('requestedAccel') != 'tcg,thread=multi' or
            state.get('fixtureKind') != fixture_kind or
            state.get('protocolPreamble') != spec['preamble'] or
            (spec['gles'] and state.get('glesPresentProfile') != '1') or
            state.get('glesForegroundRequested') is not spec['gles'] or
            state.get('guestUserSemihostingRequested') is not spec['gles'] or
            type(state.get('serial')) is not int or state['serial'] <= serial or
            state.get('semihost') != EXPECTED_STREAM[:len(leases) + 1] or
            type(state.get('framePoolSlots')) is not int or
            state['framePoolSlots'] != FRAME_POOL_SLOTS):
        raise RuntimeError('Invalid or out-of-order LCD frame evidence: ' + json.dumps(state))
    lease = state.get('slotLease')
    if not isinstance(lease, dict):
        raise RuntimeError('Missing acquired frame-slot evidence')
    for field in ('slotIndex', 'freeSlotMaskBeforeAcquire', 'busySlotMaskAfterCommit',
                  'providerReleasesBeforeAcquire'):
        if type(lease.get(field)) is not int or lease[field] < 0:
            raise RuntimeError('Invalid frame-slot integer: ' + field)
    slot = lease['slotIndex']
    mask = (1 << FRAME_POOL_SLOTS) - 1
    if (slot >= FRAME_POOL_SLOTS or lease.get('stage') != expected_stage or
            type(lease.get('serial')) is not int or lease['serial'] != state['serial'] or
            lease['freeSlotMaskBeforeAcquire'] > mask or
            lease['busySlotMaskAfterCommit'] > mask or
            not lease['freeSlotMaskBeforeAcquire'] & (1 << slot) or
            not lease['busySlotMaskAfterCommit'] & (1 << slot)):
        raise RuntimeError('Slot was not observed free before acquire and busy after commit: ' +
                           json.dumps(lease))
    prior = next((item for item in reversed(leases) if item['slotIndex'] == slot), None)
    if (lease.get('slotReused') is not (prior is not None) or
            lease.get('slotPreviousStage') != (prior['stage'] if prior else '') or
            (prior and lease['providerReleasesBeforeAcquire'] <=
             prior['providerReleasesBeforeAcquire'])):
        raise RuntimeError('Reused slot lacks its prior provider-release callback: ' + json.dumps(lease))
    expected_leases = leases + [lease]
    reuse_count = sum(item['slotReused'] for item in expected_leases)
    if (type(state.get('frameCount')) is not int or
            state['frameCount'] != len(expected_leases) or
            state.get('frameLeases') != expected_leases or
            type(state.get('slotReuseCount')) is not int or state['slotReuseCount'] != reuse_count):
        raise RuntimeError('Frame-slot history or reuse count is inconsistent: ' + json.dumps(state))
    return lease


def validate_completion(final, leases, fixture_kind):
    spec = fixture_spec(fixture_kind)
    if (len(leases) != len(STAGES) or
            final.get('phase') != 'completed' or final.get('result') != 'pass' or
            type(final.get('engineExit')) is not int or final['engineExit'] != 0 or
            final.get('engineExited') is not True or final.get('semihost') != EXPECTED_STREAM or
            final.get('fixtureKind') != fixture_kind or
            final.get('protocolPreamble') != spec['preamble'] or
            final.get('glesForegroundRequested') is not spec['gles'] or
            final.get('guestUserSemihostingRequested') is not spec['gles'] or
            type(final.get('framePoolSlots')) is not int or
            final['framePoolSlots'] != FRAME_POOL_SLOTS or
            type(final.get('frameCount')) is not int or final['frameCount'] != len(STAGES) or
            final.get('frameLeases') != leases or
            type(final.get('slotReuseCount')) is not int or
            final['slotReuseCount'] != sum(item['slotReused'] for item in leases) or
            final['slotReuseCount'] < len(STAGES) - FRAME_POOL_SLOTS):
        raise RuntimeError('Frame host did not complete seven frames with real slot recycling: ' +
                           json.dumps(final))


def validate_gles_runtime(host_log, contract):
    text = Path(host_log).read_text(encoding='utf-8', errors='replace')
    rules = contract['runtime_log_contract']
    host_matches = list(re.finditer(rules['host_gl_up_pattern'], text, re.M))
    if len(host_matches) != 1:
        raise RuntimeError('Expected one actual GLES host GL up log, observed %d' % len(host_matches))
    match = host_matches[0]
    host = {'version': match.group('version'), 'renderer': match.group('renderer'),
            'advertised_present_path': match.group('path'),
            'host_up_guest_api': int(match.group('api'))}
    if not host['version'].strip() or not host['renderer'].strip():
        raise RuntimeError('GLES host GL-up line lacks version/renderer text')
    mismatch = re.search(r'(?i)(?:gles|gl).*version.*mismatch|version.*mismatch.*(?:gles|gl)', text)
    if mismatch:
        raise RuntimeError('GLES runtime logged a version mismatch: ' + mismatch.group(0))
    present = [re.search(rules['present_profile_pattern'], line) for line in text.splitlines()]
    present = [m for m in present if m]
    routes = [m.group('path') for m in present]
    if not routes:
        raise RuntimeError('GLES runtime did not log an actual present route after the validated-frame hold')
    invalid = sorted(set(routes) - {'mapped', 'readback'})
    if invalid:
        raise RuntimeError('GLES copied-frame log has unsupported route(s): ' + ','.join(invalid))
    details = []
    detail_pattern = re.compile(r'\[gles-present\] path=(?P<path>invalid|mapped|readback|test).*?\bcalls (?P<calls>\d+) errors (?P<errors>\d+)')
    for line in text.splitlines():
        match = detail_pattern.search(line)
        if match:
            calls, errors = int(match.group('calls')), int(match.group('errors'))
            if calls < 1 or errors != 0:
                raise RuntimeError('GLES present route had no successful call(s): ' + line.strip())
            details.append({'path': match.group('path'), 'calls': calls, 'errors': errors})
    if len(details) != len(routes):
        raise RuntimeError('GLES present route summary lacked exact calls/error counters')
    host['present_profile_routes'] = routes
    host['present_profile_details'] = details
    host['route_counts'] = {route: routes.count(route) for route in sorted(set(routes))}
    host['eagl_surface_route_observed'] = True
    host['route_source'] = 'timed [gles-present] route log; host GL-up advertisement is recorded separately'
    return host


def run_app(app, runtime, device, verifier, work, evidence, report, fixture_kind, gles_contract=None):
    udid = graphics.command(['xcrun', 'simctl', 'create', 'OldNewiOS real frame bridge',
                             device['identifier'], runtime['identifier']], timeout=60)[1].strip()
    uuid.UUID(udid)
    report['simulator'] = {'udid': udid, 'runtime': runtime['identifier'], 'device_type': device['name']}
    documents = None
    stage = 'boot'
    try:
        graphics.command(['xcrun', 'simctl', 'boot', udid], timeout=90)
        stage = 'readiness'
        graphics.wait_until_responsive(udid, evidence, report)
        stage = 'install'
        graphics.command(['xcrun', 'simctl', 'install', udid, app], timeout=120)
        stage = 'container'
        container = graphics.command(['xcrun', 'simctl', 'get_app_container', udid, BUNDLE, 'data'], timeout=30)[1].strip()
        documents = Path(container) / 'Documents'
        stage = 'launch'
        logged(['xcrun', 'simctl', 'launch', '--terminate-running-process', udid, BUNDLE],
               evidence / 'simctl-frame-launch.log', 60)
        deadline = time.monotonic() + 240
        leases = []
        stages = []
        report['frame_stages'] = stages
        for expected_stage, rgb in STAGES:
            stage = 'frame-' + expected_stage
            state = wait_state(documents, lambda value: value.get('phase') == 'presented', deadline)
            lease = validate_stage(state, expected_stage, leases, fixture_kind)
            report.update(guest_code_executed=True, ios27_application_tested=True,
                          actual_frame_bridge_tested=True)
            serial = state['serial']
            save(evidence / ('stage-' + expected_stage + '-state.json'), state)
            screenshot = evidence / ('stage-' + expected_stage + '.png')
            capture = capture_simulator_screenshot(
                udid, screenshot, evidence / ('stage-' + expected_stage + '-capture.log'),
                documents / ('internal-stage-' + expected_stage + '.png'))
            decoded = logged([verifier, screenshot, *map(str, rgb)],
                             evidence / ('stage-' + expected_stage + '-screenshot.json'), 15)
            screen = json.loads(decoded)
            if (screen.get('passed') is not True or not screen.get('tested_pixels') or
                    screen.get('matching_pixels') != screen.get('tested_pixels')):
                raise RuntimeError('Actual simulator screenshot did not match ' + expected_stage)
            stages.append({'stage': expected_stage, 'serial': serial, 'guest_pixels_matched': 153600,
                           'slot_lease': lease,
                           'screenshot': screenshot.name, 'screenshot_sha256': sha(screenshot),
                           'screenshot_transport_timeout_accepted': capture['command_timed_out'],
                           'screenshot_source': capture.get('source', 'simctl'),
                           'screen_verdict': screen})
            leases.append(lease)
            controlled_hold = 0.0
            if fixture_spec(fixture_kind)['gles'] and expected_stage == 'A':
                # Wait only after the first actual screenshot and pixel oracle
                # have passed; this lets the next normal present reach the
                # upstream profiler's five-second observation window.
                controlled_hold = 5.2
                time.sleep(controlled_hold)
            stages[-1]['controlled_hold_seconds'] = controlled_hold
            if len(leases) > FRAME_POOL_SLOTS:
                report['actual_frame_pool_recycling_tested'] = True
            temporary = documents / 'frame-host-ack.tmp'
            temporary.write_text(expected_stage.lower(), encoding='ascii')
            os.replace(temporary, documents / 'frame-host-ack.txt')
            # Wait until this acknowledgement is consumed before polling the
            # next stage; never accept the preceding stage twice.
            wait_state(documents, lambda value: value.get('phase') != 'presented' or
                       value.get('stage') != expected_stage, deadline)
        stage = 'completion'
        final = wait_state(documents, lambda value: value.get('phase') == 'completed', deadline)
        validate_completion(final, leases, fixture_kind)
        if fixture_spec(fixture_kind)['gles']:
            log_path = documents / 'frame-host.log'
            if not log_path.is_file():
                raise RuntimeError('GLES runtime log is missing')
            report['gles_runtime'] = validate_gles_runtime(log_path, gles_contract)
            report['gles_runtime']['profile_environment'] = GLES_PROFILE_ENV
            report['gles_runtime']['profiling_changes_queue_or_thread_configuration'] = False
            report['gles_runtime']['async_present_context_scope'] = 'ctx=0 legacy drawable only; native-context async queue not claimed'
            report['gles_runtime']['app_level_gles_shim_used'] = False
            report['gles_runtime']['ca_layer_screenshot_is_separate_from_guest_surface_route'] = True
            report['gles_runtime']['os_boot_tested'] = False
            report['gles_runtime']['guest_context'] = 'legacyctx0'
            report['gles_runtime']['mmu_guard_preamble_observed'] = fixture_kind in ('gles-mmu', 'gles-mmu-fault')
            report['gles_runtime']['fault_retry_guards_observed'] = fixture_kind == 'gles-mmu-fault'
        report.update(result='pass', guest_code_executed=True, ios27_application_tested=True,
                      actual_frame_bridge_tested=True, actual_frame_bridge_passed=True,
                      actual_frame_pool_recycling_passed=True, host_completion=final)
        report['screenshot_source_counts'] = {
            source: sum(item.get('screenshot_source') == source for item in stages)
            for source in sorted({item.get('screenshot_source') for item in stages})}
    except BaseException as error:
        report['failure'] = {'stage': stage, 'type': type(error).__name__, 'error': str(error)}
        raise
    finally:
        errors = []
        if documents and documents.is_dir():
            for name in ('frame-host-state.json', 'frame-host.log'):
                path = documents / name
                try:
                    if path.is_file():
                        shutil.copyfile(path, evidence / name)
                except Exception as error:
                    errors.append({'operation': 'preserve-' + name, 'error': str(error)})
        for operation, args, timeout in (
                ('terminate', ['xcrun', 'simctl', 'terminate', udid, BUNDLE], 10),
                ('shutdown', ['xcrun', 'simctl', 'shutdown', udid], 20),
                ('delete', ['xcrun', 'simctl', 'delete', udid], 20)):
            try:
                graphics.command(args, timeout=timeout, check=False)
            except Exception as error:
                errors.append({'operation': operation, 'error': str(error)})
        if errors:
            report['cleanup_errors'] = errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path, default=Path('build/firmware-frame-bridge'))
    parser.add_argument('--backend', choices=('tci', 'tcti'), default='tcti',
                        help='Use the production TCTI by default; TCI is an explicit baseline.')
    parser.add_argument('--fixture', choices=tuple(FIXTURES), default='lcd',
                        help='Use the LCD-only baseline or the authored generic GLES surface protocol ROM.')
    parser.add_argument('--build-engine-only', action='store_true',
                        help='Build the standalone Simulator engine without executing a ROM or app.')
    args = parser.parse_args()
    if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
        raise SystemExit('This integration probe requires an Xcode27 Apple arm64 host.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence = work / 'evidence'
    evidence.mkdir(exist_ok=True)
    report = {'result': 'not-run', 'physical_device': False, 'apple_firmware_executed': False,
              'guest_boot_tested': False, 'guest_code_executed': False,
              'ios27_application_tested': False, 'actual_frame_bridge_tested': False,
              'actual_frame_pool_recycling_tested': False, 'actual_frame_pool_recycling_passed': False,
              'required_frame_stages': len(STAGES), 'frame_pool_slots': FRAME_POOL_SLOTS,
              'actual_frame_bridge_passed': False, 'backend': args.backend,
              'frame_probe_requested': not args.build_engine_only,
              'runtime_environment': RUNTIME_ENVIRONMENT, 'fixture_kind': args.fixture,
              'scope': 'authored ARM stores -> LCD -> iOS QEMU frame ring -> copy -> CGImage -> simctl screenshot'}
    try:
        report['toolchain'] = graphics.select_toolchain(evidence)
        if not args.build_engine_only:
            report['rom_preflight'] = preflight_rom(args.fixture, work, evidence)
        from simulator_engine import build_engine
        library, engine = build_engine(work, evidence, env=dict(graphics.COMMAND_ENV), backend=args.backend)
        report['engine'] = engine
        if args.build_engine_only:
            report['result'] = 'compiled-only'
            report['scope'] = 'standalone Simulator engine build; no ROM or iOS app executed'
        else:
            gles_contract = None
            if fixture_spec(args.fixture)['gles']:
                from gles_fixture_contract import verify
                gles_contract = verify(engine, work, evidence)
                report['gles_fixture_contract'] = gles_contract
                report['scope'] = ('authored GLES protocol -> native EAGL/IOSurface-or-readback -> LCD -> '
                                   'iOS QEMU frame ring -> copy -> CGImage -> actual Simulator screenshots')
            rom, report['rom'] = compile_rom(Path(engine['source_dir']), args.fixture, work, evidence, graphics.COMMAND_ENV)
            app, report['app'] = build_app(library, engine, rom, args.fixture, work, evidence)
            verifier, report['screenshot_verifier'] = screenshot_verifier(work, evidence)
            runtime, device = graphics.available_simulator(evidence)
            run_app(app, runtime, device, verifier, work, evidence, report, args.fixture, gles_contract)
    except BaseException as error:
        report['result'] = 'fail'
        report['error'] = type(error).__name__ + ': ' + str(error)
        raise
    finally:
        save(evidence / 'frame-bridge-check.json', report)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
