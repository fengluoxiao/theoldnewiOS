"""Run only public CF/interpreter contracts in an actual iOS27 host.

No original game, system framework binary/resource pack or device IPA is
downloaded, imported or uploaded. Instrumentation is confined to CI output.
"""
from pathlib import Path
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[2]
OUTPUT=ROOT/'build/runloop-native'
RUNTIME=ROOT/'build/runtime'


def append(path,text):
    with path.open('a',encoding='utf-8',newline='\n')as stream:stream.write('\n'+text)


def instrument():
    # Only the dedicated generated app has these exported test entry points.
    driver=RUNTIME/'src/frameworks/core_foundation/cf_run_loop/oldnewios_driver.rs'
    if 'fn ci_runloop_lifecycle' in driver.read_text(encoding='utf-8'):
        assert driver.read_text(encoding='utf-8').endswith(Path(__file__).with_name('runloop_lifecycle_probe.rs').read_text(encoding='utf-8'))
    else:
        spec=importlib.util.spec_from_file_location('compile_runloop',Path(__file__).with_name('compile_runloop.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    append(RUNTIME/'src/lib.rs',r'''
pub fn ci_runloop_native() -> Result<(), String> {
    let icon=image::Image::from_pixel_vec(vec![0,0,0,255],(1,1));
    let env=Environment::new_without_app(Default::default(),icon)?;
    env.run_app_picker(|env| {
        frameworks::core_foundation::cf_run_loop::oldnewios_driver::ci_runloop_lifecycle(env);
    });
    Ok(())
}
''')
    append(RUNTIME/'platform/ios/rust-entry/src/lib.rs',r'''
#[no_mangle]
pub extern "C" fn oldnewios_ci_runloop_native() -> i32 {
    match std::panic::catch_unwind(touchHLE::ci_runloop_native) {
        Ok(Ok(())) => 0,
        Ok(Err(error)) => {eprintln!("[CI-RUNLOOP-FAIL] {}",error);1},
        Err(_) => {eprintln!("[CI-RUNLOOP-FAIL] interpreter callback panic");2}
    }
}
''')
    source=RUNTIME/'platform/ios/Sources/main.m'
    text=source.read_text(encoding='utf-8')
    text=text.replace('#import <Foundation/Foundation.h>','#import <Foundation/Foundation.h>\n#import <UIKit/UIKit.h>\n#include "runloop_reference.inc"')
    before='    start_native_host();\n    return 0;'
    assert text.count(before)==1
    text=text.replace(before,r'''
    start_native_host();
    if(getenv("OLDNEWIOS_RUNLOOP_TOKEN"))dispatch_async(dispatch_get_main_queue(),^{
        NSURL *docs=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
        NSURL *stage=[docs URLByAppendingPathComponent:@"runloop-stage.log"];
        [@"native fixture started" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        NSString *version=UIDevice.currentDevice.systemVersion;
        if(![version hasPrefix:@"27."])abort();
        NSDictionary *reference=ONRunLoopReference();
        [@"native CF reference complete" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        NSString *library=[NSBundle.mainBundle.privateFrameworksPath stringByAppendingPathComponent:@"liboldnewios_core.dylib"];
        void *handle=dlopen(library.UTF8String,RTLD_NOW|RTLD_LOCAL);
        int32_t(*probe)(void)=handle?(int32_t(*)(void))dlsym(handle,"oldnewios_ci_runloop_native"):NULL;
        [@"entering interpreter callback probe" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        SDL_iPhoneSetEventPump(SDL_TRUE);
        int32_t status=probe?probe():3;
        SDL_iPhoneSetEventPump(SDL_FALSE);
        NSDictionary *result=@{@"token":@(getenv("OLDNEWIOS_RUNLOOP_TOKEN")),@"system_version":version,
            @"native_reference":reference,@"interpreter_status":@(status),
            @"passed":@(status==0&&[reference[@"passed"] boolValue]),
            @"evidence":@"Native iOS27 CF and interpreter callbacks only; no original UIKit/application/UI pass"};
        NSData *data=[NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingSortedKeys error:NULL];
        [data writeToURL:[docs URLByAppendingPathComponent:@"runloop-result.json"] options:NSDataWritingAtomic error:NULL];
        [@"callback probe finished" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
    });
    return 0;''')
    source.write_text(text,encoding='utf-8',newline='\n')
    shutil.copyfile(Path(__file__).with_name('runloop_reference.inc'),source.parent/'runloop_reference.inc')
    print('Instrumented one CI-only interpreter host; no original UIKit/application pass claimed.')


def observe():
    spec=importlib.util.spec_from_file_location('metadata',Path(__file__).with_name('backend_metadata.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    OUTPUT.mkdir(parents=True,exist_ok=True);module.OUTPUT=OUTPUT
    run=module.run
    sdk=run('xcrun','--sdk','iphonesimulator','--show-sdk-version').stdout.strip()
    if not sdk.startswith('27.'):raise RuntimeError('iOS27 SDK required')
    types=json.loads(run('xcrun','simctl','list','devicetypes','--json').stdout)['devicetypes']
    phone=next(t for t in types if t['name']=='iPhone 17')
    runtimes=json.loads(run('xcrun','simctl','list','runtimes','--json').stdout)['runtimes']
    runtime=module.compatible_runtime(runtimes,phone['identifier'])
    module.recover_ephemeral_service()
    device=run('xcrun','simctl','create','OldNewiOS CF callback probe',phone['identifier'],runtime['identifier']).stdout.strip()
    uuid.UUID(device)
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    manifest=json.loads((ROOT/'dist/build-manifest.json').read_text())
    if manifest['commit']!=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip():
        raise RuntimeError('Native host source does not match this checkout')
    if manifest['guest_jit']or manifest['guest_aot']:raise RuntimeError('Interpreter-only test required')
    bundle='io.github.fengluoxiao.theoldnewios';token=uuid.uuid4().hex
    container=None
    try:
        run('codesign','--force','--deep','--sign','-',app,timeout=90)
        run('xcrun','simctl','boot',device,check=False)
        run('xcrun','simctl','bootstatus',device,'-b',timeout=180)
        run('xcrun','simctl','install',device,app,timeout=90)
        container=Path(run('xcrun','simctl','get_app_container',device,bundle,'data').stdout.strip())
        env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_RUNLOOP_TOKEN=token)
        process=subprocess.run(['xcrun','simctl','launch','--terminate-running-process',device,bundle],
            capture_output=True,text=True,env=env,timeout=60)
        (OUTPUT/'launch.log').write_text(process.stdout+'\n'+process.stderr)
        process.check_returncode()
        result=container/'Documents/runloop-result.json';deadline=time.monotonic()+90
        while not result.exists()and time.monotonic()<deadline:time.sleep(2)
        if not result.exists():raise RuntimeError('Native process did not complete the interpreter callback probe')
        report=json.loads(result.read_text());report.update(source=manifest['commit'],runtime=runtime['identifier'],manifest=manifest)
        (OUTPUT/'result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        if report['token']!=token or not report['system_version'].startswith('27.'):
            raise RuntimeError('Result did not come from this iOS27 native launch')
        if not report.get('passed'):raise RuntimeError('Native CF/interpreter callback contract failed; inspect result/logs')
        print(json.dumps(report,indent=2),flush=True)
    finally:
        if container:
            for name in ['touchhle-host.log','touchHLE_log.txt','runloop-stage.log','runloop-result.json']:
                path=container/'Documents'/name
                if path.is_file():shutil.copyfile(path,OUTPUT/name)
        for operation in ['shutdown','delete']:
            try:run('xcrun','simctl',operation,device,timeout=30,check=False)
            except (OSError,subprocess.SubprocessError):pass


if __name__=='__main__':{'instrument':instrument,'run':observe}[sys.argv[1]]()
