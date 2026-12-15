"""Read one native iOS27 backend API inventory with a small standalone host tool.

No guest binaries/resources, Rust build, application replay, or IPA packaging.
The temporary simulator belongs to this invocation and is removed in finally.
"""
from pathlib import Path
import json
import platform
import subprocess
import uuid

ROOT=Path(__file__).resolve().parents[2]
OUTPUT=ROOT/'build/backend-metadata'


def run(*args,timeout=60,check=True):
    result=subprocess.run([str(arg) for arg in args],capture_output=True,text=True,timeout=timeout)
    with (OUTPUT/'tool.log').open('a',encoding='utf-8')as log:
        log.write('Command: '+' '.join(str(arg)for arg in args)+'\n')
        log.write(result.stdout+'\n'+result.stderr+'\n')
    if check:result.check_returncode()
    return result


def main():
    OUTPUT.mkdir(parents=True,exist_ok=True)
    sdk=run('xcrun','--sdk','iphonesimulator','--show-sdk-version').stdout.strip()
    if not sdk.startswith('27.'):raise RuntimeError('An iOS27 simulator SDK is required')
    runtimes=json.loads(run('xcrun','simctl','list','runtimes','--json').stdout)['runtimes']
    candidates=[runtime for runtime in runtimes if runtime.get('isAvailable')
                and runtime.get('version','').startswith('27.') and '.iOS-'in runtime['identifier']]
    if not candidates:raise RuntimeError('No native iOS27 simulator runtime is available')
    runtime=max(candidates,key=lambda r:tuple(map(int,r['version'].split('.'))))
    types=json.loads(run('xcrun','simctl','list','devicetypes','--json').stdout)['devicetypes']
    phones=[t for t in types if t['name'].startswith('iPhone')]
    preferred=next((t for t in phones if t['name']=='iPhone 17'),None)
    if preferred is None:raise RuntimeError('Expected iPhone17 simulator device type is absent')
    sdk_path=run('xcrun','--sdk','iphonesimulator','--show-sdk-path').stdout.strip()
    arch=platform.machine()
    if arch not in ('arm64','aarch64'):raise RuntimeError('An ARM64 Xcode27 host is required')
    executable=OUTPUT/'backend-metadata'
    run('xcrun','--sdk','iphonesimulator','clang','-target','arm64-apple-ios27.0-simulator',
        '-isysroot',sdk_path,'-fobjc-arc','-fblocks','-Werror=implicit-function-declaration',
        ROOT/'scripts/native-probes/backend_metadata.m','-framework','Foundation','-framework','CoreText',
        '-framework','QuartzCore','-framework','UIKit','-o',executable,timeout=90)
    run('codesign','--force','--sign','-',executable)
    device=run('xcrun','simctl','create','OldNewiOS API metadata',preferred['identifier'],runtime['identifier']).stdout.strip()
    uuid.UUID(device)
    try:
        run('xcrun','simctl','boot',device)
        run('xcrun','simctl','bootstatus',device,'-b',timeout=180)
        result=run('xcrun','simctl','spawn',device,executable,timeout=90)
        report=json.loads(result.stdout)
        if not report.get('simulator')or not report.get('system_version','').startswith('27.'):
            raise RuntimeError('Native tool did not execute on iOS27')
        if len(report.get('classes',[]))<30:raise RuntimeError('Native class inventory is incomplete')
        if not any(c['name']=='CALayer'and c['available']for c in report['classes']):
            raise RuntimeError('The native QuartzCore baseline is missing')
        report.update(sdk=sdk,runtime=runtime['identifier'])
        (OUTPUT/'native-backend-contracts.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps({'system':report['system_version'],'classes':len(report['classes']),
                          'available_classes':sum(c['available']for c in report['classes']),
                          'exports':len(report['symbols']),'available_exports':sum(s['available']for s in report['symbols']),
                          'evidence':report['evidence']}),flush=True)
    finally:
        run('xcrun','simctl','shutdown',device,check=False)
        run('xcrun','simctl','delete',device,check=False)


if __name__=='__main__':main()
