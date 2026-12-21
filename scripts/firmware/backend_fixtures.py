"""Standalone ARMv6 LCD scanout fixture; no Apple firmware or iOS UI bridge."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import socket
import subprocess
import tempfile
import time

FIXTURE = 'tests/firmware-backend-display.S'
CPU_FIXTURE = 'tests/firmware-backend-cpu.S'
EXPECTED_STREAM = b'ABCDEFGZ'
MODES = ('single', 'multi')
TIMEOUT = 30
STAGES = ((b'A', (0, 255, 0)), (b'B', (0, 0, 255)), (b'C', (255, 0, 0)),
          (b'D', (255, 255, 0)), (b'E', (0, 255, 255)),
          (b'F', (255, 0, 255)), (b'G', (255, 255, 255)))


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()


def inspect_fixtures(root: Path) -> dict:
    return {
        'schema': 1, 'fixture_sha256': {name: _sha(Path(root) / name)
                                     for name in (FIXTURE, CPU_FIXTURE)},
        'source_only': True, 'guest_code_executed': False,
        'guest_boot_tested': False, 'apple_firmware_executed': False,
        'ios27_application_tested': False, 'ios_display_bridge_tested': False,
        'input_contracts': {'display': {
            'fixture': FIXTURE, 'boards': ['iPod-Touch'], 'threads': list(MODES),
            'stage_markers': list(EXPECTED_STREAM.decode()),
            'expected_semihost_hex': EXPECTED_STREAM.hex(),
            'pixel_stages': {m.decode(): list(c) for m, c in STAGES},
            'framebuffer_addresses': ['0x08010000', '0x08110000'],
            'guest_writes_lcd_mmio': True, 'guest_writes_framebuffer': True,
            'stage_barrier': 'two guest-polled virtual vblanks then SYS_READC host acknowledgement',
            'same_buffer_dirty_stages': ['B', 'D', 'F'],
            'new_base_commit_stages': ['C', 'E', 'G'],
            'machine_amc_mode': 'handshake', 'display_frontend': 'none',
            'qmp_screendump_format': 'ppm', 'timeout_seconds': TIMEOUT,
            'scope': 'guest CPU stores -> LCD MMIO/latched scanout -> QMP display surface',
        }},
    }


def _remaining(deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('Display fixture exceeded its total deadline')
    return remaining


def _connect(path, proc, deadline):
    while True:
        if proc.poll() is not None:
            raise RuntimeError('QEMU exited before socket connection: ' + str(proc.returncode))
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        sock.settimeout(min(2, _remaining(deadline)))
        try:
            sock.connect(str(path))
            return sock
        except (FileNotFoundError, ConnectionRefusedError):
            sock.close()
            time.sleep(min(.02, _remaining(deadline)))
        except BaseException:
            sock.close()
            raise


class _QMP:
    def __init__(self, sock, deadline):
        self.sock, self.deadline, self.buffer, self.sequence = sock, deadline, b'', 0
        if 'QMP' not in self._read():
            raise RuntimeError('QMP greeting missing')
        self.cmd('qmp_capabilities')

    def _read(self):
        while b'\n' not in self.buffer:
            self.sock.settimeout(min(5, _remaining(self.deadline)))
            data = self.sock.recv(65536)
            if not data:
                raise EOFError('QMP connection closed')
            self.buffer += data
            if len(self.buffer) > 1048576:
                raise RuntimeError('QMP response exceeded 1 MiB')
        line, self.buffer = self.buffer.split(b'\n', 1)
        return json.loads(line)

    def cmd(self, name, args=None):
        self.sequence += 1
        command = {'execute': name, 'id': self.sequence}
        if args is not None:
            command['arguments'] = args
        self.sock.settimeout(min(5, _remaining(self.deadline)))
        self.sock.sendall((json.dumps(command) + '\n').encode())
        while True:
            response = self._read()
            if response.get('id') != self.sequence:
                continue
            if 'error' in response:
                raise RuntimeError('QMP ' + name + ': ' + json.dumps(response['error']))
            if 'return' in response:
                return response['return']


def _compile(qemu, source, root, work, env):
    # Use the exact pinned upstream relocation packer. Paths are positional
    # arguments, never interpolated into shell source. Its QEMU guard refers
    # to the already-built native binary supplied by the parent harness.
    src, rom = root / FIXTURE, work / 'display.rom'
    shell = source / 'tests/ipod/bare-rom.sh'
    if not shell.is_file():
        raise FileNotFoundError('Pinned bare-ROM packer missing: ' + str(shell))
    script = ('set -euo pipefail; ROOT="$1"; SRC="$2"; '
              'source "$ROOT/tests/ipod/bare-rom.sh"; image 0x08000000 131072 "$3"')
    with (work / 'compile.stdout').open('wb') as out, (work / 'compile.stderr').open('wb') as err:
        result = subprocess.run(['bash', '-c', script, 'display-rom', str(source), str(src), str(rom)],
                                env=dict(env, QEMU=str(qemu)), stdout=out, stderr=err, timeout=15)
    if result.returncode:
        raise RuntimeError('Display ROM compilation failed: ' +
                           (work / 'compile.stderr').read_text(errors='replace')[-2000:])
    if not rom.is_file() or rom.stat().st_size != 131072:
        raise RuntimeError('Display ROM does not match the 128 KiB bootrom contract')
    return rom


def _ppm(path, expected):
    data = path.read_bytes()
    position, fields = 0, []
    while len(fields) < 4:
        while position < len(data):
            if data[position] in b' \r\n\t':
                position += 1
            elif data[position] == ord('#'):
                end = data.find(b'\n', position)
                if end < 0:
                    raise RuntimeError('Unterminated PPM comment')
                position = end + 1
            else:
                break
        end = position
        while end < len(data) and data[end] not in b' \r\n\t#':
            end += 1
        if end == position:
            raise RuntimeError('Incomplete PPM header')
        fields.append(data[position:end])
        position = end
    if fields[0] != b'P6':
        raise RuntimeError('Screendump is not binary PPM')
    width, height, maximum = map(int, fields[1:])
    # The binary payload begins after exactly the maxval separator. Skipping
    # arbitrary whitespace here would eat legitimate 0x09/0x0a/0x20 pixels.
    if position >= len(data) or data[position] not in b' \r\n\t':
        raise RuntimeError('PPM maxval separator missing')
    position += 2 if data[position:position + 2] == b'\r\n' else 1
    pixels = data[position:]
    if (width, height, maximum) != (320, 480, 255) or len(pixels) != width * height * 3:
        raise RuntimeError('Unexpected PPM geometry or payload length')
    matching = sum(pixels[i:i + 3] == bytes(expected) for i in range(0, len(pixels), 3))
    ratio = matching / (width * height)
    return {'width': width, 'height': height, 'expected_rgb': list(expected),
            'matching_pixels': matching, 'pixel_ratio': ratio,
            'passed': matching == width * height,
            'sha256': hashlib.sha256(data).hexdigest(), 'file': path.name}


def _marker(console, expected, stream, deadline):
    console.settimeout(min(10, _remaining(deadline)))
    marker = console.recv(1)
    if not marker:
        raise EOFError('Semihost console closed before ' + expected.decode())
    stream.extend(marker)
    if marker != expected:
        raise RuntimeError('Expected semihost marker ' + repr(expected) + ', received ' + repr(marker))


def _run_display_mode(mode, qemu, source, root, work, env, rom):
    """Run one stage-barrier case; mode is the only backend scheduling input."""
    key = f'display/{mode}/iPod-Touch'
    case_dir = work / mode
    case_dir.mkdir(parents=True, exist_ok=True)
    stream = bytearray()
    result = {'key': key, 'mode': mode, 'verdict_stream': '', 'display_results': {},
              'passed': False, 'forced_kill': False}
    proc = qmp = qmp_socket = console = None
    deadline = time.monotonic() + TIMEOUT
    try:
        nand = case_dir / 'nand'
        nand.mkdir()
        (case_dir / 'nor.bin').write_bytes(bytes(1048576))
        with tempfile.TemporaryDirectory(prefix='onfw-display-', dir='/tmp') as sockets:
            qmp_path, console_path = Path(sockets) / 'qmp', Path(sockets) / 'sh'
            command = [str(qemu), '-S', '-accel', f'tcg,thread={mode}', '-M',
                       f'iPod-Touch,bootrom={rom},nor={case_dir / "nor.bin"},nand={nand},amc-mode=handshake',
                       '-display', 'none', '-monitor', 'none', '-serial', 'none', '-nic', 'none',
                       '-audio', 'driver=none', '-qmp', f'unix:{qmp_path},server=on,wait=off',
                       '-semihosting-config', 'enable=on,target=native,chardev=sh',
                       '-chardev', f'socket,id=sh,path={console_path},server=on,wait=on']
            result['command'] = command
            with (case_dir / 'qemu.stdout').open('wb') as out, (case_dir / 'qemu.stderr').open('wb') as err:
                proc = subprocess.Popen(command, env=dict(env), stdin=subprocess.DEVNULL, stdout=out, stderr=err)
                console = _connect(console_path, proc, deadline)
                qmp_socket = _connect(qmp_path, proc, deadline)
                qmp = _QMP(qmp_socket, deadline)
                qmp.cmd('cont')
                for marker, color in STAGES:
                    _marker(console, marker, stream, deadline)
                    dump = case_dir / (marker.decode() + '.ppm')
                    qmp.cmd('screendump', {'filename': str(dump), 'format': 'ppm'})
                    result['display_results'][marker.decode()] = _ppm(dump, color)
                    console.settimeout(min(2, _remaining(deadline)))
                    console.sendall(marker.lower())
                _marker(console, b'Z', stream, deadline)
                result['verdict_stream'] = bytes(stream).hex()
                result['passed'] = (bytes(stream) == EXPECTED_STREAM and
                    len(result['display_results']) == len(STAGES) and
                    all(item['passed'] for item in result['display_results'].values()))
    except Exception as error:
        result['error'] = type(error).__name__ + ': ' + str(error)
        result['passed'] = False
    finally:
        result['verdict_stream'] = bytes(stream).hex()
        if qmp is not None:
            try:
                qmp.deadline = time.monotonic() + 2
                qmp.cmd('quit')
            except Exception as error:
                result['cleanup_error'] = type(error).__name__ + ': ' + str(error)
        for connection in (console, qmp_socket):
            if connection is not None:
                connection.close()
        if proc is not None:
            try:
                proc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                result['forced_kill'] = True
                proc.kill()
                proc.wait(timeout=3)
            result['qemu_returncode'] = proc.returncode
        result['passed'] = (result['passed'] and proc is not None and proc.returncode == 0 and
                            not result['forced_kill'] and 'cleanup_error' not in result)
        (case_dir / 'semihost.out').write_bytes(stream)
        (case_dir / 'result.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
    return result


def run_suite(qemu: Path, source: Path, root: Path, evidence: Path, env: dict, backend: str) -> dict:
    qemu, source, root, evidence = map(Path, (qemu, source, root, evidence))
    evidence.mkdir(parents=True, exist_ok=True)
    report = inspect_fixtures(root)
    report.update(source='ARMv6 guest LCD MMIO -> QMP screendump', backend=backend,
                  source_only=False, verdict_streams={}, display_results={}, passed=False,
                  display_results_by_mode={})
    work = Path(tempfile.mkdtemp(prefix='backend-display-', dir=str(evidence)))
    report['evidence_directory'] = work.name
    started = time.monotonic()
    try:
        rom = _compile(qemu, source, root, work, env)
        report['rom_sha256'] = hashlib.sha256(rom.read_bytes()).hexdigest()
        report['input_contracts']['display']['rom_sha256'] = report['rom_sha256']
        for mode in MODES:
            case = _run_display_mode(mode, qemu, source, root, work, env, rom)
            key = case.pop('key')
            report['verdict_streams'][key] = case.get('verdict_stream', '')
            report['display_results_by_mode'][mode] = case
            report['display_results'][mode] = case.get('display_results', {})
        report['guest_code_executed'] = any(bool(value) for value in report['verdict_streams'].values())
        report['display_passed'] = all(case.get('passed') is True for case in report['display_results_by_mode'].values())
    except Exception as error:
        report['error'] = type(error).__name__ + ': ' + str(error)
        report['display_passed'] = False
        report['guest_code_executed'] = any(bool(value) for value in report['verdict_streams'].values())
    # The CPU suite is independent of display. Preserve and run it even if
    # QMP, scanout or the display ROM failed; never hide one behind the other.
    report['cpu_passed'] = False
    report['cpu_results'] = []
    try:
        from backend_cpu_fixture import run_cpu_suite
        cpu = run_cpu_suite(qemu, source, root, evidence, env, backend)
        for name in ('fixture_sha256', 'verdict_streams', 'input_contracts'):
            for key, value in cpu.get(name, {}).items():
                if key in report[name] and report[name][key] != value:
                    raise RuntimeError('Conflicting CPU/display evidence: ' + name + '/' + key)
                report[name][key] = value
        report['cpu_results'] = cpu.get('cpu_results', [])
        report['cpu_passed'] = cpu.get('passed') is True
        report['guest_code_executed'] |= cpu.get('guest_code_executed') is True
        if 'error' in cpu:
            report['cpu_error'] = cpu['error']
    except Exception as error:
        report['cpu_error'] = type(error).__name__ + ': ' + str(error)
    report['passed'] = report['display_passed'] and report['cpu_passed']
    report['elapsed_seconds'] = time.monotonic() - started
    report['source'] = 'handwritten ARM CPU contracts and guest LCD MMIO -> QMP screendump'
    try:
        (work / 'result.json').write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    except OSError as error:
        report['passed'] = False
        report['evidence_error'] = str(error)
    return report
