"""CPU report-contract controls only; no native/guest execution evidence."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts/firmware'))
import simulator_cpu_check as probe


def completed():
    return {
        'phase': 'completed', 'result': 'pass',
        'semihost': probe.EXPECTED.decode(),
        'expectedSemihost': probe.EXPECTED.decode(),
        'engineStarted': True, 'engineExited': True, 'engineJoined': True,
        'engineExit': 0, 'guestCodeExecuted': True,
        'appleFirmwareExecuted': False, 'requestedAccel': 'tcg,thread=multi',
    }


class CompletionTests(unittest.TestCase):
    def test_boolean_and_exact_legacy_integer_one(self):
        for value in (True, 1):
            state = completed()
            state['guestCodeExecuted'] = value
            self.assertIs(probe.validate_completion(state), state)

    def test_execution_flag_does_not_accept_truthiness(self):
        for value in (False, 0, 2, -1, 1.0, '1', 'true', None, [], {}):
            with self.subTest(value=value):
                state = completed()
                state['guestCodeExecuted'] = value
                with self.assertRaises(RuntimeError):
                    probe.validate_completion(state)

    def test_all_execution_and_join_evidence_is_still_required(self):
        for field in ('engineStarted', 'engineExited', 'engineJoined'):
            for value in (False, 1, None):
                with self.subTest(field=field, value=value):
                    state = completed()
                    state[field] = value
                    with self.assertRaises(RuntimeError):
                        probe.validate_completion(state)

    def test_exit_zero_is_an_integer_not_false(self):
        for value in (False, True, 1, -1, 0.0, '0', None):
            state = completed()
            state['engineExit'] = value
            with self.assertRaises(RuntimeError):
                probe.validate_completion(state)

    def test_full_independent_cpu_oracle_is_required(self):
        self.assertEqual(len(probe.EXPECTED), 29)
        self.assertEqual(len(probe.EXPECTED[:-1]), 28)
        for field in ('semihost', 'expectedSemihost'):
            for value in ('', probe.EXPECTED[:-1].decode(),
                          probe.EXPECTED.decode().replace('d', 'D'), 'ABCE'):
                state = completed()
                state[field] = value
                with self.assertRaises(RuntimeError):
                    probe.validate_completion(state)

    def test_phase_scope_and_configuration_are_required(self):
        for field, value in (('phase', 'running'), ('result', 'fail'),
                             ('appleFirmwareExecuted', True),
                             ('appleFirmwareExecuted', 0),
                             ('requestedAccel', 'tcg,thread=single')):
            state = completed()
            state[field] = value
            with self.assertRaises(RuntimeError):
                probe.validate_completion(state)

    def test_non_objects_are_rejected(self):
        for value in (None, [], 'pass', 1, True):
            with self.assertRaises(RuntimeError):
                probe.validate_completion(value)


if __name__ == '__main__':
    unittest.main()
