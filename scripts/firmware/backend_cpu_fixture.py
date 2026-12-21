"""Authored ARMv6k CPU fixture for native interpreter comparison; no firmware."""
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile
import time

FIXTURE = 'tests/firmware-backend-cpu.S'
# a-y: integer, flags, memory and interworking; three z checks: VFPv2.
EXPECTED_STREAM = b'abcdefghijklmnopqrstuvwxyzzzE'
BOARDS = (('ARM1176', 'iPod-Touch', '0x08000000', 131072),
          ('Cortex-A8', 'ipad1', '0x40000000', 65536))
THREADS = ('single', 'multi')
TIMEOUT = 30


def _digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _compile(qemu, source, fixture, ram, size, destination, env):
    # Reuse the reviewed upstream assembler/ELF-relocation packer. All paths
    # are arguments, not shell source, including checkout paths with spaces.
    script = ('set -euo pipefail; ROOT="$1"; SRC="$2"; '
              'source "$ROOT/tests/ipod/bare-rom.sh"; image "$3" "$4" "$5"')
    with destination.with_suffix('.compile.stdout').open('wb') as out, \
            destination.with_suffix('.compile.stderr').open('wb') as err:
        result = subprocess.run(['bash', '-c', script, 'cpu-edge-rom', str(source),
                                 str(fixture), ram, str(size), str(destination)],
                                env=dict(env, QEMU=str(qemu)), stdout=out, stderr=err,
                                timeout=20)
    if result.returncode:
        raise RuntimeError('Authored CPU ROM compilation failed: ' +
            destination.with_suffix('.compile.stderr').read_text(errors='replace')[-2000:])
    if not destination.is_file() or destination.stat().st_size != size:
        raise RuntimeError('Authored CPU ROM has unexpected size')
    return _digest(destination)


def run_cpu_suite(qemu, source, root, evidence, env, backend):
    qemu, source, root, evidence = map(Path, (qemu, source, root, evidence))
    fixture = root / FIXTURE
    report = {'schema': 1, 'backend': backend, 'passed': False,
              'guest_code_executed': False, 'guest_boot_tested': False,
              'apple_firmware_executed': False, 'ios27_application_tested': False,
              'fixture_sha256': {FIXTURE: hashlib.sha256(
                  fixture.read_bytes().replace(b'\r\n', b'\n')).hexdigest()},
              'verdict_streams': {}, 'input_contracts': {}, 'cpu_results': {}}
    work = Path(tempfile.mkdtemp(prefix='backend-cpu-', dir=str(evidence)))
    report['evidence_directory'] = work.name
    for board, machine, ram, size in BOARDS:
        board_dir = work / board
        board_dir.mkdir()
        rom = board_dir / 'cpu.rom'
        try:
            rom_hash = _compile(qemu, source, fixture, ram, size, rom, env)
        except Exception as error:
            report['cpu_results'][board + '/compile'] = {
                'passed': False, 'error': type(error).__name__ + ': ' + str(error)}
            continue
        for mode in THREADS:
            key = 'cpu-edge/' + mode + '/' + machine
            case_dir = board_dir / mode
            case_dir.mkdir()
            console = case_dir / 'semihost.out'
            model = machine + ',bootrom=' + str(rom)
            normalized_model = machine + ',bootrom=sha256:' + rom_hash
            if machine == 'iPod-Touch':
                nor, nand = case_dir / 'nor.bin', case_dir / 'nand'
                nor.write_bytes(bytes(1048576))
                nand.mkdir()
                model += ',nor=' + str(nor) + ',nand=' + str(nand) + ',amc-mode=handshake'
                normalized_model += ',nor=zero-1048576,nand=empty-directory,amc-mode=handshake'
            command = [str(qemu), '-accel', 'tcg,thread=' + mode, '-M', model,
                       '-display', 'none', '-monitor', 'none', '-serial', 'none',
                       '-nic', 'none', '-audio', 'driver=none',
                       '-semihosting-config', 'enable=on,target=native,chardev=sh',
                       '-chardev', 'file,id=sh,path=' + str(console)]
            report['input_contracts'][key] = {
                'fixture': FIXTURE, 'rom_sha256': rom_hash,
                'model': normalized_model, 'thread': mode,
                'expected_semihost_hex': EXPECTED_STREAM.hex(),
                'display': 'none', 'semihosting': 'native-file',
                'timeout_seconds': TIMEOUT}
            item = {'command': command, 'passed': False, 'timed_out': False}
            began = time.monotonic()
            try:
                with (case_dir / 'stdout').open('wb') as out, \
                        (case_dir / 'stderr').open('wb') as err:
                    result = subprocess.run(command, env=dict(env), stdin=subprocess.DEVNULL,
                                            stdout=out, stderr=err, timeout=TIMEOUT)
                    item['returncode'] = result.returncode
            except subprocess.TimeoutExpired:
                item.update(timed_out=True, error='Authored CPU ROM execution timed out')
            except Exception as error:
                item['error'] = type(error).__name__ + ': ' + str(error)
            stream = console.read_bytes() if console.is_file() else b''
            item.update(semihost_hex=stream.hex(), semihost_sha256=hashlib.sha256(stream).hexdigest(),
                        verdict_matches=stream == EXPECTED_STREAM,
                        elapsed_seconds=time.monotonic() - began)
            item['passed'] = (item.get('returncode') == 0 and not item['timed_out'] and
                              item['verdict_matches'])
            report['guest_code_executed'] |= bool(stream)
            report['verdict_streams'][key] = stream.hex()
            report['cpu_results'][key] = item
            (case_dir / 'result.json').write_text(json.dumps(item, indent=2) + '\n', encoding='utf-8')
    expected_cases = len(BOARDS) * len(THREADS)
    report['passed'] = (len(report['cpu_results']) == expected_cases and
                        len(report['input_contracts']) == expected_cases and
                        all(item['passed'] for item in report['cpu_results'].values()))
    (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    return report
