"""Verifier negative controls only; no guest execution or iOS runtime evidence."""
import copy
from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/firmware'))
import backend_fixtures as backend
import frame_bridge_check as bridge


def states_for(slots=(0, 1, 2, 0, 1, 2, 0)):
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
        for slots in ((0, 1, 2, 0, 1, 2, 0), (0, 1, 0, 1, 0, 1, 0)):
            states, final = states_for(slots)
            leases = []
            for state in states:
                leases.append(bridge.validate_stage(state, state['stage'], leases))
            bridge.validate_completion(final, leases)

    def reject_stage(self, change, index=3):
        states, _ = states_for()
        leases = []
        for state in states[:index]:
            leases.append(bridge.validate_stage(state, state['stage'], leases))
        bad = states[index]
        change(bad)
        with self.assertRaises(RuntimeError):
            bridge.validate_stage(bad, bridge.STAGES[index][0], leases)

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
                bridge.validate_completion(bad_final, bad_leases)


if __name__ == '__main__':
    unittest.main()
