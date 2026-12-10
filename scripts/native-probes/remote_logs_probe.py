"""Run the production iOS27 log sender against the actual Python collector."""
from pathlib import Path
import json
import os
import sys
import time
sys.path.insert(0, str(Path(os.environ['GITHUB_WORKSPACE']) / 'tools/live-logs'))
from collector import Collector
import simulator_probe as probe

folder = probe.REPORTS / 'synthetic-remote-logs'
folder.mkdir(parents=True, exist_ok=True)
collector = Collector(folder / 'received', '127.0.0.1', 27891)
collector.start()
started = time.monotonic()
passed = False
try:
    device = probe.prepare_device()
    probe.stop_host()
    data = Path(probe.call('xcrun', 'simctl', 'get_app_container', device, probe.IDENTIFIER, 'data'))
    env = dict(os.environ, SIMCTL_CHILD_OLDNEWIOS_REMOTE_LOG_IP='127.0.0.1')
    env.pop('SIMCTL_CHILD_OLDNEWIOS_PROBE_APP', None)
    probe.remember_host(probe.fresh_launch(device, env, data / 'Documents'))
    event = collector.events.get(timeout=35)
    report = event['report']
    assert report.startswith('OldNewiOS diagnostic report\n')
    assert probe.compiled_commit() in report
    assert all(name in report for name in ['touchHLE_log.txt', 'touchhle-host.log', 'touchhle-host-previous.log'])
    assert len(report.encode('utf-8')) < 1024 * 1024
    passed = True
    print('[CI-REMOTE-LOGS-TEST] production iOS27 sender connected to Python collector and delivered UTF-8 report, exact build identity and bounded current/previous log tails', flush=True)
finally:
    probe.stop_host()
    collector.close()
    (folder / 'result.json').write_text(json.dumps(dict(synthetic_api_test=True, suite='remote-logs',
        passed=passed, core_commit=probe.compiled_commit(), game_execution=False,
        seconds=time.monotonic()-started), indent=2)+'\n')
