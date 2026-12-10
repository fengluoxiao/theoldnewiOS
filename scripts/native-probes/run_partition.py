"""Honor a requested batch in both observation stages without extra fixtures."""
import json
import os
from pathlib import Path
import subprocess
import sys

phase = sys.argv[1]
assert phase in ('first', 'rest', 'all')
env = dict(os.environ)
custom = env.get('OLDNEWIOS_CUSTOM_CASES', '')
if custom:
    cases = json.loads(custom)
    assert isinstance(cases, list) and len(cases) == len(set(cases))
    # Long profiling observations publish the first original immediately;
    # the rest keep running in the same job without another build.
    early = 1 if env.get('OLDNEWIOS_EXTERNAL_SAMPLE') == '1' else 3
    selected = cases if phase == 'all' else cases[:early] if phase == 'first' else cases[early:]
    if not selected:
        print('No remaining cases in this observation stage.', flush=True)
        raise SystemExit(0)
    env['OLDNEWIOS_PROBE_CASES'] = json.dumps(selected)
selected = json.loads(env['OLDNEWIOS_PROBE_CASES'])
lanes = int(env.get('OLDNEWIOS_NATIVE_LANES', '2'))
assert lanes in (1, 2)
parallel = len(selected) > 1 and lanes == 2
runner = 'parallel_probe.py' if parallel else 'simulator_probe.py'
print('Observing', len(selected), 'originals on', 2 if parallel else 1,
      'native iOS27 simulators; concurrent FPS is not an isolated benchmark.', flush=True)
raise SystemExit(subprocess.run(
    [sys.executable, '-u', str(Path(__file__).with_name(runner))] + ([] if parallel else ['run']),
    env=env).returncode)
