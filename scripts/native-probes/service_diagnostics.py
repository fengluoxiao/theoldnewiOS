"""Bounded native iOS27 service diagnosis, without installing any application.

Do not reset CoreSimulator, repair mounts or reuse a compiled guest host. This
collects the missing process/resource evidence; no output is an application,
UIKit rendering or compatibility pass. Only disposable public CI may boot a
device. No Apple binary, device data or original fixture is copied/uploaded.
"""
from pathlib import Path
import json,os,platform,re,subprocess,time,uuid
from backend_metadata import compatible_runtime

ROOT=Path(__file__).resolve().parents[2]
OUTPUT=ROOT/'build/native-service-diagnostics'
COMMANDS=[]


def command(label,args,timeout=20):
    started=time.monotonic();record=dict(label=label,command=list(map(str,args)))
    try:
        process=subprocess.run(record['command'],capture_output=True,timeout=timeout)
        record['exit_code']=process.returncode
        data=process.stdout+b'\n'+process.stderr
    except subprocess.TimeoutExpired as error:
        record.update(exit_code=None,timed_out=True)
        data=(error.stdout or b'')+b'\n'+(error.stderr or b'')
    record['elapsed_seconds']=round(time.monotonic()-started,3)
    # Retain text only and bound large native service listings.
    (OUTPUT/(label+'.log')).write_bytes(data[:2*1024*1024])
    record['truncated']=len(data)>2*1024*1024
    COMMANDS.append(record)
    (OUTPUT/'commands.json').write_text(json.dumps(COMMANDS,indent=2)+'\n')
    print(json.dumps(record),flush=True)
    return record,data.decode('utf-8',errors='replace')


def inventory(label,*args):
    status,text=command(label,['xcrun','simctl',*args],20)
    if status['exit_code']!=0:raise RuntimeError('Native inventory failed: '+label)
    value=json.loads(text)
    (OUTPUT/(label+'.json')).write_text(json.dumps(value,indent=2)+'\n')
    return value


def select(runtimes,types,devices):
    candidates=[]
    for runtime in runtimes:
        for device in devices.get(runtime['identifier'],[]):
            if not device.get('isAvailable')or not device.get('deviceTypeIdentifier','').startswith('com.apple.CoreSimulator.SimDeviceType.iPhone'):continue
            try:compatible_runtime([runtime],device['deviceTypeIdentifier'])
            except RuntimeError:continue
            version=tuple(map(int,runtime['version'].split('.')))
            # The previous measured failure picked a model-specific Duo
            # runtime. The independent successful native metadata run used
            # a standard iPhone17/generic27.2. Compare that target without
            # changing services, mounts or installing an application.
            standard=device['deviceTypeIdentifier']=='com.apple.CoreSimulator.SimDeviceType.iPhone-17'
            score=(device.get('state')=='Booted',standard,version,device.get('dataPathSize',0))
            candidates.append((score,runtime,device))
    if candidates:
        _,runtime,device=max(candidates,key=lambda item:item[0]);return runtime,device,False
    for device_type in types:
        if not device_type['name'].startswith('iPhone'):continue
        try:runtime=compatible_runtime(runtimes,device_type['identifier'])
        except RuntimeError:continue
        status,text=command('create',['xcrun','simctl','create','OldNewiOS service diagnosis',device_type['identifier'],runtime['identifier']],30)
        if status['exit_code']!=0:raise RuntimeError('Native diagnostic device creation failed')
        identifier=text.strip();uuid.UUID(identifier)
        return runtime,dict(udid=identifier,state='Shutdown',deviceTypeIdentifier=device_type['identifier']),True
    raise RuntimeError('No available compatible iPhone/iOS27 diagnostic target')


def resources(prefix):
    for label,args in [
        ('cpu',['sysctl','hw.ncpu','hw.memsize','vm.swapusage']),
        ('vm',['vm_stat']),('disk',['df','-h']),
        ('pressure',['memory_pressure','-Q']),
        ('processes',['ps','-axo','pid,ppid,stat,%cpu,%mem,rss,vsz,time,comm'])]:
        command(prefix+'-'+label,args,7)


def samples():
    status,text=command('sample-targets',['ps','-axo','pid,ppid,comm'],15)
    if status['exit_code']!=0:return
    targets=[];used=set()
    for line in text.splitlines()[1:]:
        match=re.match(r'\s*(\d+)\s+(\d+)\s+(.+)',line)
        if not match:continue
        pid,parent,path=match.groups();name=Path(path).name
        kind=None
        if name=='com.apple.CoreSimulator.CoreSimulatorService':kind='core-simulator'
        elif name=='launchd_sim':kind='launchd-sim'
        elif '/RuntimeRoot/'in path and name in {'installd','SpringBoard','backboardd'}:kind=name
        if not kind or kind in used:continue
        used.add(kind);targets.append(dict(pid=int(pid),parent=int(parent),kind=kind,path=path))
    (OUTPUT/'sample-targets.json').write_text(json.dumps(dict(targets=targets,
        limit='Process names identify simulator services; association with a selected UDID is not independently established.'),indent=2)+'\n')
    for target in targets:
        command('sample-'+target['kind'],['sample',str(target['pid']),'3','1','-file',str(OUTPUT/('stack-'+target['kind']+'.txt'))],8)


def main():
    if not(platform.system()=='Darwin'and os.environ.get('GITHUB_ACTIONS')=='true'
           and os.environ.get('GITHUB_REPOSITORY')=='fengluoxiao/theoldnewiOS'
           and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted'):
        raise RuntimeError('Native diagnosis requires the disposable public xcode-27 runner')
    OUTPUT.mkdir(parents=True,exist_ok=True)
    report=dict(evidence='Native iOS27 process/service diagnosis only; no application installation, launch, UI or compatibility pass',
        reset_performed=False,application_installed=False,application_executed=False,
        source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip())
    target=None;created=False;booted_here=False
    try:
        status,sdk=command('sdk',['xcrun','--sdk','iphonesimulator','--show-sdk-version'],15)
        if status['exit_code']!=0 or not sdk.strip().startswith('27.'):raise RuntimeError('iOS27 SDK required')
        runtimes=inventory('runtimes','list','runtimes','--json')['runtimes']
        types=inventory('device-types','list','devicetypes','--json')['devicetypes']
        devices=inventory('devices-before','list','devices','available','--json')['devices']
        resources('before')
        runtime,target,created=select(runtimes,types,devices)
        identifier=target['udid'];uuid.UUID(identifier)
        report.update(runtime=runtime['identifier'],target=target,created=created)
        report['target_policy']='Keep an already Booted native iOS27 target; otherwise prefer the standard iPhone17 from the successful native metadata run over model-specific Duo runtimes.'
        if target.get('state')!='Booted':
            booted_here=True
            command('boot',['xcrun','simctl','boot',identifier],30)
        command('bootstatus',['xcrun','simctl','bootstatus',identifier,'-b'],45)
        resources('after-boot')
        # Built-in launchctl is an independent native process/control probe.
        # A timeout is preserved as a service failure, not a missing API.
        status,_=command('native-launchctl',['xcrun','simctl','spawn',identifier,'launchctl','print','system/com.apple.mobile.installd'],15)
        report['native_process_probe']=status
        resources('after-probe');samples()
        command('native-host-log',['log','show','--style','compact','--last','3m','--predicate',
            'process == "CoreSimulatorService" OR process == "launchd_sim" OR process == "simdiskimaged"'],12)
        inventory('devices-after','list','devices','available','--json')
        report['process_probe_succeeded']=status['exit_code']==0
    except (OSError,ValueError,RuntimeError)as error:
        report['error']=str(error)
    finally:
        (OUTPUT/'result.json').write_text(json.dumps(report,indent=2)+'\n')
        # Restore only a device booted here. Never reset other simulators,
        # purge registrations or remove an existing device's data.
        if target and (created or booted_here):
            command('shutdown-own-target',['xcrun','simctl','shutdown',target['udid']],20)
            if created:command('delete-own-target',['xcrun','simctl','delete',target['udid']],20)
    if not report.get('process_probe_succeeded'):raise SystemExit(1)


if __name__=='__main__':main()
