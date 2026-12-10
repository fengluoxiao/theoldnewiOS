"""Honor a requested batch in both observation stages without extra fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys

phase = sys.argv[1]
assert phase in ('first', 'rest')
env = dict(os.environ)
custom = env.get('OLDNEWIOS_CUSTOM_CASES', '')
if custom:
    cases = json.loads(custom)
    assert isinstance(cases, list) and len(cases) == len(set(cases))
    selected = cases[:3] if phase == 'first' else cases[3:]
    if not selected:
        print('No remaining cases in this observation stage.', flush=True)
        raise SystemExit(0)
    env['OLDNEWIOS_PROBE_CASES'] = json.dumps(selected)
raise SystemExit(subprocess.run(
    [sys.executable, '-u', str(Path(__file__).with_name('simulator_probe.py')), 'run'],
    env=env).returncode)
