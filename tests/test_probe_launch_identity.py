"""Tooling protocol checks only; these do not run or validate any iOS app."""
import importlib.util
from pathlib import Path
import subprocess
import tempfile
import unittest
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('native_probe',Path(__file__).resolve().parents[1]/'scripts/native-probes/simulator_probe.py')
probe=importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class LaunchIdentityTests(unittest.TestCase):
    def test_game_launch_disables_synthetic_modes_and_requests_relaunch(self):
        with patch.object(probe,'call',return_value='app: 42') as command:
            probe.fresh_launch('device',{})
        self.assertIn('--terminate-running-process',command.call_args.args)
        env=command.call_args.kwargs['env']
        self.assertEqual(env['SIMCTL_CHILD_OLDNEWIOS_GLKIT_SELFTEST_ONLY'],'0')
        self.assertEqual(env['SIMCTL_CHILD_OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY'],'0')
        self.assertTrue(env['SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN'])

    def test_only_the_requested_synthetic_suite_is_enabled(self):
        with patch.object(probe,'call',return_value='app: 42') as command:
            probe.fresh_launch('device',{'SIMCTL_CHILD_OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY':'1'})
        env=command.call_args.kwargs['env']
        self.assertEqual(env['SIMCTL_CHILD_OLDNEWIOS_GLKIT_SELFTEST_ONLY'],'0')
        self.assertEqual(env['SIMCTL_CHILD_OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY'],'1')

    def timeout_case(self,token):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        documents=Path(temp.name)
        (documents/'touchhle-host.log').write_text(f'[CI-LAUNCH-IDENTITY] token={token} app=fixture.app glkit=0 filesystem=0 pid=42\n')
        return documents,{'SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN':'expected'}

    def test_timeout_accepts_the_current_native_token_and_live_pid(self):
        documents,env=self.timeout_case('expected')
        with patch.object(probe,'call',side_effect=subprocess.TimeoutExpired('simctl',90)),patch.object(probe.os,'kill') as alive:
            result=probe.fresh_launch('device',env,documents)
        self.assertEqual(result,probe.IDENTIFIER+': 42')
        alive.assert_called_once_with(42,0)

    def test_timeout_rejects_a_previous_process_log(self):
        documents,env=self.timeout_case('previous')
        with patch.object(probe,'call',side_effect=subprocess.TimeoutExpired('simctl',90)),patch.object(probe.os,'kill') as alive:
            with self.assertRaises(subprocess.TimeoutExpired):probe.fresh_launch('device',env,documents)
        alive.assert_not_called()

    def test_timeout_rejects_a_process_that_has_exited(self):
        documents,env=self.timeout_case('expected')
        with patch.object(probe,'call',side_effect=subprocess.TimeoutExpired('simctl',90)),patch.object(probe.os,'kill',side_effect=ProcessLookupError):
            with self.assertRaises(ProcessLookupError):probe.fresh_launch('device',env,documents)


if __name__=='__main__':unittest.main()
