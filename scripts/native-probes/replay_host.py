"""Reuse an attested native host after CI-only edits; diagnose simulator boot.

Never substitute another runtime build for changed compatibility code.
"""
from pathlib import Path
import hashlib, io, json, os, subprocess, sys, time, urllib.parse, urllib.request, zipfile

REPO=Path(__file__).resolve().parents[2]
WORK=REPO/'build/native-probes'


def command(*args,timeout=90,check=True):
    print('Native recovery:', ' '.join(map(str,args)),flush=True)
    result=subprocess.run(args,capture_output=True,text=True,timeout=timeout)
    print(result.stdout,flush=True)
    if result.stderr:print(result.stderr,flush=True)
    if check:result.check_returncode()
    return result.stdout.strip()


def api(path,raw=False):
    headers={'Accept':'application/vnd.github+json','User-Agent':'OldNewiOS-native-replay'}
    if os.environ.get('GH_TOKEN'):headers['Authorization']='Bearer '+os.environ['GH_TOKEN']
    request=urllib.request.Request('https://api.github.com/repos/'+os.environ['GITHUB_REPOSITORY']+path,headers=headers)
    # urllib drops the Authorization header manually on a cross-host redirect.
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,headers,url):
            redirected=super().redirect_request(req,fp,code,msg,headers,url)
            if redirected and urllib.parse.urlsplit(req.full_url).netloc!=urllib.parse.urlsplit(url).netloc:
                redirected.remove_header('Authorization')
            return redirected
    with urllib.request.build_opener(Redirect()).open(request,timeout=120) as response:data=response.read()
    return data if raw else json.loads(data)


def wait_for_compiled_artifact(run_id, timeout=1200):
    started=time.monotonic()
    while True:
        run=api('/actions/runs/'+run_id)
        artifacts=api('/actions/runs/'+run_id+'/artifacts')['artifacts']
        # Original fixtures can download while this exact source compiles.
        # Never substitute a previous run when the requested build is absent.
        names=[f"native-compiled-host-{run['run_number']}-{run['run_attempt']}",
               f"native-public-apps-{run['run_number']}-{run['run_attempt']}"]
        artifact=next((item for name in names for item in artifacts
                       if item['name']==name and not item.get('expired',False)),None)
        if artifact:return run,artifact
        if run['status']=='completed':
            raise RuntimeError(f"Source run {run_id} completed without its compiled host: {run['conclusion']}")
        if time.monotonic()-started>=timeout:
            raise TimeoutError(f"Source run {run_id} did not publish its compiled host within {timeout}s")
        print(f"Waiting for the exact compiled iOS27 host from run {run_id}; source status={run['status']}",flush=True)
        time.sleep(30)


def fetch(run_id):
    assert run_id.isdigit()
    run,artifact=wait_for_compiled_artifact(run_id)
    archive=api('/actions/artifacts/'+str(artifact['id'])+'/zip',raw=True)
    assert 'sha256:'+hashlib.sha256(archive).hexdigest()==artifact['digest']
    with zipfile.ZipFile(io.BytesIO(archive)) as outer:
        assert outer.testzip() is None
        prefix='' if artifact['name'].startswith('native-compiled-host-') else 'dist/'
        manifest=json.loads(outer.read(prefix+'build-manifest.json'))
        host=outer.read(prefix+'OldNewiOS-simulator.zip')
    source=manifest['commit']
    assert source==run['head_sha'] and len(source)==40
    assert manifest['sdk']=='iphonesimulator' and str(manifest['sdk_version']).startswith('27.')
    assert manifest['cpu_backend']=='interpreter' and manifest['guest_jit'] is False and manifest['guest_aot'] is False
    command('git','fetch','--depth','1','origin',source)
    changes=command('git','diff','--name-only',source,'HEAD','--','runtime','ios','engine','scripts').splitlines()
    assert all(path.startswith('scripts/native-probes/') for path in changes),changes
    target=REPO/'build/runtime/build/host-iphonesimulator/Build/Products/Release-iphonesimulator'
    target.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(host)) as inner:
        assert inner.testzip() is None
        for entry in inner.infolist():
            path=(target/entry.filename).resolve()
            assert path.is_relative_to(target.resolve())
            assert entry.filename.startswith('OldNewiOS.app/')
        packed=WORK/'reused-native-host.zip';packed.parent.mkdir(parents=True,exist_ok=True);packed.write_bytes(host)
    command('ditto','-x','-k',str(packed),str(target))
    record=dict(source_commit=source,harness_commit=command('git','rev-parse','HEAD'),
                run_id=run_id,artifact_id=artifact['id'],artifact_digest=artifact['digest'],
                compiled_host_sha256=hashlib.sha256(host).hexdigest(),
                production_sources_unchanged=True,manifest=manifest)
    (WORK/'host-provenance.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record,indent=2),flush=True)


def recover():
    reports=WORK/'simulator-reports';reports.mkdir(exist_ok=True)
    health=reports/'simulator-health';health.mkdir(exist_ok=True)
    provenance=WORK/'host-provenance.json'
    if not provenance.exists():
        # A newly compiled host has the same manifest contract as a reused
        # artifact. Keep its compilation identity before preparing the device.
        manifest=json.loads((REPO/'dist/build-manifest.json').read_text())
        source=command('git','rev-parse','HEAD')
        assert manifest['commit']==source
        assert manifest['sdk']=='iphonesimulator' and str(manifest['sdk_version']).startswith('27.')
        assert manifest['cpu_backend']=='interpreter' and not manifest['guest_jit'] and not manifest['guest_aot']
        host=REPO/'dist/OldNewiOS-simulator.zip'
        provenance.write_text(json.dumps(dict(source_commit=source,harness_commit=source,
            source_mode='compiled in this job',run_id=os.environ['GITHUB_RUN_ID'],
            compiled_host_sha256=hashlib.sha256(host.read_bytes()).hexdigest(),
            production_sources_unchanged=True,manifest=manifest),indent=2)+'\n')
    (reports/'host-provenance.json').write_bytes((WORK/'host-provenance.json').read_bytes())
    # These are ephemeral CI devices. Clear the stuck service, then boot one
    # fresh iOS27 device with the Simulator app managing its GUI lifecycle.
    for args in [('xcrun','simctl','shutdown','all'),
                 ('killall','-9','com.apple.CoreSimulator.CoreSimulatorService')]:
        try:command(*args,timeout=30,check=False)
        except subprocess.TimeoutExpired as error:print('Cleanup timeout:',error,flush=True)
    inventory=command('xcrun','simctl','list','devices','available','--json')
    (health/'devices-before.json').write_text(inventory+'\n')
    original=json.loads((reports/'device.json').read_text())
    assert '.iOS-27-' in original['runtime']
    identifier=original['deviceTypeIdentifier']
    device=command('xcrun','simctl','create','OldNewiOS capture recovery',identifier,original['runtime'])
    original.update(udid=device,name='OldNewiOS capture recovery',state='Shutdown')
    for stale in ['dataPath','logPath','dataPathSize']:original.pop(stale,None)
    (reports/'device.json').write_text(json.dumps(original,indent=2)+'\n')
    developer=Path(command('xcode-select','-p'))
    simulator=developer/'Applications/Simulator.app'
    # CI Xcode installations need not be registered with LaunchServices;
    # a stripped image can omit the GUI entirely. The native simctl path is
    # still usable (the GLKit API test already executed on this image).
    tools=dict(developer=str(developer),simulator_gui_present=simulator.is_dir(),
               simctl=command('xcrun','--find','simctl'))
    (health/'xcode-tools.json').write_text(json.dumps(tools,indent=2)+'\n')
    if simulator.is_dir():command('open','-a',str(simulator),'--args','-CurrentDeviceUDID',device)
    else:print('Simulator GUI absent; continue through native CoreSimulator APIs.',flush=True)
    try:command('xcrun','simctl','boot',device,timeout=60,check=False)
    except subprocess.TimeoutExpired as error:
        print('Boot request timed out; retain bootstatus progress:',error,flush=True)
    log_path=health/'bootstatus.log'
    with log_path.open('w') as log:
        process=subprocess.Popen(['xcrun','simctl','bootstatus',device,'-b'],stdout=log,stderr=subprocess.STDOUT)
        started=time.monotonic();offset=0
        while process.poll() is None:
            time.sleep(10)
            content=log_path.read_text(errors='replace');print(content[offset:],end='',flush=True);offset=len(content)
            if time.monotonic()-started>300:
                process.kill();process.wait();break
    (health/'boot-result.json').write_text(json.dumps(dict(returncode=process.returncode,seconds=time.monotonic()-started))+'\n')
    try:command('xcrun','simctl','io',device,'screenshot',str(health/'springboard.png'),timeout=30,check=False)
    except subprocess.TimeoutExpired as error:
        (health/'screenshot-error.txt').write_text(str(error)+'\n')
        print('Diagnostic screenshot unavailable; actual app execution is still untested.',flush=True)
    try:
        command('ps','-axo','pid,pcpu,pmem,comm',timeout=10,check=False)
    except (OSError,subprocess.SubprocessError) as error:
        # Process enumeration is diagnostic only. A slow ps must not turn a
        # successful CoreSimulator boot into skipped application observations.
        (health/'process-observation-error.txt').write_text(str(error)+'\n')
        print('Optional process observation unavailable; continue to application tests:',error,flush=True)
    if process.returncode:raise SystemExit('iOS27 simulator did not boot; no application execution claimed')


if __name__=='__main__':
    {'fetch':lambda:fetch(sys.argv[2]),'recover':recover}[sys.argv[1]]()
