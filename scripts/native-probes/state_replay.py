"""Observe cold/warm starts and real cross-version saves on native iOS27.

Only the normal host launcher and original SHA-pinned IPAs are used. No guest
data is fabricated, repaired, or included in artifacts; save inventories contain
relative names, lengths and SHA256 only. This is a diagnostic, not a workaround.
"""
from pathlib import Path
import hashlib,json,sys,urllib.request
import simulator_probe as probe

LEGACY=dict(fixture='AngryBirds1.0.ipa',
    url='https://archive.org/download/angry-birds-1.0_202602/AngryBirds1.0.ipa',
    sha256='34015568a02ec395da034b8d031764a9c439dbf89d8f8830fca966abf0ccb89c')


def inventory(device):
    data=Path(probe.call('xcrun','simctl','get_app_container',device,probe.IDENTIFIER,'data'))
    root=data/'Documents/touchHLE_sandbox'
    return [dict(path=path.relative_to(root).as_posix(),size=path.stat().st_size,
                 sha256=hashlib.sha256(path.read_bytes()).hexdigest())
            for path in sorted(root.rglob('*')) if path.is_file()]


def run(phase):
    assert phase in ['fresh-warm','upgrade']
    manifest=probe.ROOT/'public-manifest.json'
    records=json.loads(manifest.read_text())
    if not any(record['fixture']==LEGACY['fixture'] for record in records):
        records.append(LEGACY);manifest.write_text(json.dumps(records,indent=2)+'\n')
    legacy=probe.ROOT/'fixtures'/LEGACY['fixture']
    if phase=='upgrade':
        if not legacy.exists():
            with urllib.request.urlopen(LEGACY['url'],timeout=120) as response:
                legacy.write_bytes(response.read())
        assert hashlib.sha256(legacy.read_bytes()).hexdigest()==LEGACY['sha256']
    device=probe.prepare_device()
    core=probe.compiled_commit()
    cases=([('state-fresh51','AngryBirds5.1.0.ipa',False,90),
            ('state-warm51','AngryBirds5.1.0.ipa',True,90)] if phase=='fresh-warm' else
           [('state-legacy10','AngryBirds1.0.ipa',False,90),
            ('state-upgrade51','AngryBirds5.1.0.ipa',True,120)])
    outcomes=[]
    for label,fixture,preserve,seconds in cases:
        original=probe.ROOT/'fixtures'/fixture
        record=next(record for record in records if record['fixture']==fixture)
        assert hashlib.sha256(original.read_bytes()).hexdigest()==record['sha256']
        before=inventory(device)
        try:
            result=probe.run_case(device,fixture,1.5,seconds,'state-replay',core,
                preserve_sandbox=preserve,report_name=label,actions_override=[])
        finally:probe.stop_host()
        after=inventory(device)
        (probe.REPORTS/label/'save-inventory.json').write_text(json.dumps(
            dict(before=before,after=after,preserved=preserve),indent=2)+'\n')
        outcomes.append(result)
        (probe.REPORTS/('state-'+phase+'.json')).write_text(json.dumps(outcomes,indent=2)+'\n')
    # Complete all observations before reporting execution failures.
    if not all(result['execution_receipt_passed'] for result in outcomes):
        raise SystemExit('State replay failed; inspect individual screenshots and logs')


if __name__=='__main__':run(sys.argv[1])
