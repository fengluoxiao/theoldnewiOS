"""Native iOS27 app regression using public download sources only.

Downloads must match the pinned original SHA256. No game IPA, extracted
payload or authentication token is published as a repository file/artifact.
"""
from pathlib import Path
import concurrent.futures,hashlib,json,os,shutil,subprocess,sys,urllib.request
REPO=Path(__file__).resolve().parents[2]
TEMPLATES=Path(__file__).resolve().parent
WORK=REPO/'build/native-probes'

def application_records():
    records=json.loads((WORK/'public-manifest.json').read_text())
    return [r for r in records if r['fixture'] in ['DoodleJump1.23.ipa', 'DoodleJump1.28.ipa', 'DoodleJump2.9.ipa', 'DoodleJump3.8.ipa', 'DoodleJump3.14.3.ipa', 'DoodleJumpFree2.0.1.ipa', 'DoodleJumpFree2.4.ipa', 'FruitNinjaFree2.3.2.ipa', 'SubwaySurf1.41.0.ipa', 'SubwaySurf1.59.1.ipa', 'DoodleJump3.11.2-alt.ipa', 'DoodleJump3.15.2.ipa']]
    if os.environ.get('OLDNEWIOS_RENDERING_BATCH')=='1':
        wanted={'FruitNinjaFree2.3.2.ipa', 'DoodleJump1.28.ipa', 'DoodleJump3.8.ipa', 'Jetpack Joyride.ipa', 'DoodleJump2.9.ipa', 'BadPiggies1.6.0.ipa', 'TempleRun2.1.15.1.ipa'}
        return [r for r in records if r['fixture'] in wanted]
    expanded=os.environ.get('OLDNEWIOS_VERSION_MATRIX')=='1'
    if expanded:
        return [r for r in records if r.get('matrix')=='expanded-angry'
                or r['fixture'] in {'AngryBirds5.1.0.ipa','TempleRun2.1.15.1.ipa'}]
    return [r for r in records if r.get('matrix') not in {'expanded-angry','doodle-versions'}]

def download(record):
    name=record['fixture']
    folder=WORK/('fixtures' if name in ['Jetpack Joyride.ipa','AngryBirds5.1.0.ipa'] else 'fixtures-new')
    folder.mkdir(exist_ok=True)
    target=folder/name
    if target.exists() and hashlib.sha256(target.read_bytes()).hexdigest()==record['sha256']:return
    assert record['url'].startswith('https://archive.org/download/')
    partial=target.with_suffix('.partial');digest=hashlib.sha256()
    with urllib.request.urlopen(record['url'],timeout=120) as response,partial.open('wb') as output:
        while data:=response.read(1024*1024):output.write(data);digest.update(data)
    assert digest.hexdigest()==record['sha256'],f'Public fixture differs from pinned original: {name}'
    partial.replace(target)
    print(name,'public original SHA256 verified',record['sha256'],flush=True)

def prepare():
    WORK.mkdir(parents=True,exist_ok=True)
    for path in TEMPLATES.iterdir():
        if path.is_file() and path.name!='bootstrap.py':shutil.copy2(path,WORK/path.name)
    source=WORK/'source'
    if not source.exists():source.symlink_to(REPO,target_is_directory=True)
    records=json.loads((WORK/'public-manifest.json').read_text())
    assert len({item['fixture'] for item in records})==len(records)
    if os.environ.get('OLDNEWIOS_API_ONLY')=='1':
        # Synthetic suites use this bundle for framework metadata only, and
        # return before its guest entry point. No game observation is claimed.
        records=[item for item in records if item['fixture']=='FruitNinjaFree2.3.2.ipa']
        if len(records)!=1:raise SystemExit('Missing synthetic API metadata fixture')
    elif os.environ.get('OLDNEWIOS_DISPATCH_ONLY')=='1':
        records=[item for item in records if item['fixture'] in {'FruitNinjaFree2.3.2.ipa','TalkingTom2.7.ipa'}]
        if len(records)!=2:raise SystemExit('Missing recursion diagnostic fixture or API metadata')
    else:
        records=application_records()
        # The synthetic API process always uses the same metadata fixture,
        # independently of which actual games this batch observes.
        if not any(r['fixture']=='FruitNinjaFree2.3.2.ipa' for r in records):
            records+=[r for r in json.loads((WORK/'public-manifest.json').read_text())
                      if r['fixture']=='FruitNinjaFree2.3.2.ipa']
    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:list(pool.map(download,records))
    devices=subprocess.check_output(['xcrun','simctl','list','devices','available','--json'],text=True)
    (WORK/'devices.json').write_text(devices)
    subprocess.run([sys.executable,'simulator_probe.py','select'],cwd=WORK,check=True)
    if os.environ.get('OLDNEWIOS_REUSE_COMPILED_HOST')!='1':
        subprocess.run([sys.executable,'simulator_probe.py','instrument'],cwd=WORK,check=True)

def aggregate():
    results=[];api_results=[]
    for path in (WORK/'simulator-reports').rglob('result.json'):
        record=json.loads(path.read_text())
        if 'app' in record:results.append(record)
        if record.get('synthetic_api_test'):api_results.append(record)
    wanted={item['fixture'] for item in application_records()}
    api_only=os.environ.get('OLDNEWIOS_API_ONLY')=='1'
    if api_only:wanted=set()
    elif os.environ.get('OLDNEWIOS_DISPATCH_ONLY')=='1':wanted={'TalkingTom2.7.ipa'}
    observed=[item['app'] for item in results]
    failed_apis=[item['suite'] for item in api_results if not item.get('passed',False)]
    failed_apps=[item['app'] for item in results if not item.get('execution_receipt_passed',False)]
    required_apis={'glkit','filesystem'} if api_only or api_results else set()
    observed_apis=[item['suite'] for item in api_results]
    missing_apis=sorted(required_apis-set(observed_apis))
    receipt=dict(results=results,api_results=api_results,failed_apis=failed_apis,failed_apps=failed_apps,
                 api_only=api_only,missing_apis=missing_apis,
                 expected=sorted(wanted),missing=sorted(wanted-set(observed)),
                 duplicate_count=len(observed)-len(set(observed)),
                 visual_review='Screenshots must be reviewed; a running compositor is not proof of game rendering.')
    (WORK/'simulator-reports/all-results.json').write_text(json.dumps(receipt,indent=2)+'\n')
    print(json.dumps(receipt,indent=2),flush=True)
    if set(observed)!=wanted or len(observed)!=len(wanted):
        raise SystemExit('Missing or duplicate app results')
    if missing_apis or len(observed_apis)!=len(set(observed_apis)):
        raise SystemExit('Missing or duplicate native API results')
    if failed_apis or failed_apps:
        raise SystemExit('Failed native probes: '+', '.join(failed_apis+failed_apps))

if __name__=='__main__':{'prepare':prepare,'aggregate':aggregate}[sys.argv[1]]()
