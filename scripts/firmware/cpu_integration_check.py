#!/usr/bin/env python3
"""Run upstream handwritten ARM ROMs on a native macOS TCTI QEMU build.

No Apple firmware, preparation utilities, guest applications or IPA are used.
This proves CPU/machine integration only, never iOS boot or iOS 27 rendering.
Windows --inspect-source checks only the fixture/source contract.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import platform
import re
import shlex
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[2]
CASES = {'psr': 2, 'asid': 2, 'sync': 1, 'ldm': 1, 'pmu': 1}
WRAPPER = '''#!/usr/bin/env python3
import json, os, pathlib, shutil, subprocess, sys, time
args = sys.argv[1:]
evidence = pathlib.Path(os.environ['OLDNEW_ROM_EVIDENCE'])
machine = args[args.index('-M') + 1].split(',', 1)[0]
# These ROMs exercise guest CPU/machine behavior only. The iPod's normal
# default enables AMC media decoding, but this intentionally minimal native
# QEMU build has no FFmpeg/libavcodec. Keep AMC registers and handshakes while
# excluding unrelated codec requirements from the CPU integration contract.
machine_arg = args.index('-M') + 1
if machine == 'iPod-Touch' and 'amc-mode=' not in args[machine_arg]:
    args[machine_arg] += ',amc-mode=handshake'
stem = os.environ['OLDNEW_ROM_CASE'] + '-' + machine
console = None
for index, value in enumerate(args[:-1]):
    if value == '-chardev' and args[index + 1].startswith('file,id=sh,path='):
        console = pathlib.Path(args[index + 1].split('path=', 1)[1])
command = [os.environ['OLDNEW_ROM_QEMU'], '-accel',
           'tcg,thread=' + os.environ['OLDNEW_ROM_THREAD']] + args
started = time.monotonic()
timed_out = False
with (evidence / (stem + '.stdout')).open('wb') as out, \
     (evidence / (stem + '.stderr')).open('wb') as err:
    try:
        completed = subprocess.run(command, stdin=subprocess.DEVNULL,
                                   stdout=out, stderr=err, timeout=32)
        code = completed.returncode
    except subprocess.TimeoutExpired:
        code = 124
        timed_out = True
if console and console.is_file():
    shutil.copyfile(console, evidence / (stem + '.semihost'))
(evidence / (stem + '.json')).write_text(json.dumps({
    'command': command, 'returncode': code, 'timed_out': timed_out,
    'elapsed_seconds': time.monotonic() - started,
    'guest_payload': 'upstream handwritten ARM test ROM',
    'apple_firmware_executed': False}, indent=2) + '\\n')
sys.exit(code)
'''


def digest(path):
    return hashlib.sha256(Path(path).read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def inspect_fixtures(source):
    source = Path(source)
    fixtures = source / 'tests/ipod'
    shared = (fixtures / 'bare-rom.sh').read_text(encoding='utf-8')
    for token in ('--target=armv6k-none-eabi', 'target=native,chardev=sh',
                  'board ARM1176 iPod-Touch', 'board Cortex-A8 ipad1'):
        if token not in shared:
            raise RuntimeError('Pinned bare-ROM harness contract changed: ' + token)
    files = ['bare-rom.sh']
    for case in CASES:
        script = (fixtures / ('tcg-' + case + '-test.sh')).read_text(encoding='utf-8')
        if ('tcg-' + case + '.S') not in script or '. "$ROOT/tests/ipod/bare-rom.sh"' not in script:
            raise RuntimeError('Bare-ROM case does not use its expected upstream fixture: ' + case)
        files.extend(('tcg-' + case + '-test.sh', 'tcg-' + case + '.S'))
    return {'fixture_sha256': {name: digest(fixtures / name) for name in files},
            'cases': CASES, 'board_case_combinations_per_thread_mode': sum(CASES.values()),
            'thread_modes': ['single', 'multi'], 'apple_firmware_executed': False,
            'guest_boot_tested': False, 'ios27_application_tested': False}


def run(command, cwd, env, log, timeout):
    print('+ ' + shlex.join(list(map(str, command))), flush=True)
    started = time.monotonic()
    with Path(log).open('w', encoding='utf-8') as output:
        output.write(shlex.join(list(map(str, command))) + '\n')
        output.flush()
        completed = subprocess.run(list(map(str, command)), cwd=cwd, env=env,
                                   stdout=output, stderr=subprocess.STDOUT, timeout=timeout)
    if completed.returncode:
        tail = Path(log).read_text(encoding='utf-8', errors='replace')[-5000:]
        raise RuntimeError('Command failed (%d): %s\n%s' % (completed.returncode, log, tail))
    return {'elapsed_seconds': time.monotonic() - started, 'log': Path(log).name}


def native(source, work, evidence, report):
    env = dict(os.environ)
    # Use the native macOS SDK. Never inherit a device-build sysroot/target.
    for name in ('SDKROOT', 'CFLAGS', 'CXXFLAGS', 'OBJCFLAGS', 'LDFLAGS',
                 'IPHONEOS_DEPLOYMENT_TARGET', 'MACOSX_DEPLOYMENT_TARGET',
                 'PKG_CONFIG_LIBDIR', 'PKG_CONFIG_PATH'):
        env.pop(name, None)
    # The build workflow may have selected the iPhoneOS SDK. Clear that target
    # above, then explicitly give Meson/clang the macOS SDK used by this native
    # host build; otherwise ld cannot resolve libSystem during its sanity check.
    sdkroot = Path(subprocess.check_output(
        ['xcrun', '--sdk', 'macosx', '--show-sdk-path'], text=True).strip())
    if not (sdkroot / 'usr/lib/libSystem.tbd').is_file():
        raise RuntimeError('xcrun macosx SDK does not contain usr/lib/libSystem.tbd: ' + str(sdkroot))
    env['SDKROOT'] = str(sdkroot)
    report['macos_sdkroot'] = str(sdkroot)
    for package in ('openssl@3', 'coreutils'):
        prefix = subprocess.check_output(['brew', '--prefix', package], text=True).strip()
        if package == 'openssl@3':
            crypto = Path(prefix)
        else:
            env['PATH'] = str(Path(prefix) / 'libexec/gnubin') + os.pathsep + env['PATH']
    if not shutil.which('truncate', path=env['PATH']):
        raise RuntimeError('Upstream bare-rom.sh requires truncate (brew coreutils).')
    from patch_engine import patch_tcti
    report['backend'] = patch_tcti(source, ROOT)
    # This also expands the target helper ABI to x0-x7. Do not test a stale
    # six-register target after patch_tcti has regenerated it.
    from tcti_call_contract import prepare
    report['helper_call'] = prepare(source, work / 'call-contract')
    (source / 'configs/devices/arm-softmmu/tcti-rom.mak').write_text(
        'CONFIG_IPOD_TOUCH_2G=y\nCONFIG_IPAD1=y\n', encoding='utf-8')
    build = work / 'native-build'
    build.mkdir()
    compiler = subprocess.check_output(['xcrun', '--sdk', 'macosx', '-f', 'clang'], text=True).strip()
    cxx = subprocess.check_output(['xcrun', '--sdk', 'macosx', '-f', 'clang++'], text=True).strip()
    args = [source / 'configure', '--target-list=arm-softmmu', '--cpu=aarch64',
            '--cc=' + compiler, '--cxx=' + cxx, '--objcc=' + compiler,
            '--extra-cflags=' + shlex.join(['-O3', '-ferror-limit=0', '-I' + str(crypto / 'include')]),
            '--extra-ldflags=' + shlex.join(['-L' + str(crypto / 'lib'), '-lcrypto']),
            '--enable-tcg', '--enable-pixman', '--without-default-devices',
            '--with-devices-arm=tcti-rom', '--without-default-features',
            '--disable-docs', '--disable-tools', '--disable-guest-agent',
            '--disable-plugins', '--disable-hvf', '--disable-cocoa', '--disable-slirp',
            '--disable-rust', '--enable-fdt=internal', '--audio-drv-list=', '--disable-werror']
    report['configure'] = run(args, build, env, evidence / 'configure.log', 240)
    run(['meson', 'configure', build, '-Doptimization=3', '-Dtcg_interpreter=false',
         '-Dtcg_threaded_interpreter=true'], ROOT, env, evidence / 'meson-configure.log', 120)
    run(['ninja', '-C', build, 'reconfigure'], ROOT, env, evidence / 'reconfigure.log', 120)
    config = (build / 'config-host.h').read_text(encoding='utf-8')
    # Meson's config_host_data emits true boolean options as either an empty
    # #define or an explicit 1, depending on the configured header template.
    if not re.search(r'^#define CONFIG_TCG_THREADED_INTERPRETER(?:\s+1)?$', config, re.M) or \
            re.search(r'^#define CONFIG_(?:TCG_INTERPRETER|HVF)\b', config, re.M):
        raise RuntimeError('Native build must select TCTI exclusively, with HVF disabled.')
    shutil.copyfile(build / 'config-host.h', evidence / 'config-host.h')
    options = json.loads(subprocess.check_output(['meson', 'introspect', '--buildoptions', build], env=env, text=True))
    selected = {item['name']: item['value'] for item in options
                if item['name'] in ('optimization', 'tcg_interpreter', 'tcg_threaded_interpreter', 'hvf')}
    if selected.get('tcg_interpreter') is not False or selected.get('tcg_threaded_interpreter') is not True:
        raise RuntimeError('Meson backend selection is not exclusively TCTI.')
    report['meson_backend'] = selected
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'qemu-system-arm-unsigned'], cwd=build, env=env, text=True)
    gadget_commands = [line for line in commands.splitlines()
                       if 'aarch64-tcti/tcti_' in line and '_gadgets.c' in line]
    if len(gadget_commands) != report['backend']['compiled_units']:
        raise RuntimeError('Native link closure omits generated TCTI gadget units.')
    (evidence / 'compile-closure.txt').write_text(commands, encoding='utf-8')
    report['build'] = run(['ninja', '-C', build, '-j2', 'qemu-system-arm-unsigned'],
                          ROOT, env, evidence / 'build.log', 1080)
    qemu = build / 'qemu-system-arm-unsigned'
    report['qemu_sha256'] = hashlib.sha256(qemu.read_bytes()).hexdigest()
    report['version'] = run([qemu, '--version'], ROOT, env, evidence / 'version.log', 15)
    wrapper = work / 'qemu-rom-wrapper.py'
    wrapper.write_text(WRAPPER, encoding='utf-8')
    wrapper.chmod(0o755)
    results = []
    for mode in ('single', 'multi'):
        for case, boards in CASES.items():
            name = mode + '-' + case
            case_env = dict(env, QEMU=str(wrapper), TIMEOUT='',
                            OLDNEW_ROM_QEMU=str(qemu), OLDNEW_ROM_THREAD=mode,
                            OLDNEW_ROM_EVIDENCE=str(evidence), OLDNEW_ROM_CASE=name)
            log = evidence / (name + '.log')
            try:
                result = run(['bash', source / ('tests/ipod/tcg-' + case + '-test.sh')],
                             source, case_env, log, boards * 40 + 15)
                output = log.read_text(encoding='utf-8')
                runs = list(evidence.glob(name + '-*.json'))
                if 'FAIL' in output or output.count('PASS ') < boards or len(runs) != boards or any(
                        json.loads(path.read_text()).get('returncode') != 0 for path in runs):
                    raise RuntimeError('Incomplete or failing ROM evidence: ' + name)
                results.append(dict(case=case, thread=mode, passed=True, boards=boards, **result))
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                results.append(dict(case=case, thread=mode, passed=False, error=str(error)))
    report['handwritten_guest_rom_executed'] = True
    report['rom_results'] = results
    report['native_guest_cpu_integration_passed'] = all(item['passed'] for item in results)
    if not report['native_guest_cpu_integration_passed']:
        raise RuntimeError('One or more upstream bare-ROM CPU cases failed; see all case logs.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path,
                        default=Path('D:/OldNewiOS/outputs/firmware-research/tcti-cpu-integration'))
    parser.add_argument('--inspect-source', type=Path, help='read-only fixture audit on Windows/macOS; no execution')
    args = parser.parse_args()
    if platform.system() not in ('Darwin', 'Windows'):
        raise SystemExit('Only Xcode macOS native checks and Windows source inspection are in scope.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence = work / 'evidence'
    evidence.mkdir(exist_ok=True)
    report = dict(native_guest_cpu_integration_passed=False, guest_boot_tested=False,
                  ios27_application_tested=False, apple_firmware_executed=False, ipa_built=False)
    try:
        lock = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))
        if args.inspect_source:
            report.update(inspect_fixtures(args.inspect_source))
            report['source_only'] = True
            return
        if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
            raise RuntimeError('Native integration requires an Apple arm64 Xcode 27 host.')
        xcode = subprocess.check_output(['xcodebuild', '-version'], text=True).strip()
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'], text=True).strip()
        if not xcode.startswith('Xcode 27.') or not sdk.startswith('27.'):
            raise RuntimeError('Xcode 27 and iPhoneOS 27 SDK are required.')
        report.update(xcode=xcode, iphoneos_sdk=sdk, qemu_commit=lock['qemu']['commit'])
        vendor = ROOT / 'firmware/engine/tcti/aarch64-tcti'
        for name, expected in lock['tcti']['files_sha256'].items():
            if digest(vendor / name) != expected:
                raise RuntimeError('TCTI vendor SHA256 mismatch: ' + name)
        source = Path(tempfile.mkdtemp(prefix='qemu-', dir=work))
        run(['git', 'init', source], ROOT, os.environ, evidence / 'git-init.log', 15)
        run(['git', '-C', source, 'fetch', '--depth=1', lock['qemu']['repository'], lock['qemu']['commit']],
            ROOT, os.environ, evidence / 'git-fetch.log', 180)
        run(['git', '-C', source, 'checkout', '--detach', 'FETCH_HEAD'],
            ROOT, os.environ, evidence / 'git-checkout.log', 45)
        if subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip() != lock['qemu']['commit']:
            raise RuntimeError('Downloaded QEMU commit differs from the reviewed pin.')
        report.update(inspect_fixtures(source))
        native(source, work, evidence, report)
    except BaseException as error:
        report['failure'] = str(error)
        raise
    finally:
        (evidence / 'integration.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
