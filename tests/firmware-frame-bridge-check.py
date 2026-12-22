"""Verifier negative controls only; no guest execution or iOS runtime evidence."""
import copy
import ast
import plistlib
from pathlib import Path
import re
import sys
import tempfile
import subprocess
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/firmware'))
import backend_fixtures as backend
import frame_bridge_check as bridge

EXPECTED_FIXTURES = {
    'lcd': ('display.rom', ''),
    'gles-surface': ('gles-surface.rom', 'PH'),
    'gles-mmu': ('gles-mmu.rom', 'MPH'),
    'gles-mmu-fault': ('gles-mmu-fault.rom', 'MFTWPH'),
}


def states_for(slots=(0, 1, 2, 0, 1, 2, 0), fixture_kind='lcd'):
    states, leases, previous, releases = [], [], {}, {}
    for index, ((stage, _), slot) in enumerate(zip(bridge.STAGES, slots)):
        prior = previous.get(slot)
        if prior:
            releases[slot] += 1
        else:
            releases[slot] = 0
        lease = {
            'stage': stage, 'serial': index + 10, 'slotIndex': slot,
            'freeSlotMaskBeforeAcquire': 1 << slot,
            'busySlotMaskAfterCommit': 7,
            'providerReleasesBeforeAcquire': releases[slot],
            'slotReused': prior is not None,
            'slotPreviousStage': prior['stage'] if prior else '',
        }
        leases.append(lease)
        previous[slot] = lease
        states.append({
            'phase': 'presented', 'result': 'pending', 'stage': stage,
            'width': 320, 'height': 480, 'pixelMatches': 153600, 'CGImage': True,
            'runtimeEnvironment': bridge.RUNTIME_ENVIRONMENT,
            'requestedAccel': 'tcg,thread=multi', 'serial': lease['serial'],
            'semihost': bridge.EXPECTED_STREAM[:index + 1],
            'fixtureKind': fixture_kind,
            'protocolPreamble': EXPECTED_FIXTURES[fixture_kind][1],
            'glesPresentProfile': '' if fixture_kind == 'lcd' else '1',
            'glesForegroundRequested': fixture_kind != 'lcd',
            'guestUserSemihostingRequested': fixture_kind != 'lcd',
            'framePoolSlots': 3, 'slotLease': copy.deepcopy(lease),
            'frameCount': len(leases), 'frameLeases': copy.deepcopy(leases),
            'slotReuseCount': sum(item['slotReused'] for item in leases),
        })
    final = copy.deepcopy(states[-1])
    final.update(phase='completed', result='pass', engineExit=0, engineExited=True,
                 semihost=bridge.EXPECTED_STREAM)
    return states, final


class FrameVerifierTests(unittest.TestCase):
    def test_seven_distinct_guest_stages_share_the_rom_contract(self):
        self.assertEqual(bridge.EXPECTED_STREAM.encode(), backend.EXPECTED_STREAM)
        self.assertEqual(bridge.STAGES, tuple((m.decode(), c) for m, c in backend.STAGES))
        source = (ROOT / 'tests/firmware-backend-display.S').read_text()
        markers = re.findall(r"mov r0, #'([A-Z])'", source)
        self.assertEqual(''.join(markers), 'ABCDEFGZ')
        colors = re.findall(r'ldr r0, =(0x[0-9a-f]+)\s+bl fill_frame', source)
        self.assertEqual([int(color, 16) for color in colors],
                         [(r << 16) | (g << 8) | b for _, (r, g, b) in bridge.STAGES])
        self.assertGreater(len(bridge.STAGES), 2 * bridge.FRAME_POOL_SLOTS)

    def test_valid_three_slot_and_two_slot_recycling(self):
        for kind in EXPECTED_FIXTURES:
            for slots in ((0, 1, 2, 0, 1, 2, 0), (0, 1, 0, 1, 0, 1, 0)):
                states, final = states_for(slots, kind)
                leases = []
                for state in states:
                    leases.append(bridge.validate_stage(state, state['stage'], leases, kind))
                bridge.validate_completion(final, leases, kind)

    def reject_stage(self, change, index=3, fixture_kind='lcd'):
        states, _ = states_for(fixture_kind=fixture_kind)
        leases = []
        for state in states[:index]:
            leases.append(bridge.validate_stage(state, state['stage'], leases, fixture_kind))
        bad = states[index]
        change(bad)
        with self.assertRaises(RuntimeError):
            bridge.validate_stage(bad, bridge.STAGES[index][0], leases, fixture_kind)

    def test_reuse_without_new_provider_callback_fails(self):
        self.reject_stage(lambda state: state['slotLease'].update(providerReleasesBeforeAcquire=0))

    def test_slot_was_busy_before_acquire_fails(self):
        self.reject_stage(lambda state: state['slotLease'].update(freeSlotMaskBeforeAcquire=0))

    def test_slot_was_free_after_commit_fails(self):
        self.reject_stage(lambda state: state['slotLease'].update(busySlotMaskAfterCommit=6))

    def test_extra_slot_cannot_substitute_for_recycling(self):
        self.reject_stage(lambda state: state['slotLease'].update(slotIndex=3))
        self.reject_stage(lambda state: state.update(framePoolSlots=7))

    def test_stale_serial_pixels_and_stage_fail(self):
        for change in (lambda state: state.update(serial=12),
                       lambda state: state.update(pixelMatches=153599),
                       lambda state: state.update(stage='C'),
                       lambda state: state.update(CGImage=False)):
            self.reject_stage(change)

    def test_fabricated_history_and_boolean_integer_fail(self):
        for change in (lambda state: state.update(frameLeases=[]),
                       lambda state: state.update(slotReuseCount=0),
                       lambda state: state['slotLease'].update(slotPreviousStage='B'),
                       lambda state: state['slotLease'].update(slotIndex=False)):
            self.reject_stage(change)

    def test_three_frames_and_old_end_marker_cannot_pass(self):
        states, final = states_for()
        leases = [state['slotLease'] for state in states]
        for bad_final, bad_leases in ((dict(final, semihost='ABCE'), leases),
                                      (final, leases[:3]),
                                      (dict(final, slotReuseCount=0), leases),
                                      (dict(final, engineExited=False), leases),
                                      (dict(final, engineExit=1), leases)):
            with self.assertRaises(RuntimeError):
                bridge.validate_completion(bad_final, bad_leases, 'lcd')

    def test_gles_wire_preamble_and_explicit_controls_are_required(self):
        for field, value in (('fixtureKind', 'lcd'), ('protocolPreamble', ''),
                             ('protocolPreamble', 'P'), ('glesPresentProfile', ''),
                             ('glesForegroundRequested', False),
                             ('glesForegroundRequested', 1),
                             ('guestUserSemihostingRequested', False),
                             ('guestUserSemihostingRequested', 1)):
            self.reject_stage(lambda state, f=field, v=value: state.update({f: v}),
                              fixture_kind='gles-surface')

    def test_mmu_fixture_requires_its_guest_guard_and_protocol_markers(self):
        for preamble in ('', 'PH', 'M', 'MP', 'PMH', 'MPH!'):
            self.reject_stage(lambda state, p=preamble: state.update(protocolPreamble=p),
                              fixture_kind='gles-mmu')
        states, final = states_for(fixture_kind='gles-mmu')
        final['protocolPreamble'] = 'PH'
        with self.assertRaises(RuntimeError):
            bridge.validate_completion(final, [s['slotLease'] for s in states], 'gles-mmu')

    def test_unknown_fixture_never_falls_back_to_lcd(self):
        for kind in ('gles-mmu-typo', '', None, 1):
            with self.assertRaises(RuntimeError):
                bridge.fixture_spec(kind)

    def test_fault_fixture_requires_all_three_retry_guards(self):
        for preamble in ('MPH', 'MFPH', 'MFTPH', 'MFTW', 'MFWTPH'):
            self.reject_stage(lambda state, p=preamble: state.update(protocolPreamble=p),
                              fixture_kind='gles-mmu-fault')
        hashes = bridge.included_source_hashes('gles-mmu-fault')
        self.assertEqual(hashes, {'tests/firmware-gles-mmu.S': bridge.sha(ROOT / 'tests/firmware-gles-mmu.S')})


def runtime_rules():
    # Read the actual fixed-source log grammar without invoking a compiler.
    # The inputs below are explicitly synthetic parser controls, not GL evidence.
    tree = ast.parse((ROOT / 'scripts/firmware/gles_fixture_contract.py').read_text(encoding='utf-8'))
    function = next(node for node in tree.body if isinstance(node, ast.FunctionDef) and node.name == 'verify')
    report = next(node.value for node in ast.walk(function)
                  if isinstance(node, ast.Assign) and any(
                      isinstance(target, ast.Name) and target.id == 'report' for target in node.targets))
    return {'runtime_log_contract': next(ast.literal_eval(value) for key, value in zip(report.keys, report.values)
                                         if isinstance(key, ast.Constant) and key.value == 'runtime_log_contract')}


class GLESRuntimeLogTests(unittest.TestCase):
    UP = '[gles] host GL up: OpenGL ES-CM 1.1 / Synthetic renderer, present by IOSurface (guest-api=1)\n'
    PROFILE = '[gles-present] path=mapped begin-ns 1 end-ns 2 calls 1 errors 0 retries 0 total-ns 1\n'

    def verdict(self, text):
        with tempfile.TemporaryDirectory(prefix='firmware-gles-log-control-') as directory:
            root = Path(directory).resolve()
            self.assertTrue(root.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            log = root / 'host.log'
            log.write_text(text, encoding='utf-8')
            return bridge.validate_gles_runtime(log, runtime_rules())

    def test_actual_route_is_separate_from_context_advertisement(self):
        for route in ('mapped', 'readback'):
            self.verdict(self.UP + self.PROFILE.replace('path=mapped', 'path=' + route))

    def test_initialization_or_selftest_alone_cannot_pass(self):
        for text in (self.UP, '[FIRMWARE-GRAPHICS] native-es pass\n', self.PROFILE):
            with self.assertRaises(RuntimeError):
                self.verdict(text)

    def test_bad_route_status_and_version_are_rejected(self):
        cases = [self.UP + self.PROFILE.replace('path=mapped', 'path=' + path) for path in ('test', 'invalid')]
        cases += [self.UP + self.PROFILE.replace('calls 1', 'calls 0'),
                  self.UP + self.PROFILE.replace('errors 0', 'errors 1'),
                  self.UP + self.PROFILE + '[gles] version mismatch\n',
                  self.UP + self.UP + self.PROFILE]
        for text in cases:
            with self.assertRaises(RuntimeError):
                self.verdict(text)


class PackagingTests(unittest.TestCase):
    """Exercise real copy/plist/receipt code, mocking only native tool calls."""

    def check_fixture(self, kind, stale_other=False):
        with tempfile.TemporaryDirectory(prefix='firmware-packaging-control-') as directory:
            root = Path(directory).resolve()
            self.assertTrue(root.is_relative_to(Path(tempfile.gettempdir()).resolve()))
            work, evidence = root / 'work', root / 'evidence'
            work.mkdir()
            evidence.mkdir()
            library, rom = root / 'source.dylib', root / 'input.rom'
            library.write_bytes(b'source-control marker; not an executable library')
            rom.write_bytes(('selected fixture ' + kind).encode('ascii'))
            expected = EXPECTED_FIXTURES[kind][0]
            if stale_other:
                app = work / 'FrameBridgeHost.app'
                app.mkdir()
                for other, _ in EXPECTED_FIXTURES.values():
                    if other != expected:
                        (app / other).write_bytes(b'stale unrelated fixture must never supply the receipt')

            def command(args, **kwargs):
                args = list(map(str, args))
                if args == ['xcrun', '--sdk', 'iphonesimulator', '-f', 'clang']:
                    return 0, 'source-control-clang\n'
                self.assertEqual(args[0], 'codesign')
                return 0, ''

            def compile_control(args, log, timeout, env=None):
                self.assertEqual(args[0], 'source-control-clang')
                binary = Path(args[args.index('-o') + 1])
                binary.write_bytes(b'source-control marker; not an executable app')
                Path(log).write_text('Mocked compiler; no native code built or executed.', encoding='utf-8')
                return ''

            engine = {'sdk_path': str(root / 'unused-sdk'), 'sdk_version': '27.1',
                      'source_dir': str(root / 'unused-qemu')}
            with mock.patch.object(bridge.graphics, 'command', side_effect=command), \
                    mock.patch.object(bridge, 'logged', side_effect=compile_control):
                app, receipt = bridge.build_app(library, engine, rom, kind, work, evidence)
            self.assertEqual((app / expected).read_bytes(), rom.read_bytes())
            self.assertEqual(receipt['rom_sha256'], bridge.sha(rom))
            self.assertEqual(receipt['rom_sha256'], bridge.sha(app / expected))
            with (app / 'Info.plist').open('rb') as stream:
                info = plistlib.load(stream)
            self.assertEqual(info['ONIOSFixtureKind'], kind)

    def test_lcd_selected_resource_and_receipt_agree(self):
        self.check_fixture('lcd')

    def test_gles_selected_resource_and_receipt_agree(self):
        self.check_fixture('gles-surface')

    def test_mmu_selected_resource_and_receipt_agree(self):
        self.check_fixture('gles-mmu')

    def test_fault_selected_resource_and_receipt_agree(self):
        self.check_fixture('gles-mmu-fault')

    def test_stale_other_resource_cannot_supply_the_hash(self):
        for kind in EXPECTED_FIXTURES:
            self.check_fixture(kind, stale_other=True)


class ScreenshotTransportTests(unittest.TestCase):
    def test_fresh_png_survives_simctl_exit_timeout(self):
        with tempfile.TemporaryDirectory(prefix='firmware-screenshot-control-') as directory:
            root = Path(directory).resolve()
            screenshot, log = root / 'stage-A.png', root / 'capture.log'
            screenshot.write_bytes(b'stale image must be removed first')

            def timed_out(args, path, timeout, env=None):
                self.assertEqual(args[0:4], ['xcrun', 'simctl', 'io', 'SIM'])
                self.assertEqual(timeout, 45)
                screenshot.write_bytes(b'fresh png bytes from simctl' + b'x' * 32)
                raise subprocess.TimeoutExpired(args, timeout)

            with mock.patch.object(bridge, 'logged', side_effect=timed_out):
                result = bridge.capture_simulator_screenshot('SIM', screenshot, log)
            self.assertTrue(result['command_timed_out'])
            self.assertEqual(screenshot.read_bytes(), b'fresh png bytes from simctl' + b'x' * 32)
            self.assertIn('fresh PNG', log.read_text(encoding='utf-8'))

    def test_timeout_without_a_fresh_file_still_fails(self):
        with tempfile.TemporaryDirectory(prefix='firmware-screenshot-control-') as directory:
            root = Path(directory).resolve()
            screenshot, log = root / 'stage-A.png', root / 'capture.log'

            def timed_out(args, path, timeout, env=None):
                raise subprocess.TimeoutExpired(args, timeout)

            with mock.patch.object(bridge, 'logged', side_effect=timed_out):
                with self.assertRaises(subprocess.TimeoutExpired):
                    bridge.capture_simulator_screenshot('SIM', screenshot, log)

    def test_timeout_uses_only_a_fresh_internal_layer_snapshot(self):
        with tempfile.TemporaryDirectory(prefix='firmware-screenshot-control-') as directory:
            root = Path(directory).resolve()
            screenshot = root / 'stage-A.png'
            internal = root / 'internal-stage-A.png'
            log = root / 'capture.log'
            internal.write_bytes(b'fresh internal PNG bytes' + b'x' * 32)

            def timed_out(args, path, timeout, env=None):
                raise subprocess.TimeoutExpired(args, timeout)

            with mock.patch.object(bridge, 'logged', side_effect=timed_out):
                result = bridge.capture_simulator_screenshot('SIM', screenshot, log, internal)
            self.assertEqual(result['source'], 'internal-layer-fallback')
            self.assertEqual(screenshot.read_bytes(), internal.read_bytes())


if __name__ == '__main__':
    unittest.main()
