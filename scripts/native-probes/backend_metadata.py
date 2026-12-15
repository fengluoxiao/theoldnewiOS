"""Read one native iOS27 backend API inventory with a small host application.

No guest binaries/resources, Rust build, application replay, or IPA packaging.
The temporary simulator belongs to this invocation and is removed in finally.
"""
from pathlib import Path
import json
import os
import platform
import plistlib
import shutil
import subprocess
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
OUTPUT=ROOT/'build/backend-metadata'


def run(*args,timeout=60,check=True):
    with (OUTPUT/'tool.log').open('a',encoding='utf-8')as log:
        log.write('Command: '+' '.join(str(arg)for arg in args)+'\n')
        log.flush()
    try:
        result=subprocess.run([str(arg) for arg in args],capture_output=True,text=True,timeout=timeout)
    except subprocess.TimeoutExpired as error:
        with (OUTPUT/'tool.log').open('a',encoding='utf-8')as log:
            for value in (error.stdout,error.stderr):
                if isinstance(value,bytes):value=value.decode('utf-8',errors='replace')
                if value:log.write(value+'\n')
            log.write('Timed out after '+str(timeout)+' seconds\n')
        raise
    with (OUTPUT/'tool.log').open('a',encoding='utf-8')as log:
        log.write(result.stdout+'\n'+result.stderr+'\n')
    if check:result.check_returncode()
    return result


def recover_ephemeral_service():
    """One recovery on an attested, disposable GitHub-hosted runner only."""
    allowed=(os.environ.get('GITHUB_ACTIONS')=='true'
             and os.environ.get('GITHUB_REPOSITORY')=='fengluoxiao/theoldnewiOS'
             and os.environ.get('OLDNEWIOS_EPHEMERAL_SIM_RESET')=='true'
             and os.environ.get('RUNNER_ENVIRONMENT')=='github-hosted')
    if not allowed:
        raise RuntimeError('CoreSimulator reset requires a disposable GitHub-hosted runner')
    for command in [('xcrun','simctl','shutdown','all'),
                    ('killall','-9','com.apple.CoreSimulator.CoreSimulatorService')]:
        try:run(*command,timeout=30,check=False)
        except subprocess.TimeoutExpired:pass
    inventory=run('xcrun','simctl','list','devices','available','--json',timeout=45).stdout
    (OUTPUT/'recovered-devices.json').write_text(inventory,encoding='utf-8')


def compatible_runtime(runtimes,device_type):
    candidates=[]
    for runtime in runtimes:
        if not runtime.get('isAvailable') or not runtime.get('version','').startswith('27.'):
            continue
        identifier=runtime['identifier']
        if '.iOS-'not in identifier:continue
        supported=runtime.get('supportedDeviceTypes')
        if supported is not None:
            if device_type not in {item['identifier']for item in supported}:continue
        else:
            # Older simctl versions omit the supported-device list. Do not
            # mistake a model-specific runtime for its generic counterpart.
            generic='com.apple.CoreSimulator.SimRuntime.iOS-'+runtime['version'].replace('.','-')
            if identifier!=generic:continue
        candidates.append(runtime)
    if not candidates:raise RuntimeError('No available iOS27 runtime supports the selected iPhone device type')
    return max(candidates,key=lambda r:tuple(map(int,r['version'].split('.'))))


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    sdk=run('xcrun','--sdk','iphonesimulator','--show-sdk-version').stdout.strip()
    if not sdk.startswith('27.'):raise RuntimeError('An iOS27 simulator SDK is required')
    runtimes=json.loads(run('xcrun','simctl','list','runtimes','--json').stdout)['runtimes']
    types=json.loads(run('xcrun','simctl','list','devicetypes','--json').stdout)['devicetypes']
    phones=[t for t in types if t['name'].startswith('iPhone')]
    preferred=next((t for t in phones if t['name']=='iPhone 17'),None)
    if preferred is None:raise RuntimeError('Expected iPhone17 simulator device type is absent')
    runtime=compatible_runtime(runtimes,preferred['identifier'])
    (OUTPUT/'runtime-selection.json').write_text(json.dumps(dict(device_type=preferred['identifier'],
        runtime=runtime['identifier'],version=runtime['version'],
        verified_supported_devices='supportedDeviceTypes'in runtime),indent=2)+'\n')
    sdk_path=run('xcrun','--sdk','iphonesimulator','--show-sdk-path').stdout.strip()
    arch=platform.machine()
    if arch not in ('arm64','aarch64'):raise RuntimeError('An ARM64 Xcode27 host is required')
    app=OUTPUT/'BackendMetadata.app';app.mkdir(exist_ok=True)
    executable=app/'BackendMetadata'
    bundle='com.oldnewios.native-backend-contracts'
    with (app/'Info.plist').open('wb')as destination:
        plistlib.dump(dict(CFBundleIdentifier=bundle,CFBundleExecutable=executable.name,
            CFBundleName='BackendMetadata',CFBundlePackageType='APPL',CFBundleVersion='1',
            CFBundleShortVersionString='1.0',MinimumOSVersion='27.0',UIDeviceFamily=[1,2],LSRequiresIPhoneOS=True,
            UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False,
                UISceneConfigurations=dict(UIWindowSceneSessionRoleApplication=[dict(
                    UISceneConfigurationName='Metadata',UISceneDelegateClassName='ONMetadataSceneDelegate')]))),destination)
    run('xcrun','--sdk','iphonesimulator','clang','-target','arm64-apple-ios27.0-simulator',
        '-isysroot',sdk_path,'-fobjc-arc','-fblocks','-Werror=implicit-function-declaration',
        ROOT/'scripts/native-probes/backend_metadata.m','-framework','Foundation','-framework','CoreText',
        '-framework','QuartzCore','-framework','UIKit','-o',executable,timeout=90)
    run('codesign','--force','--sign','-',app)
    # Prior attempts reached a false "Booted" state with both spawn/install
    # blocked. Reset that service once before creating this invocation's owned
    # device, but never disturb a local Mac or a persistent self-hosted runner.
    recover_ephemeral_service()
    device=run('xcrun','simctl','create','OldNewiOS API metadata',preferred['identifier'],runtime['identifier']).stdout.strip()
    uuid.UUID(device)
    try:
        developer=Path(run('xcode-select','-p').stdout.strip())
        simulator=developer/'Applications/Simulator.app'
        (OUTPUT/'environment.json').write_text(json.dumps(dict(developer=str(developer),
            simulator_gui_present=simulator.is_dir(),device=device,runtime=runtime['identifier']),indent=2))
        if simulator.is_dir():
            run('open','-a',simulator,'--args','-CurrentDeviceUDID',device,timeout=30)
        # The GUI may have already booted this exact owned device.
        run('xcrun','simctl','boot',device,check=False)
        run('xcrun','simctl','bootstatus',device,'-b',timeout=180)
        run('xcrun','simctl','install',device,app,timeout=60)
        container=Path(run('xcrun','simctl','get_app_container',device,bundle,'data',timeout=30).stdout.strip())
        path=container/'Documents/native-backend-contracts.json'
        stage=container/'Documents/native-stage.log'
        try:
            try:run('xcrun','simctl','launch','--terminate-running-process',device,bundle,timeout=45)
            except subprocess.TimeoutExpired:
                # The report is written atomically inside the actual native
                # scene. That evidence remains readable if simctl's ack stalls.
                pass
            deadline=time.monotonic()+60
            while not path.is_file()and time.monotonic()<deadline:time.sleep(2)
            if not path.is_file():raise RuntimeError('Native iOS27 scene did not write the metadata report')
            report=json.loads(path.read_text(encoding='utf-8'))
        finally:
            if stage.is_file():shutil.copyfile(stage,OUTPUT/'native-stage.log')
        if not report.get('simulator')or not report.get('system_version','').startswith('27.'):
            raise RuntimeError('Native tool did not execute on iOS27')
        if len(report.get('classes',[]))<30:raise RuntimeError('Native class inventory is incomplete')
        if not any(c['name']=='CALayer'and c['available']for c in report['classes']):
            raise RuntimeError('The native QuartzCore baseline is missing')
        if not report.get('runloop_reference',{}).get('passed'):
            (OUTPUT/'native-backend-contracts.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
            raise RuntimeError('Native public CF callback reference did not match the required contract')
        report.update(sdk=sdk,runtime=runtime['identifier'])
        (OUTPUT/'native-backend-contracts.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({'system':report['system_version'],'classes':len(report['classes']),
                          'available_classes':sum(c['available']for c in report['classes']),
                          'exports':len(report['symbols']),'available_exports':sum(s['available']for s in report['symbols']),
                          'evidence':report['evidence']}),flush=True)
    finally:
        # Cleanup failures must not hide the original boot/execution failure.
        for operation in ('shutdown','delete'):
            try:run('xcrun','simctl',operation,device,check=False,timeout=30)
            except (OSError,subprocess.SubprocessError)as error:
                with (OUTPUT/'tool.log').open('a',encoding='utf-8')as log:log.write('Owned simulator cleanup: '+str(error)+'\n')


if __name__=='__main__':main()
