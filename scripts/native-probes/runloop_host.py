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
import plistlib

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
    append(RUNTIME/'src/frameworks/front_board_services/application_service.rs',
           Path(__file__).with_name('front_board_probe.rs').read_text(encoding='utf-8'))
    append(RUNTIME/'src/frameworks/front_board_services.rs',
           'pub(crate) use application_service::ci_application_service;')
    shutil.copyfile(Path(__file__).with_name('front_board_probe.inc'),RUNTIME/'native/front_board_probe.inc')
    append(RUNTIME/'native/front_board.m','#include "front_board_probe.inc"')
    append(RUNTIME/'src/frameworks/front_board_services/scene_settings.rs',
           Path(__file__).with_name('scene_settings_probe.rs').read_text(encoding='utf-8'))
    path=RUNTIME/'src/frameworks/front_board_services.rs';text=path.read_text(encoding='utf-8')
    text=text.replace('scene_settings::CLASSES]', 'scene_settings::CLASSES,scene_settings::CI_CLASSES]')
    path.write_text(text+'\npub(crate) use scene_settings::ci_scene_settings;\n',encoding='utf-8',newline='\n')
    append(RUNTIME/'src/frameworks/core_text/native_fonts/glyph_storage/transport.rs',
           Path(__file__).with_name('glyph_storage_probe.rs').read_text(encoding='utf-8'))
    append(RUNTIME/'src/frameworks/core_text/native_fonts/glyph_storage.rs',
           'pub(crate) use transport::{CI_CLASSES,ci_glyph_storage};')
    append(RUNTIME/'src/frameworks/core_text/native_fonts/private_layout.rs',
           Path(__file__).with_name('private_text_probe.rs').read_text(encoding='utf-8'))
    append(RUNTIME/'src/frameworks/core_text/native_fonts/mutable_layout.rs',
           Path(__file__).with_name('mutable_text_probe.rs').read_text(encoding='utf-8'))
    path=RUNTIME/'src/frameworks/core_text.rs';text=path.read_text(encoding='utf-8')
    before='    class_exports: &[';assert text.count(before)==1
    path.write_text(text.replace(before,before+'native_fonts::glyph_storage::CI_CLASSES,'),encoding='utf-8',newline='\n')
    shutil.copyfile(Path(__file__).with_name('glyph_storage_probe.inc'),RUNTIME/'native/glyph_storage_probe.inc')
    append(RUNTIME/'native/core_text_fonts.m','#include "glyph_storage_probe.inc"')
    append(RUNTIME/'src/environment.rs',r'''
impl Environment {
    // A CI-only fixture uses the production multi-thread scheduler. The app
    // picker's single-thread executor cannot validate dispatch workers.
    pub(crate) fn ci_services(mut self,case:u32) {
        #[cfg(target_os="ios")]
        crate::clear_host_exit_request();
        self.is_app_picker=false;
        self.options.popup_errors=false;
        self.threads[0].host_context=Some(coroutine_with_big_stack(move |yielder,mut env| {
            let result=std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
                env.with_yielder(yielder,move |env| {
                    match case {
                        0=>frameworks::core_foundation::cf_run_loop::oldnewios_driver::ci_runloop_lifecycle(env),
                        1=>libc::dispatch::ci_dispatch_services(env),
                        2=>frameworks::core_text::native_fonts::glyph_storage::ci_glyph_storage(env),
                        3=>frameworks::core_text::native_fonts::private_layout::ci_private_text(env),
                        _=>panic!("Unknown native callback fixture"),
                    }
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
pub fn ci_runloop_native(case:u32) -> Result<(), String> {
    let icon=image::Image::from_pixel_vec(vec![0,0,0,255],(1,1));
    let env=Environment::new_without_app(Default::default(),icon)?;
    env.ci_services(case);
    Ok(())
}
''')
    append(RUNTIME/'platform/ios/rust-entry/src/lib.rs',r'''
#[no_mangle]
pub extern "C" fn oldnewios_ci_runloop_native(case:u32) -> i32 {
    match std::panic::catch_unwind(||touchHLE::ci_runloop_native(case)) {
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
        uint32_t testcase=(uint32_t)strtoul(getenv("OLDNEWIOS_CALLBACK_CASE")?:"0",NULL,10);
        NSDictionary *reference=testcase==0?ONRunLoopReference():@{@"passed":@YES,@"evidence":@"CF oracle belongs to the separate run-loop fixture"};
        [@"native CF reference complete" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        NSString *library=[NSBundle.mainBundle.privateFrameworksPath stringByAppendingPathComponent:@"liboldnewios_core.dylib"];
        void *handle=dlopen(library.UTF8String,RTLD_NOW|RTLD_LOCAL);
        int32_t(*probe)(uint32_t)=handle?(int32_t(*)(uint32_t))dlsym(handle,"oldnewios_ci_runloop_native"):NULL;
        [@"entering interpreter callback probe" writeToURL:stage atomically:YES encoding:NSUTF8StringEncoding error:NULL];
        SDL_iPhoneSetEventPump(SDL_TRUE);
        int32_t status=probe?probe(testcase):3;
        SDL_iPhoneSetEventPump(SDL_FALSE);
        NSDictionary *result=@{@"token":@(getenv("OLDNEWIOS_RUNLOOP_TOKEN")),@"case":@(testcase),@"system_version":version,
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
            Path(__file__).with_name('front_board_probe.rs').read_bytes(),
            Path(__file__).with_name('front_board_probe.inc').read_bytes(),
            Path(__file__).with_name('scene_settings_probe.rs').read_bytes(),
            Path(__file__).with_name('glyph_storage_probe.rs').read_bytes(),
            Path(__file__).with_name('glyph_storage_probe.inc').read_bytes(),
            Path(__file__).with_name('private_text_probe.rs').read_bytes(),
            Path(__file__).with_name('mutable_text_probe.rs').read_bytes(),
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


def fixture_target(module,runtimes,types,devices,sdk):
    """Prefer a prepared device on the exact installed SDK's iOS27 runtime.

    Earlier failures only exercised new iPhone17 devices on27.0/27.2. The
    inventory also contains a prepared model-specific27.1 device; compatibility
    must be decided from supportedDeviceTypes, not a hardcoded model name.
    """
    candidates=[]
    for runtime in runtimes:
        for phone in types:
            if not phone['name'].startswith('iPhone'):continue
            try:module.compatible_runtime([runtime],phone['identifier'])
            except RuntimeError:continue
            prepared=[d for d in devices.get(runtime['identifier'],[])
                      if d.get('isAvailable')and d.get('deviceTypeIdentifier')==phone['identifier']
                      and d.get('dataPathSize',0)>1024*1024]
            prepared.sort(key=lambda d:d.get('dataPathSize',0),reverse=True)
            version=tuple(map(int,runtime['version'].split('.')))
            exact=version[:2]==tuple(map(int,sdk.split('.')))[:2]
            score=(exact,bool(prepared),version,phone['name']=='iPhone 17')
            candidates.append((score,runtime,phone,prepared[0]if prepared else None))
    if not candidates:raise RuntimeError('No compatible native iOS27 fixture device')
    _,runtime,phone,prepared=max(candidates,key=lambda c:c[0])
    return runtime,phone,prepared


def check_compiled_source(manifest,contract):
    source=subprocess.check_output(['git','rev-parse','HEAD'],cwd=ROOT,text=True).strip()
    compiled=manifest['commit']
    if contract['source']!=compiled:raise RuntimeError('Compiled manifests disagree')
    inputs=[inspect.getsource(instrument).encode(),Path(__file__).with_name('runloop_reference.inc').read_bytes(),
            Path(__file__).with_name('runloop_lifecycle_probe.rs').read_bytes(),
            Path(__file__).with_name('dispatch_service_probe.rs').read_bytes(),
            Path(__file__).with_name('glyph_storage_probe.rs').read_bytes(),
            Path(__file__).with_name('glyph_storage_probe.inc').read_bytes(),
            Path(__file__).with_name('private_text_probe.rs').read_bytes(),
            Path(__file__).with_name('mutable_text_probe.rs').read_bytes(),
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


def build_service_readiness(module):
    """Compile before booting a simulator, independently of its services."""
    run=module.run;app=OUTPUT/'ServiceReadiness.app';app.mkdir(exist_ok=True)
    bundle='com.oldnewios.service-readiness';executable=app/'ServiceReadiness'
    with (app/'Info.plist').open('wb')as destination:
        plistlib.dump(dict(CFBundleIdentifier=bundle,CFBundleExecutable=executable.name,
            CFBundleName='ServiceReadiness',CFBundlePackageType='APPL',CFBundleVersion='1',
            CFBundleShortVersionString='1.0',MinimumOSVersion='27.0',UIDeviceFamily=[1,2],LSRequiresIPhoneOS=True,
            UIApplicationSceneManifest=dict(UIApplicationSupportsMultipleScenes=False,
                UISceneConfigurations=dict(UIWindowSceneSessionRoleApplication=[dict(
                    UISceneConfigurationName='Readiness',UISceneDelegateClassName='ONReadyScene')]))),destination)
    sdk=run('xcrun','--sdk','iphonesimulator','--show-sdk-path').stdout.strip()
    run('xcrun','--sdk','iphonesimulator','clang','-target','arm64-apple-ios27.0-simulator',
        '-isysroot',sdk,'-fobjc-arc','-fblocks',Path(__file__).with_name('service_readiness.m'),
        '-framework','UIKit','-framework','Foundation','-o',executable,timeout=120)
    run('codesign','--force','--sign','-',app,timeout=30)
    return app,bundle


def service_readiness(module,device,app,bundle):
    """One independent native scene, without the interpreter/library bundle.

    This is a diagnostic control, not a retry or proof that old UI works. A
    failed install/launch remains an infrastructure failure and stops the run.
    """
    run=module.run
    report=dict(phase='install',passed=False,evidence='Independent native service readiness only; not compatibility')
    installed=False
    try:
        run('xcrun','simctl','install',device,app,timeout=60);installed=True
        report['phase']='container'
        container=Path(run('xcrun','simctl','get_app_container',device,bundle,'data',timeout=30).stdout.strip())
        path=container/'Documents/service-ready.json';path.unlink(missing_ok=True)
        token=uuid.uuid4().hex;env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_SERVICE_TOKEN=token)
        report['phase']='launch'
        process=subprocess.run(['xcrun','simctl','launch',device,bundle],env=env,capture_output=True,text=True,timeout=45)
        (OUTPUT/'service-readiness-launch.log').write_text(process.stdout+'\n'+process.stderr)
        if process.returncode:raise RuntimeError('Native baseline launch failed')
        deadline=time.monotonic()+35
        while not path.is_file()and time.monotonic()<deadline:time.sleep(1)
        if not path.is_file():raise RuntimeError('Independent native UIKit scene did not report readiness')
        result=json.loads(path.read_text())
        if result.get('token')!=token or not result.get('scene_connected')or not result.get('system_version','').startswith('27.'):
            raise RuntimeError('Native baseline report does not match this iOS27 process')
        report.update(phase='scene',passed=True,native=result)
    except (OSError,subprocess.SubprocessError,RuntimeError,ValueError)as error:
        report['error']=str(error);raise
    finally:
        (OUTPUT/'service-readiness.json').write_text(json.dumps(report,indent=2)+'\n')
        if installed:
            try:run('xcrun','simctl','uninstall',device,bundle,timeout=15,check=False)
            except (OSError,subprocess.SubprocessError):pass


def observe():
    spec=importlib.util.spec_from_file_location('metadata',Path(__file__).with_name('backend_metadata.py'))
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    OUTPUT.mkdir(parents=True,exist_ok=True);module.OUTPUT=OUTPUT
    run=module.run
    sdk=run('xcrun','--sdk','iphonesimulator','--show-sdk-version').stdout.strip()
    if not sdk.startswith('27.'):raise RuntimeError('iOS27 SDK required')
    types=json.loads(run('xcrun','simctl','list','devicetypes','--json').stdout)['devicetypes']
    runtimes=json.loads(run('xcrun','simctl','list','runtimes','--json').stdout)['runtimes']
    module.recover_ephemeral_service()
    repair_spec=importlib.util.spec_from_file_location('runtime_mount_repair',Path(__file__).with_name('runtime_mount_repair.py'))
    repair_module=importlib.util.module_from_spec(repair_spec);repair_spec.loader.exec_module(repair_module)
    repair_module.repair(module,OUTPUT)
    # A remount can change availability. Select from the actual fresh native
    # iOS27 inventory, keeping the compiled host and its source checks intact.
    runtimes=json.loads(run('xcrun','simctl','list','runtimes','--json').stdout)['runtimes']
    readiness=dict(phase='compile',passed=False)
    try:
        baseline_app,baseline_bundle=build_service_readiness(module)
        readiness.update(phase='compiled',passed=True,evidence='Native baseline compilation only')
    except (OSError,subprocess.SubprocessError)as error:
        readiness['error']=str(error);raise
    finally:
        (OUTPUT/'service-readiness-build.json').write_text(json.dumps(readiness,indent=2)+'\n')
    try:
        mounts=run('xcrun','simctl','runtime','list','--json',timeout=30).stdout
        (OUTPUT/'runtime-mounts-before.json').write_text(mounts)
    except (OSError,subprocess.SubprocessError):pass
    inventory=json.loads((OUTPUT/'recovered-devices.json').read_text())['devices']
    selected,phone,prepared=fixture_target(module,runtimes,types,inventory,sdk)
    attempts=[selected]
    (OUTPUT/'runtime-selection.json').write_text(json.dumps(dict(sdk=sdk,runtime=selected['identifier'],
        device_type=phone['identifier'],prepared_device=prepared['udid']if prepared else None,
        evidence='One compatible native iOS27 runtime; prepared-device recovery hypothesis, not a root cause'),indent=2)+'\n')
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    manifest=json.loads((ROOT/'dist/build-manifest.json').read_text())
    contract=json.loads((OUTPUT/'compiled-probe-contract.json').read_text())
    source,compiled=check_compiled_source(manifest,contract)
    if manifest['guest_jit']or manifest['guest_aot']:raise RuntimeError('Interpreter-only test required')
    bundle='io.github.fengluoxiao.theoldnewios'
    container=None;devices=[];boot_attempts=[]
    try:
        run('codesign','--force','--deep','--sign','-',app,timeout=90)
        for index,runtime in enumerate(attempts):
            device=prepared['udid']if prepared else run('xcrun','simctl','create','OldNewiOS callback contracts',phone['identifier'],runtime['identifier']).stdout.strip()
            uuid.UUID(device);devices.append((device,prepared is None))
            record=dict(runtime=runtime['identifier'],device=device,phase='boot',created=prepared is None)
            boot_attempts.append(record)
            try:
                developer=Path(run('xcode-select','-p').stdout.strip())
                simulator=developer/'Applications/Simulator.app'
                if simulator.is_dir():
                    run('open','-a',simulator,'--args','-CurrentDeviceUDID',device,timeout=30)
                run('xcrun','simctl','boot',device,check=False)
                run('xcrun','simctl','bootstatus',device,'-b',timeout=360)
                record['phase']='independent-native-readiness'
                service_readiness(module,device,baseline_app,baseline_bundle)
                record['phase']='install'
                run('xcrun','simctl','install',device,app,timeout=90)
                record['phase']='ready';break
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError,RuntimeError)as error:
                record['error']=str(error)
                # Preserve the reason the native runtime did not boot. This
                # reads only OS/service state on this disposable CI host.
                for label,command in [
                    ('services',('ps','-axo','pid,ppid,stat,%cpu,time,comm')),
                    ('runtime-mounts',('xcrun','simctl','runtime','list','--json')),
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
        reports=[]
        for case,name in enumerate(['runloop','dispatch','glyph-storage','private-text']):
            prefix='case-'+str(case)+'-'+name;token=uuid.uuid4().hex
            result=container/'Documents/runloop-result.json'
            try:run('xcrun','simctl','terminate',device,bundle,timeout=15,check=False)
            except (OSError,subprocess.SubprocessError):pass
            for filename in ['runloop-result.json','runloop-stage.log','touchhle-host.log','touchHLE_log.txt']:
                (container/'Documents'/filename).unlink(missing_ok=True)
            env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_RUNLOOP_TOKEN=token,SIMCTL_CHILD_OLDNEWIOS_CALLBACK_CASE=str(case))
            try:
                process=subprocess.run(['xcrun','simctl','launch','--terminate-running-process',device,bundle],
                    capture_output=True,text=True,env=env,timeout=60)
                (OUTPUT/(prefix+'-launch.log')).write_text(process.stdout+'\n'+process.stderr)
                process.check_returncode();deadline=time.monotonic()+90
                while not result.exists()and time.monotonic()<deadline:time.sleep(2)
                if not result.exists():raise RuntimeError('Native fixture process did not produce its result')
                report=json.loads(result.read_text())
                if report.get('token')!=token or report.get('case')!=case or not report.get('system_version','').startswith('27.'):
                    raise RuntimeError('Result did not come from this exact iOS27 fixture process')
            except (OSError,subprocess.SubprocessError,RuntimeError,ValueError)as error:
                report=dict(passed=False,error=str(error))
            report.update(case=case,name=name,source=compiled,execution_source=source,runtime=runtime['identifier'])
            reports.append(report)
            (OUTPUT/(prefix+'-result.json')).write_text(json.dumps(report,indent=2)+'\n')
            for filename in ['touchhle-host.log','touchHLE_log.txt','runloop-stage.log']:
                path=container/'Documents'/filename
                if path.is_file():shutil.copyfile(path,OUTPUT/(prefix+'-'+filename))
        report=dict(source=compiled,execution_source=source,manifest=manifest,cases=reports,
            passed=all(r.get('passed')for r in reports),evidence='Native API/ABI fixtures only; original UIKit/application UI not tested')
        (OUTPUT/'result.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,indent=2),flush=True)
        if not report['passed']:raise RuntimeError('One or more independent native callback cases failed; inspect individual results')
    finally:
        if container:
            for name in ['touchhle-host.log','touchHLE_log.txt','runloop-stage.log','runloop-result.json']:
                path=container/'Documents'/name
                if path.is_file():shutil.copyfile(path,OUTPUT/name)
        for device,created in devices:
            if not created:
                try:run('xcrun','simctl','uninstall',device,bundle,timeout=30,check=False)
                except (OSError,subprocess.SubprocessError):pass
            for operation in (['shutdown','delete']if created else ['shutdown']):
                try:run('xcrun','simctl',operation,device,timeout=30,check=False)
                except (OSError,subprocess.SubprocessError):pass


if __name__=='__main__':{'instrument':instrument,'replay':replay,'restore':restore,'run':observe}[sys.argv[1]]()
