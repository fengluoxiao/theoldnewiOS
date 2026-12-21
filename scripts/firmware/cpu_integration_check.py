#!/usr/bin/env python3
"""Run handwritten ARM ROMs on native macOS TCI and/or TCTI QEMU builds.

No Apple firmware, preparation utilities, guest applications or IPA are used.
This proves CPU/machine integration only, never iOS boot or iOS 27 rendering.
Windows --inspect-source checks only the fixture/source contract.
"""
import argparse
import hashlib
import importlib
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
RUNTIME_ENVIRONMENT = {'IT_LCD_READY': '1', 'IT_TVOUT_READY': '1'}
WRAPPER = '''#!/usr/bin/env python3
import hashlib, json, os, pathlib, shutil, subprocess, sys, time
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
contract_args = list(args)
machine_options = []
for option in args[machine_arg].split(','):
    key, sep, value = option.partition('=')
    if sep and key in ('bootrom', 'nor'):
        value = 'sha256:' + hashlib.sha256(pathlib.Path(value).read_bytes()).hexdigest()
    elif sep and key == 'nand':
        directory = pathlib.Path(value)
        if any(directory.iterdir()):
            raise RuntimeError('Bare-ROM NAND fixture must begin empty')
        value = 'empty-directory'
    machine_options.append(key + sep + value)
contract_args[machine_arg] = ','.join(machine_options)
stem = os.environ['OLDNEW_ROM_CASE'] + '-' + machine
console = None
for index, value in enumerate(args[:-1]):
    if value == '-chardev' and args[index + 1].startswith('file,id=sh,path='):
        console = pathlib.Path(args[index + 1].split('path=', 1)[1])
        contract_args[index + 1] = 'file,id=sh,path=<semihost-console>'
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
    'backend': os.environ['OLDNEW_ROM_BACKEND'],
    'thread': os.environ['OLDNEW_ROM_THREAD'],
    'machine': machine,
    'input_args': contract_args,
    'semihost_hex': console.read_bytes().hex() if console and console.is_file() else None,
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


def expected_verdict(source, case):
    script = (Path(source) / ('tests/ipod/tcg-' + case + '-test.sh')).read_text(encoding='utf-8')
    match = re.search(r'^CHECKS="([^"]+)"', script, re.M)
    if not match:
        raise RuntimeError('Missing upstream verdict specification: ' + case)
    letters = ''.join(line.split()[0] for line in match.group(1).splitlines() if line.strip())
    if not re.fullmatch('[a-z]+', letters):
        raise RuntimeError('Unexpected upstream check letters: ' + case)
    return (letters + 'E').encode()


def collect_case_evidence(source, evidence, name, case, boards, backend, mode):
    """Keep the guest's actual verdict, including failures and missing output."""
    expected = expected_verdict(source, case)
    paths = sorted(evidence.glob(name + '-*.json'))
    records = []
    for path in paths:
        record = json.loads(path.read_text(encoding='utf-8'))
        console = path.with_suffix('.semihost')
        stream = console.read_bytes() if console.is_file() else None
        expected_machine = record.get('machine') in ('iPod-Touch', 'ipad1')
        if record.get('machine') == 'iPod-Touch' and case not in ('psr', 'asid'):
            expected_machine = False
        verdict_matches = stream is not None and stream.rstrip(b'\r\n') == expected
        record.update(semihost_hex=stream.hex() if stream is not None else None,
                      semihost_sha256=hashlib.sha256(stream).hexdigest() if stream is not None else None,
                      expected_semihost_hex=expected.hex(),
                      verdict_matches=verdict_matches, evidence=path.name)
        record['passed'] = (record.get('returncode') == 0 and not record.get('timed_out') and
                            verdict_matches and expected_machine and
                            isinstance(record.get('input_args'), list) and bool(record['input_args']) and
                            record.get('backend') == backend and record.get('thread') == mode)
        path.write_text(json.dumps(record, indent=2) + '\n', encoding='utf-8')
        records.append(record)
    machine_set = {r.get('machine') for r in records}
    expected_machines = {'iPod-Touch', 'ipad1'} if boards == 2 else {'ipad1'}
    complete = len(records) == boards and machine_set == expected_machines
    return records, complete and all(item['passed'] for item in records)


def validate_backend(config, selected, commands, backend, backend_report):
    defined = lambda name: bool(re.search(
        r'^#define ' + name + r'(?:[ \t]+1)?[ \t]*$', config, re.M))
    wanted = 'CONFIG_TCG_THREADED_INTERPRETER' if backend == 'tcti' else 'CONFIG_TCG_INTERPRETER'
    other = 'CONFIG_TCG_INTERPRETER' if backend == 'tcti' else 'CONFIG_TCG_THREADED_INTERPRETER'
    if not defined(wanted) or defined(other) or defined('CONFIG_HVF'):
        raise RuntimeError('Native build must select ' + backend.upper() + ' exclusively, with HVF disabled.')
    if selected.get('tcg_interpreter') != (backend == 'tci') or \
            selected.get('tcg_threaded_interpreter', False) != (backend == 'tcti') or \
            selected.get('hvf') not in (False, 'disabled'):
        raise RuntimeError('Meson backend selection differs from ' + backend.upper() + '.')
    gadget_commands = [line for line in commands.splitlines()
                       if 'aarch64-tcti/tcti_' in line and '_gadgets.c' in line]
    tci_commands = [line for line in commands.splitlines() if 'tcg/tci.c' in line]
    if backend == 'tcti':
        if len(gadget_commands) != backend_report['compiled_units'] or tci_commands:
            raise RuntimeError('Native TCTI compile closure is incomplete or also contains TCI.')
    elif gadget_commands or len(tci_commands) != 1:
        raise RuntimeError('Native TCI compile closure must contain one tci.c and no TCTI gadgets.')
    return {'tcti_gadget_units': len(gadget_commands), 'tci_interpreter_units': len(tci_commands)}


def native(source, work, evidence, report, backend='tcti', extended=False):
    env = dict(os.environ)
    # Never inherit experimental feature switches, trace options or guest
    # configuration from a previous runner job. Keep the same documented
    # hardware compatibility inputs on both backends; layout stays each
    # production backend's default (TCI's patch forces adjacent metadata).
    for name in tuple(env):
        if name.startswith(('IT_', 'LT_')):
            env.pop(name)
    env.update(RUNTIME_ENVIRONMENT)
    report['runtime_environment'] = dict(RUNTIME_ENVIRONMENT)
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
    if backend == 'tcti':
        from patch_engine import patch_tcti
        report['backend'] = patch_tcti(source, ROOT)
        # This also expands the target helper ABI to x0-x7. Do not test a stale
        # six-register target after patch_tcti has regenerated it.
        from tcti_call_contract import prepare
        report['helper_call'] = prepare(source, work / 'call-contract')
    else:
        from patch_engine import patch_interpreter
        ffi = Path(subprocess.check_output(['brew', '--prefix', 'libffi'], text=True).strip())
        env['PKG_CONFIG_PATH'] = str(ffi / 'lib/pkgconfig')
        patch_interpreter(source)
        if (source / 'tcg/aarch64-tcti').exists():
            raise RuntimeError('Pristine TCI source must not contain a TCTI-mutated target.')
        report['backend'] = {'name': 'tci', 'production_patch': 'patch_interpreter',
                             'patched_tcg_sha256': digest(source / 'tcg/tcg.c'),
                             'patched_tci_sha256': digest(source / 'tcg/tci.c')}
    report['backend_name'] = backend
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
    if backend == 'tci':
        args.append('--enable-tcg-interpreter')
    report['configure'] = run(args, build, env, evidence / 'configure.log', 240)
    meson_args = ['meson', 'configure', build, '-Doptimization=3']
    if backend == 'tcti':
        meson_args.extend(['-Dtcg_interpreter=false', '-Dtcg_threaded_interpreter=true'])
    run(meson_args, ROOT, env, evidence / 'meson-configure.log', 120)
    run(['ninja', '-C', build, 'reconfigure'], ROOT, env, evidence / 'reconfigure.log', 120)
    config = (build / 'config-host.h').read_text(encoding='utf-8')
    shutil.copyfile(build / 'config-host.h', evidence / 'config-host.h')
    options = json.loads(subprocess.check_output(['meson', 'introspect', '--buildoptions', build], env=env, text=True))
    selected = {item['name']: item['value'] for item in options
                if item['name'] in ('optimization', 'tcg_interpreter', 'tcg_threaded_interpreter', 'hvf')}
    report['meson_backend'] = selected
    commands = subprocess.check_output(['ninja', '-t', 'commands', 'qemu-system-arm-unsigned'], cwd=build, env=env, text=True)
    report['compile_closure'] = validate_backend(config, selected, commands, backend, report['backend'])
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
    report['rom_execution_attempted'] = True
    for mode in ('single', 'multi'):
        for case, boards in CASES.items():
            name = mode + '-' + case
            case_env = dict(env, QEMU=str(wrapper), TIMEOUT='',
                            OLDNEW_ROM_QEMU=str(qemu), OLDNEW_ROM_THREAD=mode,
                            OLDNEW_ROM_EVIDENCE=str(evidence), OLDNEW_ROM_CASE=name,
                            OLDNEW_ROM_BACKEND=backend)
            log = evidence / (name + '.log')
            result = {}
            failure = None
            try:
                result = run(['bash', source / ('tests/ipod/tcg-' + case + '-test.sh')],
                             source, case_env, log, boards * 40 + 15)
                output = log.read_text(encoding='utf-8')
                if 'FAIL' in output or output.count('PASS ') < boards:
                    raise RuntimeError('Incomplete or failing ROM evidence: ' + name)
            except (RuntimeError, subprocess.TimeoutExpired) as error:
                failure = str(error)
            records, verdicts_passed = collect_case_evidence(source, evidence, name, case, boards, backend, mode)
            item = dict(case=case, thread=mode, passed=failure is None and verdicts_passed,
                        boards=boards, runs=records, **result)
            if failure is not None:
                item['error'] = failure
            elif not verdicts_passed:
                item['error'] = 'Actual semihosting verdict differs from the pinned fixture specification.'
            results.append(item)
    report['handwritten_guest_rom_executed'] = any(
        run_record.get('semihost_hex') for item in results for run_record in item['runs'])
    report['rom_results'] = results
    report['native_guest_cpu_integration_passed'] = all(item['passed'] for item in results)
    if extended:
        try:
            suite = importlib.import_module('backend_fixtures')
            report['extended_fixtures'] = suite.run_suite(qemu, source, ROOT, evidence, env, backend)
            report['handwritten_guest_rom_executed'] |= (
                report['extended_fixtures'].get('guest_code_executed') is True)
            report['native_guest_cpu_integration_passed'] &= report['extended_fixtures'].get('passed') is True
        except Exception as error:
            report['extended_fixtures'] = {'passed': False, 'failure': str(error)}
            report['native_guest_cpu_integration_passed'] = False
    if not report['native_guest_cpu_integration_passed']:
        raise RuntimeError('One or more handwritten ROM checks failed; see upstream and extended case logs.')


def compare_backends(backends, extended=False):
    """Compare actual guest outputs and inputs, never process success alone."""
    left, right = backends['tci'], backends['tcti']
    comparison = {'schema': 1, 'backends': ['tci', 'tcti'], 'passed': False,
                  'guest_boot_tested': False, 'ios27_application_tested': False}
    comparison['fixture_hashes_match'] = (bool(left.get('fixture_sha256')) and
        left.get('fixture_sha256') == right.get('fixture_sha256'))
    comparison['runtime_environment_matches'] = (left.get('runtime_environment') == RUNTIME_ENVIRONMENT and
        right.get('runtime_environment') == RUNTIME_ENVIRONMENT)
    def upstream_records(report):
        values = {}
        for case in report.get('rom_results', []):
            for run_record in case.get('runs', []):
                key = '/'.join((case['case'], case['thread'], run_record['machine']))
                if key in values:
                    raise RuntimeError('Duplicated backend evidence key: ' + key)
                values[key] = run_record
        return values
    lhs, rhs = upstream_records(left), upstream_records(right)
    expected_count = sum(CASES.values()) * 2
    keys = sorted(set(lhs) | set(rhs))
    comparison['expected_board_thread_cases'] = expected_count
    comparison['collected_board_thread_cases'] = {'tci': len(lhs), 'tcti': len(rhs)}
    comparison['missing_tci_cases'] = sorted(set(rhs) - set(lhs))
    comparison['missing_tcti_cases'] = sorted(set(lhs) - set(rhs))
    comparison['verdict_differences'] = [key for key in keys if key not in lhs or key not in rhs or
        not isinstance(lhs[key].get('semihost_hex'), str) or not lhs[key]['semihost_hex'] or
        not isinstance(rhs[key].get('semihost_hex'), str) or not rhs[key]['semihost_hex'] or
        lhs[key]['semihost_hex'] != rhs[key]['semihost_hex']]
    comparison['input_differences'] = [key for key in keys if key not in lhs or key not in rhs or
        not isinstance(lhs[key].get('input_args'), list) or not lhs[key]['input_args'] or
        not isinstance(rhs[key].get('input_args'), list) or not rhs[key]['input_args'] or
        lhs[key]['input_args'] != rhs[key]['input_args']]
    comparison['semihost_verdicts_match'] = (len(lhs) == expected_count and len(rhs) == expected_count and
        not comparison['verdict_differences'])
    comparison['runtime_inputs_match'] = (len(lhs) == expected_count and len(rhs) == expected_count and
        not comparison['input_differences'])
    comparison['passed'] = (left.get('native_guest_cpu_integration_passed') is True and
        right.get('native_guest_cpu_integration_passed') is True and
        comparison['fixture_hashes_match'] and comparison['semihost_verdicts_match'] and
        comparison['runtime_inputs_match'] and comparison['runtime_environment_matches'])
    if extended:
        a, b = left.get('extended_fixtures', {}), right.get('extended_fixtures', {})
        checks = {name + '_match': bool(a.get(name)) and a.get(name) == b.get(name)
                  for name in ('fixture_sha256', 'verdict_streams', 'input_contracts')}
        checks['passed'] = a.get('passed') is True and b.get('passed') is True and all(checks.values())
        comparison['extended'] = checks
        comparison['passed'] &= checks['passed']
    return comparison


def checkout_source(lock, work, evidence):
    source = Path(tempfile.mkdtemp(prefix='qemu-', dir=work))
    run(['git', 'init', source], ROOT, os.environ, evidence / 'git-init.log', 15)
    run(['git', '-C', source, 'fetch', '--depth=1', lock['qemu']['repository'], lock['qemu']['commit']],
        ROOT, os.environ, evidence / 'git-fetch.log', 180)
    run(['git', '-C', source, 'checkout', '--detach', 'FETCH_HEAD'],
        ROOT, os.environ, evidence / 'git-checkout.log', 45)
    check_pristine(source, lock['qemu']['commit'])
    return source


def check_pristine(source, commit):
    actual = subprocess.check_output(['git', '-C', source, 'rev-parse', 'HEAD'], text=True).strip()
    dirty = subprocess.check_output(['git', '-C', source, 'status', '--porcelain',
                                     '--untracked-files=all'], text=True).strip()
    if actual != commit or dirty:
        raise RuntimeError('Backend source must be pristine at the identical reviewed QEMU pin.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--work', type=Path,
                        default=Path('D:/OldNewiOS/outputs/firmware-research/tcti-cpu-integration'))
    parser.add_argument('--inspect-source', type=Path, help='read-only fixture audit on Windows/macOS; no execution')
    parser.add_argument('--backend', choices=('tci', 'tcti', 'both'), default='tcti',
                        help='production CPU backend(s); both uses separate pristine sources')
    parser.add_argument('--extended', action='store_true',
                        help='also run the optional authored CPU/display fixture suite')
    args = parser.parse_args()
    if platform.system() not in ('Darwin', 'Windows'):
        raise SystemExit('Only Xcode macOS native checks and Windows source inspection are in scope.')
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    evidence = work / 'evidence'
    evidence.mkdir(exist_ok=True)
    report = dict(native_guest_cpu_integration_passed=False, guest_boot_tested=False,
                  ios27_application_tested=False, apple_firmware_executed=False, ipa_built=False,
                  requested_backend=args.backend, extended_requested=args.extended,
                  handwritten_guest_rom_executed=False, rom_execution_attempted=False)
    try:
        lock = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))
        if args.inspect_source:
            report.update(inspect_fixtures(args.inspect_source))
            if args.extended:
                suite = importlib.import_module('backend_fixtures')
                report['extended_fixtures'] = suite.inspect_fixtures(ROOT)
            report['source_only'] = True
            return
        if platform.system() != 'Darwin' or platform.machine().lower() not in ('arm64', 'aarch64'):
            raise RuntimeError('Native integration requires an Apple arm64 Xcode 27 host.')
        xcode = subprocess.check_output(['xcodebuild', '-version'], text=True).strip()
        sdk = subprocess.check_output(['xcrun', '--sdk', 'iphoneos', '--show-sdk-version'], text=True).strip()
        if not xcode.startswith('Xcode 27.') or not sdk.startswith('27.'):
            raise RuntimeError('Xcode 27 and iPhoneOS 27 SDK are required.')
        report.update(xcode=xcode, iphoneos_sdk=sdk, qemu_commit=lock['qemu']['commit'])
        if args.backend in ('tcti', 'both'):
            vendor = ROOT / 'firmware/engine/tcti/aarch64-tcti'
            for name, expected in lock['tcti']['files_sha256'].items():
                if digest(vendor / name) != expected:
                    raise RuntimeError('TCTI vendor SHA256 mismatch: ' + name)
        source = checkout_source(lock, work, evidence)
        report.update(inspect_fixtures(source))
        if args.backend != 'both':
            native(source, work, evidence, report, args.backend, args.extended)
        else:
            # Neither backend ever sees files modified by the other. Share only
            # immutable Git objects with the pristine fetched baseline.
            report['backends'] = {}
            for backend in ('tci', 'tcti'):
                backend_work = work / backend
                backend_work.mkdir()
                backend_evidence = evidence / backend
                backend_evidence.mkdir()
                item = dict(qemu_commit=lock['qemu']['commit'], backend_name=backend,
                            native_guest_cpu_integration_passed=False, guest_boot_tested=False,
                            ios27_application_tested=False, apple_firmware_executed=False, ipa_built=False,
                            handwritten_guest_rom_executed=False, rom_execution_attempted=False)
                report['backends'][backend] = item
                try:
                    backend_source = backend_work / 'source'
                    run(['git', 'clone', '--shared', '--no-checkout', source, backend_source],
                        ROOT, os.environ, backend_evidence / 'git-clone.log', 45)
                    run(['git', '-C', backend_source, 'checkout', '--detach', lock['qemu']['commit']],
                        ROOT, os.environ, backend_evidence / 'git-checkout.log', 45)
                    check_pristine(backend_source, lock['qemu']['commit'])
                    item.update(inspect_fixtures(backend_source))
                    native(backend_source, backend_work, backend_evidence, item, backend, args.extended)
                except Exception as error:
                    item['failure'] = str(error)
                    print(backend.upper() + ' failed; retaining evidence and continuing the other backend.', flush=True)
                finally:
                    (backend_evidence / 'integration.json').write_text(
                        json.dumps(item, indent=2) + '\n', encoding='utf-8')
            report['backend_comparison'] = compare_backends(report['backends'], args.extended)
            report['native_guest_cpu_integration_passed'] = report['backend_comparison']['passed']
            report['handwritten_guest_rom_executed'] = any(
                item.get('handwritten_guest_rom_executed') for item in report['backends'].values())
            report['rom_execution_attempted'] = any(
                item.get('rom_execution_attempted') for item in report['backends'].values())
            if not report['native_guest_cpu_integration_passed']:
                raise RuntimeError('TCI/TCTI parity or execution checks failed; both backend reports retained.')
    except BaseException as error:
        report['failure'] = str(error)
        raise
    finally:
        (evidence / 'integration.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')


if __name__ == '__main__':
    main()
