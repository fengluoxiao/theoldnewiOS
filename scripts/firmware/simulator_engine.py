"""Isolated iOS 27 Simulator interpreter builder for an authored-ROM test.

No application or firmware preparation entry point is imported.  This module
compiles host dependencies and QEMU; it never executes the resulting engine.
The caller supplies existing work/evidence directories and its selected Xcode
environment.  Device and macOS object caches are never consulted.
"""
from __future__ import annotations

import configparser
import email
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shlex
import shutil
import struct
import subprocess
import sys
import tarfile
import time
import tomllib
import urllib.request
import zipfile


ROOT = Path(__file__).resolve().parents[2]
TARGET = 'arm64-apple-ios27.0-simulator'
INSTALL_NAME = '@rpath/libFirmwareFrameProbe.dylib'
QEMU_REPOSITORY = 'https://github.com/blake-lucas/qemu-ios.git'
QEMU_COMMIT = 'caccc2bd009c066718695ef20ac83e3541c45fcb'
INTL_REPOSITORY = 'https://github.com/frida/proxy-libintl.git'
INTL_COMMIT = 'c03e1a74b17fa7ec467e110130775409e4828a4c'
SUBPROJECTS = {
    'dtc': ('https://gitlab.com/qemu-project/dtc.git',
            'b6910bec11614980a21e46fbccc35934b671bd81'),
    'keycodemapdb': ('https://gitlab.com/qemu-project/keycodemapdb.git',
                   'f5772a62ec52591ff6870b7e8ef32482371f22c6'),
    'berkeley-softfloat-3': ('https://gitlab.com/qemu-project/berkeley-softfloat-3.git',
                            'b64af41c3276f97f0e181920400ee056b9c88037'),
    'berkeley-testfloat-3': ('https://gitlab.com/qemu-project/berkeley-testfloat-3.git',
                            'e7af9751d9f9fd3b47911f51a5cfd08af256a9ab'),
}
# These are the exact upstream QEMU Meson overlays named by patch_directory.
# They describe configure-time test targets; they do not replace FP model code.
UPSTREAM_BUILD_OVERLAYS = {
    'berkeley-softfloat-3': {
        'meson.build': '8104589664dc6ba779c1a213be5244c408c45f10f948a6bfd97a4cd2769a8776',
        'meson_options.txt': '47c42c20a764882121e5249331b8bc86cf7732c3ef0962d3d201fd8cfef8f225',
    },
    'berkeley-testfloat-3': {
        'meson.build': '66dfc76a49e9213074ef71d57e86ff8731aad2137cf97163aba7fdac65d65f23',
        'meson_options.txt': '47c42c20a764882121e5249331b8bc86cf7732c3ef0962d3d201fd8cfef8f225',
    },
}
DEPENDENCIES = {
    'libffi': ('3.8.3', 'ec4eced49619165c5a18a66b00a0a501250e74eb1b0e7b6547c8beabf95a98e2'),
    'pcre2': ('10.44', 'd34f02e113cf7193a1ebf2770d3ac527088d485d4e047ed10e5d217c6ef5de96'),
    'pixman': ('0.44.2', '6349061ce1a338ab6952b92194d1b0377472244208d47ff25bef86fc71973466'),
    'glib': ('2.82.5', '05c2031f9bdf6b5aba7a06ca84f0b4aced28b19bf1b50c6ab25cc675277cbc3f'),
    'openssl': ('3.6.3', '243a86649cf6f23eeb6a2ff2456e09e5d77dd9018a54d3d96b0c6bdd6ba6c7f1'),
    'lzfse': ('1.0-88e2d278', '6a0dabed625c0d4801252d24b16e3ea947ebb95d48ea242c856fd41fadee0ec1'),
}
HOST_WHEELS = {
    'setuptools': {
        'version': '84.2.1', 'archive': 'setuptools-84.2.1-py3-none-any.whl',
        'url': 'https://files.pythonhosted.org/packages/ef/55/6dc6d6bb953bdfc52519a0059592c52b6e3b8ad51cf8256dffceb55b0610/setuptools-84.2.1-py3-none-any.whl',
        'sha256': 'ca140b45d5325a9478f880e351484f62fef15f336462e449ca0c03c873d589c2',
        'size': 876263,
    },
    'wheel': {
        'version': '0.48.0', 'archive': 'wheel-0.48.0-py3-none-any.whl',
        'url': 'https://files.pythonhosted.org/packages/2e/29/69cfbb602cd91690c55d38ba9fe53e6a7e76a6fa647bf38f19c138d25449/wheel-0.48.0-py3-none-any.whl',
        'sha256': '3217dcc807155e45db462d7ef2431f5ddda0d7273b700d05a67b271ceb1287ab',
        'size': 33320,
    },
    'pip': {
        'version': '26.3.1', 'archive': 'pip-26.3.1-py3-none-any.whl',
        'url': 'https://files.pythonhosted.org/packages/81/58/267b69da183283de67d6f1567dca30b7725f556a5a96451a096e426097e4/pip-26.3.1-py3-none-any.whl',
        'sha256': '5a08f47025d7d2502ca1434017098ba9ad26ab253cbfde8065aa4accc0d22afb',
        'size': 1951159,
    },
    'packaging': {
        'version': '26.4', 'archive': 'packaging-26.4-py3-none-any.whl',
        'url': 'https://files.pythonhosted.org/packages/ba/7b/5504f91c9c2733f693d7759e50ede5d27119d4da7e5836c46d3b5ff81d56/packaging-26.4-py3-none-any.whl',
        'sha256': '81383611a09c1bc0b08b76e0fd5829d7c6824c65b27a6aee339da133f4233ea2',
        'size': 140049,
    },
}
BUNDLED_HOST_WHEELS = {
    'meson': {'version': '1.10.0', 'archive': 'meson-1.10.0-py3-none-any.whl',
              'sha256': '4b27aafce281e652dcb437b28007457411245d975c48b5db3a797d3e93ae1585', 'size': 1057029},
    'pycotap': {'version': '1.3.1', 'archive': 'pycotap-1.3.1-py3-none-any.whl',
               'sha256': '1c3a25b3ff89e48f4e00f1f71dbbc1642b4f65c65d416524d07e73492fff25ea', 'size': 5119},
    'qemu.qmp': {'version': '0.0.5', 'archive': 'qemu_qmp-0.0.5-py3-none-any.whl',
                 'sha256': 'e05782d6df5844b34e0d2f7c68693525da074deef7b641c1401dda6e4e3d6303', 'size': 72263},
}
EXPORTS = ('qemu_ios_main', 'qemu_ios_ui_ready', 'qemu_ios_ui_frame_size',
           'qemu_ios_ui_quit', 'qemu_ios_set_foreground',
           'onios_frame_changed', 'onios_copy_frame')
PATCH_INPUTS = (
    'scripts/firmware/patch_engine.py', 'scripts/firmware/tci_dispatch.py',
    'firmware/engine/devices.json',
    'firmware/engine/tci-dispatch.inc', 'firmware/engine/eagl-context.c',
    'firmware/engine/eagl-platform.h', 'firmware/engine/eagl-surface.inc',
    'firmware/engine/frame-copy.inc', 'firmware/engine/scheduling.c',
)
# The unmodified portable UI refers to these implementations even when the
# selected runtime machine never calls them.  Compile the production models;
# runtime selection is a separate contract, not a linker dead-code assumption.
MODEL_SYMBOLS = {
    'hw/arm/ipod_touch_2g.c': ('ipod_touch_press_button',),
    'hw/arm/ipod_touch_1g.c': ('ipod_touch_1g_press_button',),
    'hw/arm/ipad1.c': ('ipad1_press_button',),
    'hw/arm/s5l8920.c': ('s5l8920_press_button',),
    'hw/arm/s5l8950.c': ('s5l8950_press_button', 's5l8950_guest_shutdown_confirmed'),
    'hw/arm/s5l8930_iop.c': ('s5l8930_iop_io_failed',),
    'hw/arm/s5l8930_i2c.c': ('s5l8930_d1815_guest_shutdown_confirmed',),
    'hw/arm/it-sampler.c': ('it_sampler_start', 'it_sampler_stop'),
    'hw/arm/host-mic.c': ('host_mic_push', 'host_mic_flush', 'host_mic_state'),
    'hw/misc/ios_vibrator.c': ('ios_vibrator_get',),
    'hw/arm/gles-host.c': ('gles_host_set_allowed', 'gles_host_context_count'),
    'hw/arm/ipod_touch_fmss.c': ('ipod_touch_fmss_io_failed',),
    'hw/arm/ipod_touch_nor_spi.c': ('ipod_touch_nor_io_failed',),
    'hw/arm/ipod_touch_pcf50633_pmu.c': ('pcf50633_guest_shutdown_confirmed',),
    'hw/arm/nand-image.c': ('nand_image_io_failed',),
    'hw/arm/ipod_touch_mipi_dsi.c': ('ipod_touch_mipi_dsi_panel_off',),
    'hw/arm/guest-pasteboard.c': ('guest_pb_guest_text',),
    'hw/arm/guest-package.c': ('guest_pkg_last_report', 'guest_pkg_gles_protocol'),
}


def _sha(path: Path) -> str:
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _json(path: Path, value) -> None:
    path.write_text(json.dumps(value, indent=2, sort_keys=True) + '\n', encoding='utf-8')


def _inside(path: Path, owner: Path) -> Path:
    path, owner = path.resolve(), owner.resolve()
    if path == owner or not path.is_relative_to(owner):
        raise RuntimeError('Operation outside the owned build directory: ' + str(path))
    return path


def _owned(path: Path, key: str) -> None:
    marker = path / '.simulator-engine-owner'
    if path.exists() and not marker.is_file() and any(path.iterdir()):
        raise RuntimeError('Nonempty directory without a Simulator ownership marker: ' + str(path))
    path.mkdir(parents=True, exist_ok=True)
    if marker.exists() and marker.read_text(encoding='utf-8') != key + '\n':
        raise RuntimeError('Simulator cache ownership/recipe mismatch: ' + str(path))
    marker.write_text(key + '\n', encoding='utf-8')


class _Commands:
    def __init__(self, evidence: Path, env: dict):
        self.evidence, self.env, self.records = evidence, env, []

    def run(self, args, *, cwd: Path, label: str, timeout: int = 3600) -> str:
        args = [str(arg) for arg in args]
        log = self.evidence / f'engine-{len(self.records) + 1:03d}-{label}.log'
        print('+', shlex.join(args[:10]) + (' ...' if len(args) > 10 else ''), flush=True)
        record = {'args': args, 'cwd': str(cwd), 'log': str(log)}
        self.records.append(record)
        started = time.monotonic()
        try:
            result = subprocess.run(args, cwd=cwd, env=self.env, stdout=subprocess.PIPE,
                                    stderr=subprocess.STDOUT, text=True, errors='replace',
                                    timeout=timeout, check=False)
            log.write_text(result.stdout, encoding='utf-8')
            record['exit_code'] = result.returncode
            if result.returncode:
                raise RuntimeError(f'{label} failed ({result.returncode}); see {log}')
            return result.stdout
        except subprocess.TimeoutExpired as exc:
            output = exc.stdout or b''
            log.write_text(output.decode(errors='replace') if isinstance(output, bytes) else output,
                           encoding='utf-8')
            record['timeout_seconds'] = timeout
            raise RuntimeError(f'{label} exceeded {timeout}s; see {log}') from exc
        finally:
            record['elapsed_seconds'] = round(time.monotonic() - started, 3)
            _json(self.evidence / 'engine-build-commands.json', self.records)


def _clean_environment(env: dict | None) -> dict:
    result = dict(os.environ if env is None else env)
    for name in ('CC', 'CXX', 'OBJC', 'AR', 'RANLIB', 'STRIP', 'NM', 'LD',
                 'CFLAGS', 'CXXFLAGS', 'OBJCFLAGS', 'CPPFLAGS', 'LDFLAGS',
                 'CPATH', 'C_INCLUDE_PATH', 'CPLUS_INCLUDE_PATH', 'OBJC_INCLUDE_PATH',
                 'LIBRARY_PATH', 'SDKROOT', 'MACOSX_DEPLOYMENT_TARGET',
                 'IPHONEOS_DEPLOYMENT_TARGET', 'TVOS_DEPLOYMENT_TARGET',
                 'WATCHOS_DEPLOYMENT_TARGET', 'PKG_CONFIG_PATH',
                 'PKG_CONFIG_LIBDIR', 'PKG_CONFIG_SYSROOT_DIR', 'CONFIG_SITE'):
        result.pop(name, None)
    result.update(GIT_TERMINAL_PROMPT='0', PKG_CONFIG_PATH='', CONFIG_SITE='/dev/null')
    return result


def _validate_libtool_ldflags(flags: list[str]) -> None:
    # GNU libtool accepts a compiler's -target/-isysroot argument pairs, but
    # requires the library search directory to be part of the same -L token.
    # Validate before any dependency configure/build consumes shared LDFLAGS.
    if any(flag == '-L' or flag.startswith('-L ') for flag in flags):
        raise ValueError('libtool requires a joined library search flag: -L<directory>')


def _target_link_flags(flags: list[str], prefix: Path, libraries=()) -> list[str]:
    result = flags[:4] + ['-L' + str(prefix / 'lib'), *libraries]
    _validate_libtool_ldflags(result)
    return result


def _toolchain(commands: _Commands) -> dict:
    def run(args, label):
        return commands.run(args, cwd=ROOT, label=label, timeout=60).strip()
    xcode = run(['xcodebuild', '-version'], 'xcode-version')
    version = run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-version'], 'sdk-version')
    sdk_build = run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-build-version'], 'sdk-build')
    sdk = run(['xcrun', '--sdk', 'iphonesimulator', '--show-sdk-path'], 'sdk-path')
    if not re.match(r'^Xcode 27(?:\.|\s)', xcode) or not version.startswith('27.'):
        raise RuntimeError('An explicitly selected Xcode 27 / iPhoneSimulator 27 SDK is required')
    if not Path(sdk).is_dir():
        raise RuntimeError('The selected Simulator SDK does not exist: ' + sdk)
    result = {'xcode': xcode, 'sdk_path': sdk, 'sdk_version': version,
              'sdk_build': sdk_build, 'target': TARGET, 'host': platform.platform(),
              'host_machine': platform.machine(), 'developer_dir': commands.env.get('DEVELOPER_DIR'),
              'python_executable': sys.executable, 'python_version': platform.python_version()}
    for name in ('clang', 'clang++', 'ar', 'ranlib', 'strip', 'nm', 'otool'):
        result[name] = run(['xcrun', '--sdk', 'iphonesimulator', '-f', name], 'tool-' + name.replace('+', 'p'))
    result['native_sdk_path'] = run(['xcrun', '--sdk', 'macosx', '--show-sdk-path'], 'native-sdk')
    result['native_clang'] = run(['xcrun', '--sdk', 'macosx', '-f', 'clang'], 'native-clang')
    result['native_clang++'] = run(['xcrun', '--sdk', 'macosx', '-f', 'clang++'], 'native-clangpp')
    for name in ('git', 'make', 'perl', 'meson', 'ninja', 'pkg-config'):
        result[name] = shutil.which(name, path=commands.env.get('PATH'))
        if not result[name]:
            raise RuntimeError('Required native build tool is unavailable: ' + name)
    result['meson_version'] = run([result['meson'], '--version'], 'meson-version')
    result['ninja_version'] = run([result['ninja'], '--version'], 'ninja-version')
    result['clang_version'] = run([result['clang'], '--version'], 'clang-version')
    if tuple(map(int, result['meson_version'].split('.')[:2])) < (1, 5):
        raise RuntimeError('Meson 1.5 or newer is required by the pinned QEMU source')
    if tuple(map(int, result['ninja_version'].split('.')[:2])) < (1, 11):
        raise RuntimeError('Ninja 1.11 or newer is required for expanded link/input evidence')
    return result


def _specifications() -> dict:
    lock = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))
    if (lock['qemu']['repository'], lock['qemu']['commit']) != (QEMU_REPOSITORY, QEMU_COMMIT):
        raise RuntimeError('Unexpected QEMU pin for the standalone Simulator builder')
    intl = lock['host_log_localization']
    if (intl['repository'], intl['commit']) != (INTL_REPOSITORY, INTL_COMMIT):
        raise RuntimeError('Unexpected gettext fallback pin')
    sources = json.loads((ROOT / 'firmware/dependencies.json').read_text(encoding='utf-8'))['sources']
    result = {}
    for name, expected in DEPENDENCIES.items():
        spec = sources[name]
        if (spec['version'], spec['sha256']) != expected:
            raise RuntimeError('Unexpected Simulator dependency pin: ' + name)
        if not spec['url'].startswith('https://') or Path(spec['archive']).name != spec['archive']:
            raise RuntimeError('Invalid pinned source URL/archive name: ' + name)
        result[name] = spec
    return result


def _tcti_inputs() -> dict:
    lock = json.loads((ROOT / 'firmware/sources.json').read_text(encoding='utf-8'))['tcti']
    if (lock['repository'], lock['commit']) != (
            'https://github.com/ktemkin/qemu.git', '671b3cefcccaada60b289cdff408b9d29907b7f2'):
        raise RuntimeError('Unexpected static TCTI source pin')
    names = {'tcg-target.c.inc', 'tcg-target.h', 'tcg-target-con-set.h',
             'tcg-target-con-str.h', 'tcg-target-opc.h.inc', 'tcg-target-has.h',
             'tcg-target-mo.h', 'tcti-gadget-gen.py', 'tcti-vector-ops.c',
             'tcti-vector-ops.h', 'tcg-runtime-tcti.c', 'tcg-target-vector.inc',
             'tcg-vector-lowering.inc', 'tcti_memory.py', 'tcti-layout.h'}
    if set(lock['files_sha256']) != names:
        raise RuntimeError('Incomplete TCTI vendor source manifest')
    result = {}
    for name, expected in lock['files_sha256'].items():
        path = ROOT / 'firmware/engine/tcti/aarch64-tcti' / name
        actual = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
        if actual != expected:
            raise RuntimeError('TCTI vendor source digest mismatch: ' + name)
        result[str(path.relative_to(ROOT)).replace('\\', '/')] = actual
    result['scripts/firmware/tcti_call_contract.py'] = _sha(ROOT / 'scripts/firmware/tcti_call_contract.py')
    return result


def _model_closure() -> dict:
    path = ROOT / 'firmware/engine/devices.json'
    payload = json.loads(path.read_text(encoding='utf-8'))
    boards, shared = payload['boards'], payload['shared']
    if len(boards) != 3 or set(boards) != {
            'CONFIG_IPOD_TOUCH_2G', 'CONFIG_IPOD_TOUCH_1G', 'CONFIG_IPAD1'}:
        raise RuntimeError('The reviewed portable UI requires the production three-board compile closure')
    expected = {
        'CONFIG_FRAMEBUFFER': 'hw/display/framebuffer.c',
        'CONFIG_SSI': 'hw/ssi/ssi.c', 'CONFIG_PL080': 'hw/dma/pl080.c',
        'CONFIG_PFLASH_CFI02': 'hw/block/pflash_cfi02.c',
        'CONFIG_UNIMP': 'hw/misc/unimp.c', 'CONFIG_SPLIT_IRQ': 'hw/core/split-irq.c',
        'CONFIG_OR_IRQ': 'hw/core/or-irq.c',
    }
    if len(shared) != len(expected) or {item['config']: item['source'] for item in shared} != expected:
        raise RuntimeError('The reviewed production shared-device source/config closure changed')
    return {'manifest': str(path), 'manifest_sha256': _sha(path),
            'requested_board_configs': boards, 'requested_shared_configs': shared,
            'required_automatic_configs': ['CONFIG_IOS_BASEBAND', 'CONFIG_IPOD_TOUCH_USB'],
            'required_link_sources': sorted(set(MODEL_SYMBOLS) | set(expected.values())),
            'required_bridge_definitions': MODEL_SYMBOLS,
            'runtime_machine_requested': 'iPod-Touch', 'machine_executed_by_builder': False}


def _fetch_archive(name: str, spec: dict, downloads: Path) -> Path:
    archive = downloads / spec['archive']
    if not archive.exists():
        temporary = archive.with_name(archive.name + '.simulator-part')
        try:
            with urllib.request.urlopen(spec['url'], timeout=90) as response, temporary.open('wb') as output:
                if not response.url.startswith('https://'):
                    raise RuntimeError('Source download redirected away from HTTPS: ' + name)
                size = 0
                while block := response.read(1024 * 1024):
                    size += len(block)
                    if size > spec.get('size', 512 * 1024 * 1024):
                        raise RuntimeError('Pinned source archive exceeds its expected size: ' + name)
                    output.write(block)
            if _sha(temporary) != spec['sha256']:
                raise RuntimeError('Source digest mismatch: ' + name)
            temporary.replace(archive)
        finally:
            temporary.unlink(missing_ok=True)
    if ('size' in spec and archive.stat().st_size != spec['size']) or _sha(archive) != spec['sha256']:
        raise RuntimeError('Cached source archive size/SHA-256 mismatch: ' + name)
    return archive


def _extract(name: str, spec: dict, archive: Path, owner: Path) -> Path:
    destination = owner / 'sources' / (name + '-' + spec['version'])
    marker = destination / '.simulator-source-sha256'
    if destination.exists():
        if not marker.is_file() or marker.read_text(encoding='utf-8').strip() != spec['sha256']:
            raise RuntimeError('Unverified extracted source cache: ' + str(destination))
        return destination
    staging = owner / 'sources' / ('.extract-' + name)
    if staging.exists():
        shutil.rmtree(_inside(staging, owner))
    staging.mkdir(parents=True)
    try:
        with tarfile.open(archive, 'r:*') as package:
            roots = set()
            for member in package.getmembers():
                path = PurePosixPath(member.name)
                if path.is_absolute() or '..' in path.parts or not path.parts:
                    raise RuntimeError('Unsafe source archive member: ' + member.name)
                roots.add(path.parts[0])
            if len(roots) != 1:
                raise RuntimeError('Expected one top-level source directory: ' + name)
            package.extractall(staging, filter='data')
        extracted = staging / roots.pop()
        if not extracted.is_dir() or extracted.is_symlink():
            raise RuntimeError('Pinned source root is not an ordinary directory: ' + name)
        extracted.rename(destination)
        marker.write_text(spec['sha256'] + '\n', encoding='utf-8')
    finally:
        shutil.rmtree(_inside(staging, owner))
    return destination


def _git_checkout(commands: _Commands, directory: Path, repository: str, commit: str, owner: Path) -> dict:
    _inside(directory, owner)
    directory.mkdir(parents=True, exist_ok=True)
    prefix = ['git', '-c', 'core.hooksPath=/dev/null', '-c', 'protocol.file.allow=never']
    def git(args, label):
        return commands.run([*prefix, *args], cwd=directory, label=label, timeout=600).strip()
    if not (directory / '.git').is_dir():
        if any(directory.iterdir()):
            raise RuntimeError('Refusing to overwrite a non-Git source directory: ' + str(directory))
        git(['init', '--quiet'], 'git-init')
    if Path(git(['rev-parse', '--show-toplevel'], 'git-root')).resolve() != directory.resolve():
        raise RuntimeError('Checkout root differs from the owned source directory')
    git(['fetch', '--no-tags', '--depth=1', repository, commit], 'git-fetch')
    git(['checkout', '--detach', '--force', commit], 'git-checkout')
    git(['reset', '--hard', commit], 'git-reset')
    git(['clean', '-fdx'], 'git-clean')
    actual = git(['rev-parse', 'HEAD'], 'git-pin')
    if actual != commit or git(['status', '--porcelain', '--untracked-files=no'], 'git-status'):
        raise RuntimeError('Source checkout is not the exact clean pin: ' + str(directory))
    return {'repository': repository, 'commit': actual, 'path': str(directory)}


def _preflight_host_sources(commands: _Commands, source: Path, tc: dict) -> dict:
    """Syntax-check both real Simulator hosts before building target libraries."""
    includes = [source / 'contrib/ios-app', ROOT / 'firmware/ios']
    flags = ['-target', TARGET, '-isysroot', tc['sdk_path'],
             '-fobjc-arc', '-fmodules', '-Wall', '-Wextra',
             '-Werror=incompatible-pointer-types', '-fsyntax-only',
             *[item for include in includes for item in ('-I', str(include))]]
    records = []
    for name in ('firmware-frame-host.m', 'firmware-cpu-host.m'):
        path = ROOT / 'tests' / name
        records.append({'source': str(path), 'source_sha256': _sha(path),
                        'command': [tc['clang'], *flags, str(path)],
                        'status': 'pending'})
    report = {
        'schema': 1, 'status': 'running', 'target': TARGET,
        'sdk_path': tc['sdk_path'], 'qemu_commit': QEMU_COMMIT,
        'scope': 'real host syntax/type checking only; no link or execution',
        'headers': {str(path): _sha(path) for path in (
            source / 'contrib/ios-app/qemu-ios-ui.h', ROOT / 'firmware/ios/FramePool.h')},
        'sources': records,
        'commands_receipt': str(commands.evidence / 'engine-build-commands.json'),
    }
    evidence = commands.evidence / 'host-syntax-preflight.json'
    _json(evidence, report)
    for record in records:
        record['status'] = 'running'
        _json(evidence, report)
        command_index = len(commands.records)
        try:
            commands.run(record['command'], cwd=ROOT,
                         label='host-syntax-' + Path(record['source']).stem, timeout=180)
        except Exception:
            record['status'] = 'failed'
            report['status'] = 'failed'
            raise
        else:
            record['status'] = 'passed'
        finally:
            if len(commands.records) > command_index:
                record['native_command'] = dict(commands.records[command_index])
            _json(evidence, report)
    report['status'] = 'passed'
    _json(evidence, report)
    return report


def _subproject_manifest(source: Path) -> list[dict]:
    """Validate all four wraps and all four overlays before fetching any wrap."""
    plans = []
    for name, (repository, commit) in SUBPROJECTS.items():
        wrap = source / 'subprojects' / (name + '.wrap')
        parser = configparser.ConfigParser()
        parser.read(wrap, encoding='utf-8')
        expected = {'url': repository, 'revision': commit, 'depth': '1'}
        if name in UPSTREAM_BUILD_OVERLAYS:
            expected['patch_directory'] = name
        if parser.sections() != ['wrap-git'] or dict(parser['wrap-git']) != expected:
            raise RuntimeError('Unreviewed QEMU subproject URL/revision/overlay contract: ' + name)
        overlays = []
        if name in UPSTREAM_BUILD_OVERLAYS:
            directory = source / 'subprojects/packagefiles' / name
            files = {str(path.relative_to(directory)).replace('\\', '/'): path
                     for path in directory.rglob('*') if path.is_file()}
            if set(files) != set(UPSTREAM_BUILD_OVERLAYS[name]) or any(path.is_symlink() for path in files.values()):
                raise RuntimeError('Unexpected or missing upstream Meson overlay file: ' + name)
            for leaf, expected_sha in UPSTREAM_BUILD_OVERLAYS[name].items():
                path = files[leaf]
                canonical = hashlib.sha256(path.read_bytes().replace(b'\r\n', b'\n')).hexdigest()
                if canonical != expected_sha:
                    raise RuntimeError('Pinned upstream Meson overlay digest mismatch: ' + str(path))
                overlays.append({'name': leaf, 'source': str(path), 'source_sha256': _sha(path),
                                 'canonical_git_sha256': canonical})
        plans.append({'name': name, 'repository': repository, 'commit': commit,
                      'wrap_sha256': _sha(wrap), 'patch_directory': expected.get('patch_directory'),
                      'upstream_meson_overlay_files': overlays})
    return plans


def _copy_upstream_build_overlay(plan: dict, directory: Path) -> list[dict]:
    reports = []
    for item in plan['upstream_meson_overlay_files']:
        source = Path(item['source'])
        target = directory / item['name']
        shutil.copyfile(source, target)
        actual = _sha(target)
        if actual != item['source_sha256']:
            raise RuntimeError('Upstream build overlay changed during its byte-for-byte copy: ' + str(source))
        reports.append(dict(item, destination=str(target), destination_sha256=actual,
                            kind='upstream Meson build description; not model implementation'))
    return reports


def _prepare_qemu_subprojects(commands: _Commands, source: Path, owner: Path) -> list[dict]:
    plans = _subproject_manifest(source)
    reports = []
    for plan in plans:
        directory = source / 'subprojects' / plan['name']
        report = _git_checkout(commands, directory, plan['repository'], plan['commit'], owner)
        report.update(name=plan['name'], wrap_sha256=plan['wrap_sha256'],
                      patch_directory=plan['patch_directory'],
                      upstream_meson_overlay_files=_copy_upstream_build_overlay(plan, directory),
                      purpose=('upstream configure-time FP test dependency; tests not executed'
                               if plan['patch_directory'] else 'engine build dependency'))
        reports.append(report)
    _json(commands.evidence / 'qemu-subprojects.json', reports)
    return reports


def _package_name(value: str) -> str:
    return re.sub(r'[-_.]+', '-', value).lower()


def _numeric_version_matches(version: str, requirement: str) -> bool:
    """The reviewed wheel/TOML closure uses only simple >= and == constraints."""
    match = re.fullmatch(r'\s*(>=|==)\s*(\d+(?:\.\d+)*)\s*', requirement)
    if not match or not re.fullmatch(r'\d+(?:\.\d+)*', version):
        raise RuntimeError('Unreviewed host wheel version constraint: ' + requirement)
    actual = tuple(map(int, version.split('.')))
    wanted = tuple(map(int, match[2].split('.')))
    width = max(len(actual), len(wanted))
    actual += (0,) * (width - len(actual))
    wanted += (0,) * (width - len(wanted))
    return actual >= wanted if match[1] == '>=' else actual == wanted


def _inspect_host_wheel(path: Path, name: str, spec: dict, origin: str) -> dict:
    if path.stat().st_size != spec['size'] or _sha(path) != spec['sha256']:
        raise RuntimeError('Pinned host wheel size/SHA-256 mismatch: ' + str(path))
    with zipfile.ZipFile(path) as wheel:
        # pip/setuptools also carry vendored dependencies' dist-info trees.
        # Only the wheel's own top-level distribution is its package identity.
        metadata = [item for item in wheel.namelist()
                    if re.fullmatch(r'[^/]+\.dist-info/METADATA', item)]
        if len(metadata) != 1:
            raise RuntimeError('Expected one wheel METADATA: ' + str(path))
        data = wheel.read(metadata[0])
        fields = email.message_from_bytes(data)
    if _package_name(fields['Name'] or '') != _package_name(name) or fields['Version'] != spec['version']:
        raise RuntimeError('Wheel name/version does not match its reviewed pin: ' + str(path))
    requires_python = fields['Requires-Python']
    if requires_python and not _numeric_version_matches(platform.python_version(), requires_python):
        raise RuntimeError('Host Python is incompatible with the pinned wheel: ' + name)
    return {'name': name, 'version': fields['Version'], 'path': str(path),
            'sha256': spec['sha256'], 'size': spec['size'], 'origin': origin,
            'metadata_sha256': hashlib.sha256(data).hexdigest(),
            'requires_python': requires_python, 'requires_dist': fields.get_all('Requires-Dist', [])}


def _host_wheel_closure(records: list[dict], groups: dict) -> list[dict]:
    by_name = {_package_name(item['name']): item for item in records}
    if len(by_name) != 7 or set(by_name) != {_package_name(name) for name in (*HOST_WHEELS, *BUNDLED_HOST_WHEELS)}:
        raise RuntimeError('The reviewed host wheelhouse must contain exactly seven packages')
    expected_groups = {'meson': {'meson', 'pycotap'},
                       'tooling': {'qemu.qmp', 'qemu', 'setuptools', 'wheel', 'pip'}}
    for group, names in expected_groups.items():
        if set(groups[group]) != names:
            raise RuntimeError('Pinned QEMU host dependency group changed: ' + group)
        for name, constraints in groups[group].items():
            if name == 'qemu':
                if constraints != {'path': 'python/'}:
                    raise RuntimeError('QEMU tooling must use only its pinned local Python source')
                continue
            record = by_name[_package_name(name)]
            if not _numeric_version_matches(record['version'], constraints['accepted']):
                raise RuntimeError('Pinned host wheel does not satisfy QEMU: ' + name)
            if 'installed' in constraints and record['version'] != constraints['installed']:
                raise RuntimeError('Pinned QEMU installed wheel version changed: ' + name)
    edges = []
    for record in records:
        for requirement in record['requires_dist']:
            dependency, separator, marker = requirement.partition(';')
            if separator:
                # Every reviewed marked requirement is an optional extra. No
                # extras are requested. Reject unfamiliar marker semantics.
                if re.search(r"\bextra\s*==\s*['\"][^'\"]+['\"]", marker) and not re.search(r'\bor\b', marker):
                    continue
                raise RuntimeError('Unreviewed active host wheel dependency marker: ' + requirement)
            match = re.fullmatch(r'\s*([A-Za-z0-9_.-]+)\s*(>=|==)\s*(\d+(?:\.\d+)*)\s*', dependency)
            if not match or _package_name(match[1]) not in by_name:
                raise RuntimeError('Unresolved host wheel dependency: ' + requirement)
            selected = by_name[_package_name(match[1])]
            if not _numeric_version_matches(selected['version'], match[2] + match[3]):
                raise RuntimeError('Unsatisfied host wheel dependency: ' + requirement)
            edges.append({'from': record['name'], 'requires': requirement,
                          'selected_name': selected['name'], 'selected_version': selected['version']})
    return edges


def _prepare_host_wheels(source: Path, downloads: Path, evidence: Path) -> dict:
    wheelhouse = source / 'python/wheels'
    for name, spec in HOST_WHEELS.items():
        archive = _fetch_archive('host-python-' + name, spec, downloads)
        shutil.copyfile(archive, wheelhouse / spec['archive'])
    specs = {**BUNDLED_HOST_WHEELS, **HOST_WHEELS}
    if {path.name for path in wheelhouse.glob('*.whl')} != {spec['archive'] for spec in specs.values()}:
        raise RuntimeError('Unexpected unreviewed wheel in the QEMU offline wheelhouse')
    records = [_inspect_host_wheel(wheelhouse / spec['archive'], name, spec,
                                   'pinned-download' if name in HOST_WHEELS else 'pinned-qemu-tree')
               for name, spec in specs.items()]
    depfile = source / 'pythondeps.toml'
    groups = tomllib.loads(depfile.read_text(encoding='utf-8'))
    report = {'wheelhouse': str(wheelhouse), 'available_wheels': records,
              'default_dependency_edges': _host_wheel_closure(records, groups),
              'groups': {name: groups[name] for name in ('meson', 'tooling')},
              'source_inputs': {name: _sha(source / name) for name in (
                  'pythondeps.toml', 'python/scripts/mkvenv.py', 'python/setup.py', 'python/setup.cfg')},
              'network_installation_allowed': False,
              'scope': 'verified available wheels; actual installed distributions are recorded separately'}
    _json(evidence / 'host-python-wheelhouse.json', report)
    return report


def _venv_python(directory: Path) -> Path:
    return directory / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def _host_python_snapshot(commands: _Commands, python: Path, cwd: Path, label: str) -> dict:
    script = '''import hashlib, importlib.metadata as m, json, platform, sys
packages = {}
for name in ('meson', 'pycotap', 'qemu.qmp', 'setuptools', 'wheel', 'pip', 'packaging', 'qemu'):
    try:
        dist = m.distribution(name)
        text = dist.read_text('METADATA') or ''
        packages[name] = {'installed': True, 'version': dist.version,
            'location': str(dist.locate_file('')),
            'metadata_text_sha256': hashlib.sha256(text.encode()).hexdigest(),
            'requires_dist': dist.requires or [], 'direct_url': dist.read_text('direct_url.json')}
    except m.PackageNotFoundError:
        packages[name] = {'installed': False}
print(json.dumps({'executable': sys.executable, 'python_version': platform.python_version(),
    'sys_prefix': sys.prefix, 'sys_base_prefix': sys.base_prefix, 'packages': packages,
    'scope': 'actual host Python distributions, not iOS application or guest execution'}))
'''
    return json.loads(commands.run([python, '-B', '-c', script], cwd=cwd, label=label, timeout=60))


def _preflight_host_python(commands: _Commands, source: Path, owner: Path) -> dict:
    host = _host_python_snapshot(commands, Path(sys.executable), owner, 'host-python-before-preflight')
    directory = owner / 'host-python-preflight'
    if directory.exists():
        shutil.rmtree(_inside(directory, owner))
    mkvenv = source / 'python/scripts/mkvenv.py'
    commands.run([sys.executable, '-B', mkvenv, 'create', directory],
                 cwd=owner, label='host-python-mkvenv-create', timeout=120)
    python = _venv_python(directory)
    for group in ('meson', 'tooling'):
        commands.run([python, '-B', mkvenv, 'ensuregroup', '--dir', source / 'python/wheels',
                      source / 'pythondeps.toml', group], cwd=owner,
                     label='host-python-ensure-' + group, timeout=180)
    nested = _host_python_snapshot(commands, python, owner, 'host-python-preflight-installed')
    # packaging is a dependency of the pinned fallback wheel, not an explicit
    # upstream tooling item. An inherited older wheel may not require it.
    missing = [name for name, value in nested['packages'].items()
               if name != 'packaging' and not value['installed']]
    if missing:
        raise RuntimeError('Upstream host mkvenv did not provide required packages: ' + repr(missing))
    report = {'passed': True, 'host': host, 'preflight_venv': nested,
              'upstream_strategy': 'non-isolated; compatible system packages may be inherited',
              'scope': 'host Python offline setup only; no compiler, engine, Simulator or guest executed'}
    _json(commands.evidence / 'host-python-preflight.json', report)
    return report


def _meson_string(value) -> str:
    return "'" + str(value).replace('\\', '\\\\').replace("'", "\\'") + "'"


def _meson_array(values) -> str:
    return '[' + ', '.join(_meson_string(item) for item in values) + ']'


def _machine_files(owner: Path, prefix: Path, tc: dict, flags: list[str]) -> tuple[Path, Path]:
    cross, native = owner / 'simulator.ini', owner / 'native.ini'
    binary = lambda name, extra=(): _meson_array([tc[name], *extra])
    cross.write_text('\n'.join([
        '[binaries]', 'c = ' + binary('clang', flags), 'cpp = ' + binary('clang++', flags),
        'objc = ' + binary('clang', flags), 'ar = ' + binary('ar'),
        'strip = ' + binary('strip'), 'pkg-config = ' + binary('pkg-config'),
        '[host_machine]', "system = 'darwin'", "subsystem = 'ios'",
        "cpu_family = 'aarch64'", "cpu = 'arm64'", "endian = 'little'",
        '[properties]', 'needs_exe_wrapper = true',
        'pkg_config_libdir = ' + _meson_array([prefix / 'lib/pkgconfig', prefix / 'share/pkgconfig']), '',
    ]), encoding='utf-8')
    native_flags = ['-isysroot', tc['native_sdk_path']]
    native.write_text('\n'.join([
        '[binaries]', 'c = ' + binary('native_clang', native_flags),
        'cpp = ' + binary('native_clang++', native_flags),
        'objc = ' + binary('native_clang', native_flags),
        '[built-in options]', 'c_args = []', 'cpp_args = []',
        'c_link_args = []', 'cpp_link_args = []', '',
    ]), encoding='utf-8')
    return cross, native


def _macho_object(data: bytes, label: str) -> dict:
    if len(data) < 32 or struct.unpack_from('<I', data)[0] != 0xfeedfacf:
        raise RuntimeError('Expected a thin 64-bit Mach-O object: ' + label)
    _, cpu, _, filetype, count, command_bytes, _, _ = struct.unpack_from('<8I', data)
    if cpu != 0x0100000c or filetype not in (1, 6):
        raise RuntimeError('Expected arm64 relocatable/dylib input: ' + label)
    if 32 + command_bytes > len(data):
        raise RuntimeError('Truncated Mach-O load commands: ' + label)
    cursor, platforms = 32, []
    for _ in range(count):
        if cursor + 8 > 32 + command_bytes:
            raise RuntimeError('Truncated Mach-O command: ' + label)
        command, size = struct.unpack_from('<II', data, cursor)
        if size < 8 or cursor + size > 32 + command_bytes:
            raise RuntimeError('Invalid Mach-O command size: ' + label)
        if command == 0x32:
            if size < 24:
                raise RuntimeError('Truncated LC_BUILD_VERSION: ' + label)
            platforms.append(struct.unpack_from('<I', data, cursor + 8)[0])
        elif command in (0x24, 0x25, 0x2f, 0x30):
            raise RuntimeError('Legacy/macOS/device version command in a Simulator input: ' + label)
        cursor += size
    if platforms != [7]:
        raise RuntimeError('Expected only iOS Simulator platform 7: ' + label + ' ' + repr(platforms))
    return {'architecture': 'arm64', 'platform': 7, 'object_count': 1}


def _audit_binary(path: Path) -> dict:
    data = path.read_bytes()
    report = {'path': str(path), 'sha256': hashlib.sha256(data).hexdigest(), 'size': len(data)}
    if not data.startswith(b'!<arch>\n'):
        return dict(report, **_macho_object(data, str(path)))
    cursor, objects, longnames = 8, 0, b''
    while cursor < len(data):
        header = data[cursor:cursor + 60]
        if len(header) != 60 or header[58:60] != b'\x60\n':
            raise RuntimeError('Invalid static archive header: ' + str(path))
        name = header[:16].decode('ascii').strip()
        size = int(header[48:58].decode('ascii').strip())
        start, end = cursor + 60, cursor + 60 + size
        if size < 0 or end > len(data):
            raise RuntimeError('Truncated static archive: ' + str(path))
        member = data[start:end]
        if name.startswith('#1/'):
            length = int(name[3:])
            if length > len(member):
                raise RuntimeError('Invalid extended archive name: ' + str(path))
            name = member[:length].rstrip(b'\0').decode('utf-8')
            member = member[length:]
        elif name == '//':
            longnames = member
        elif name.startswith('/') and name[1:].isdigit():
            offset = int(name[1:])
            name = longnames[offset:].split(b'/\n', 1)[0].decode('utf-8')
        if name not in ('/', '//', '/SYM64/') and not name.startswith('__.SYMDEF'):
            _macho_object(member, str(path) + '(' + name + ')')
            objects += 1
        cursor = end + (size & 1)
    if not objects:
        raise RuntimeError('Static archive contains no auditable target objects: ' + str(path))
    return dict(report, architecture='arm64', platform=7, object_count=objects)


def _build_dependencies(commands: _Commands, owner: Path, prefix: Path, downloads: Path,
                        specs: dict, tc: dict, flags: list[str], key: str) -> list[dict]:
    cross, native = _machine_files(owner, prefix, tc, flags)
    expected = {
        'libffi': ('libffi.a',), 'pcre2': ('libpcre2-8.a',),
        'pixman': ('libpixman-1.a',), 'openssl': ('libcrypto.a', 'libssl.a'),
        'lzfse': ('liblzfse.a',),
        'glib': ('libglib-2.0.a', 'libgobject-2.0.a', 'libgmodule-2.0.a',
                 'libgio-2.0.a', 'libgthread-2.0.a', 'libintl.a'),
    }
    reports = []
    jobs = str(max(1, min(os.cpu_count() or 2, 8)))
    for name, spec in specs.items():
        archive = _fetch_archive(name, spec, downloads)
        source = _extract(name, spec, archive, owner)
        stamp = owner / ('stamp-' + name + '.json')
        products = [prefix / 'lib' / leaf for leaf in expected[name]]
        report = {'name': name, 'source': spec, 'archive_path': str(archive),
                  'source_dir': str(source), 'target': TARGET, 'recipe_key': key}
        if stamp.is_file():
            previous = json.loads(stamp.read_text(encoding='utf-8'))
            hashes = {item['path']: item['sha256'] for item in previous.get('products', [])}
            if previous.get('recipe_key') == key and all(
                    path.is_file() and hashes.get(str(path)) == _sha(path) for path in products):
                report['products'] = [_audit_binary(path) for path in products]
                report['cache_hit'] = True
                if 'gettext' in previous:
                    report['gettext'] = previous['gettext']
                reports.append(report)
                continue
            raise RuntimeError('Stale or changed Simulator dependency products: ' + name)
        build = owner / ('dep-' + name)
        if build.exists():
            shutil.rmtree(_inside(build, owner))
        build.mkdir()
        if name in ('libffi', 'pcre2'):
            guess = next((path for path in (source / 'config.guess', source / 'build-aux/config.guess')
                          if path.is_file()), None)
            if guess is None:
                raise RuntimeError('Pinned Autoconf source has no config.guess: ' + name)
            triplet = commands.run(['sh', guess], cwd=build, label=name + '-native-triplet', timeout=60).strip()
            if not re.fullmatch(r'[A-Za-z0-9_.+-]+', triplet) or triplet == 'aarch64-apple-darwin':
                raise RuntimeError('Cannot distinguish Autoconf native build from Simulator host')
            options = ['--build=' + triplet, '--host=aarch64-apple-darwin',
                       '--prefix=' + str(prefix), '--libdir=' + str(prefix / 'lib'),
                       '--enable-static', '--disable-shared']
            options += (['--disable-exec-static-tramp'] if name == 'libffi' else
                        ['--disable-jit', '--disable-pcre2grep-libz', '--disable-pcre2grep-libbz2'])
            commands.run([source / 'configure', *options], cwd=build, label=name + '-configure')
            commands.run([tc['make'], '-j', jobs], cwd=build, label=name + '-build')
            commands.run([tc['make'], 'install'], cwd=build, label=name + '-install')
        elif name == 'openssl':
            commands.run([tc['perl'], source / 'Configure', 'iossimulator-arm64-xcrun',
                          'no-shared', 'no-tests', 'no-dso', 'no-module',
                          '--prefix=' + str(prefix), '--libdir=lib'], cwd=build, label='openssl-configure')
            commands.run([tc['make'], '-j', jobs, 'build_libs'], cwd=build, label='openssl-build')
            commands.run([tc['make'], 'install_dev'], cwd=build, label='openssl-install')
        elif name == 'lzfse':
            # Apple publishes LZFSE as a small portable C library. Compile its
            # pinned decoder/encoder sources for the selected iOS SDK instead
            # of assuming a host Homebrew library can be linked into iOS.
            source_names = (
                'lzfse_decode.c', 'lzfse_decode_base.c', 'lzfse_encode.c',
                'lzfse_encode_base.c', 'lzfse_fse.c', 'lzvn_decode_base.c',
                'lzvn_encode_base.c',
            )
            object_dir = build / 'objects'
            object_dir.mkdir()
            objects = []
            for source_name in source_names:
                source_file = source / 'src' / source_name
                if not source_file.is_file():
                    raise RuntimeError('Pinned LZFSE source is missing: ' + source_name)
                obj = object_dir / (source_name + '.o')
                commands.run([tc['clang'], *flags, '-std=c99', '-fvisibility=hidden',
                              '-I' + str(source / 'src'), '-c', source_file, '-o', obj],
                             cwd=build, label='lzfse-compile-' + source_name)
                objects.append(obj)
            commands.run([tc['ar'], 'crs', products[0], *objects],
                         cwd=build, label='lzfse-static-archive')
            include_dir = prefix / 'include'
            include_dir.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / 'src/lzfse.h', include_dir / 'lzfse.h')
        else:
            options = ['-Dtests=disabled', '-Ddemos=disabled', '-Dgtk=disabled']
            if name == 'glib':
                report['gettext'] = _git_checkout(commands, source / 'subprojects/proxy-libintl',
                                                   INTL_REPOSITORY, INTL_COMMIT, owner)
                wrap = source / 'subprojects/proxy-libintl.wrap'
                text, count = re.subn(r'^revision\s*=.*$', 'revision = ' + INTL_COMMIT,
                                      wrap.read_text(encoding='utf-8'), flags=re.M)
                if count != 1:
                    raise RuntimeError('Pinned GLib gettext fallback wrap no longer matches')
                wrap.write_text(text, encoding='utf-8')
                options = ['-Dtests=false', '-Dinstalled_tests=false', '-Ddocumentation=false',
                           '-Dman-pages=disabled', '-Ddtrace=disabled', '-Dsystemtap=disabled',
                           '-Dsysprof=disabled', '-Dlibmount=disabled', '-Dselinux=disabled',
                           '-Dlibelf=disabled', '-Dintrospection=disabled', '-Dnls=disabled',
                           '-Dxattr=false', '--force-fallback-for=intl']
            commands.run([tc['meson'], 'setup', build, source, '--cross-file', cross,
                          '--native-file', native, '--prefix', prefix, '--libdir', 'lib',
                          '--default-library=static', '--wrap-mode=nodownload',
                          '-Doptimization=3', *options], cwd=owner, label=name + '-configure')
            commands.run([tc['ninja'], '-C', build, '-j', jobs, 'install'],
                         cwd=owner, label=name + '-build-install')
        if not all(path.is_file() for path in products):
            raise RuntimeError('Missing Simulator dependency archive(s): ' + name)
        report['products'] = [_audit_binary(path) for path in products]
        report['cache_hit'] = False
        _json(stamp, report)
        reports.append(report)
    for package in ('libavcodec', 'libavutil', 'libavformat', 'libswscale', 'libswresample'):
        if any(prefix.rglob(package + '.pc')):
            raise RuntimeError('Unexpected optional codec in the authored-ROM prefix: ' + package)
    return reports


def _query_inputs(text: str) -> list[str]:
    active, result = False, []
    for line in text.splitlines():
        if line.startswith('  input:'):
            active = True
        elif line.startswith('  outputs:'):
            active = False
        elif active and line.startswith('    '):
            value = line.strip()
            if value.startswith('|| '):
                value = value[3:]
            elif value.startswith('| '):
                value = value[2:]
            if value:
                result.append(value)
    if not result:
        raise RuntimeError('Ninja did not report the executable target input closure')
    return list(dict.fromkeys(result))


def _tokens(command: str) -> list[str]:
    result = shlex.split(command)
    if any(token in ('&&', '||', '|', ';', '>', '<') for token in result):
        raise RuntimeError('Unexpected shell composition in a Ninja compiler/linker command')
    return result


def _expand_responses(tokens: list[str], build: Path, seen=()) -> list[str]:
    result = []
    for token in tokens:
        if token.startswith('@'):
            path = (build / token[1:]).resolve()
            if path in seen or len(seen) > 8 or not path.is_file():
                raise RuntimeError('Unresolved/cyclic Ninja response file: ' + str(path))
            result.extend(_expand_responses(_tokens(path.read_text(encoding='utf-8')), build, (*seen, path)))
        else:
            result.append(token)
    return result


def _link_command(commands: _Commands, build: Path, target: str, ninja: str) -> tuple[list[str], str, list[dict]]:
    text = commands.run([ninja, '-t', 'commands', target], cwd=build, label='qemu-commands')
    # compdb -x expands rule rspfile_content before a response file exists.  Do
    # not link the CLI just to obtain its response file, or drop @ arguments.
    database = json.loads(commands.run([ninja, '-t', 'compdb', '-x'], cwd=build, label='qemu-compdb'))
    for collection in ([entry['command'] for entry in database], text.splitlines()):
        for line in collection:
            if target not in line:
                continue
            # Other build edges may contain shell redirection; inspect the
            # output first and apply the no-shell rule to the linker only.
            tokens = shlex.split(line)
            if '-o' in tokens and Path(tokens[tokens.index('-o') + 1]).name == target:
                tokens = _tokens(line)
                return _expand_responses(tokens, build), text, database
    raise RuntimeError('No unambiguous expanded QEMU linker command was found')


def _relink(tokens: list[str], main_object: str, objects: list[Path], library: Path, exports: Path) -> list[str]:
    if tokens.count(main_object) != 1 or tokens.count('-o') != 1:
        raise RuntimeError('Expected one system/main.c object and one linker output')
    result, index = [], 0
    while index < len(tokens):
        token = tokens[index]
        if token == '-o':
            result.extend(('-o', str(library)))
            index += 2
            continue
        if token == main_object:
            result.extend(map(str, objects))
        elif token in ('-pie', '-Wl,-pie'):
            pass
        elif token == '-Xlinker' and index + 1 < len(tokens) and tokens[index + 1] == '-pie':
            index += 2
            continue
        else:
            result.append(token)
        index += 1
    result.extend(('-dynamiclib', '-install_name', INSTALL_NAME,
                   '-Wl,-exported_symbols_list,' + str(exports)))
    return result


def _artifact_inputs(tokens: list[str], build: Path) -> list[Path]:
    values = []
    for token in tokens[1:]:
        candidates = token[4:].split(',') if token.startswith('-Wl,') else [token]
        for value in candidates:
            if value.endswith(('.a', '.o')):
                path = (build / value).resolve()
                if not path.is_file():
                    raise RuntimeError('Missing real linker input: ' + str(path))
                if path not in values:
                    values.append(path)
    return values


def _defined(text: str, name: str) -> bool:
    # Meson configuration_data.set(bool) emits a bare define; Kconfig emits 1.
    return bool(re.search(r'^#define[ \t]+' + re.escape(name) + r'(?:[ \t]+1)?[ \t]*$', text, re.M))


def _archive_members(path: Path) -> list[dict]:
    """Index genuine ar member byte ranges without loading large TCTI archives."""
    records, longnames = [], b''
    total = path.stat().st_size
    with path.open('rb') as stream:
        if stream.read(8) != b'!<arch>\n':
            raise RuntimeError('Expected a regular static archive: ' + str(path))
        cursor = 8
        while cursor < total:
            stream.seek(cursor)
            header = stream.read(60)
            if len(header) != 60 or header[58:60] != b'\x60\n':
                raise RuntimeError('Invalid archive member header: ' + str(path))
            name = header[:16].decode('ascii').strip()
            size = int(header[48:58].decode('ascii').strip())
            start, end = cursor + 60, cursor + 60 + size
            if size < 0 or end > total:
                raise RuntimeError('Truncated archive member: ' + str(path))
            length = 0
            if name.startswith('#1/'):
                length = int(name[3:])
                if length > size:
                    raise RuntimeError('Invalid archive extended name: ' + str(path))
                name = stream.read(length).rstrip(b'\0').decode('utf-8')
            elif name == '//':
                longnames = stream.read(size)
            elif name.startswith('/') and name[1:].isdigit():
                offset = int(name[1:])
                if offset >= len(longnames):
                    raise RuntimeError('Invalid archive long-name offset: ' + str(path))
                name = longnames[offset:].split(b'/\n', 1)[0].decode('utf-8')
            elif name.endswith('/') and name not in ('/', '/SYM64/'):
                name = name[:-1]
            if name not in ('/', '//', '/SYM64/') and not name.startswith('__.SYMDEF'):
                records.append({'archive': str(path), 'member': name,
                                'basename': PurePosixPath(name).name,
                                'offset': start + length, 'size': size - length})
            cursor = end + (size & 1)
    return records


def _model_input_index(artifacts: list[Path]) -> dict:
    by_name = {}
    for path in artifacts:
        if path.suffix == '.o':
            by_name.setdefault(path.name, {'kind': 'object', 'object': str(path)})
        elif path.suffix == '.a':
            for member in _archive_members(path):
                by_name.setdefault(member['basename'], dict(member, kind='archive-member'))
    return by_name


def _model_units(by_name: dict, ninja_commands: str, required_sources: list[str]) -> list[dict]:
    units, missing = [], []
    for source in required_sources:
        name = source.replace('/', '_') + '.o'
        if name not in by_name or name not in ninja_commands:
            missing.append(source)
        else:
            units.append(dict(by_name[name], source=source))
    if missing:
        raise RuntimeError('Required genuine model/shared sources absent from the embedded link: ' + repr(missing))
    return units


def _verify_model_closure(commands: _Commands, build: Path, link: list[str],
                          ninja_commands: str, closure: dict, nm: str) -> dict:
    artifacts = _artifact_inputs(link, build)
    by_name = _model_input_index(artifacts)
    units = _model_units(by_name, ninja_commands, closure['required_link_sources'])
    # Check the whole known portable-UI cross-board ABI in one batch before the
    # final link.  Definitions must come from the actual input objects, never
    # a generated stub or a prediction based only on a Kconfig macro.
    symbol_objects = []
    materialized = build / 'model-closure-members'
    materialized.mkdir(exist_ok=True)
    for unit in units:
        if unit['source'] not in MODEL_SYMBOLS:
            continue
        if unit['kind'] == 'archive-member':
            path = materialized / (unit['source'].replace('/', '_') + '.o')
            with Path(unit['archive']).open('rb') as stream:
                stream.seek(unit['offset'])
                data = stream.read(unit['size'])
            if len(data) != unit['size']:
                raise RuntimeError('Model archive member changed during verification: ' + unit['member'])
            _macho_object(data, unit['archive'] + '(' + unit['member'] + ')')
            path.write_bytes(data)
            unit['materialized_for_symbol_audit'] = str(path)
            unit['member_sha256'] = hashlib.sha256(data).hexdigest()
        else:
            path = Path(unit['object'])
        symbol_objects.append(path)
    output = commands.run([nm, '-gUj', *symbol_objects], cwd=build, label='portable-ui-model-definitions')
    actual = {line.strip() for line in output.splitlines() if line.strip().startswith('_')}
    expected = {'_' + symbol for symbols in MODEL_SYMBOLS.values() for symbol in symbols}
    missing_symbols = sorted(expected - actual)
    if missing_symbols:
        raise RuntimeError('Portable UI genuine model definitions are missing: ' + repr(missing_symbols))
    return dict(closure, actual_link_units=units, verified_bridge_definitions=sorted(expected))


def build_engine(work: Path, evidence: Path, env: dict | None = None,
                 backend: str = 'tcti') -> tuple[Path, dict]:
    """Compile the isolated Simulator dylib; never launch QEMU or a Simulator."""
    if platform.system() != 'Darwin':
        raise RuntimeError('Only an Xcode 27 Apple host may build this Simulator engine')
    if backend not in ('tci', 'tcti'):
        raise ValueError('backend must be tcti (production) or tci (baseline)')
    work, evidence = Path(work).resolve(), Path(evidence).resolve()
    if not work.is_dir() or not evidence.is_dir():
        raise RuntimeError('The caller must create the work and evidence directories')
    commands = _Commands(evidence, _clean_environment(env))
    tc = _toolchain(commands)
    specs = _specifications()
    models = _model_closure()
    inputs = {name: _sha(ROOT / name) for name in PATCH_INPUTS}
    if backend == 'tcti':
        inputs.update(_tcti_inputs())
    inputs['scripts/firmware/simulator_engine.py'] = _sha(Path(__file__))
    recipe = {'schema': 1, 'target': TARGET, 'toolchain': tc, 'qemu_commit': QEMU_COMMIT,
              'dependencies': specs, 'patch_inputs': inputs, 'compiled_models': models,
              'qemu_subproject_pins': SUBPROJECTS, 'upstream_build_overlay_pins': UPSTREAM_BUILD_OVERLAYS,
              'host_wheel_pins': {'downloaded': HOST_WHEELS, 'qemu_bundled': BUNDLED_HOST_WHEELS},
              'backend': backend, 'amc_mode': 'handshake'}
    key = hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).hexdigest()
    leaf = TARGET + '-' + backend + '-' + key[:16]
    owner, prefix = work / 'simulator-deps' / leaf, work / 'prefix-ios27-simulator' / leaf
    _owned(owner, key)
    _owned(prefix, key)
    downloads = work / 'downloads'
    downloads.mkdir(exist_ok=True)
    # Resolve the entire offline host Python closure before compiling any
    # target library. These settings affect this command environment only.
    for name in ('PIP_INDEX_URL', 'PIP_EXTRA_INDEX_URL', 'PIP_FIND_LINKS',
                 'PIP_TRUSTED_HOST', 'PIP_CONSTRAINT', 'PIP_REQUIREMENT', 'PIP_CONFIG_SETTINGS'):
        commands.env.pop(name, None)
    commands.env.update(PIP_CONFIG_FILE=os.devnull, PIP_NO_INDEX='1',
                        PIP_DISABLE_PIP_VERSION_CHECK='1')
    source = owner / 'sources/qemu'
    qemu = _git_checkout(commands, source, QEMU_REPOSITORY, QEMU_COMMIT, owner)
    host_syntax = _preflight_host_sources(commands, source, tc)
    subprojects = _prepare_qemu_subprojects(commands, source, owner)
    host_wheels = _prepare_host_wheels(source, downloads, evidence)
    host_python = _preflight_host_python(commands, source, owner)
    flags = ['-target', TARGET, '-isysroot', tc['sdk_path'], '-O3', '-fPIC']
    commands.env.update(CC=tc['clang'], CXX=tc['clang++'], OBJC=tc['clang'],
                        AR=tc['ar'], RANLIB=tc['ranlib'], NM=tc['nm'], STRIP=tc['strip'],
                        CFLAGS=shlex.join(flags), CXXFLAGS=shlex.join(flags),
                        OBJCFLAGS=shlex.join(flags), CPPFLAGS='-I' + shlex.quote(str(prefix / 'include')),
                        LDFLAGS=shlex.join(_target_link_flags(flags, prefix)),
                        PKG_CONFIG=tc['pkg-config'], PKG_CONFIG_PATH='',
                        PKG_CONFIG_LIBDIR=os.pathsep.join(map(str, (prefix / 'lib/pkgconfig', prefix / 'share/pkgconfig'))))
    dependencies = _build_dependencies(commands, owner, prefix, downloads, specs, tc, flags, key)
    from patch_engine import patch_interpreter, patch_renderer, patch_tcti
    backend_report = {'backend': 'tci', 'kind': 'baseline; production uses TCTI'}
    if backend == 'tcti':
        backend_report = patch_tcti(source, ROOT)
        from tcti_call_contract import prepare
        backend_report['call_contract'] = prepare(source, owner / 'tcti-call-contract')
    else:
        patch_interpreter(source)
    patch_renderer(source, ROOT)
    ui = source / 'contrib/ios-app/qemu-ios-ui.c'
    ui.write_text(ui.read_text(encoding='utf-8') + '\n' +
                  (ROOT / 'firmware/engine/frame-copy.inc').read_text(encoding='utf-8'), encoding='utf-8')
    board = source / 'configs/devices/arm-softmmu/frameprobe.mak'
    requested_configs = models['requested_board_configs'] + [
        item['config'] for item in models['requested_shared_configs']]
    board.write_text(''.join(name + '=y\n' for name in requested_configs), encoding='utf-8')
    diff = commands.run(['git', 'diff', '--binary', '--no-ext-diff'], cwd=source, label='qemu-host-patch-diff')
    qemu['patched_diff_sha256'] = hashlib.sha256(diff.encode()).hexdigest()
    generated = ['hw/arm/gles-host-onios.c.inc', 'hw/arm/onios-surface.inc',
                 'hw/arm/eagl-platform.h', 'configs/devices/arm-softmmu/frameprobe.mak']
    if backend == 'tcti':
        generated += [str(path.relative_to(source)).replace('\\', '/')
                      for path in sorted((source / 'tcg/aarch64-tcti').iterdir()) if path.is_file()]
    else:
        generated.append('tcg/onios-tci-dispatch.inc')
    qemu['generated_inputs'] = {name: _sha(source / name) for name in generated}
    build = owner / 'qemu-build'
    if build.exists():
        shutil.rmtree(_inside(build, owner))
    build.mkdir()
    native_cc = shlex.join([tc['native_clang'], '-isysroot', tc['native_sdk_path']])
    configure = [source / 'configure', '--target-list=arm-softmmu', '--cpu=aarch64',
                 '--cross-prefix=', '--host-cc=' + native_cc, '--python=' + sys.executable,
                 '--cc=' + tc['clang'], '--cxx=' + tc['clang++'], '--objcc=' + tc['clang'],
                 '--extra-cflags=' + shlex.join(flags + ['-I' + str(prefix / 'include'), '-ferror-limit=0']),
                 '--extra-cxxflags=' + shlex.join(flags), '--extra-objcflags=' + shlex.join(flags),
                 '--extra-ldflags=' + shlex.join(_target_link_flags(flags, prefix, ['-lcrypto'])),
                 '--enable-tcg', '--enable-pixman',
                 '--without-default-devices', '--with-devices-arm=frameprobe',
                 '--without-default-features', '--disable-docs', '--disable-tools',
                 '--disable-guest-agent', '--disable-plugins', '--disable-hvf',
                 '--disable-cocoa', '--disable-slirp', '--disable-rust', '--disable-modules',
                 '--enable-fdt=internal', '--audio-drv-list=', '--disable-werror',
                 '--disable-download', '-Doptimization=3', '-Dcoroutine_backend=sigaltstack']
    if backend == 'tcti':
        configure += ['-Dtcg_threaded_interpreter=true', '-Dtcg_interpreter=false']
    else:
        configure.append('--enable-tcg-interpreter')
    commands.run(configure, cwd=build, label='qemu-configure')
    host_python['configure_venv'] = _host_python_snapshot(
        commands, _venv_python(build / 'pyvenv'), build, 'host-python-configure-installed')
    _json(evidence / 'host-python-preflight.json', host_python)
    commands.run([tc['ninja'], '-C', build, 'reconfigure'], cwd=owner, label='qemu-reconfigure')
    config = (build / 'config-host.h').read_text(encoding='utf-8')
    devices = (build / 'arm-softmmu-config-devices.h').read_text(encoding='utf-8')
    cross_config = (build / 'config-meson.cross').read_text(encoding='utf-8')
    enabled = 'CONFIG_TCG_THREADED_INTERPRETER' if backend == 'tcti' else 'CONFIG_TCG_INTERPRETER'
    disabled = 'CONFIG_TCG_INTERPRETER' if backend == 'tcti' else 'CONFIG_TCG_THREADED_INTERPRETER'
    if not _defined(config, enabled):
        raise RuntimeError('QEMU did not configure its selected no-JIT interpreter backend')
    if _defined(config, 'CONFIG_HVF') or _defined(config, disabled):
        raise RuntimeError('Unexpected execution backend in the standalone Simulator engine')
    missing_configs = [name for name in requested_configs + models['required_automatic_configs']
                       if not _defined(devices, name)]
    if missing_configs:
        raise RuntimeError('Portable UI production compile closure is incomplete: ' + repr(missing_configs))
    if not re.search(r'^needs_exe_wrapper\s*=\s*true\s*$', cross_config, re.M):
        raise RuntimeError('QEMU cross configuration may execute Simulator build probes')
    options = json.loads(commands.run([tc['meson'], 'introspect', '--buildoptions', build],
                                     cwd=owner, label='qemu-build-options'))
    actual_options = {item['name']: item['value'] for item in options}
    if str(actual_options.get('optimization')) != '3' or actual_options.get('tcg_interpreter') is not (backend == 'tci'):
        raise RuntimeError('QEMU Meson options do not select the optimized interpreter')
    if backend == 'tcti' and actual_options.get('tcg_threaded_interpreter') is not True:
        raise RuntimeError('QEMU Meson did not select the production TCTI backend')
    target = 'qemu-system-arm-unsigned'
    direct = _query_inputs(commands.run([tc['ninja'], '-t', 'query', target],
                                       cwd=build, label='qemu-link-input-query'))
    if any(Path(item).name == target for item in direct):
        raise RuntimeError('Unexpected recursive executable link dependency')
    # Compile every actual edge input, including link-control files, without
    # linking or running the CLI target itself.
    commands.run([tc['ninja'], '-k0', '-j2', *direct], cwd=build, label='qemu-input-build')
    link, ninja_commands, database = _link_command(commands, build, target, tc['ninja'])
    if Path(link[0]).absolute() not in (Path(tc['clang']).absolute(), Path(tc['clang++']).absolute()):
        raise RuntimeError('Unexpected link driver/wrapper in the real QEMU target')
    main_objects = [arg for arg in link if arg.endswith('system_main.c.o')]
    if len(main_objects) != 1:
        raise RuntimeError('Cannot identify exactly one real system/main.c link input')
    main_object = main_objects[0]
    models = _verify_model_closure(commands, build, link, ninja_commands, models, tc['nm'])
    for name in ('hw_arm_gles-host.c.o', 'hw_arm_gles-host-eagl.c.o', 'libltm-pvrtc.a'):
        if name not in ninja_commands:
            raise RuntimeError('Native renderer/C++ closure is missing: ' + name)
    if '-DIT_HAVE_AVCODEC' in ninja_commands or '-DIT_HAVE_MEDIA' in ninja_commands:
        raise RuntimeError('Unexpected optional codec bridge in the authored-ROM engine')
    backend_source = 'tcg/tcg.c' if backend == 'tcti' else 'tcg/tci.c'
    engine_commands = [line for line in ninja_commands.splitlines() if backend_source in line and ' -c ' in line]
    if len(engine_commands) != 1 or re.findall(r'(?<!\S)-O([0-3sz])(?:\s|$)', engine_commands[0])[-1:] != ['3']:
        raise RuntimeError('Actual interpreter compile command does not end in -O3')
    if backend == 'tcti':
        gadgets = [line for line in ninja_commands.splitlines()
                   if 'aarch64-tcti/tcti_' in line and '_gadgets.c' in line and ' -c ' in line]
        if len(gadgets) != 27:
            raise RuntimeError('Expected exactly 27 compiled production TCTI gadget units')
        backend_report['compiled_gadget_units'] = len(gadgets)
    if Path(link[0]).absolute() != Path(tc['clang++']).absolute() and '-lc++' not in link:
        raise RuntimeError('Preserved PVRTC closure has lost its C++ runtime/link driver')
    cflags = shlex.split(commands.run([tc['pkg-config'], '--cflags', 'glib-2.0', 'pixman-1'],
                                     cwd=build, label='embedding-cflags'))
    includes = [build, build / 'qapi', build / 'trace', build / 'ui', source, source / 'include',
                source / 'contrib/ios-app', source / 'contrib/macos-app',
                source / 'host/include/aarch64', source / 'host/include/generic', source / 'tcg/tci']
    glue = [source / 'contrib/ios-app/qemu-ios-entry.c', source / 'contrib/ios-app/qemu-ios-ui.c',
            source / 'contrib/macos-app/qemu-macos-extras.c', ROOT / 'firmware/engine/scheduling.c']
    objects, glue_records = [], []
    for path in glue:
        obj = build / (path.stem + '.o')
        args = [tc['clang'], *flags, '-std=gnu11', '-D_GNU_SOURCE', '-D_FILE_OFFSET_BITS=64',
                *[item for include in includes for item in ('-I', str(include))],
                *cflags, '-c', path, '-o', obj]
        commands.run(args, cwd=build, label='embedding-' + path.stem)
        objects.append(obj)
        glue_records.append({'source': str(path), 'source_sha256': _sha(path),
                             'object': _audit_binary(obj), 'command': list(map(str, args))})
    exports = build / 'frameprobe-exports.txt'
    exports.write_text(''.join('_' + name + '\n' for name in EXPORTS), encoding='utf-8')
    library = build / 'libFirmwareFrameProbe.dylib'
    original_artifacts = _artifact_inputs(link, build)
    audited = [_audit_binary(path) for path in original_artifacts if path != (build / main_object).resolve()]
    final_link = _relink(link, main_object, objects, library, exports)
    commands.run(final_link, cwd=build, label='embedding-link')
    artifact = _audit_binary(library)
    defined = commands.run([tc['nm'], '-gUj', library], cwd=build, label='engine-defined-symbols')
    exported = sorted(line.strip() for line in defined.splitlines() if line.strip())
    if exported != sorted('_' + name for name in EXPORTS):
        raise RuntimeError('Simulator dylib does not expose exactly its reviewed ABI: ' + repr(exported))
    load_commands = commands.run([tc['otool'], '-l', library], cwd=build, label='engine-load-commands')
    if INSTALL_NAME not in load_commands:
        raise RuntimeError('Simulator dylib install_name differs from the host contract')
    runtime = commands.run([tc['otool'], '-L', library], cwd=build, label='engine-runtime-dependencies')
    for line in runtime.splitlines()[1:]:
        value = line.strip().split(' (', 1)[0]
        if value != INSTALL_NAME and not value.startswith(('/System/Library/', '/usr/lib/')):
            raise RuntimeError('Unbundled host/third-party dynamic dependency: ' + value)
    leaves = commands.run([tc['ninja'], '-t', 'inputs', target], cwd=build, label='qemu-transitive-inputs')
    transitive = []
    for value in leaves.splitlines():
        if value.strip():
            path = (build / value.strip()).resolve()
            if path.is_file():
                transitive.append({'path': str(path), 'sha256': _sha(path)})
    configuration = {}
    for name in ('config-host.h', 'arm-softmmu-config-devices.h', 'arm-softmmu-config-target.h',
                 'config-meson.cross', 'config-meson.native', 'build.ninja'):
        path = build / name
        if not path.is_file():
            raise RuntimeError('Missing actual QEMU build configuration: ' + name)
        shutil.copy2(path, evidence / ('engine-' + name))
        configuration[name] = {'sha256': _sha(path), 'path': str(path)}
    metadata = {
        'schema': 1, 'status': 'compiled-only; no engine/Simulator/ROM executed',
        'source_dir': str(source), 'sdk_path': tc['sdk_path'], 'sdk_version': tc['sdk_version'],
        'target': TARGET, 'backend': backend, 'backend_report': backend_report,
        'library': artifact, 'install_name': INSTALL_NAME, 'exports': exported,
        'toolchain': tc, 'recipe_key': key, 'recipe': recipe, 'prefix': str(prefix),
        'target_link_flags': shlex.split(commands.env['LDFLAGS']),
        'work_dir': str(owner), 'dependencies': dependencies, 'qemu': qemu,
        'host_python_wheelhouse': host_wheels, 'host_python': host_python,
        'host_syntax_preflight': host_syntax,
        'compiled_models': models,
        'qemu_subprojects': subprojects, 'configure_command': list(map(str, configure)),
        'meson_build_options': options, 'configuration': configuration,
        'host_macros': re.findall(r'^#define[ \t]+(\w+)(?:[ \t]+([^\n]+))?', config, re.M),
        'device_macros': re.findall(r'^#define[ \t]+(\w+)(?:[ \t]+([^\n]+))?', devices, re.M),
        'original_link': link, 'final_link': final_link, 'link_artifacts': audited,
        'embedding_objects': glue_records, 'transitive_inputs': transitive,
        'compile_database_entries': len(database), 'runtime_dependencies': runtime,
        'commands_receipt': str(evidence / 'engine-build-commands.json'),
        'guest_inputs': 'none; authored-ROM construction is owned by the caller',
        'runtime_contract': {'machine': 'iPod-Touch', 'amc-mode': 'handshake',
                             'accel': 'tcg,thread=multi', 'display': 'none'},
    }
    _json(evidence / 'simulator-engine.json', metadata)
    return library, metadata
