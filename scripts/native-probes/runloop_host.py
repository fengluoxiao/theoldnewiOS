"""Run only public CF/interpreter contracts in an actual iOS27 host.

No original game, system framework binary/resource pack or device IPA is
downloaded, imported or uploaded. Instrumentation is confined to CI output.
"""
from pathlib import Path
import importlib.util
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import time
import uuid
import zipfile
import urllib.request
import io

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
    shutil.copyfile(Path(__file__).with_name('dispatch_service_probe.rs'),RUNTIME/'src/libc/dispatch/ci_services.rs')
    append(RUNTIME/'src/libc/dispatch.rs','\nmod ci_services;\npub(crate) use ci_services::ci_dispatch_services;\n')
    append(RUNTIME/'src/environment.rs',r'''
impl Environment {
    // A CI-only fixture uses the production multi-thread scheduler. The app
    // picker's single-thread executor cannot validate dispatch workers.
    pub(crate) fn ci_services(mut self) {
        #[cfg(target_os="ios")]
        crate::clear_host_exit_request();
        self.is_app_picker=false;
        self.options.popup_errors=false;
        self.threads[0].host_context=Some(coroutine_with_big_stack(|yielder,mut env| {
            let result=std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                env.with_yielder(yielder,|env| {
                    frameworks::core_foundation::cf_run_loop::oldnewios_driver::ci_runloop_lifecycle(env);
                    libc::dispatch::ci_dispatch_services(env);
                    #[cfg(target_os="ios")]
                    crate::request_host_exit();
                    env.yield_thread(ThreadBlock::NotBlocked);
                    panic!("CI fixture resumed after requesting host exit");
                })
            }));
            if let Err(error)=result {
                env.panic_cell.clone().set(Some(env));
                std::panic::resume_unwind(error);
            }
            env
        }));
        self.run();
    }
}
''')
    append(RUNTIME/'src/lib.rs',r'''
pub fn ci_runloop_native() -> Result<(), String> {
    let icon=image::Image::from_pixel_vec(vec![0,0,0,255],(1,1));
    let env=Environment::new_without_app(Default::default(),icon)?;
    env.ci_services();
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
    OUTPUT.mkdir(parents=True,exist_ok=True)
    inputs=[inspect.getsource(instrument).encode(),Path(__file__).with_name('runloop_reference.inc').read_bytes(),
            Path(__file__).with_name('runloop_lifecycle_probe.rs').read_bytes(),
            Path(__file__).with_name('dispatch_service_probe.rs').read_bytes(),
            Path(__file__).with_name('compile_runloop.py').read_bytes()]
    digest=hashlib.sha256(b'\0'.join(inputs)).hexdigest()
    (OUTPUT/'compiled-probe-contract.json').write_text(json.dumps(dict(probe_contract_sha256=digest,
        source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()),indent=2)+'\n')
    print('Instrumented one CI-only interpreter host; no original UIKit/application pass claimed.')


def runtime_attempts(module,runtimes,phone,sdk):
    # Prefer a device-compatible runtime at/below this SDK. Some installed
    # runtimes are model-specific, while a newer generic runtime can have its
    # own boot problems. Both selected attempts must still be native iOS27.
    candidates=[]
    for runtime in runtimes:
        try:selected=module.compatible_runtime([runtime],phone)
        except RuntimeError:continue
        candidates.append(selected)
    candidates.sort(key=lambda r:tuple(map(int,r['version'].split('.'))),reverse=True)
    # The successful native metadata fixture used generic 27.2 first. Trying
    # the older runtime first may leave the service wedged before fallback.
    # This is a bounded infrastructure hypothesis, not an established cause.
    result=candidates
    if not result:raise RuntimeError('No native iOS27 runtime supports the selected device')
    return result[:2]


def check_compiled_source(manifest,contract):
    source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    compiled=manifest['commit']
    if contract['source']!=compiled:raise RuntimeError('Compiled manifests disagree')
    inputs=[inspect.getsource(instrument).encode(),Path(__file__).with_name('runloop_reference.inc').read_bytes(),
            Path(__file__).with_name('runloop_lifecycle_probe.rs').read_bytes(),
            Path(__file__).with_name('dispatch_service_probe.rs').read_bytes(),
            Path(__file__).with_name('compile_runloop.py').read_bytes()]
    if contract['probe_contract_sha256']!=hashlib.sha256(b'\0'.join(inputs)).hexdigest():
        raise RuntimeError('Compiled probe does not match the current callback fixture')
    if source!=compiled:
        # Only read-only execution tooling may change. Keep the actual runtime,
        # native bridges, generator/build scripts and engine pinned exactly.
        available=subprocess.run(['git','cat-file','-e',compiled+'^{commit}'],cwd=ROOT,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL).returncode==0
        if not available:
            subprocess.run(['git','fetch','--no-tags','--depth=1','origin',compiled],cwd=ROOT,check=True,timeout=90)
        paths=['runtime','ios','engine','scripts/prepare.py','scripts/build-ios.sh','scripts/xcode-version.sh',
               'scripts/patch*.py']
        subprocess.run(['git','diff','--exit-code',compiled,source,'--',*paths],cwd=ROOT,
                       check=True,stdout=subprocess.DEVNULL,timeout=30)
    return source,compiled


def replay():
    run_id=os.environ['OLDNEWIOS_REPLAY_RUN']
    if not run_id.isdecimal():raise ValueError('Expected a numeric source run')
    base='https://api.github.com/repos/fengluoxiao/theoldnewiOS'
    token=os.environ['GITHUB_TOKEN']
    def fetch(path):
        request=urllib.request.Request(base+path,headers={
            'Authorization':'Bearer '+token,'Accept':'application/vnd.github+json','User-Agent':'OldNewiOS-host-replay'})
        # GitHub redirects artifact downloads to a short-lived signed URL.
        # Strip Authorization on the cross-origin request.
        class Redirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self,req,fp,code,msg,headers,url):
                redirected=super().redirect_request(req,fp,code,msg,headers,url)
                if redirected:redirected.remove_header('Authorization')
                return redirected
        with urllib.request.build_opener(Redirect()).open(request,timeout=60)as response:return response.read()
    run=json.loads(fetch('/actions/runs/'+run_id))
    artifacts=json.loads(fetch('/actions/runs/'+run_id+'/artifacts'))['artifacts']
    name=f"native-runloop-compiled-{run['run_number']}-{run['run_attempt']}"
    matches=[a for a in artifacts if a['name']==name and not a['expired']]
    if len(matches)!=1:raise RuntimeError('Expected one unexpired compiled callback host artifact')
    artifact=matches[0];data=fetch('/actions/artifacts/'+str(artifact['id'])+'/zip')
    digest='sha256:'+hashlib.sha256(data).hexdigest()
    if artifact.get('digest')!=digest:raise RuntimeError('Compiled artifact digest mismatch')
    allowed={'dist/OldNewiOS-simulator.zip','dist/build-manifest.json','build/runloop-native/compiled-probe-contract.json'}
    with zipfile.ZipFile(io.BytesIO(data))as archive:
        files={n for n in archive.namelist()if not n.endswith('/')}
        if files!=allowed:raise RuntimeError('Unexpected callback host artifact members')
        manifest=json.loads(archive.read('dist/build-manifest.json'))
        contract=json.loads(archive.read('build/runloop-native/compiled-probe-contract.json'))
        if manifest['commit']!=run['head_sha']:raise RuntimeError('Compiled host does not belong to source run')
        check_compiled_source(manifest,contract)
        for name in allowed:
            target=ROOT/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(archive.read(name))
    (OUTPUT/'replay-artifact.json').write_text(json.dumps(dict(run=int(run_id),
        artifact=artifact['id'],digest=digest,source=run['head_sha']),indent=2)+'\n')


def restore():
    """Restore only this checkout's build, with no guest/system payload."""
    manifest=json.loads((ROOT/'dist/build-manifest.json').read_text())
    contract=json.loads((OUTPUT/'compiled-probe-contract.json').read_text())
    source,compiled=check_compiled_source(manifest,contract)
    if manifest['guest_jit'] or manifest['guest_aot'] or manifest['sdk']!='iphonesimulator':
        raise RuntimeError('Expected the native simulator interpreter host')
    archive=ROOT/'dist/OldNewiOS-simulator.zip'
    destination=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator'
    destination.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(archive)as contents:
        if contents.testzip()is not None:raise RuntimeError('Compiled host CRC mismatch')
        for name in contents.namelist():
            path=(destination/name).resolve()
            if not path.is_relative_to(destination.resolve()):raise RuntimeError('Unsafe compiled host path')
            if not (name.startswith('OldNewiOS.app/')or name.startswith('__MACOSX/')):
                raise RuntimeError('Unexpected compiled host archive member')
    # ditto preserves the executable modes and framework symlinks in the app.
    subprocess.run(['ditto','-x','-k',str(archive),str(destination)],check=True,timeout=60)
    inside=json.loads((destination/'OldNewiOS.app/oldnewios-build.json').read_text())
    if inside!=manifest:raise RuntimeError('Restored application manifest mismatch')
    (OUTPUT/'restored-host.json').write_text(json.dumps(dict(source=source,compiled_source=compiled,
        zip_sha256=hashlib.sha256(archive.read_bytes()).hexdigest(),
        evidence='Exact compiled host restored on fresh runner; not an execution result'),indent=2)+'\n')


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
    attempts=runtime_attempts(module,runtimes,phone['identifier'],sdk)
    module.recover_ephemeral_service()
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    manifest=json.loads((ROOT/'dist/build-manifest.json').read_text())
    contract=json.loads((OUTPUT/'compiled-probe-contract.json').read_text())
    source,compiled=check_compiled_source(manifest,contract)
    if manifest['guest_jit']or manifest['guest_aot']:raise RuntimeError('Interpreter-only test required')
    bundle='io.github.fengluoxiao.theoldnewios';token=uuid.uuid4().hex
    container=None;devices=[];boot_attempts=[]
    try:
        run('codesign','--force','--deep','--sign','-',app,timeout=90)
        for index,runtime in enumerate(attempts):
            device=run('xcrun','simctl','create','OldNewiOS CF callback probe',phone['identifier'],runtime['identifier']).stdout.strip()
            uuid.UUID(device);devices.append(device)
            record=dict(runtime=runtime['identifier'],device=device,phase='boot')
            boot_attempts.append(record)
            try:
                developer=Path(run('xcode-select','-p').stdout.strip())
                simulator=developer/'Applications/Simulator.app'
                if simulator.is_dir():
                    run('open','-a',simulator,'--args','-CurrentDeviceUDID',device,timeout=30)
                run('xcrun','simctl','boot',device,check=False)
                run('xcrun','simctl','bootstatus',device,'-b',timeout=120)
                record['phase']='install'
                run('xcrun','simctl','install',device,app,timeout=90)
                record['phase']='ready';break
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError)as error:
                record['error']=str(error)
                # Preserve the reason the native runtime did not boot. This
                # reads only OS/service state on this disposable CI host.
                for label,command in [
                    ('services',('ps','-axo','pid,ppid,stat,comm')),
                    ('simulator-system',('log','show','--style','compact','--last','3m','--predicate',
                        'process == "CoreSimulatorService" OR process == "launchd_sim"')),
                ]:
                    try:
                        result=subprocess.run(command,capture_output=True,text=True,timeout=20)
                        (OUTPUT/(str(index)+'-'+label+'.log')).write_text((result.stdout+'\n'+result.stderr)[-250000:])
                    except (OSError,subprocess.SubprocessError):pass
                if index+1==len(attempts):raise
                # Retry only pre-launch infrastructure. An actual callback
                # failure below is retained as a failed test, never retried.
                module.recover_ephemeral_service()
            finally:
                (OUTPUT/'boot-attempts.json').write_text(json.dumps(boot_attempts,indent=2)+'\n')
        container=Path(run('xcrun','simctl','get_app_container',device,bundle,'data').stdout.strip())
        env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_RUNLOOP_TOKEN=token)
        process=subprocess.run(['xcrun','simctl','launch','--terminate-running-process',device,bundle],
            capture_output=True,text=True,env=env,timeout=60)
        (OUTPUT/'launch.log').write_text(process.stdout+'\n'+process.stderr)
        process.check_returncode()
        result=container/'Documents/runloop-result.json';deadline=time.monotonic()+90
        while not result.exists()and time.monotonic()<deadline:time.sleep(2)
        if not result.exists():raise RuntimeError('Native process did not complete the interpreter callback probe')
        report=json.loads(result.read_text());report.update(source=compiled,execution_source=source,runtime=runtime['identifier'],manifest=manifest)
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
        for device in devices:
            for operation in ['shutdown','delete']:
                try:run('xcrun','simctl',operation,device,timeout=30,check=False)
                except (OSError,subprocess.SubprocessError):pass


if __name__=='__main__':{'instrument':instrument,'replay':replay,'restore':restore,'run':observe}[sys.argv[1]]()
