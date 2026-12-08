"""Run synthetic packet API tests as an iOS 27 simulator process.

Only generated PCM data is used. No private repository, game fixture, JIT,
guest AOT, older iOS, Linux or WSL is involved.
"""
import json
import pathlib
import subprocess


def call(*args):
    return subprocess.check_output(args, text=True).strip()


devices = json.loads(call('xcrun', 'simctl', 'list', 'devices', 'available', '--json'))['devices']
candidates = [(runtime, device) for runtime, group in devices.items()
              if '.iOS-27-' in runtime for device in group
              if device.get('isAvailable') and device['name'].startswith('iPhone')]
if not candidates:
    raise RuntimeError('An available iOS 27 iPhone simulator is required')
runtime, device = candidates[0]
print('Native packet test runtime:', runtime, device['name'], device['udid'], flush=True)
if device['state'] != 'Booted':
    subprocess.check_call(['xcrun', 'simctl', 'boot', device['udid']])
subprocess.check_call(['xcrun', 'simctl', 'bootstatus', device['udid'], '-b'])
build = subprocess.run(['cargo', '+stable', 'test', '--manifest-path', 'tests/audio-packet-harness/Cargo.toml',
                        '--locked', '--target', 'aarch64-apple-ios-sim', '--no-run', '--message-format=json'],
                       text=True, capture_output=True)
print(build.stderr, flush=True)
build.check_returncode()
binaries = [item['executable'] for line in build.stdout.splitlines() if line.startswith('{')
            for item in [json.loads(line)] if item.get('reason') == 'compiler-artifact'
            and item.get('executable') and item.get('profile', {}).get('test')]
if len(binaries) != 1:
    raise RuntimeError('Expected exactly one native packet test binary: ' + repr(binaries))
binary = str(pathlib.Path(binaries[0]).resolve())
subprocess.check_call(['codesign', '--force', '--sign', '-', binary])
subprocess.check_call(['xcrun', 'simctl', 'spawn', device['udid'], binary, '--test-threads=1', '--nocapture'])
