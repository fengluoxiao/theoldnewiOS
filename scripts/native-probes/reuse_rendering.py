"""Observe original public fixtures on one attested, unchanged iOS27 host.

All launch settings are ordinary user-selectable options. Native accessibility
input only operates the actual score-upload dialog; guest code stays unchanged.
"""
from pathlib import Path
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys

REPO = Path(__file__).resolve().parents[2]
TEMPLATES = Path(__file__).resolve().parent
WORK = REPO / 'build/native-probes'
DOODLE = ['DoodleJump1.23.ipa']
OTHER = []


def prepare(run_id):
    os.chdir(REPO)
    WORK.mkdir(parents=True, exist_ok=True)
    for path in TEMPLATES.iterdir():
        if path.is_file():
            shutil.copy2(path, WORK / path.name)
    (WORK / 'source').symlink_to(REPO, target_is_directory=True)
    from replay_host import fetch, recover
    fetch(run_id)
    records = json.loads((WORK / 'public-manifest.json').read_text())
    records = [record for record in records if record['fixture'] in DOODLE + OTHER]
    assert {record['fixture'] for record in records} == set(DOODLE + OTHER)
    plans = json.loads((WORK / 'input-plan.json').read_text())
    for record in records:
        if record['fixture'] in DOODLE:
            record['observation'] = 180
            record['launch_options'] = ['--force-composition', '--no-ios-es2-direct-present']
            plans[record['fixture']] = [dict(seconds=70, kind='click', start=[.33, .31]), dict(seconds=110, kind='click', start=[.50,.46]), dict(seconds=130,kind='click',start=[.50,.38])]
    (WORK / 'public-manifest.json').write_text(json.dumps(records, indent=2) + '\n')
    (WORK / 'fixtures-new.json').write_text(json.dumps(records, indent=2) + '\n')
    (WORK / 'input-plan.json').write_text(json.dumps(plans, indent=2) + '\n')
    from bootstrap import download
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(download, records))
    devices = subprocess.check_output(['xcrun', 'simctl', 'list', 'devices', 'available', '--json'], text=True)
    (WORK / 'devices.json').write_text(devices)
    subprocess.run([sys.executable, 'simulator_probe.py', 'select'], cwd=WORK, check=True)
    recover()


def observe(phase):
    assert phase in ['doodle', 'direct', 'uncapped', 'remaining']
    reports = WORK / 'simulator-reports'
    lane = reports / phase
    lane.mkdir(exist_ok=True)
    shutil.copy2(reports / 'device.json', lane / 'device.json')
    cases = DOODLE if phase == 'doodle' else DOODLE[:1] if phase in ['direct','uncapped'] else OTHER
    path = WORK / 'public-manifest.json'
    records = json.loads(path.read_text())
    if phase in ['direct','uncapped']:
        for record in records:
            if record['fixture'] in cases:
                record['launch_options'] = ['--ios-es2-direct-present', '--no-force-composition']
                if phase=='uncapped':record['launch_options'].append('--fps-limit=off')
        path.write_text(json.dumps(records, indent=2) + '\n')
    env = dict(os.environ, OLDNEWIOS_REPORT_LANE=phase,
               OLDNEWIOS_PROBE_SELECTION='compatibility-batch',
               OLDNEWIOS_PROBE_CASES=json.dumps(cases))
    result = subprocess.run([sys.executable, '-u', 'simulator_probe.py', 'run'], cwd=WORK, env=env)
    raise SystemExit(result.returncode)


if __name__ == '__main__':
    if sys.argv[1] == 'prepare':
        prepare(sys.argv[2])
    else:
        observe(sys.argv[1])
