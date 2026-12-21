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


def save(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + '\n', encoding='utf-8')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def logged(args, path, timeout, env=None):
    code, output = graphics.command(args, timeout=timeout, env=env, check=False)
    Path(path).write_text(output, encoding='utf-8')
    if code:
        raise RuntimeError('Command failed (%d), see %s:\n%s' % (code, path, output[-5000:]))
    return output


def compile_rom(source, work, evidence, env):
    """Use only the pinned upstream image() assembler/ELF relocation packer."""
    packer = source / 'tests/ipod/bare-rom.sh'
    matches = re.findall(r'(?ms)^image\(\) \{.*?^\}', packer.read_text(encoding='utf-8'))
    if len(matches) != 1:
        raise RuntimeError('Pinned standalone ROM image() packer contract changed.')
    assembly = work / 'rom-assembly'
    assembly.mkdir(exist_ok=True)
    rom = work / 'display.rom'
    script = ('set -euo pipefail\nSRC="$1"\nTMP="$2"\n' + matches[0] +
              '\nimage 0x08000000 131072 "$3"\n')
    compile_env = dict(env)
    for key in ('SDKROOT', 'CFLAGS', 'CXXFLAGS', 'LDFLAGS', 'IPHONEOS_DEPLOYMENT_TARGET'):
        compile_env.pop(key, None)
    coreutils = graphics.command(['brew', '--prefix', 'coreutils'], timeout=30)[1].strip()
    compile_env['PATH'] = str(Path(coreutils) / 'libexec/gnubin') + os.pathsep + compile_env['PATH']
    logged(['bash', '-c', script, 'frame-rom-packer', ROOT / 'tests/firmware-backend-display.S',
            assembly, rom], evidence / 'compile-rom.log', 30, compile_env)
    if not rom.is_file() or rom.stat().st_size != 131072:
        raise RuntimeError('Authored LCD ROM must be exactly 128 KiB.')
    return rom, {'source_sha256': sha(ROOT / 'tests/firmware-backend-display.S'),
                 'packer_sha256': sha(packer), 'rom_sha256': sha(rom),
                 'apple_firmware': False, 'expected_semihost_stream': EXPECTED_STREAM}


def build_app(library, engine, rom, work, evidence):
    sdk = engine['sdk_path']
    clang = graphics.command(['xcrun', '--sdk', 'iphonesimulator', '-f', 'clang'], timeout=30)[1].strip()
    app = work / 'FrameBridgeHost.app'
    frameworks = app / 'Frameworks'
    frameworks.mkdir(parents=True, exist_ok=True)
    embedded = frameworks / 'libFirmwareFrameProbe.dylib'
    shutil.copyfile(library, embedded)
    shutil.copyfile(rom, app / 'display.rom')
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
                 'bundle_identifier': BUNDLE, 'rom_sha256': sha(app / 'display.rom')}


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


def validate_stage(state, expected_stage, leases):
    """Require a real acquired slot and prior provider callback on every reuse."""
    serial = leases[-1]['serial'] if leases else 0
    if (len(leases) >= len(STAGES) or STAGES[len(leases)][0] != expected_stage or
            state.get('phase') != 'presented' or state.get('stage') != expected_stage or
            state.get('width') != 320 or state.get('height') != 480 or
            state.get('pixelMatches') != 153600 or state.get('CGImage') is not True or
            state.get('runtimeEnvironment') != RUNTIME_ENVIRONMENT or
            state.get('requestedAccel') != 'tcg,thread=multi' or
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


def validate_completion(final, leases):
    if (len(leases) != len(STAGES) or
            final.get('phase') != 'completed' or final.get('result') != 'pass' or
            type(final.get('engineExit')) is not int or final['engineExit'] != 0 or
            final.get('engineExited') is not True or final.get('semihost') != EXPECTED_STREAM or
            type(final.get('framePoolSlots')) is not int or
            final['framePoolSlots'] != FRAME_POOL_SLOTS or
            type(final.get('frameCount')) is not int or final['frameCount'] != len(STAGES) or
            final.get('frameLeases') != leases or
            type(final.get('slotReuseCount')) is not int or
            final['slotReuseCount'] != sum(item['slotReused'] for item in leases) or
            final['slotReuseCount'] < len(STAGES) - FRAME_POOL_SLOTS):
        raise RuntimeError('Frame host did not complete seven frames with real slot recycling: ' +
                           json.dumps(final))


def run_app(app, runtime, device, verifier, work, evidence, report):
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
            lease = validate_stage(state, expected_stage, leases)
            report.update(guest_code_executed=True, ios27_application_tested=True,
                          actual_frame_bridge_tested=True)
            serial = state['serial']
            save(evidence / ('stage-' + expected_stage + '-state.json'), state)
            screenshot = evidence / ('stage-' + expected_stage + '.png')
            logged(['xcrun', 'simctl', 'io', udid, 'screenshot', '--type=png', screenshot],
                   evidence / ('stage-' + expected_stage + '-capture.log'), 45)
            decoded = logged([verifier, screenshot, *map(str, rgb)],
                             evidence / ('stage-' + expected_stage + '-screenshot.json'), 15)
            screen = json.loads(decoded)
            if (screen.get('passed') is not True or not screen.get('tested_pixels') or
                    screen.get('matching_pixels') != screen.get('tested_pixels')):
                raise RuntimeError('Actual simulator screenshot did not match ' + expected_stage)
            stages.append({'stage': expected_stage, 'serial': serial, 'guest_pixels_matched': 153600,
                           'slot_lease': lease,
                           'screenshot': screenshot.name, 'screenshot_sha256': sha(screenshot),
                           'screen_verdict': screen})
            leases.append(lease)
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
        validate_completion(final, leases)
        report.update(result='pass', guest_code_executed=True, ios27_application_tested=True,
                      actual_frame_bridge_tested=True, actual_frame_bridge_passed=True,
                      actual_frame_pool_recycling_passed=True, host_completion=final)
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
              'runtime_environment': RUNTIME_ENVIRONMENT,
              'scope': 'authored ARM stores -> LCD -> iOS QEMU frame ring -> copy -> CGImage -> simctl screenshot'}
    try:
        report['toolchain'] = graphics.select_toolchain(evidence)
        from simulator_engine import build_engine
        library, engine = build_engine(work, evidence, env=dict(graphics.COMMAND_ENV), backend=args.backend)
        report['engine'] = engine
        if args.build_engine_only:
            report['result'] = 'compiled-only'
            report['scope'] = 'standalone Simulator engine build; no ROM or iOS app executed'
        else:
            rom, report['rom'] = compile_rom(Path(engine['source_dir']), work, evidence, graphics.COMMAND_ENV)
            app, report['app'] = build_app(library, engine, rom, work, evidence)
            verifier, report['screenshot_verifier'] = screenshot_verifier(work, evidence)
            runtime, device = graphics.available_simulator(evidence)
            run_app(app, runtime, device, verifier, work, evidence, report)
    except BaseException as error:
        report['result'] = 'fail'
        report['error'] = type(error).__name__ + ': ' + str(error)
        raise
    finally:
        save(evidence / 'frame-bridge-check.json', report)
    print(json.dumps(report, indent=2), flush=True)


if __name__ == '__main__':
    main()
