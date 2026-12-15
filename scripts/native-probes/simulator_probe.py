"""Exercise the normal native host entry, with CI-only launch/input triggers.

No changes to guest code or compatibility behavior. These prepared-tree edits
are never committed to the runtime or included in the user-facing device IPA.
"""
from pathlib import Path
import hashlib, json, os, plistlib, re, shutil, signal, subprocess, sys, time, traceback, urllib.request, zipfile, uuid

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / 'source/build/runtime'
REPORTS = ROOT / 'simulator-reports' / os.environ.get('OLDNEWIOS_REPORT_LANE', '')
IDENTIFIER = 'io.github.fengluoxiao.theoldnewios'


def compiled_commit():
    provenance=ROOT/'host-provenance.json'
    if provenance.exists():return json.loads(provenance.read_text())['source_commit']
    return call('git','-C',str(ROOT/'source'),'rev-parse','HEAD')

def call(*args, check=True, env=None, timeout=90):
    print('Native command:', ' '.join(map(str,args)),flush=True)
    result = subprocess.run(args, capture_output=True, text=True, check=check, env=env, timeout=timeout)
    return result.stdout.strip()


def stop_host(folder=REPORTS):
    # simctl terminate can wait on a wedged UIKit main thread after a guest
    # panic. Kill only the PID returned by this lane's own simctl launch.
    record=folder/'host-process.json'
    if not record.exists():return
    process=json.loads(record.read_text())
    try:os.kill(process['pid'],signal.SIGKILL)
    except ProcessLookupError:pass
    record.unlink()


def remember_host(launch,folder=REPORTS):
    match=re.search(r':\s*(\d+)\s*$',launch)
    assert match,'simctl launch did not return a host PID'
    (folder/'host-process.json').write_text(json.dumps({'pid':int(match.group(1))})+'\n')


def capture_native_failure(device, folder):
    """Retain this launched host's native stack/crash, never another app's report."""
    record=REPORTS/'host-process.json'
    if not record.exists():return
    pid=int(json.loads(record.read_text())['pid'])
    diagnosis=folder/'native-failure';diagnosis.mkdir(exist_ok=True)
    try:
        os.kill(pid,0)
        result=subprocess.run(['sample',str(pid),'3','10','-file',str(diagnosis/'host-stack.txt')],
                              capture_output=True,text=True,timeout=15)
        (diagnosis/'sample-status.txt').write_text(result.stdout+'\n'+result.stderr)
    except ProcessLookupError:
        pass
    except (OSError,subprocess.SubprocessError) as error:
        (diagnosis/'sample-error.txt').write_text(str(error))
    locations=[Path.home()/'Library/Logs/DiagnosticReports',
               Path.home()/'Library/Developer/CoreSimulator/Devices'/device/'data/Library/Logs/CrashReporter']
    matched=[]
    for root in locations:
        if not root.exists():continue
        for path in root.rglob('*'):
            if path.suffix not in ('.ips','.crash'):continue
            try:
                if path.stat().st_mtime<time.time()-900 or path.stat().st_size>8*1024*1024:continue
                text=path.read_text(errors='replace')
                if not re.search(r'"pid"\s*:\s*'+str(pid)+r'\b',text) and not re.search(r'^Process:.*\['+str(pid)+r'\]',text,re.M):continue
                name=str(len(matched))+'-'+path.name
                (diagnosis/name).write_text(text);matched.append(name)
                if len(matched)>=16:break
            except OSError:continue
    (diagnosis/'identity.json').write_text(json.dumps(dict(pid=pid,device=device,reports=matched),indent=2)+'\n')
    try:
        result=subprocess.run(['xcrun','simctl','spawn',device,'log','show','--last','3m','--style','compact',
                               '--predicate','processIdentifier == '+str(pid)],capture_output=True,text=True,timeout=25)
        (diagnosis/'system-log.txt').write_text(result.stdout[-2*1024*1024:]+'\n'+result.stderr)
    except (OSError,subprocess.SubprocessError) as error:
        (diagnosis/'system-log-error.txt').write_text(str(error))


def fresh_launch(device,env,documents=None):
    # A simulator launch can return an already running application. Force a
    # real relaunch, especially after a synthetic suite parks before guest entry.
    launch_env=dict(env)
    token=env.get('SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN',uuid.uuid4().hex)
    launch_env['SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN']=token
    for name in ['OLDNEWIOS_GLKIT_SELFTEST_ONLY','OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY']:
        launch_env['SIMCTL_CHILD_'+name]='0'
    for name in ['OLDNEWIOS_GLKIT_SELFTEST_ONLY','OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY']:
        if env.get('SIMCTL_CHILD_'+name)=='1':launch_env['SIMCTL_CHILD_'+name]='1'
    try:
        return call('xcrun','simctl','launch','--terminate-running-process',device,IDENTIFIER,env=launch_env)
    except subprocess.TimeoutExpired:
        # CoreSimulator can start the app but hang while replying. Accept only
        # this exact launch token emitted by the actual new native process.
        if documents is not None:
            path=documents/'touchhle-host.log'
            log=path.read_text(errors='replace') if path.exists() else ''
            match=re.search(r'\[CI-LAUNCH-IDENTITY\] token='+re.escape(token)+r'[^\n]* pid=(\d+)',log)
            if match:
                pid=int(match.group(1));os.kill(pid,0)
                print('Timed-out launch verified by fresh native token and live PID:',token,pid,flush=True)
                return IDENTIFIER+': '+str(pid)
        raise


def error_text(error,field):
    value=getattr(error,field,None)
    return value.decode('utf-8',errors='replace') if isinstance(value,bytes) else value


def sign_host():
    # The app bundle is immutable after compilation/extraction. Sign once per
    # job, before any lane starts, rather than rewriting it during setup.
    marker=ROOT/'host-signature-ready'
    if marker.exists():return
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    call('codesign','--force','--deep','--sign','-',str(app),timeout=180)
    marker.write_text('signed in this job\n')

def native_receipt(log, process_alive, expected_checks=()):
    fatal=any(marker in log for marker in ['Guest execution stopped','panicked at','emulator returned 2','[CACHED-FRAMEWORK-FAILURE]'])
    first_frame=any(marker in log for marker in ['[EAGLContext presentRenderbuffer:] first call','[UIKIT-PRESENT] first guest UI frame'])
    render_loop=any(marker in log for marker in ['frame 60 reached','frame 120 reached'])
    checks={marker:marker in log for marker in expected_checks}
    return dict(process_alive=process_alive,fatal_diagnostic=fatal,first_guest_frame=first_frame,
                render_loop=render_loop,checks=checks,
                execution_receipt_passed=process_alive and first_frame and render_loop and not fatal and all(checks.values()),
                visual_review='required; execution receipt does not establish correct game content or completed navigation')

def select():
    inventory = json.loads((ROOT/'devices.json').read_text())
    candidates = [(r, d) for r, devices in inventory['devices'].items()
                  if '.iOS-27-' in r for d in devices
                  if d.get('isAvailable') and d['name'].startswith('iPhone')]
    if not candidates:
        raise RuntimeError('No available iOS 27 iPhone simulator; do not substitute Linux or an older iOS result')
    # Prefer the newest installed iOS27 runtime instead of inventory order.
    # The current Xcode27.1 image also carries an older iOS27.0 runtime.
    candidates.sort(key=lambda item:tuple(map(int,re.search(r'\.iOS-(\d+(?:-\d+)*)',item[0])[1].split('-'))),reverse=True)
    runtime, device = candidates[0]
    REPORTS.mkdir(exist_ok=True)
    (REPORTS/'device.json').write_text(json.dumps({'runtime':runtime, **device}, indent=2))
    print('Native test target:', runtime, device['name'], device['udid'], flush=True)

def instrument():
    if (ROOT/'composition_alpha_probe.rs').exists():
        path=RUNTIME/'src/frameworks/core_animation/composition.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'composition_alpha_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'native/widgets.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'composition_alpha_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/core_animation.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) use composition::ci_bitmap_alpha;\n',encoding='utf-8')
    if (ROOT/'attributed_value_probe.rs').exists():
        path=RUNTIME/'src/frameworks/foundation/oldnewios_attributed.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'attributed_value_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/foundation.rs'
        source=path.read_text(encoding='utf-8');before='    class_exports: &[';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n        oldnewios_attributed::ci_attributed_values::CLASSES,'),encoding='utf-8')
        path=RUNTIME/'native/widgets.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'attributed_value_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
    if (ROOT/'ui_batch_probe.rs').exists():
        shutil.copy2(ROOT/'ui_batch_probe.rs',RUNTIME/'src/oldnewios_ci_ui_batch.rs')
        path=RUNTIME/'src/lib.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_ui_batch;\n',encoding='utf-8')
        path=RUNTIME/'native/widgets.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'ui_batch_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
    if (RUNTIME/'src/objc/oldnewios_runtime_contracts.rs').exists():
        path=RUNTIME/'src/objc/oldnewios_runtime_contracts.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'runtime_contracts_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/foundation.rs'
        source=path.read_text(encoding='utf-8');before='    class_exports: &[';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n        crate::objc::oldnewios_runtime_contracts::ci_runtime_contracts::CLASSES,'),encoding='utf-8')
        path=RUNTIME/'native/widgets.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'runtime_contracts_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
    metrics = RUNTIME/'src/frameworks/foundation/oldnewios_attributed/measurement.rs'
    if metrics.exists():
        source = metrics.read_text()
        marker = '    if ok == 0 {'
        assert source.count(marker) == 1
        metrics.write_text(source.replace(marker,'''    static SAMPLES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
    if SAMPLES.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < 160 {
        let length: u32 = msg![env;text length];
        eprintln!("[CI-TEXT-LAYOUT] value={:?} len={} limit={:?} opts={:#x} ok={} bounds={:?} draw={} ink={}",
            string, length, limit, options, ok, &out[..4], origin.is_some(), pixels.chunks_exact(4).any(|p|p[3]!=0));
    }
'''+marker))
    from audio_route_instrument import instrument as instrument_audio_route
    instrument_audio_route(RUNTIME)
    from asset_io_instrument import instrument as instrument_asset_io
    instrument_asset_io(ROOT, RUNTIME)

    appearance=RUNTIME/'src/frameworks/uikit/ui_view_controller/oldnewios_containment.rs'
    if appearance.exists():
        source=appearance.read_text()
        before='pub(super) fn begin(env: &mut Environment, this: id, appearing: bool, animated: bool) {'
        assert source.count(before)==1
        source=source.replace(before,before+'''
    static TRACE:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
    if TRACE.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<96 {
        let class=crate::objc::ObjC::read_isa(this,&env.mem);
        eprintln!("[CI-CONTROLLER-TRANSITION] {} appearing={} animated={}",env.objc.try_get_class_name(class).unwrap_or("?"),appearing,animated);
    }
''')
        appearance.write_text(source)

    if (ROOT/"gpu_instrument.py").exists():
        from gpu_instrument import instrument as instrument_gpu
        instrument_gpu(ROOT, RUNTIME)
    # Observe every dispatch with an RAII frame, isolated by runtime owner and
    # guest coroutine. Dump only the first overflow, without bypassing calls.
    shutil.copy2(ROOT/'dispatch_chain_probe.rs',RUNTIME/'src/oldnewios_ci_dispatch.rs')
    path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_dispatch;\n')
    path=RUNTIME/'src/objc/messages.rs';source=path.read_text()
    before='    let depth = _guard.depth();';assert source.count(before)==1
    source=source.replace(before,before+'''
    let _ci_dispatch_guard=crate::oldnewios_ci_dispatch::enter(env,
        std::rc::Rc::as_ptr(&env.objc.dispatch_depths) as usize,receiver,selector,depth);
''')
    before='IMP::Guest(guest_imp) => guest_imp.call_without_pushing_stack_frame(env),\n                }'
    assert source.count(before)==1
    source=source.replace(before,before+'\n                crate::oldnewios_ci_dispatch::contract(env,std::rc::Rc::as_ptr(&env.objc.dispatch_depths) as usize,receiver,selector,true);')
    path.write_text(source)
    cookie_path=RUNTIME/'src/frameworks/foundation/ns_http_cookie.rs'
    if cookie_path.exists():
        source=cookie_path.read_text()
        before='    let result = native_http::cookies(env, fields);'
        assert source.count(before)==1
        source=source.replace(before,'''    static TRACE:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
    let trace=TRACE.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<192;
    if trace {
        let keys=fields.get("properties").and_then(Value::as_dictionary).map(|p|p.keys().cloned().collect::<Vec<_>>()).unwrap_or_default();
        eprintln!("[CI-COOKIE-TRANSFER] operation={} property_keys={:?} scoped={}",name,keys,fields.contains_key("scope"));
    }
'''+before+'''
    if trace {eprintln!("[CI-COOKIE-TRANSFER] operation={} created={} cookies={}",name,result.contains_key("cookie"),result.get("cookies").and_then(Value::as_array).map_or(0,Vec::len));}
''')
        cookie_path.write_text(source)
    path=RUNTIME/'platform/ios/Sources/NativeHost.swift'
    source=path.read_text()
    before='        migrateLegacyNetworkSetting(in: documents)\n        reload()'
    assert source.count(before)==1
    after=before+'''
        // CI-only trigger: same library metadata and native launch path as a tap.
        if let name = ProcessInfo.processInfo.environment["OLDNEWIOS_PROBE_APP"] {
            DispatchQueue.main.asyncAfter(deadline: .now() + 2) { [weak self] in
                guard let self, let game = self.games.first(where: { $0.url.lastPathComponent == name }) else {
                    print("[CI-PROBE] fixture missing from native library")
                    return
                }
                if let mode = ProcessInfo.processInfo.environment["OLDNEWIOS_PROFILE_SELFTEST"] {
                    var profile = GameLaunchProfile()
                    profile.orientation = mode == "local-left" ? 1 : mode == "local-right" ? 2 : 4
                    profile.screen = .widescreen
                    profile.networkAccess = false
                    profile.frameLimit = .thirty
                    profile.gameCenter = mode == "default" ? .automatic : .localPlayer
                    GameProfileStore().save(profile, for: name)
                } else { GameProfileStore().remove(name) }
                if let pack = ProcessInfo.processInfo.environment["OLDNEWIOS_CI_RESOURCE_PACK"] {
                    do {
                        let (id, destination) = try ResourcePackStore.newDestination()
                        let core = try EmulatorCore.load(.interpreter)
                        let count = try core.importResources(from: URL(fileURLWithPath: pack), to: destination)
                        var profile = GameProfileStore().load(name)
                        profile.resourcePackID = id
                        profile.resourcePackName = URL(fileURLWithPath: pack).lastPathComponent
                        GameProfileStore().save(profile, for: name)
                        print("[CI-RESOURCE-IMPORT] original support data imported through production API: \\(count) entries")
                    } catch {
                        print("[CI-RESOURCE-IMPORT-FAIL] \\(error)")
                        return
                    }
                }
                self.launch(game, scaleHack: 1, orientation: 0, networkAccess: ProcessInfo.processInfo.environment["OLDNEWIOS_PROBE_NETWORK"] == "1", analogTilt: true)
            }
        }
'''
    source=source.replace(before,after)
    before='                self.launch(game, scaleHack: 1, orientation: 0, networkAccess: ProcessInfo.processInfo.environment["OLDNEWIOS_PROBE_NETWORK"] == "1", analogTilt: true)'
    assert source.count(before)==1
    source=source.replace(before,'''                if let fixture = ProcessInfo.processInfo.environment["OLDNEWIOS_IMPORT_AUDIO_FIXTURE"] {
                    Task { @MainActor in
                        do {
                            let imported = try await ImportedMusicFiles.importTrack(URL(fileURLWithPath:fixture))
                            var catalog = ImportedMusicFiles.read()
                            if !catalog.tracks.contains(where:{$0.digest==imported.digest}) { catalog.tracks.append(imported) }
                            try ImportedMusicFiles.save(catalog)
                            guard imported.title == "Local Audio Test", imported.playbackDuration > 40 else {
                                print("[CI-AUDIO-IMPORT-FAIL] production importer metadata mismatch")
                                return
                            }
                            var profile = GameProfileStore().load(name)
                            UserDefaults.standard.set(true, forKey: "useImportedMusic")
                            profile.networkAccess = nil
                            GameProfileStore().save(profile,for:name)
                            print("[CI-AUDIO-IMPORT] production file coordination, audio validation, duration, hash, copy and persistent catalog passed")
                            self.launch(game,scaleHack:1,orientation:0,networkAccess:ProcessInfo.processInfo.environment["OLDNEWIOS_PROBE_NETWORK"] == "1",analogTilt:true)
                        } catch {print("[CI-AUDIO-IMPORT-FAIL] \\(error)")}
                    }
                    return
                }
'''+before)
    before='            coreOverride = CoreSelection.override(forBundleIdentifier: game.bundleIdentifier)'
    assert source.count(before)==1
    source=source.replace(before,before+'''
            if ProcessInfo.processInfo.environment["OLDNEWIOS_PROFILE_UI"] == game.url.lastPathComponent {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                    showingGameSettings = true
                    print("[CI-PROFILE-UI] opened per-game settings from library state")
                    fflush(nil)
                }
            }
''')
    path.write_text(source)
    shutil.copy2(ROOT/'profile_probe.rs',RUNTIME/'src/oldnewios_ci_profile.rs')
    remote=RUNTIME/'platform/ios/Sources/RemoteLogs.swift'
    if remote.exists():
        source=remote.read_text()
        before='    func startIfConfigured() {'
        assert source.count(before)==1
        source=source.replace(before,before+'''
        // CI-only loopback configuration; exercise the normal production sender.
        if let ip = ProcessInfo.processInfo.environment["OLDNEWIOS_REMOTE_LOG_IP"] {
            address = ip
        }
''')
        remote.write_text(source)
    path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_profile;\n')
    path=RUNTIME/'src/environment.rs';source=path.read_text()
    before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
    path.write_text(source.replace(before,before+'''
                    if std::env::var_os("OLDNEWIOS_PROFILE_SELFTEST").is_some() {
                        crate::oldnewios_ci_profile::run(env);
                        loop { env.sleep(std::time::Duration::from_millis(50)); }
                    }
                    if std::env::var_os("OLDNEWIOS_IMPORT_AUDIO_FIXTURE").is_some() {
                        crate::frameworks::media_player::native_media::ci_verify_imported_guest(env);
                    }
'''))
    # Compare Foundation's answer with the VFS directly. Record observations
    # only: do not bypass an API result or alter resource lookup behavior.
    path=RUNTIME/'src/frameworks/foundation/ns_bundle.rs';source=path.read_text()
    before='    let file_exists: bool = msg![env; file_manager fileExistsAtPath:path];'
    assert source.count(before)==1
    path.write_text(source.replace(before,before+'''
    if !file_exists {
        let requested = crate::frameworks::foundation::ns_string::to_rust_string(env, path);
        let guest = crate::fs::GuestPath::new(requested.as_ref());
        let direct = env.fs.exists(guest);
        let parent = guest.parent();
        let entries = parent.and_then(|parent| env.fs.enumerate(parent).ok().map(|entries| entries.count()));
        eprintln!("[CI-BUNDLE-EXISTS] path={:?} foundation={} vfs={} parent_entries={:?}", requested, file_exists, direct, entries);
    }
'''))
    path=RUNTIME/'platform/ios/Sources/main.m'
    source=path.read_text()
    assert source.count('#import <Foundation/Foundation.h>')==1
    source=source.replace('#import <Foundation/Foundation.h>', '''#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
static dispatch_source_t ci_target_timer;
static UITextField *ci_text_field(UIView *view) {
    if ([view isKindOfClass:[UITextField class]] && view.isFirstResponder) { return (UITextField *)view; }
    for (UIView *child in view.subviews) {
        UITextField *found = ci_text_field(child);
        if (found != nil) { return found; }
    }
    return nil;
}
''')
    before='    SDL_iPhoneSetEventPump(SDL_TRUE);'
    assert source.count(before)==1
    after='''    // CI-only ordinary SDL touch input into the centered game viewport.
    const char *probe_aspect = getenv("OLDNEWIOS_PROBE_ASPECT");
    if (probe_aspect != NULL) {
        double aspect = atof(probe_aspect);
        void (^probe_touch)(double, double, double, double, double) = ^(double relative_x, double relative_y, double end_x, double end_y, double duration) {
            SDL_Window *window = SDL_GetWindowFromID(1);
            if (window == NULL) { fprintf(stderr, "[CI-INPUT] no SDL window\\n"); return; }
            int width, height;
            SDL_GetWindowSize(window, &width, &height);
            double viewport_width = width, viewport_height = width / aspect;
            if (viewport_height > height) { viewport_height = height; viewport_width = height * aspect; }
            SDL_Event click;
            SDL_zero(click);
            click.type = SDL_FINGERDOWN;
            click.tfinger.timestamp = SDL_GetTicks();
            click.tfinger.windowID = SDL_GetWindowID(window);
            click.tfinger.touchId = 1;
            click.tfinger.fingerId = 0x1357;
            click.tfinger.pressure = 1.0;
            click.tfinger.x = ((width - viewport_width) / 2 + relative_x * viewport_width) / width;
            click.tfinger.y = ((height - viewport_height) / 2 + relative_y * viewport_height) / height;
            SDL_PushEvent(&click);
            fprintf(stderr, "[CI-INPUT] down at %.3f,%.3f in %dx%d\\n", click.tfinger.x, click.tfinger.y, width, height);
            double normalized_end_x = ((width - viewport_width) / 2 + end_x * viewport_width) / width;
            double normalized_end_y = ((height - viewport_height) / 2 + end_y * viewport_height) / height;
            if (end_x != relative_x || end_y != relative_y) {
                for (int step=1; step<=12; step++) {
                    double fraction=step/12.0;
                    dispatch_after(dispatch_time(DISPATCH_TIME_NOW, duration*fraction*NSEC_PER_SEC),dispatch_get_main_queue(),^{
                        SDL_Event move=click;
                        move.type=SDL_FINGERMOTION;
                        move.tfinger.timestamp=SDL_GetTicks();
                        move.tfinger.x=click.tfinger.x+(normalized_end_x-click.tfinger.x)*fraction;
                        move.tfinger.y=click.tfinger.y+(normalized_end_y-click.tfinger.y)*fraction;
                        SDL_PushEvent(&move);
                    });
                }
            }
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW, duration*NSEC_PER_SEC), dispatch_get_main_queue(), ^{
                SDL_Event up = click;
                up.type = SDL_FINGERUP;
                up.tfinger.timestamp = SDL_GetTicks();
                up.tfinger.pressure = 0.0;
                up.tfinger.x = normalized_end_x;
                up.tfinger.y = normalized_end_y;
                SDL_PushEvent(&up);
                fprintf(stderr, "[CI-INPUT] up\\n");
            });
        };
        const char *target_path = getenv("OLDNEWIOS_PROBE_TARGET_POINT");
        if(target_path) {
            NSString *queue = [NSString stringWithUTF8String:target_path];
            ci_target_timer = dispatch_source_create(DISPATCH_SOURCE_TYPE_TIMER,0,0,dispatch_get_main_queue());
            dispatch_source_set_timer(ci_target_timer,DISPATCH_TIME_NOW,NSEC_PER_SEC/5,NSEC_PER_SEC/50);
            dispatch_source_set_event_handler(ci_target_timer,^{
                NSData *data=[NSData dataWithContentsOfFile:queue];
                NSArray *point=data?[NSJSONSerialization JSONObjectWithData:data options:0 error:NULL]:nil;
                if([point isKindOfClass:NSArray.class] && point.count==2) {
                    [NSFileManager.defaultManager removeItemAtPath:queue error:NULL];
                    double x=[point[0] doubleValue], y=[point[1] doubleValue];
                    probe_touch(x,y,x,y,0.20);
                }
            });
            dispatch_resume(ci_target_timer);
        }
        const char *input_json = getenv("OLDNEWIOS_PROBE_INPUT");
        if (input_json != NULL) {
            NSData *input_data = [[NSString stringWithUTF8String:input_json] dataUsingEncoding:NSUTF8StringEncoding];
            NSArray *actions = [NSJSONSerialization JSONObjectWithData:input_data options:0 error:nil];
            for (NSDictionary *action in actions) {
                double seconds = [action[@"seconds"] doubleValue];
                NSArray *point = action[@"start"];
                double x = [point[0] doubleValue], y = [point[1] doubleValue];
                NSArray *end = action[@"end"] ?: point;
                double ex = [end[0] doubleValue], ey = [end[1] doubleValue];
                double duration = action[@"duration"] ? [action[@"duration"] doubleValue] : 0.25;
                duration=duration<0.05?0.05:(duration>2.0?2.0:duration);
                dispatch_after(dispatch_time(DISPATCH_TIME_NOW, seconds * NSEC_PER_SEC), dispatch_get_main_queue(), ^{ probe_touch(x, y, ex, ey, duration); });
            }
        }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 5 * NSEC_PER_SEC), dispatch_get_main_queue(), ^{
            fprintf(stderr, "[CI-MAIN-QUEUE] deferred native work executed during guest session\\n");
        });
        dispatch_block_t probe_ime = ^{
            UITextField *field = nil;
            for (UIWindow *native_window in UIApplication.sharedApplication.windows) {
                field = ci_text_field(native_window);
                if (field != nil) { break; }
            }
            if (field == nil) { fprintf(stderr, "[CI-IME] no active native text field\\n"); return; }
            [field setMarkedText:@"play" selectedRange:NSMakeRange(4, 0)];
            [NSNotificationCenter.defaultCenter postNotificationName:UITextFieldTextDidChangeNotification object:field];
            fprintf(stderr, "[CI-IME] marked composition active=%d\\n", field.markedTextRange != nil);
            [field setMarkedText:@"Player" selectedRange:NSMakeRange(6, 0)];
            [field unmarkText];
            [NSNotificationCenter.defaultCenter postNotificationName:UITextFieldTextDidChangeNotification object:field];
            fprintf(stderr, "[CI-IME] composition committed; type=%ld secure=%d\\n", (long)field.keyboardType, field.secureTextEntry);
            if ([field.delegate respondsToSelector:@selector(textFieldShouldReturn:)]) {
                [field.delegate textFieldShouldReturn:field];
            }
        };
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 90 * NSEC_PER_SEC), dispatch_get_main_queue(), probe_ime);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 450 * NSEC_PER_SEC), dispatch_get_main_queue(), probe_ime);
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW, 560 * NSEC_PER_SEC), dispatch_get_main_queue(), probe_ime);
    }
'''+before
    path.write_text(source.replace(before,after))
    target=RUNTIME/'src/frameworks/uikit/ui_view/oldnewios_ci_target_input.rs'
    shutil.copy2(ROOT/'target_input_probe.rs',target)
    path=RUNTIME/'src/frameworks/uikit/ui_view.rs'
    path.write_text(path.read_text()+'\nmod oldnewios_ci_target_input;\n')
    path=RUNTIME/'src/frameworks/uikit/ui_view/oldnewios_layout.rs'
    source=path.read_text()
    before='pub(crate) fn flush(env: &mut Environment) {'
    assert source.count(before)==1
    path.write_text(source.replace(before,before+'\n    super::oldnewios_ci_target_input::poll(env);'))
    path=RUNTIME/'platform/ios/rust-entry/src/lib.rs'
    source=path.read_text()
    before='    args.push("--no-error-popup".to_owned());'
    assert source.count(before)==1
    path.write_text(source.replace(before,before+'\n    args.push("--print-fps".to_owned());'))
    # Diagnostic timing is CI-only and never enters the distributable source.
    (RUNTIME/'src/oldnewios_ci_perf.rs').write_text('''
use std::collections::BTreeMap;
use std::sync::{atomic::{AtomicU64, Ordering}, Mutex, OnceLock};
use std::time::Instant;
struct State { start: Instant, last: Instant, totals: BTreeMap<&'static str, (u64, u128)> }
static STATE: OnceLock<Mutex<State>> = OnceLock::new();
static CALLS: AtomicU64 = AtomicU64::new(0);
pub struct Guard { tag: &'static str, start: Option<Instant>, weight: u64 }
pub fn measure(tag: &'static str, weight: u64) -> Guard {
    let sampled = weight == 1 || CALLS.fetch_add(1, Ordering::Relaxed) % weight == 0;
    Guard { tag, start: sampled.then(Instant::now), weight }
}
impl Drop for Guard {
    fn drop(&mut self) {
        let Some(start) = self.start else { return; };
        let elapsed = start.elapsed().as_nanos() * self.weight as u128;
        record(self.tag, elapsed);
    }
}
pub fn record_wait(duration: std::time::Duration) { record("requested_frame_wait", duration.as_nanos()); }
fn record(tag: &'static str, elapsed: u128) {
        let now = Instant::now();
        let state = STATE.get_or_init(|| Mutex::new(State { start: now, last: now, totals: BTreeMap::new() }));
        let mut state = state.lock().unwrap();
        let total = state.totals.entry(tag).or_default();
        total.0 += 1; total.1 += elapsed;
        if now.duration_since(state.last).as_secs() >= 5 {
            state.last = now;
            for (tag, (samples, nanos)) in &state.totals {
                eprintln!("[CI-PERF] tag={} wall_ms={} estimated_inclusive_ms={} samples={}", tag, now.duration_since(state.start).as_millis(), nanos / 1_000_000, samples);
            }
        }
}
''')
    path=RUNTIME/'src/lib.rs'
    path.write_text(path.read_text()+'\nmod oldnewios_ci_perf;\n')
    for relative, before, tag, weight in [
        ('src/cpu.rs','    pub fn run_or_step(&mut self, mem: &mut Mem, mut ticks: Option<&mut u64>) -> CpuState {','cpu',256),
        ('src/frameworks/opengles/eagl.rs','- (bool)presentRenderbuffer:(NSUInteger)target {','eagl_present',1),
        ('src/frameworks/opengles/eagl.rs','unsafe fn present_renderbuffer(env: &mut Environment, context: id) {','gpu_direct_present',1),
        ('src/frameworks/opengles/eagl.rs','unsafe fn read_renderbuffer(gles: &mut dyn GLES, pixel_buffer: Vec<u8>) -> Option<(Vec<u8>, u32, u32)> {','gpu_readback',1),
        ('src/frameworks/core_animation/composition.rs','pub fn recomposite_if_necessary(env: &mut Environment, force: bool) -> Option<Instant> {','uikit_composite',1),
        ('src/window.rs','    pub fn poll_for_events(&mut self, options: &Options) {','native_event_pump',256),
    ]:
        path=RUNTIME/relative;source=path.read_text();assert source.count(before)==1
        path.write_text(source.replace(before,before+f'\n    let _ci_perf = crate::oldnewios_ci_perf::measure("{tag}", {weight});'))
    path=RUNTIME/'src/frameworks/opengles/eagl.rs';source=path.read_text()
    sleep_variables = ['sleep_for', 'remaining']
    assert sum(source.count('env.sleep('+name+');') for name in sleep_variables)==4
    for name in sleep_variables:
        source=source.replace('env.sleep('+name+');', 'crate::oldnewios_ci_perf::record_wait('+name+'); env.sleep('+name+');')
    path.write_text(source)
    # Compile the CI-only ABI checks into this host, never into a device IPA.
    if (RUNTIME/'src/objc/oldnewios_signature.rs').exists():
        shutil.copy2(ROOT/'invocation_probe.rs',RUNTIME/'src/oldnewios_ci_invocation.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_invocation;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                    if std::env::var_os("OLDNEWIOS_INVOCATION_SELFTEST").is_some() { crate::oldnewios_ci_invocation::run(env); }'))
    if (RUNTIME/'src/frameworks/audio_toolbox/audio_queue/oldnewios_timeline.rs').exists():
        shutil.copy2(ROOT/'audio_timeline_probe.rs',RUNTIME/'src/oldnewios_ci_audio.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_audio;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                    if std::env::var_os("OLDNEWIOS_AUDIO_SELFTEST").is_some() { crate::oldnewios_ci_audio::run(env); }'))

    if (RUNTIME/'src/frameworks/uikit/ui_view/ui_web_view/oldnewios_web_load.rs').exists():
        shutil.copy2(ROOT/'web_load_probe.rs',RUNTIME/'src/oldnewios_ci_web.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_web;\n')
        path=RUNTIME/'src/frameworks/uikit.rs';source=path.read_text()
        before='    class_exports: &[';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n        crate::oldnewios_ci_web::CLASSES,'))
        path=RUNTIME/'src/frameworks/uikit/ui_view/ui_web_view.rs'
        path.write_text(path.read_text()+'''\npub(crate) fn ci_pending_timer(env: &Environment, view: id) -> id {
    env.objc.borrow::<UIWebViewHostObject>(view).pending_load_timer
}\n''')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                    if std::env::var_os("OLDNEWIOS_WEB_SELFTEST").is_some() { crate::oldnewios_ci_web::run(env); }'))

    if (RUNTIME/'src/frameworks/core_graphics/cg_bitmap_context/oldnewios_pixels.rs').exists():
        shutil.copy2(ROOT/'bitmap_probe.rs',RUNTIME/'src/oldnewios_ci_bitmap.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_bitmap;\n')

    if (RUNTIME/'src/fs/oldnewios_io.rs').exists():
        shutil.copy2(ROOT/'fs_error_probe.rs',RUNTIME/'src/oldnewios_ci_fs.rs')
        shutil.copy2(ROOT/'bundle_resource_probe.rs',RUNTIME/'src/oldnewios_ci_bundle.rs')
        shutil.copy2(ROOT/'sqlite_capability_probe.rs',RUNTIME/'src/oldnewios_ci_sqlite.rs')
        shutil.copy2(ROOT/'host_imp_probe.rs',RUNTIME/'src/oldnewios_ci_imp.rs')
        shutil.copy2(ROOT/'image_probe.rs',RUNTIME/'src/oldnewios_ci_image.rs')
        shutil.copy2(ROOT/'motion_probe.rs',RUNTIME/'src/oldnewios_ci_motion.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_fs;\nmod oldnewios_ci_bundle;\nmod oldnewios_ci_sqlite;\n')
        path.write_text(path.read_text()+'\nmod oldnewios_ci_imp;\n')
        path.write_text(path.read_text()+'\nmod oldnewios_ci_image;\n')
        path.write_text(path.read_text()+'\nmod oldnewios_ci_motion;\n')
        path=RUNTIME/'src/frameworks/foundation.rs';source=path.read_text()
        before='    class_exports: &[';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n        crate::oldnewios_ci_imp::CLASSES,'))
        path=RUNTIME/'src/fs.rs';path.write_text(path.read_text()+'''
pub(crate) fn ci_remove_backing_file(fs: &Fs, path: &GuestPath) {
    let Some(FsNode::File { location: FileLocation::Path(path), .. }) = fs.lookup_node(path) else { panic!("CI fixture backing file missing") };
    std::fs::remove_file(path).unwrap();
}
pub(crate) fn ci_remove_backing_directory(fs: &Fs, path: &GuestPath) {
    let Some(FsNode::Directory { writeable:Some(path), .. }) = fs.lookup_node(path) else { panic!("CI fixture backing directory missing") };
    std::fs::remove_dir(path).unwrap();
}
''')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
        path.write_text(source.replace(before,before+'''
                    if std::env::var_os("OLDNEWIOS_AUDIO_SELFTEST").is_some() { crate::oldnewios_ci_fs::run(env); }
                    if std::env::var("OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY").as_deref()==Ok("1") {
                        crate::oldnewios_ci_fs::run(env);
                        crate::oldnewios_ci_imp::run(env);
                        crate::oldnewios_ci_bundle::run(env);
                        crate::oldnewios_ci_sqlite::run(env);
                        crate::oldnewios_ci_image::run(env);
                        crate::oldnewios_ci_motion::run(env);
                        loop { env.sleep(std::time::Duration::from_millis(50)); }
                    }
'''))
        if (RUNTIME/'src/objc/oldnewios_runtime_contracts.rs').exists():
            source=path.read_text(encoding='utf-8')
            before='                        crate::oldnewios_ci_imp::run(env);'
            assert source.count(before)==1
            source=source.replace(before,'                        crate::objc::oldnewios_runtime_contracts::ci_runtime_contracts::run(env);\n'+before)
            start=source.index('if std::env::var("OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY").as_deref()==Ok("1")')
            assert start<source.index('ci_runtime_contracts::run(env)')<source.index('loop { env.sleep(std::time::Duration::from_millis(50)); }',start)
            path.write_text(source,encoding='utf-8')
        if (RUNTIME/'src/oldnewios_ci_ui_batch.rs').exists():
            source=path.read_text(encoding='utf-8')
            before='                        crate::oldnewios_ci_imp::run(env);'
            assert source.count(before)==1
            source=source.replace(before,'                        crate::oldnewios_ci_ui_batch::run(env);\n'+before)
            start=source.index('if std::env::var("OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY").as_deref()==Ok("1")')
            assert start<source.index('oldnewios_ci_ui_batch::run(env)')<source.index('loop { env.sleep(std::time::Duration::from_millis(50)); }',start)
            path.write_text(source,encoding='utf-8')
        if (ROOT/'attributed_value_probe.rs').exists():
            source=path.read_text(encoding='utf-8')
            before='                        crate::oldnewios_ci_imp::run(env);'
            assert source.count(before)==1
            path.write_text(source.replace(before,'                        crate::frameworks::foundation::oldnewios_attributed::ci_attributed_values::run(env);\n'+before),encoding='utf-8')

    if (RUNTIME/'src/oldnewios_ci_bitmap.rs').exists():
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_motion::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_bitmap::run(env);'))

    if (RUNTIME/'src/frameworks/core_media/oldnewios_time.rs').exists():
        shutil.copy2(ROOT/'shared_abi_probe.rs',RUNTIME/'src/oldnewios_ci_shared.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_shared;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                    if std::env::var_os("OLDNEWIOS_SHARED_SELFTEST").is_some() { crate::oldnewios_ci_shared::run(env); }'))

    if (RUNTIME/'src/libc/pthread/key.rs').exists() and 'pub fn thread_pointer' in (RUNTIME/'src/libc/pthread/key.rs').read_text():
        shutil.copy2(ROOT/'thread_storage_probe.rs',RUNTIME/'src/oldnewios_ci_tsd.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_tsd;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                    if std::env::var_os("OLDNEWIOS_SHARED_SELFTEST").is_some() { crate::oldnewios_ci_tsd::run(env); }'))

    if (RUNTIME/'src/frameworks/gl_kit/drawable.rs').exists():
        if (ROOT/'layer_display_probe.rs').exists():
            path=RUNTIME/'src/frameworks/core_animation/ca_eagl_layer.rs'
            source=path.read_text(encoding='utf-8')
            before='@end\n\n};';assert source.count(before)==1
            source=source.replace(before,'''@end
@implementation OldNewiOSDisplayProbeLayer: CALayer
- (())display { ci_display_callback(); }
@end

};''')
            path.write_text(source+'\n'+(ROOT/'layer_display_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (ROOT/'input_view_probe.rs').exists():
            path=RUNTIME/'src/frameworks/uikit/ui_text_input.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'input_view_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (ROOT/'picker_sheet_probe.rs').exists():
            shutil.copy2(ROOT/'picker_sheet_probe.rs',RUNTIME/'src/oldnewios_ci_picker_sheet.rs')
            path=RUNTIME/'src/lib.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_picker_sheet;\n',encoding='utf-8')
            path=RUNTIME/'src/frameworks/uikit.rs';source=path.read_text(encoding='utf-8')
            before='    class_exports: &[';assert source.count(before)==1
            path.write_text(source.replace(before,before+'\n        crate::oldnewios_ci_picker_sheet::CLASSES,'),encoding='utf-8')
        if (ROOT/'touch_semantics_probe.rs').exists():
            path=RUNTIME/'src/frameworks/uikit/ui_touch.rs'
            source=path.read_text(encoding='utf-8')
            before='@end\n\n};';assert source.count(before)==1
            source=source.replace(before,'''@end
@implementation OldNewIOSTouchProbe: NSObject
- (())didTap { CI_TAPS.fetch_add(1, std::sync::atomic::Ordering::SeqCst); }
- (())didSwipe { CI_SWIPES.fetch_add(1, std::sync::atomic::Ordering::SeqCst); }
- (())didControlUp { CI_CONTROL_UP.fetch_add(1, std::sync::atomic::Ordering::SeqCst); }
- (())didControlCancel { CI_CONTROL_CANCEL.fetch_add(1, std::sync::atomic::Ordering::SeqCst); }
@end

};''')
            path.write_text(source+'\n'+(ROOT/'touch_semantics_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (ROOT/'audio_route_probe.rs').exists():
            path=RUNTIME/'src/frameworks/audio_toolbox/audio_session.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'audio_route_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (ROOT/'present_arbitration_probe.rs').exists():
            shutil.copy2(ROOT/'present_arbitration_probe.rs',RUNTIME/'src/oldnewios_ci_present_arbitration.rs')
            path=RUNTIME/'src/lib.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_present_arbitration;\n',encoding='utf-8')
        if (ROOT/'framebuffer_attachment_probe.rs').exists():
            path=RUNTIME/'src/frameworks/opengles/gles_guest.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'framebuffer_attachment_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
            path=RUNTIME/'src/frameworks/opengles.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_framebuffer_attachments(env: &mut crate::Environment) { gles_guest::ci_verify_framebuffer_attachments(env); }\n',encoding='utf-8')
        if (RUNTIME/'src/frameworks/foundation/ns_run_loop/oldnewios_deadlines.rs').exists():
            path=RUNTIME/'src/frameworks/foundation/ns_run_loop.rs'
            source=path.read_text(encoding='utf-8')
            before='@end\n\n};';assert source.count(before)==1
            source=source.replace(before,'''@end
@implementation OldNewiOSTimerDeadlineProbe: NSObject
- (())replaceTimer:(id)timer { ci_timer_replace(env, this, timer); }
- (())childDidFire:(id)_timer {}
- (())slowTimer:(id)_timer {
    CI_SLOW_TIMER_CALLS.fetch_add(1,std::sync::atomic::Ordering::SeqCst);
    std::thread::sleep(std::time::Duration::from_millis(125));
}
@end

};''')
            path.write_text(source+'\n'+(ROOT/'timer_deadline_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (ROOT/'display_timing_probe.rs').exists():
            path=RUNTIME/'src/frameworks/core_animation/ca_display_link.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'display_timing_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        if (RUNTIME/'src/frameworks/uikit/ui_view/ui_window/oldnewios_nib_root.rs').exists():
            shutil.copy2(ROOT/'nib_root_probe.rs',RUNTIME/'src/oldnewios_ci_nibroot.rs')
            path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_nibroot;\n')
        if 'fn glCopyTextureLevelsAPPLE(' in (RUNTIME/'src/frameworks/opengles/gles_guest.rs').read_text():
            path=RUNTIME/'src/frameworks/opengles/gles_guest.rs'
            path.write_text(path.read_text()+'\n'+(ROOT/'gles_extensions_probe.rs').read_text())
            path=RUNTIME/'src/frameworks/opengles.rs'
            path.write_text(path.read_text()+'\npub(crate) fn ci_verify_native_extensions(env: &mut crate::Environment) { gles_guest::ci_verify_native_extensions(env); }\n')
        if 'fn native_context_string(' in (RUNTIME/'src/frameworks/opengles/gles_guest.rs').read_text(encoding='utf-8'):
            path=RUNTIME/'src/frameworks/opengles/gles_guest.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'gles_profile_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
            path=RUNTIME/'src/frameworks/opengles.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_native_profile(env: &mut crate::Environment) { gles_guest::ci_verify_native_profile(env); }\n',encoding='utf-8')
        path=RUNTIME/'src/frameworks/opengles/eagl.rs'
        path.write_text(path.read_text()+'\n'+(ROOT/'readback_probe.rs').read_text())
        path=RUNTIME/'src/frameworks/opengles.rs'
        path.write_text(path.read_text()+'\npub(crate) fn ci_verify_readback(env: &mut crate::Environment) { eagl::ci_verify_readback(env); }\n')
        path.write_text(path.read_text()+'\npub(crate) fn ci_verify_present_swap(env: &mut crate::Environment) { eagl::ci_verify_present_swap(env); }\n')
        shutil.copy2(ROOT/'glkit_probe.rs',RUNTIME/'src/oldnewios_ci_glkit.rs')
        if 'ci_verify_native_profile' in (RUNTIME/'src/frameworks/opengles.rs').read_text(encoding='utf-8'):
            path=RUNTIME/'src/oldnewios_ci_glkit.rs';source=path.read_text(encoding='utf-8')
            before='pub fn run(env:&mut Environment) {';assert source.count(before)==1
            path.write_text(source.replace(before,before+'\n    crate::frameworks::opengles::ci_verify_native_profile(env);'),encoding='utf-8')
        if 'ci_verify_native_extensions' in (RUNTIME/'src/frameworks/opengles.rs').read_text(encoding='utf-8'):
            path=RUNTIME/'src/oldnewios_ci_glkit.rs';source=path.read_text(encoding='utf-8')
            before='pub fn run(env:&mut Environment) {';assert source.count(before)==1
            path.write_text(source.replace(before,before+'\n    crate::frameworks::opengles::ci_verify_native_extensions(env);'),encoding='utf-8')
        if (ROOT/'input_view_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::uikit::ui_text_input::ci_verify_input_view(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'image_context_probe.rs').exists():
            shutil.copy2(ROOT/'image_context_probe.rs',RUNTIME/'src/oldnewios_ci_image_context.rs')
            path=RUNTIME/'src/lib.rs'
            path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_image_context;\n',encoding='utf-8')
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::oldnewios_ci_image_context::run(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'picker_sheet_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::oldnewios_ci_picker_sheet::run(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'touch_semantics_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::uikit::ui_touch::ci_verify_touch_semantics(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'audio_route_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::audio_toolbox::audio_session::ci_verify_audio_route(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'present_arbitration_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::oldnewios_ci_present_arbitration::run(env);')
            path.write_text(source,encoding='utf-8')
        if (ROOT/'framebuffer_attachment_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::opengles::ci_verify_framebuffer_attachments(env);')
            path.write_text(source,encoding='utf-8')
        if (RUNTIME/'src/frameworks/foundation/ns_run_loop/oldnewios_deadlines.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::foundation::ns_run_loop::ci_verify_timer_deadlines(env);')
            path.write_text(source,encoding='utf-8')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_glkit;\n')
        if (ROOT/'display_timing_probe.rs').exists():
            path=RUNTIME/'src/oldnewios_ci_glkit.rs'
            source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
                'pub fn run(env:&mut Environment) {\n    crate::frameworks::core_animation::ca_display_link::ci_verify_timing(env);')
            path.write_text(source,encoding='utf-8')
        path=RUNTIME/'src/frameworks/gl_kit.rs';source=path.read_text()
        before='@end\n\n};';assert source.count(before)==1
        source=source.replace(before,'''@end
@implementation OldNewiOSGLKitProbeController: GLKViewController
- (())update { crate::oldnewios_ci_glkit::update(); }
- (())glkView:(id)_view drawInRect:(CGRect)_rect { crate::oldnewios_ci_glkit::draw(env); }
@end

};''')
        path.write_text(source)
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;';assert source.count(before)==1
        path.write_text(source.replace(before,before+'''
                    if std::env::var("OLDNEWIOS_GLKIT_SELFTEST_ONLY").as_deref()==Ok("1") {
                        crate::oldnewios_ci_glkit::run(env);
                        // A synthetic check must not return and free the primary
                        // stack or start guest code. simctl terminates this process.
                        loop { env.sleep(std::time::Duration::from_millis(50)); }
                    }
'''))

        path=RUNTIME/'src/frameworks/gl_kit.rs'
        path.write_text(path.read_text()+'''
static CI_RESOLVED_PIXEL:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
pub(crate) fn ci_color_storage(env:&mut Environment,view:id)->((i32,[i32;4],i32),Option<(i32,[i32;4],i32)>) {
    drawable::ci_color_storage(env,view)
}
pub(crate) fn ci_clear(env:&mut Environment) {
    let mut gl=crate::frameworks::opengles::sync_context(&mut env.framework_state.opengles,
        &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
    unsafe {gl.ClearColor(0.2,0.6,0.9,1.0);gl.Clear(0x4000|0x100|0x400);}
}
pub(crate) fn ci_pixel(env:&mut Environment)->[u8;4] {
    let _=env;
    CI_RESOLVED_PIXEL.load(std::sync::atomic::Ordering::Relaxed).to_le_bytes()
}
pub(crate) fn ci_capture_resolved_pixel(env:&mut Environment) {
    let mut pixel=[0u8;4];
    let mut gl=crate::frameworks::opengles::sync_context(&mut env.framework_state.opengles,
        &mut env.objc,env.window.as_mut().unwrap(),env.current_thread).unwrap();
    unsafe {
        assert_eq!(gl.GetError(),0,"GLKit allocation/draw/resolve GL error");
        gl.ReadPixels(1,1,1,1,0x1908,0x1401,pixel.as_mut_ptr().cast());
        assert_eq!(gl.GetError(),0,"GLKit resolved framebuffer readback error");
    }
    CI_RESOLVED_PIXEL.store(u32::from_le_bytes(pixel),std::sync::atomic::Ordering::Relaxed);
}
''')
        # Read resolved pixels before presentation: non-retained drawable contents
        # are undefined after presentRenderbuffer, and MSAA buffers cannot be read.
        path=RUNTIME/'src/frameworks/gl_kit/drawable.rs';source=path.read_text()
        before='        msg![env;context presentRenderbuffer:RB]';assert source.count(before)==1
        path.write_text(source.replace(before,'        if std::env::var("OLDNEWIOS_GLKIT_SELFTEST_ONLY").as_deref()==Ok("1") { super::ci_capture_resolved_pixel(env); }\n'+before)+'''
pub(super) fn ci_color_storage(env:&mut Environment,view:id)->((i32,[i32;4],i32),Option<(i32,[i32;4],i32)>) {
    let d=&env.objc.borrow::<GLKViewHostObject>(view).drawable;
    let (color,multisample_color)=(d.color,d.multisample_color);
    gl(env,|g|unsafe {
        assert_eq!(g.GetError(),0,"EAGL color allocation or MSAA resolve error");
        let mut previous=0;g.GetIntegerv(0x8ca7,&mut previous);
        let mut storage=|buffer| {
            g.BindRenderbufferOES(RB,buffer);
            let mut format=0;let mut bits=[0;4];let mut samples=0;
            g.GetRenderbufferParameterivOES(RB,0x8d44,&mut format);
            for (parameter,value) in [0x8d50,0x8d51,0x8d52,0x8d53].into_iter().zip(bits.iter_mut()) {
                g.GetRenderbufferParameterivOES(RB,parameter,value);
            }
            g.GetRenderbufferParameterivOES(RB,0x8cab,&mut samples);
            (format,bits,samples)
        };
        let resolve=storage(color);
        let draw=if multisample_color!=0 {Some(storage(multisample_color))}else{None};
        g.BindRenderbufferOES(RB,previous as u32);
        assert_eq!(g.GetError(),0,"EAGL resolve and MSAA color storage queries");
        (resolve,draw)
    }).unwrap()
}
''')

    path=RUNTIME/'src/frameworks/uikit/ui_view.rs'
    source=path.read_text(encoding='utf-8')
    before='    let inside: bool = msg![env; layer containsPoint:point];'
    assert source.count(before)==1
    source=source.replace(before,before+'''
    if std::env::var_os("OLDNEWIOS_TRACE_VIEWS").is_some() {
        static COUNT:std::sync::atomic::AtomicU32=std::sync::atomic::AtomicU32::new(0);
        if COUNT.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<256 {
            let name=env.objc.get_class_name(ObjC::read_isa(this,&env.mem)).to_owned();
            let bounds:CGRect=msg![env; this bounds];
            let frame:CGRect=msg![env; this frame];
            eprintln!("[CI-HIT-TEST] view={this:?} class={name} point={point:?} inside={inside} bounds={bounds:?} frame={frame:?}");
        }
    }
''')
    path.write_text(source,encoding='utf-8')

    # Capture the first corrupt cleanup arguments before the final return
    # address/stack is damaged. This only observes the normal guest execution.
    path=RUNTIME/'src/libc/stdlib.rs';source=path.read_text()
    before='fn free(env: &mut Environment, ptr: MutVoidPtr) {';assert source.count(before)==1
    source=source.replace(before,before+'''
    if std::env::var_os("OLDNEWIOS_CLEANUP_TRACE").is_some() && !ptr.is_null()
        && !env.mem.is_known_allocation(ptr.to_bits()) {
        use std::sync::atomic::{AtomicU32,Ordering};
        static BAD_FREE: AtomicU32=AtomicU32::new(0);
        if BAD_FREE.fetch_add(1,Ordering::Relaxed)<6 {
            eprintln!("[CI-BAD-FREE] first invalid cleanup argument {:?}",ptr);
            env.cpu.dump_regs();
            let mut frame=env.cpu.regs()[7];
            for _ in 0..12 {
                let Some(bytes)=env.mem.get_bytes_fallible(crate::mem::Ptr::from_bits(frame),8) else {break};
                let next=u32::from_le_bytes(bytes[0..4].try_into().unwrap());
                let lr=u32::from_le_bytes(bytes[4..8].try_into().unwrap());
                eprintln!("[CI-BAD-FREE] frame={:#x} saved_fp={:#x} lr={:#x}",frame,next,lr);
                if next<=frame {break} frame=next;
            }
            for reg in 4..12 {
                let address=env.cpu.regs()[reg];
                if let Some(bytes)=env.mem.get_bytes_fallible(crate::mem::Ptr::from_bits(address),32) {
                    eprintln!("[CI-BAD-FREE] r{}={:#x} memory={:02x?}",reg,address,bytes);
                }
            }
        }
    }
''')
    path.write_text(source)
    shutil.copy2(ROOT/'tree_probe.rs',RUNTIME/'src/oldnewios_ci_tree.rs')
    path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_tree;\n')
    path=RUNTIME/'src/dyld.rs';source=path.read_text()
    before='        objc.register_bins_classes(bundle, bins, mem);';assert source.count(before)==1
    path.write_text(source.replace(before,'        crate::oldnewios_ci_tree::register(bins);\n'+before))
    path=RUNTIME/'src/cpu/interpreter/mod.rs';source=path.read_text()
    before='        self.last_pc = pc;';assert source.count(before)==1
    source=source.replace(before,before+'\n        crate::oldnewios_ci_tree::observe(pc, &self.regs, mem);')
    if (ROOT/'instruction_state_probe.rs').exists():
        shutil.copy2(ROOT/'instruction_state_probe.rs',RUNTIME/'src/oldnewios_ci_instruction.rs')
        library=RUNTIME/'src/lib.rs'
        library.write_text(library.read_text()+'\nmod oldnewios_ci_instruction;\n')
        source=source.replace(before,before+'\n        crate::oldnewios_ci_instruction::observe(pc, &self.regs, mem);')
    before='        #[cfg(debug_assertions)]\n        {\n            self.trace[self.trace_pos] = (pc, insn);';assert source.count(before)==1
    source=source.replace(before,before.replace('        #[cfg(debug_assertions)]\n',''))
    path.write_text(source)
    if (RUNTIME/'src/libc/dispatch/oldnewios_semaphore.rs').exists():
        shutil.copy2(ROOT/'dispatch_semaphore_probe.rs',RUNTIME/'src/oldnewios_ci_semaphore.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_semaphore;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_bitmap::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_semaphore::run(env);'))
    if 'fn cache_metadata(&self)' in (RUNTIME/'src/fs/bundle.rs').read_text(encoding='utf-8'):
        path=RUNTIME/'src/fs/bundle.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'ipa_metadata_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/fs.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_check_ipa_metadata() { bundle::ci_check_ipa_metadata(); }\n',encoding='utf-8')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_semaphore::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::fs::ci_check_ipa_metadata();'))
    if (ROOT/'scalar_math_probe.rs').exists() and 'fn llroundl(' in (RUNTIME/'src/libc/math.rs').read_text(encoding='utf-8'):
        shutil.copy2(ROOT/'scalar_math_probe.rs',RUNTIME/'src/oldnewios_ci_math.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_math;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::fs::ci_check_ipa_metadata();'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_math::run(env);'))
    if (ROOT/'number_bridge_probe.rs').exists() and 'fn CFNumberGetType(' in (RUNTIME/'src/frameworks/core_foundation/cf_number.rs').read_text(encoding='utf-8'):
        shutil.copy2(ROOT/'number_bridge_probe.rs',RUNTIME/'src/oldnewios_ci_number.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_number;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_math::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_number::run(env);'))
    if (ROOT/'dispatch_queue_probe.rs').exists() and 'fn with_queue<' in (RUNTIME/'src/libc/dispatch.rs').read_text(encoding='utf-8'):
        shutil.copy2(ROOT/'dispatch_queue_probe.rs',RUNTIME/'src/oldnewios_ci_queue.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_queue;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_number::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_queue::run(env);'))
    if (RUNTIME/'src/frameworks/foundation/ns_map_table.rs').exists():
        shutil.copy2(ROOT/'map_table_probe.rs',RUNTIME/'src/oldnewios_ci_map.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_map;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_queue::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_map::run(env);'))
    if (RUNTIME/'src/libc/dispatch/oldnewios_main.rs').exists():
        shutil.copy2(ROOT/'dispatch_main_probe.rs',RUNTIME/'src/oldnewios_ci_main_dispatch.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_main_dispatch;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_map::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_main_dispatch::run(env);'))
    if (RUNTIME/'src/frameworks/core_foundation/cf_run_loop/oldnewios_sources.rs').exists():
        path=RUNTIME/'src/frameworks/core_foundation/cf_run_loop.rs'
        path.write_text(path.read_text()+'\n'+(ROOT/'runloop_sources_probe.rs').read_text())
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_main_dispatch::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::frameworks::core_foundation::cf_run_loop::ci_runloop_sources(env);'))
        driver=RUNTIME/'src/frameworks/core_foundation/cf_run_loop/oldnewios_driver.rs'
        if driver.exists():
            driver.write_text(driver.read_text()+'\n'+(ROOT/'runloop_lifecycle_probe.rs').read_text())
            path=RUNTIME/'src/environment.rs';source=path.read_text()
            before='                        crate::frameworks::core_foundation::cf_run_loop::ci_runloop_sources(env);'
            assert source.count(before)==1
            path.write_text(source.replace(before,before+'\n                        crate::frameworks::core_foundation::cf_run_loop::oldnewios_driver::ci_runloop_lifecycle(env);'))
    if (RUNTIME/'src/frameworks/javascript_core.rs').exists():
        shutil.copy2(ROOT/'http_cookie_probe.rs',RUNTIME/'src/oldnewios_ci_http_cookies.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_http_cookies;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::frameworks::core_foundation::cf_run_loop::ci_runloop_sources(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_http_cookies::run(env);'))
        shutil.copy2(ROOT/'xml_tree_probe.rs',RUNTIME/'src/oldnewios_ci_xml_tree.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_xml_tree;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_http_cookies::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_xml_tree::run(env);'))
        shutil.copy2(ROOT/'javascript_core_probe.rs',RUNTIME/'src/oldnewios_ci_javascript.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_javascript;\n')
        path=RUNTIME/'src/frameworks/javascript_core.rs'
        source=path.read_text();before='class_exports: &[CLASSES],';assert source.count(before)==1
        path.write_text(source.replace(before,'class_exports: &[CLASSES,crate::oldnewios_ci_javascript::CLASSES],'))
        # Bounded API trace: observe original callbacks without logging script
        # contents, credentials or changing their execution/results.
        path=RUNTIME/'src/frameworks/javascript_core.rs';source=path.read_text()
        before='    if context == nil {\n        return Dictionary::new();\n    }'
        assert source.count(before)==1
        trace='''    static TRACE: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
    if matches!(operation,"evaluate"|"invoke"|"call"|"get"|"set"|"has") && TRACE.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<400 {
        eprintln!("[CI-JS-COMMAND] {} context={:?} target={} name={}",operation,context,token(&fields,"target"),text(&fields,"name"));
    }
'''
        path.write_text(source.replace(before,trace+before))
        path=RUNTIME/'src/frameworks/javascript_core/exports.rs';source=path.read_text()
        before='pub(super) fn callback(env: &mut Environment, vm: id, event: &Dictionary) -> Result<Wire, String> {'
        assert source.count(before)==1
        trace='''
    static TRACE: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
    if TRACE.fetch_add(1,std::sync::atomic::Ordering::Relaxed)<600 {
        let object=id::from_bits(token(event,"target")as u32);
        let class=crate::objc::ObjC::read_isa(object,&env.mem);
        eprintln!("[CI-JS-CALLBACK] {} {} {}",env.objc.try_get_class_name(class).unwrap_or("?"),text(event,"operation"),text(event,"name"));
    }
'''
        path.write_text(source.replace(before,before+trace))
        # Observe the decoded return, not the guest's register or raw wire
        # handle. Do not print string contents, headers or URLs.
        path=RUNTIME/'native/javascript_core.m';source=path.read_text()
        before='    return decode(worker,ctx,response[@"value"]?:@{@"kind":@"undefined"});'
        assert source.count(before)==1
        path.write_text(source.replace(before,r'''    JSValue *decoded=decode(worker,ctx,response[@"value"]?:@{@"kind":@"undefined"});
    if ([name isEqual:@"getBag"] || [name isEqual:@"networkConnectionType"] ||
        [name isEqual:@"makeStoreXMLHttpRequest"] || [name isEqual:@"eligibilityForService"]) {
        const char *kind=!decoded ? "nil" : decoded.isUndefined ? "undefined" : decoded.isNull ? "null" :
            decoded.isString ? "string" : decoded.isObject ? "object" : "scalar";
        long count=-1;
        if (decoded.isString) count=(long)decoded.toString.length;
        if ([name isEqual:@"getBag"] && decoded.isObject && !ctx.exception) {
            JSObjectRef object=JSValueToObject(ctx.JSGlobalContextRef,decoded.JSValueRef,NULL);
            if (object) {
                JSPropertyNameArrayRef keys=JSObjectCopyPropertyNames(ctx.JSGlobalContextRef,object);
                count=(long)JSPropertyNameArrayGetCount(keys);
                JSPropertyNameArrayRelease(keys);
            }
        }
        fprintf(stderr,"[CI-JS-RETURN] name=%s kind=%s count=%ld\n",name.UTF8String,kind,count);
    }
    return decoded;'''))
        path=RUNTIME/'src/objc/js_export.rs'
        path.write_text(path.read_text()+'''\npub(crate) fn ci_attach_protocols(env:&mut Environment,class:id,list:u32) {
    env.objc.borrow_mut::<ClassHostObject>(class).binary_protocols=ConstVoidPtr::from_bits(list);
}\n''')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_xml_tree::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_javascript::run(env);'))
    if (RUNTIME/'src/frameworks/foundation/ns_calendar/oldnewios_range.rs').exists():
        shutil.copy2(ROOT/'calendar_range_probe.rs',RUNTIME/'src/oldnewios_ci_calendar_range.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_calendar_range;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_main_dispatch::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_calendar_range::run(env);'))
    if (ROOT/'random_devices_probe.rs').exists():
        shutil.copy2(ROOT/'random_devices_probe.rs',RUNTIME/'src/oldnewios_ci_random_devices.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_random_devices;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_calendar_range::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_random_devices::run(env);'))
    if (RUNTIME/'src/libc/sys/socket/oldnewios_options.rs').exists():
        shutil.copy2(ROOT/'socket_options_probe.rs',RUNTIME/'src/oldnewios_ci_socket_options.rs')
        path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_socket_options;\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_random_devices::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_socket_options::run(env);'))
    if (ROOT/'connection_queue_probe.rs').exists():
        for name in ['connection_queue', 'dictionary_exports', 'malloc_statistics', 'ifaddrs', 'dynamic_data', 'dispatch_workers', 'dynamic_guest', 'mmap_ranges', 'once_completion', 'neon_fixed', 'signed_half', 'color_drawing', 'bulk_memory', 'native_integer', 'application_launch', 'collection_view', 'font_descriptor', 'framework_resource', 'tab_navigation', 'http_transport', 'table_contract']:
            shutil.copy2(ROOT/(name+'_probe.rs'),RUNTIME/('src/oldnewios_ci_'+name+'.rs'))
            path=RUNTIME/'src/lib.rs';path.write_text(path.read_text()+'\nmod oldnewios_ci_'+name+';\n')
        shutil.copy2(ROOT/'neon_fixed_vectors.rs',RUNTIME/'src/oldnewios_ci_neon_fixed_vectors.rs')
        shutil.copy2(ROOT/'signed_half_vectors.rs',RUNTIME/'src/oldnewios_ci_signed_half_vectors.rs')
        path=RUNTIME/'src/frameworks/core_graphics/cg_context.rs'
        path.write_text(path.read_text(encoding='utf-8')+'''
pub(crate) fn ci_color_drawing_state(env:&Environment,context:CGContextRef)->((CGFloat,CGFloat,CGFloat,CGFloat),(CGFloat,CGFloat,CGFloat,CGFloat)) {
    let state=env.objc.borrow::<CGContextHostObject>(context);
    (state.rgb_fill_color,state.rgb_stroke_color)
}
''',encoding='utf-8')
        path=RUNTIME/'src/frameworks/uikit.rs';source=path.read_text()
        before='    class_exports: &[';assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n        crate::oldnewios_ci_connection_queue::CLASSES,\n        crate::oldnewios_ci_dictionary_exports::CLASSES,\n        crate::oldnewios_ci_application_launch::CLASSES,\n        crate::oldnewios_ci_collection_view::CLASSES,\n        crate::oldnewios_ci_http_transport::CLASSES,\n        crate::oldnewios_ci_table_contract::CLASSES,'))
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_socket_options::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::oldnewios_ci_connection_queue::run(env);\n                        crate::oldnewios_ci_dictionary_exports::run(env);\n                        crate::oldnewios_ci_malloc_statistics::run(env);\n                        crate::oldnewios_ci_ifaddrs::run(env);\n                        crate::oldnewios_ci_dynamic_data::run(env);'))
        path=RUNTIME/'src/frameworks/foundation/ns_keyed_unarchiver.rs'
        path.write_text(path.read_text()+'\n'+(ROOT/'archive_graph_probe.rs').read_text())
        path=RUNTIME/'src/frameworks/foundation.rs'
        path.write_text(path.read_text()+'\npub(crate) fn ci_verify_archive_graph(env: &mut crate::Environment) { ns_keyed_unarchiver::ci_verify_archive_graph(env); }\n')
        path=RUNTIME/'src/environment.rs';source=path.read_text()
        before='                        crate::oldnewios_ci_dynamic_data::run(env);'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n                        crate::frameworks::foundation::ci_verify_archive_graph(env);\n                        crate::oldnewios_ci_dispatch_workers::run(env);\n                        crate::oldnewios_ci_dynamic_guest::run(env);\n                        crate::oldnewios_ci_mmap_ranges::run(env);\n                        crate::oldnewios_ci_once_completion::run(env);\n                        crate::oldnewios_ci_neon_fixed::run(env);\n                        crate::oldnewios_ci_signed_half::run(env);\n                        crate::oldnewios_ci_color_drawing::run(env);\n                        crate::oldnewios_ci_font_descriptor::run(env);\n                        crate::oldnewios_ci_tab_navigation::run(env);\n                        crate::oldnewios_ci_table_contract::run(env);\n                        crate::oldnewios_ci_framework_resource::run(env);\n                        crate::oldnewios_ci_bulk_memory::run(env);\n                        crate::oldnewios_ci_native_integer::run(env);'))
        # Exercise local contracts even when the simulator loopback server times out.
        source=path.read_text()
        last='                        crate::oldnewios_ci_javascript::run(env);'
        if last not in source:
            last='                        crate::oldnewios_ci_native_integer::run(env);'
        assert source.count(last)==1
        path.write_text(source.replace(last,last+'\n                        crate::oldnewios_ci_http_transport::run(env);'))
        path=RUNTIME/'src/dyld.rs'
        path.write_text(path.read_text()+'''
pub(crate) fn ci_import_data(env: &mut Environment, name: &str) -> ConstVoidPtr {
    let (symbol, template) = search_host_dylibs(|library| library.constant_exports, name).unwrap();
    let slot = env.mem.alloc_and_write(ConstVoidPtr::null());
    env.dyld.constants_to_link_later.push((slot, *symbol, template));
    Dyld::do_late_linking(env);
    let address = env.mem.read(slot);
    env.mem.free(slot.cast());
    address
}
pub(crate) fn ci_prepare_integer_import(env: &mut Environment, index: usize) {
    let image = &env.bins[index];
    env.dyld.setup_lazy_linking(image, &mut env.mem);
    env.dyld.do_non_lazy_linking(image, &env.bins, &mut env.mem, &mut env.objc);
    env.cpu.invalidate_cache_range(image.text_base, 4096);
}
''')
        # Bounded histories expose both acquisitions of a failed mutex without
        # changing its lock type, return value, or scheduling behavior.
        path=RUNTIME/'src/libc/pthread/mutex.rs';source=path.read_text()
        before='    env.lock_mutex(mutex_id).err().unwrap_or(0)';assert source.count(before)==1
        source=source.replace(before,'''    ci_mutex_event(env, mutex.to_bits(), "lock", false);
    let result = env.lock_mutex(mutex_id).err().unwrap_or(0);
    if result != 0 { ci_mutex_event(env, mutex.to_bits(), "failure", true); }
    result''')
        before='    env.unlock_mutex(mutex_id).err().unwrap_or(0)';assert source.count(before)==1
        source=source.replace(before,'''    ci_mutex_event(env, mutex.to_bits(), "unlock", false);
    env.unlock_mutex(mutex_id).err().unwrap_or(0)''')
        source+='''
fn ci_mutex_event(env: &Environment, address: u32, action: &'static str, dump: bool) {
    if std::env::var_os("OLDNEWIOS_MUTEX_TRACE").is_none() { return; }
    type Event = (u32, &'static str, [u32; 8], Vec<(u32,u32)>);
    static HISTORY: std::sync::OnceLock<std::sync::Mutex<std::collections::HashMap<u32, Vec<Event>>>> = std::sync::OnceLock::new();
    let mut frames = [0; 8]; frames[0] = env.cpu.regs()[14];
    let mut fp = env.cpu.regs()[7];
    for slot in frames.iter_mut().skip(1) {
        let Some(bytes) = env.mem.get_bytes_fallible(crate::mem::Ptr::from_bits(fp), 8) else { break; };
        let next = u32::from_le_bytes(bytes[..4].try_into().unwrap());
        *slot = u32::from_le_bytes(bytes[4..].try_into().unwrap());
        if next <= fp { break; } fp = next;
    }
    let mut history = HISTORY.get_or_init(Default::default).lock().unwrap();
    if history.len() > 8192 { history.clear(); }
    let events = history.entry(address).or_default();
    if events.len() == 16 { events.remove(0); }
    events.push((env.current_thread as u32, action, frames, crate::abi::ci_guest_calls(env.current_thread)));
    if dump { for event in events.iter() { eprintln!("[CI-MUTEX-HISTORY] address={address:#x} thread={} action={} LR/frames={:x?} host_to_guest_calls={:x?}", event.0,event.1,event.2,event.3); } }
}
'''
        path.write_text(source)
        path=RUNTIME/'src/abi.rs';source=path.read_text()
        before='                log_dbg!("Begin call to guest function {:?}", self);'
        assert source.count(before)==1
        source=source.replace(before,before+'\n                let _ci_call = CiGuestCall::enter(env, *self);')
        before='    pub fn call_without_pushing_stack_frame(self, env: &mut Environment) {'
        assert source.count(before)==1
        source=source.replace(before,before+'\n        let _ci_call = CiGuestCall::enter(env, self);')
        source+='''
// Diagnostic-only host-to-guest nesting; no guest execution is bypassed.
type CiCalls = std::collections::HashMap<crate::ThreadId, Vec<(u32,u32)>>;
fn ci_calls() -> &'static std::sync::Mutex<CiCalls> {
    static CALLS: std::sync::OnceLock<std::sync::Mutex<CiCalls>> = std::sync::OnceLock::new();
    CALLS.get_or_init(Default::default)
}
pub(crate) fn ci_guest_calls(thread: crate::ThreadId) -> Vec<(u32,u32)> {
    ci_calls().lock().unwrap().get(&thread).cloned().unwrap_or_default()
}
struct CiGuestCall(Option<crate::ThreadId>);
impl CiGuestCall {
    fn enter(env: &Environment, function: GuestFunction) -> Self {
        static ENABLED: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
        if !*ENABLED.get_or_init(|| std::env::var_os("OLDNEWIOS_MUTEX_TRACE").is_some()) {
            return Self(None);
        }
        let mut calls=ci_calls().lock().unwrap();
        let entries=calls.entry(env.current_thread).or_default();
        if entries.len()>=128 { return Self(None); }
        entries.push((function.addr_with_thumb_bit(),env.cpu.regs()[Cpu::PC]));
        Self(Some(env.current_thread))
    }
}
impl Drop for CiGuestCall {
    fn drop(&mut self) {
        if let Some(thread)=self.0 {
            let mut calls=ci_calls().lock().unwrap();
            let entries=calls.get_mut(&thread).unwrap();entries.pop();
            if entries.is_empty() {calls.remove(&thread);}
        }
    }
}
'''
        path.write_text(source)
    path=RUNTIME/'src/cpu.rs';source=path.read_text()
    before='        let state = self.inner.run_or_step(mem, ticks.as_deref_mut());';assert source.count(before)==1
    path.write_text(source.replace(before,before+'\n        if matches!(state, CpuState::Error(_)) { self.inner.dump_trace(); }'))

    # Observe generic view and operation lifetimes while the loading frame is
    # visible. These diagnostics do not change scheduling or guest execution.
    if (ROOT/'native_media_probe.rs').exists():
        path=RUNTIME/'src/frameworks/media_player/native_media.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'imported_guest_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/media_player/native_media.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'native_media_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'native/media_library.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'native_media_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::media_player::native_media::ci_verify_media(env);'),encoding='utf-8')
    if (ROOT/'resource_pack_probe.rs').exists():
        path=RUNTIME/'src/fs/resource_pack.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'resource_pack_probe.rs').read_text(encoding='utf-8')+'\n'+(ROOT/'shared_resource_pack_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::fs::resource_pack::ci_verify(env);'),encoding='utf-8')
    if (ROOT/'application_script_probe.rs').exists():
        path=RUNTIME/'src/frameworks/private_media/application_controller.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'application_script_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        shutil.copy2(ROOT/'document_contract.js',path.parent/'document_contract.js')
        path=RUNTIME/'src/frameworks/private_media.rs'
        text=path.read_text(encoding='utf-8');before='application_controller::STORE_CLASSES,'
        assert text.count(before)==1
        text=text.replace(before,before+' application_controller::PROBE_CLASSES,')
        path.write_text(text+'\npub(crate) fn ci_verify_script(env:&mut crate::Environment){application_controller::ci_verify_script(env);}\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::private_media::ci_verify_script(env);'),encoding='utf-8')
    if (ROOT/'framework_classes_probe.rs').exists():
        path=RUNTIME/'src/objc/classes.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'framework_classes_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/objc.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_framework_classes(env: &mut crate::Environment) { classes::ci_verify_framework_classes(env); }\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::objc::ci_verify_framework_classes(env);'),encoding='utf-8')
    if (ROOT/'cache_mapping_probe.rs').exists():
        path=RUNTIME/'src/mem/cache_file.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'cache_mapping_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/mem.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_cache_mapping() { cache_file::ci_verify_cache_mapping(); }\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::mem::ci_verify_cache_mapping();'),encoding='utf-8')
    if (ROOT/'cache_import_probe.rs').exists():
        path=RUNTIME/'src/mach_o.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'cache_import_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/dyld.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_prepare_cache_imports(env:&mut Environment,index:usize) { env.dyld.setup_lazy_linking(&env.bins[index],&mut env.mem); }\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::mach_o::ci_verify_cache_imports(env);'),encoding='utf-8')
    if (ROOT/'bag_observer_probe.rs').exists():
        path=RUNTIME/'src/frameworks/private_media/online_media.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'bag_observer_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/private_media.rs'
        text=path.read_text(encoding='utf-8')
        assert text.count('online_media::BAG_CLASSES')==1
        path.write_text(text.replace('online_media::BAG_CLASSES','online_media::BAG_CLASSES, online_media::CI_BAG_CLASSES'),encoding='utf-8')
    if (ROOT/'store_services_probe.rs').exists():
        path=RUNTIME/'src/frameworks/private_media/store_services.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'store_services_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/private_media.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_store_services(env:&mut crate::Environment) {store_services::ci_verify_store_services(env);}\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::private_media::ci_verify_store_services(env);'),encoding='utf-8')
    if (ROOT/'itunes_operation_probe.rs').exists():
        path=RUNTIME/'src/frameworks/private_media/itunes_store.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'itunes_operation_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/private_media.rs'
        text=path.read_text(encoding='utf-8');before='itunes_store::CLASSES,'
        assert text.count(before)==1
        path.write_text(text.replace(before,'itunes_store::CLASSES, itunes_store::CI_CLASSES,')+'\npub(crate) fn ci_verify_itunes_operations(env:&mut crate::Environment) {itunes_store::ci_verify_itunes_operations(env);}\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::private_media::ci_verify_itunes_operations(env);'),encoding='utf-8')
    if (ROOT/'camera_application_probe.rs').exists():
        path=RUNTIME/'src/frameworks/camera_ui.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'camera_application_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::camera_ui::ci_verify_camera_application(env);'),encoding='utf-8')
    if (ROOT/'application_options_probe.rs').exists():
        path=RUNTIME/'src/frameworks/private_media/application_options.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'application_options_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/private_media.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) fn ci_verify_options(env: &mut crate::Environment) { application_options::ci_verify_options(env); }\n',encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_glkit.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env:&mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::private_media::ci_verify_options(env);'),encoding='utf-8')
    if (ROOT/'animation_scope_probe.rs').exists():
        path=RUNTIME/'src/frameworks/uikit/ui_view.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'animation_scope_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'native/widgets.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'animation_scope_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_glkit.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env:&mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::uikit::ui_view::ci_verify_animation_scope(env);'),encoding='utf-8')
    if (ROOT/'camera_picker_probe.rs').exists():
        path=RUNTIME/'src/frameworks/uikit/ui_image_picker_controller/native_picker.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'camera_picker_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'native/camera_picker.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'camera_picker_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/uikit.rs'
        text=path.read_text(encoding='utf-8');before='    class_exports: &['
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'ui_image_picker_controller::native_picker::CI_CLASSES, '),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        text=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert text.count(before)==1
        path.write_text(text.replace(before,before+'\n    crate::frameworks::uikit::ui_image_picker_controller::native_picker::ci_verify_picker(env);'),encoding='utf-8')
    if (ROOT/'camera_devices_probe.rs').exists():
        path=RUNTIME/'src/frameworks/avfoundation/av_capture/native_devices.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'camera_devices_probe.rs').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'native/motion.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'camera_devices_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        source=path.read_text(encoding='utf-8');before='pub fn run(env: &mut Environment) {'
        assert source.count(before)==1
        path.write_text(source.replace(before,before+'\n    crate::frameworks::avfoundation::av_capture::native_devices::ci_verify_devices(env);'),encoding='utf-8')
    if (ROOT/'math_leaf_probe.rs').exists():
        shutil.copy2(ROOT/'math_leaf_probe.rs',RUNTIME/'src/oldnewios_ci_math_leaf.rs')
        path=RUNTIME/'src/lib.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_math_leaf;\n',encoding='utf-8')
        path=RUNTIME/'native/motion.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'math_leaf_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_bundle.rs'
        source=path.read_text(encoding='utf-8')
        before='pub fn run(env: &mut Environment) {'
        assert source.count(before)==1
        source=source.replace(before,before+'\n    crate::oldnewios_ci_math_leaf::run(env);')
        path.write_text(source,encoding='utf-8')
    if (ROOT/'media_services_probe.rs').exists():
        shutil.copy2(ROOT/'media_services_probe.rs',RUNTIME/'src/oldnewios_ci_media_services.rs')
        path=RUNTIME/'src/lib.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_media_services;\n',encoding='utf-8')
        path=RUNTIME/'native/motion.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'media_services_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/frameworks/celestial.rs'
        source=path.read_text(encoding='utf-8').replace('class_exports: &[CLASSES]',
            'class_exports: &[CLASSES, crate::oldnewios_ci_media_services::CLASSES]')
        path.write_text(source,encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_glkit.rs'
        source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
            'pub fn run(env:&mut Environment) {\n    crate::oldnewios_ci_media_services::run(env);')
        path.write_text(source,encoding='utf-8')
    if (ROOT/'mutex_contract_probe.rs').exists():
        shutil.copy2(ROOT/'mutex_contract_probe.rs',RUNTIME/'src/oldnewios_ci_mutex_contract.rs')
        path=RUNTIME/'src/lib.rs'
        path.write_text(path.read_text(encoding='utf-8')+'\nmod oldnewios_ci_mutex_contract;\n',encoding='utf-8')
        path=RUNTIME/'native/motion.m'
        path.write_text(path.read_text(encoding='utf-8')+'\n'+(ROOT/'mutex_contract_probe.m').read_text(encoding='utf-8'),encoding='utf-8')
        path=RUNTIME/'src/oldnewios_ci_glkit.rs'
        source=path.read_text(encoding='utf-8').replace('pub fn run(env:&mut Environment) {',
            'pub fn run(env:&mut Environment) {\n    crate::oldnewios_ci_mutex_contract::run(env);')
        path.write_text(source,encoding='utf-8')
    if (ROOT/'widget_capture.rs').exists():
        path=RUNTIME/'src/frameworks/core_animation/ca_layer.rs'
        source=path.read_text(encoding='utf-8')
        before='    () = msg![env; delegate drawLayer:this inContext:cg_context];'
        assert source.count(before)==1
        source=source.replace(before,before+'\n    ci_capture_widget(env, delegate, cg_context);')
        path.write_text(source+'\n'+(ROOT/'widget_capture.rs').read_text(encoding='utf-8'),encoding='utf-8')
    path=RUNTIME/'src/frameworks/uikit/ui_view.rs';source=path.read_text()
    before='- (())removeFromSuperview {';assert source.count(before)==1
    source=source.replace(before,before+'''
    let isa=crate::objc::ObjC::read_isa(this,&env.mem);
    eprintln!("[CI-VIEW-REMOVE] view={:?} class={} parent={:?}",this,
        env.objc.get_class_name(isa),env.objc.borrow::<UIViewHostObject>(this).superview);
''')
    source+='\npub(crate) fn ci_dump_views(env: &mut Environment) { oldnewios_trace::on_touch(env); }\n'
    path.write_text(source)
    path=RUNTIME/'src/frameworks/opengles/eagl.rs';source=path.read_text()
    before='        let n = FRAME_COUNTER.fetch_add(1, Ordering::Relaxed) + 1;';assert source.count(before)==1
    path.write_text(source.replace(before,before+'\n        if n==600 { crate::frameworks::uikit::ui_view::ci_dump_views(env); }'))
    path=RUNTIME/'src/frameworks/foundation/ns_operation.rs';source=path.read_text()
    before='- (())addOperation:(id)op {';assert source.count(before)==1
    source=source.replace(before,before+'\n    ci_observe_operation(env,this,op,"enqueue");')
    scheduler=RUNTIME/'src/frameworks/foundation/ns_operation/scheduling.rs'
    if scheduler.exists():
        code=scheduler.read_text()
        before='        () = msg![env;op start];';assert code.count(before)==1
        code=code.replace(before,before+'\n        super::ci_observe_operation(env,queue,op,"start-returned");')
        before='    () = msg![env;array removeObject:operation];';assert code.count(before)==1
        code=code.replace(before,before+'\n    super::ci_observe_operation(env,queue,operation,"queue-detached");')
        scheduler.write_text(code)
    else:
        before='            () = msg![env; op start];';assert source.count(before)==2
        source=source.replace(before,before+'\n            ci_observe_operation(env,this,op,"start-returned");')
        before='    () = msg![env; operations removeObject:op];\n    release(env, op);';assert source.count(before)==1
        source=source.replace(before,before+'\n    ci_observe_operation(env,this,op,"queue-released");')
    source+='''
pub(super) fn ci_observe_operation(env:&mut crate::Environment,queue:id,op:id,phase:&str) {
    use std::sync::atomic::{AtomicU32,Ordering};
    static EVENTS:AtomicU32=AtomicU32::new(0);
    if op==nil || EVENTS.fetch_add(1,Ordering::Relaxed)>=256 {return;}
    let isa=crate::objc::ObjC::read_isa(op,&env.mem);
    if isa==nil {
        eprintln!("[CI-OPERATION] {} queue={:?} operation={:?} released=true",phase,queue,op);
        return;
    }
    let class=env.objc.get_class_name(isa).to_owned();
    let finished:bool=msg![env;op isFinished];
    let executing:bool=msg![env;op isExecuting];
    eprintln!("[CI-OPERATION] {} queue={:?} operation={:?} class={} finished={} executing={}",phase,queue,op,class,finished,executing);
}
'''
    path.write_text(source)
    path=RUNTIME/'src/environment.rs';source=path.read_text()
    before='                    env.cpu.regs_mut()[Cpu::SP] = 0xFFFFF000;'
    assert source.count(before)==1
    path.write_text(source.replace(before,before+'''
                    if let Ok(token)=std::env::var("OLDNEWIOS_OBSERVATION_TOKEN") {
                        eprintln!("[CI-LAUNCH-IDENTITY] token={} app={} glkit={} filesystem={} pid={}",token,
                            std::env::var("OLDNEWIOS_PROBE_APP").unwrap_or_default(),
                            std::env::var("OLDNEWIOS_GLKIT_SELFTEST_ONLY").unwrap_or_default(),
                            std::env::var("OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY").unwrap_or_default(),std::process::id());
                    }
'''))


def profiles_selftest():
    device=prepare_device()
    stop_host()
    data=Path(call('xcrun','simctl','get_app_container',device,IDENTIFIER,'data',timeout=180)).resolve()
    documents=data/'Documents';documents.mkdir(exist_ok=True)
    apps=documents/'touchHLE_apps';apps.mkdir(exist_ok=True)
    from materialize_fixture import install
    name=install(ROOT,'FruitNinjaFree2.3.2.ipa',apps)
    folder=REPORTS/'profiles';folder.mkdir(exist_ok=True)
    outcomes=[]
    # Inspect the real SwiftUI settings sheet in the iOS27 host.
    env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_PROFILE_UI=name)
    remember_host(fresh_launch(device,env,documents))
    time.sleep(6)
    call('xcrun','simctl','io',device,'screenshot',str(folder/'game-settings.png'))
    log=(documents/'touchhle-host.log').read_text(errors='replace')
    (folder/'ui-host.log').write_text(log)
    outcomes.append(dict(case='settings-sheet',passed='[CI-PROFILE-UI]' in log))
    stop_host()
    marker='[CI-PROFILE-TEST] native iOS27 persisted settings reach device'
    for mode in ['default','local-left','local-right']:
        (documents/'touchhle-host.log').unlink(missing_ok=True)
        env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_PROBE_APP=name,SIMCTL_CHILD_OLDNEWIOS_PROFILE_SELFTEST=mode)
        remember_host(fresh_launch(device,env,documents))
        log=''
        for _ in range(60):
            time.sleep(1)
            path=documents/'touchhle-host.log'
            if path.exists():log=path.read_text(errors='replace')
            if marker in log or native_receipt(log,True)['fatal_diagnostic']:break
        (folder/(mode+'.log')).write_text(log)
        outcomes.append(dict(case=mode,passed=marker in log and not native_receipt(log,True)['fatal_diagnostic']))
        print(mode,log[-10000:],flush=True)
        stop_host()
    (folder/'profile-results.json').write_text(json.dumps(dict(cases=outcomes,core_commit=compiled_commit()),indent=2)+'\n')
    if not all(item['passed'] for item in outcomes):raise SystemExit('Native per-game profile checks failed')


def synthetic_selftest(suite):
    settings={
        'glkit': ('oldnewios_ci_glkit.rs','OLDNEWIOS_GLKIT_SELFTEST_ONLY',[
            '[CI-GLKIT-TEST] iOS27 framebuffer pixels, update/draw order, pause/resume, scale/resize, depth/stencil, MSAA resolve and drawable recreation passed',
            '[CI-READBACK-TEST] native iOS27 selected renderbuffer, odd-width packing, state restoration and incomplete-target rejection passed',
            '[CI-READBACK-SPLIT-TEST] native iOS27 distinct read/draw framebuffers preserve both bindings and read the requested renderbuffer passed',
            '[CI-ES2-PRESENT-STATE-TEST] native iOS27 actual shader-present pixels, distinct read/draw bindings and odd-width pack/unpack8 preservation passed',
            '[CI-ES2-GPU-COPY-TEST] native iOS27 GPU-copied RGBA and RGB565 actual shader output, format change, odd-width resize and read/draw binding preservation passed',
            '[CI-PRESENT-SWAP-TEST] native iOS27 ES1 and ES2 three actual UIKit swaps preserve selected renderbuffer, draw/read framebuffers and guest pixels passed',
            '[CI-ES2-CONTEXT-CACHE-TEST] native iOS27 independent and shared contexts preserve actual shader output across switching and sibling destruction passed',
            '[CI-ES1-PRESENT-TEXTURE-TEST] native iOS27 actual copied texture pixels after reuse, frame color change and drawable resize passed',
            '[CI-ES1-MSAA-TEST] native iOS27 real four-sample ES1 storage and APPLE resolve into the selected drawable produce expected pixels passed',
            '[CI-NIB-ROOT-TEST] native iOS27 root-before-view outlets, nested NIB completion, final view hit-testing and pending-root cancellation passed',
            '[CI-ASPRINTF-ABI] native iOS27 exported varargs string, split register/stack u64, double, signed integer, terminator and output guards passed',
            '[CI-EAGL-FORMAT-TEST] native iOS27 RGB565 and RGBA8 component widths, pixels and matching MSAA resolve passed']),
        'filesystem': ('oldnewios_ci_bundle.rs','OLDNEWIOS_FILESYSTEM_SELFTEST_ONLY',[
            '[CI-HOST-IMP-TEST] native iOS27 direct calls, stable saved implementations, replacement, exchange, stack arguments and struct returns passed',
            '[CI-FS-DIRECTORY-TEST] native iOS27 stale-directory recovery, nonrecursive failure, Foundation NSError and file-collision preservation passed',
            '[CI-BUNDLE-TEST] native iOS27 root precedence, Data resource paths, extensions, localization, nested names and URL lookup passed',
            '[CI-SQLITE-CAPABILITY-TEST] native iOS27 initialization, compile options and thread mode agree with actual SQL engine queries',
            '[CI-SQLITE-PARAMETER-TEST] native iOS27 sparse, repeated, named and anonymous parameters; stable guest names; SQL bindings verified',
            '[CI-IMAGE-TEST] native iOS27 suffix lookup, scale, point sizes, orientation metadata, cap scale, nil failures and cache lifetime passed',
            '[CI-BUTTON-TEST] native iOS27 natural image/title size, sizeToFit, nonoverlapping content rectangles, insets and state fallback passed',
            '[CI-MOTION-TEST] native iOS27 synthetic samples, copied ARM32 handlers, requested main/background queues, timestamps, deduplication and stop cancellation passed; hardware tilt untested']),
    }
    module,variable,markers=settings[suite]
    if suite=='filesystem' and (ROOT/'runtime_contracts_probe.rs').exists():
        markers.append('[CI-RUNTIME-CONTRACTS]')
    if suite=='filesystem' and (ROOT/'attributed_value_probe.rs').exists():
        markers.append('[CI-ATTRIBUTED-VALUES]')
    if suite=='filesystem' and (ROOT/'ui_batch_probe.rs').exists():
        markers.append('[CI-UI-BATCH]')
    if suite=='filesystem' and (ROOT/'math_leaf_probe.rs').exists():
        markers.append('[CI-MATH-LEAF-TEST]')
    if suite=='filesystem' and (ROOT/'resource_pack_probe.rs').exists():
        markers.append('[CI-RESOURCE-PACK-TEST]')
        markers.append('[CI-SHARED-SYSTEM-RESOURCES]')
    if suite=='filesystem' and (ROOT/'native_media_probe.rs').exists():
        markers.append('[CI-NATIVE-MEDIA-TEST]')
    if suite=='filesystem' and (ROOT/'application_script_probe.rs').exists():
        markers.append('[CI-APPLICATION-SCRIPT-TEST]')
    if suite=='filesystem' and (ROOT/'framework_classes_probe.rs').exists():
        markers.append('[CI-FRAMEWORK-CLASSES-TEST]')
    if suite=='filesystem' and (ROOT/'cache_mapping_probe.rs').exists():
        markers.append('[CI-CACHE-MAPPING-TEST]')
    if suite=='filesystem' and (ROOT/'cache_import_probe.rs').exists():
        markers.append('[CI-CACHE-IMPORT-TEST]')
    if suite=='filesystem' and (ROOT/'store_services_probe.rs').exists():
        markers.append('[CI-STORE-SERVICES-TEST]')
        markers.append('[CI-STORE-BAG-DISK]')
    if suite=='filesystem' and (ROOT/'itunes_operation_probe.rs').exists():
        markers.append('[CI-ITUNES-OPERATION-TEST]')
    if suite=='filesystem' and (ROOT/'camera_devices_probe.rs').exists():
        markers.append('[CI-CAMERA-DEVICES-TEST]')
        markers.append('[CI-CAMERA-PERMISSION-DELIVERY]')
        if (ROOT/'camera_picker_probe.rs').exists():markers.append('[CI-CAMERA-PICKER-TEST]')
        if (ROOT/'camera_application_probe.rs').exists():markers.append('[CI-CAMERA-APPLICATION-TEST]')
    if suite=='glkit' and (ROOT/'picker_sheet_probe.rs').exists():
        if (ROOT/'composition_alpha_probe.rs').exists():markers.append('[CI-COMPOSITION-ALPHA]')
        if (ROOT/'application_options_probe.rs').exists():markers.append('[CI-STOREKIT-OPTIONS-TEST]')
        if (ROOT/'animation_scope_probe.rs').exists():markers.append('[CI-ANIMATION-SCOPE-TEST]')
        markers.append('[CI-PICKER-SHEET-TEST]')
        if (ROOT/'image_context_probe.rs').exists():markers.append('[CI-IMAGE-CONTEXT-TEST]')
        if (ROOT/'mutex_contract_probe.rs').exists():markers.append('[CI-MUTEX-CONTRACT]')
        if (ROOT/'media_services_probe.rs').exists():
            markers.append('[CI-MEDIA-SERVICES-TEST]')
            markers.append('[CI-MEDIA-WEAK-STRING-TEST]')
    if suite=='glkit' and (ROOT/'input_view_probe.rs').exists():
        markers.append('[CI-INPUT-VIEW-TEST] native iOS27 empty custom inputView suppresses SDL keyboard while ordinary fields keep native IME and guest editing passed')
    if suite=='glkit' and (ROOT/'touch_semantics_probe.rs').exists():
        markers.append('[CI-MULTITOUCH-TEST]')
        markers.append('[CI-TOUCH-SEMANTICS-TEST] native iOS27 child-to-ancestor tap/swipe dispatch, irreversible tap slop, release-only movement and cancellation passed')
        markers.append('[CI-LIST-TOUCH]')
        markers.append('[CI-CONTROL-CANCEL-TEST] native iOS27 recognized tap/swipe cancel control tracking before up-inside, explicit opt-out preserves clicks and native cancellation clears tracking passed')
    if suite=='glkit' and (ROOT/'audio_route_probe.rs').exists():
        markers.append('[CI-AUDIO-ROUTE-TEST] native iOS27 actual AVAudioSession ports match owned ARM32 route dictionaries and undersized output preserves guards passed')
    if suite=='glkit' and (ROOT/'present_arbitration_probe.rs').exists():
        markers.append('[CI-PRESENT-ARBITRATION-TEST] native iOS27 transparent siblings, real text overlays, forced composition and absence of competing compositor swaps passed')
    if suite=='glkit' and (ROOT/'framebuffer_attachment_probe.rs').exists():
        markers.append('[CI-FRAMEBUFFER-ATTACHMENT-TEST] native iOS27 guest color-only attachment, resize, four-sample completeness and detach preserve the requested attachment set passed')
    if suite=='glkit' and (RUNTIME/'src/frameworks/foundation/ns_run_loop/oldnewios_deadlines.rs').exists():
        markers.append('[CI-RUNLOOP-TIMER-TEST] native iOS27 callback-created short timer, earlier fire-date mutation and cancellation refresh the live wait deadline passed')
        markers.append('[CI-TIMER-OVERRUN-TEST]')
    if suite=='glkit' and (ROOT/'display_timing_probe.rs').exists():
        markers.append('[CI-DISPLAY-TIMING-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_bitmap.rs').exists():
        if (RUNTIME/'src/frameworks/core_foundation/cf_run_loop/oldnewios_sources.rs').exists():
            markers.append('[CI-RUNLOOP-SOURCE-TEST]')
        if (RUNTIME/'src/frameworks/javascript_core.rs').exists():
            markers.append('[CI-HTTP-COOKIE-TEST]')
            markers.append('[CI-DATE-COOKIE-TEST]')
            markers.append('[CI-JS-OWNER-TEST]')
            markers.append('[CI-XML-TREE-ABI-TEST]')
            markers.append('[CI-XML-XPATH-ABI-TEST]')
            markers.append('[CI-XML-ERROR-ABI-TEST]')
            markers.append('[CI-XML-MEMORY-ABI-TEST]')
            markers.append('[CI-JAVASCRIPT-CORE-TEST]')
            markers.append('[CI-JAVASCRIPT-C-API-TEST]')
        markers.append('[CI-NETWORK-CLASS-TEST]')
        markers.append('[CI-BITMAP-TEST] native iOS27 RGBA/BGRA Quartz reference, packed RGB555 byte order, row padding, external-buffer guards, image snapshots and invalid-layout rejection passed')
        markers.append('[CI-BITMAP-BLENDS]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_tsd.rs').exists():
        markers.append('[CI-PTHREAD-ATTR-TEST]')
        markers.append('[CI-FAST-TSD-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_semaphore.rs').exists():
        markers.append('[CI-DISPATCH-SEMAPHORE-TEST]')
    if suite=='filesystem' and (ROOT/'ipa_metadata_probe.rs').exists() and (RUNTIME/'src/fs/bundle.rs').exists() and 'fn cache_metadata(&self)' in (RUNTIME/'src/fs/bundle.rs').read_text(encoding='utf-8'):
        markers.append('[CI-IPA-METADATA-TEST]')
        markers.append('[CI-IPA-SHARED-BUFFER-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_math.rs').exists():
        markers.append('[CI-SCALAR-MATH-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_number.rs').exists():
        markers.append('[CI-NUMBER-BRIDGE-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_queue.rs').exists():
        markers.append('[CI-DISPATCH-QUEUE-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_map.rs').exists():
        markers.append('[CI-MAP-TABLE-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_main_dispatch.rs').exists():
        markers.append('[CI-DISPATCH-MAIN-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_calendar_range.rs').exists():
        markers.append('[CI-CALENDAR-RANGE-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_random_devices.rs').exists():
        markers.append('[CI-RANDOM-DEVICES-TEST]')
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_socket_options.rs').exists():
        markers.append('[CI-SOCKET-OPTIONS-TEST]')
    if suite=='glkit' and 'ci_verify_native_profile' in (RUNTIME/'src/frameworks/opengles.rs').read_text(encoding='utf-8'):
        markers.append('[CI-GLES-PROFILE-TEST]')
    if suite=='glkit' and 'ci_verify_native_extensions' in (RUNTIME/'src/frameworks/opengles.rs').read_text():
        markers.append('[CI-GLES-EXTENSIONS-TEST]')
        markers.append('[CI-COMPRESSED-UPDATES-TEST]')
    if suite=='filesystem' and (ROOT/'connection_queue_probe.rs').exists():
        markers.extend(['[CI-CONNECTION-QUEUE-TEST]', '[CI-DICTIONARY-EXPORTS-TEST]'])
        markers.append('[CI-MALLOC-STATISTICS-TEST]')
        markers.append('[CI-IFADDRS-TEST]')
        markers.append('[CI-DYNAMIC-DATA-TEST]')
        markers.append('[CI-ARCHIVE-GRAPH-TEST]')
        markers.append('[CI-DISPATCH-WORKERS-TEST]')
        markers.append('[CI-DYNAMIC-GUEST-TEST]')
        markers.append('[CI-DYNAMIC-HANDLE-TEST]')
        markers.append('[CI-DYNAMIC-SCOPE-TEST]')
        markers.append('[CI-MMAP-RANGES-TEST]')
        markers.append('[CI-ONCE-COMPLETION-TEST]')
        markers.append('[CI-APPLICATION-URL-TEST]')
        markers.append('[CI-NEON-FIXED-TEST]')
        markers.append('[CI-SIGNED-HALF-TEST]')
        markers.append('[CI-COLOR-DRAWING-TEST]')
        markers.append('[CI-INSET-LAYOUT-ABI]')
        markers.append('[CI-APPLICATION-LAUNCH]')
        markers.append('[CI-TRAIT-INHERITANCE]')
        markers.append('[CI-CONTROLLER-LAYOUT]')
        if (RUNTIME/'src/frameworks/uikit/ui_view_controller/oldnewios_containment.rs').exists():
            markers.append('[CI-CONTROLLER-APPEARANCE]')
        markers.append('[CI-COLLECTION-VIEW]')
        markers.append('[CI-COLLECTION-SUPPLEMENTARY]')
        markers.append('[CI-AUTORESIZING]')
        markers.append('[CI-SUPER-STRET]')
        markers.append('[CI-FONT-DESCRIPTOR]')
        markers.append('[CI-TAB-NAVIGATION]')
        markers.append('[CI-HTTP-TRANSPORT]')
        markers.append('[CI-TABLE-CONTRACTS]')
        markers.append('[CI-TABLE-DISPLAY]')
        markers.append('[CI-TRAIT-BACKDROP]')
        markers.append('[CI-FRAMEWORK-RESOURCES]')
        markers.append('[CI-BULK-MEMORY-TEST]')
        markers.append('[CI-NATIVE-INTEGER-TEST]')
    if suite=='filesystem' and 'verify_rotation_hooks(env)' in (ROOT/'host_imp_probe.rs').read_text(encoding='utf-8'):
        markers.append('[CI-ROTATION-IMP-TEST]')
    if not (RUNTIME/'src'/module).exists():
        raise SystemExit(suite+' selftest unavailable in this source revision; no API pass')
    device=prepare_device()
    stop_host()
    data=Path(call('xcrun','simctl','get_app_container',device,IDENTIFIER,'data')).resolve()
    documents=data/'Documents';documents.mkdir(exist_ok=True)
    # Each synthetic suite starts with its own clean CI-only resources; a
    # prior game/suite must not provide files that make a lookup test pass.
    for relative in ['touchHLE_apps','touchHLE_sandbox']:
        target=(documents/relative).resolve()
        assert target.is_relative_to(data)
        if target.exists():shutil.rmtree(target)
    apps=documents/'touchHLE_apps';apps.mkdir()
    # Metadata supplies a normal Environment/linked framework catalogue only.
    # The CI-only branch returns before any guest static initializer or entry.
    from materialize_fixture import install
    launch_name=install(ROOT,'FruitNinjaFree2.3.2.ipa',apps)
    if suite == 'filesystem':
        # Only this synthetic bundle gets generated resource fixtures. No
        # original IPA or normal game installation is changed.
        import struct, zlib
        def chunk(kind, data):
            return struct.pack('>I', len(data))+kind+data+struct.pack('>I', zlib.crc32(kind+data))
        png=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',struct.pack('>IIBBBBB',6,4,8,6,0,0,0))
        png+=chunk(b'IDAT',zlib.compress((b'\0'+bytes([128,64,255,255])*6)*4))+chunk(b'IEND',b'')
        bundle=apps/launch_name
        assert bundle.is_dir(), 'synthetic fixture installation did not produce a bundle'
        for index in range(14):
            (bundle/f'ci-image-{index}@2x~iphone.png').write_bytes(png)
        (bundle/'ci-image-invalid.png').write_bytes(b'not an image')
        nested=bundle/'ci-images.bundle';nested.mkdir()
        (nested/'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier':'oldnewios.ci.images','CFBundleName':'CI Images','CFBundlePackageType':'BNDL'}))
        (nested/'ci-image-0.png').write_bytes(png)
        # Build a real modern catalog as a native UIImage bridge fixture. The
        # source PNG remains outside the guest bundle; only Assets.car is read.
        catalog=bundle/'ci-catalog.bundle';catalog.mkdir()
        (catalog/'Info.plist').write_bytes(plistlib.dumps({'CFBundleIdentifier':'oldnewios.ci.catalog','CFBundlePackageType':'BNDL'}))
        assets=ROOT/'ci-native-catalog.xcassets';images=assets/'catalog-only.imageset';images.mkdir(parents=True,exist_ok=True)
        (assets/'Contents.json').write_text(json.dumps({'info':{'version':1,'author':'xcode'}}))
        (images/'sample.png').write_bytes(png)
        (images/'Contents.json').write_text(json.dumps({'images':[{'idiom':'universal','filename':'sample.png','scale':'2x'}],'info':{'version':1,'author':'xcode'}}))
        call('xcrun','actool','--compile',str(catalog),'--platform','iphonesimulator','--minimum-deployment-target','27.0','--target-device','iphone','--target-device','ipad',str(assets),timeout=180)
    token=uuid.uuid4().hex
    env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_PROBE_APP=launch_name,
             SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN=token)
    env['SIMCTL_CHILD_'+variable]='1'
    http_server=None
    if suite=='filesystem':
        from http_fixture import start
        http_server,http_url=start()
        env['SIMCTL_CHILD_OLDNEWIOS_HTTP_FIXTURE']=http_url
    if suite=='filesystem' and (RUNTIME/'src/oldnewios_ci_tsd.rs').exists():
        env['SIMCTL_CHILD_OLDNEWIOS_SHARED_SELFTEST']='1'
    folder=REPORTS/('synthetic-'+suite);folder.mkdir(exist_ok=True)
    for name in ['touchhle-host.log','touchHLE_log.txt']:
        (documents/name).unlink(missing_ok=True)
    remember_host(fresh_launch(device,env,documents))
    log=''
    started=time.monotonic()
    try:
        for _ in range(120):
            time.sleep(1)
            path=documents/'touchhle-host.log'
            if path.exists():log=path.read_text(errors='replace')
            if all(marker in log for marker in markers) or native_receipt(log,True)['fatal_diagnostic']:break
        for name in ['touchhle-host.log','touchHLE_log.txt']:
            path=documents/name
            if path.exists():shutil.copy2(path,folder/name)
        print(log[-16000:],flush=True)
        checks={marker:marker in log for marker in markers}
        identity=f'[CI-LAUNCH-IDENTITY] token={token} app={launch_name} glkit={int(suite=="glkit")} filesystem={int(suite=="filesystem")}'
        fresh=identity in log
        passed=fresh and all(checks.values()) and not native_receipt(log,True)['fatal_diagnostic']
        (folder/'result.json').write_text(json.dumps({'synthetic_api_test':True,'suite':suite,'passed':passed,
            'checks':checks,'fresh_launch_identity':fresh,'observation_token':token,'seconds':time.monotonic()-started,
            'game_execution':False,'core_commit':compiled_commit()},indent=2)+'\n')
        if not passed:
            capture_native_failure(device,folder)
            raise SystemExit('Synthetic '+suite+' API test failed; game success was not tested')
    finally:
        stop_host()
        if http_server:
            http_server.shutdown()
            http_server.server_close()


def installed_host_receipt(device, app):
    """Attest a completed simulator copy even if simctl's reply timed out."""
    info=plistlib.loads((app/'Info.plist').read_bytes())
    required=['oldnewios-build.json',info['CFBundleExecutable'],'Frameworks/liboldnewios_core.dylib']
    expected={name:hashlib.sha256((app/name).read_bytes()).hexdigest() for name in required}
    # Use this job's exact ephemeral device UUID, never another simulator's
    # app or the stale dataPath copied from the source device inventory.
    containers=Path.home()/'Library/Developer/CoreSimulator/Devices'/device/'data/Containers/Bundle/Application'
    for candidate in containers.glob('*/OldNewiOS.app'):
        try:
            actual={name:hashlib.sha256((candidate/name).read_bytes()).hexdigest() for name in required}
        except OSError:
            continue
        if actual==expected:
            return dict(bundle=str(candidate),sha256=actual,copy_matches_compiled_host=True)
    return None


def prepare_device(folder=REPORTS):
    device=json.loads((folder/'device.json').read_text())['udid']
    if os.environ.get('OLDNEWIOS_DEVICE_PREPARED')=='1':return device
    receipt=folder/'device-prepared.json'
    expected=dict(device=device,compiled_commit=compiled_commit())
    if receipt.exists() and json.loads(receipt.read_text())==expected:return device
    preparation=dict(device=device,compiled_commit=compiled_commit())
    try:
        call('xcrun','simctl','boot',device,check=False,timeout=60)
    except subprocess.TimeoutExpired as error:
        # A boot request can time out while CoreSimulator continues booting.
        # bootstatus remains the authoritative check below.
        preparation['boot_request_error']=str(error)
        print('Boot request timed out; verify actual bootstatus.',flush=True)
    call('xcrun','simctl','bootstatus',device,'-b',timeout=300)
    app=RUNTIME/'build/host-iphonesimulator/Build/Products/Release-iphonesimulator/OldNewiOS.app'
    if os.environ.get('OLDNEWIOS_PARALLEL_WORKER')!='1':
        sign_host()
    try:
        call('xcrun','simctl','install',device,str(app),timeout=180)
    except subprocess.TimeoutExpired as error:
        preparation['install_request_error']=str(error)
        # The native service may finish the copy before returning its reply.
        # Do not accept a stale app, a partial copy, or a mere existing folder.
        for _ in range(12):
            installed=installed_host_receipt(device,app)
            if installed:
                preparation['installed_host']=installed
                print('Timed-out install completed: manifest, executable and core SHA256 match this build.',flush=True)
                break
            time.sleep(5)
        else:
            (folder/'device-preparation.json').write_text(json.dumps(preparation,indent=2)+'\n')
            raise
    (folder/'device-preparation.json').write_text(json.dumps(preparation,indent=2)+'\n')
    permission_record=dict(scope='Simulator authorization only; physical microphone capture and sound still need device validation.')
    try:
        permission=subprocess.run(['xcrun','simctl','privacy',device,'grant','microphone',IDENTIFIER],
                                  capture_output=True,text=True,timeout=30)
        permission_record.update(returncode=permission.returncode,stdout=permission.stdout,stderr=permission.stderr)
    except subprocess.SubprocessError as error:
        permission_record.update(error=str(error),stdout=error_text(error,'stdout'),stderr=error_text(error,'stderr'))
    (folder/'microphone-authorization.json').write_text(json.dumps(permission_record,indent=2)+'\n')
    receipt.write_text(json.dumps(expected)+'\n')
    return device

def selected_cases(selection):
    cases=json.loads((ROOT/'public-manifest.json').read_text())
    phase=os.environ.get('OLDNEWIOS_BATCH_PHASE','all')
    initial={'Jetpack Joyride.ipa','FruitNinjaFree2.3.2.ipa'}
    if phase=='initial':cases=[case for case in cases if case['fixture'] in initial]
    elif phase=='remaining':cases=[case for case in cases if case['fixture'] not in initial]
    elif phase!='all':raise ValueError(phase)
    if 'OLDNEWIOS_PROBE_CASES' in os.environ:
        requested=json.loads(os.environ['OLDNEWIOS_PROBE_CASES'])
        assert len(requested)==len(set(requested))
        assert set(requested)<=set(case['fixture'] for case in cases)
        by_name={case['fixture']:case for case in cases}
        cases=[by_name[name] for name in requested]
    return [(case['fixture'],case['aspect'],case['observation']) for case in cases]

def ensure_fixtures(cases):
    records=json.loads((ROOT/'public-manifest.json').read_text())
    for filename,_,_ in cases:
        record=next(record for record in records if record['fixture']==filename)
        original=ROOT/('fixtures' if filename in ['Jetpack Joyride.ipa','AngryBirds5.1.0.ipa'] else 'fixtures-new')/filename
        assert hashlib.sha256(original.read_bytes()).hexdigest()==record['sha256']


def run_case(device, filename, aspect, observation, selection, core_commit, pass_index=1):
    if os.environ.get('OLDNEWIOS_PROBE_SECONDS'):
        observation=int(os.environ['OLDNEWIOS_PROBE_SECONDS'])
        assert 30<=observation<=1200, 'Observation duration must be bounded'
    stop_host()
    data=Path(call('xcrun','simctl','get_app_container',device,IDENTIFIER,'data')).resolve()
    documents=data/'Documents'
    documents.mkdir(exist_ok=True)
    for name in ['touchhle-host.log','touchHLE_log.txt']:
        (documents/name).unlink(missing_ok=True)
    for relative in ['touchHLE_apps','touchHLE_sandbox']:
        if relative=='touchHLE_sandbox' and pass_index>1:
            continue
        target=(documents/relative).resolve()
        assert target.is_relative_to(data)
        if target.exists(): shutil.rmtree(target)
    apps=documents/'touchHLE_apps';apps.mkdir()
    launch_name=filename
    record=next(item for item in json.loads((ROOT/'public-manifest.json').read_text()) if item['fixture']==filename)
    if pass_index>1 and 'relaunch_target_inputs' in record:record={**record,'target_inputs':record['relaunch_target_inputs']}
    timings=record.get('observation_seconds_by_pass')
    if timings:observation=int(timings[pass_index-1])
    if record.get('install_original_ipa',False):
        original=ROOT/'fixtures-new'/filename
        assert zipfile.is_zipfile(original), 'Direct IPA observation requires an intact original ZIP'
        shutil.copy2(original,apps/filename)
    elif selection in ['new-batch','fruit-and-new-batch','compatibility-batch'] and filename not in ['Fruit Ninja.ipa','AngryBirds5.1.0.ipa','Jetpack Joyride.ipa']:
        from materialize_fixture import install
        launch_name=install(ROOT,filename,apps)
    else:
        shutil.copy2(ROOT/'fixtures'/filename,apps/filename)
    # The pinned tracer calls glGetError after every GL export, consuming an
    # error before the application can observe it. Ordinary app observations
    # must preserve the default error path. Keep explicit diagnostic runs
    # labelled separately until that tracer has a per-context error buffer.
    trace_gl=record.get('trace_gl_errors',False) and os.environ.get('OLDNEWIOS_DIAGNOSTIC_GL_ERRORS')=='1'
    launch_options=list(record.get('launch_options',[]))
    assert all(isinstance(option,str) and option.startswith('--')
        and not any(character.isspace() for character in option) for option in launch_options)
    if trace_gl:launch_options.append('--trace-gl-errors')
    options=documents/'touchHLE_options.txt'
    if launch_options:
        # This is an explicit diagnostic run: preserve its mode in result.json.
        # The existing tracer attributes errors to calls and preserves guest errors.
        bundle=apps/launch_name
        if bundle.is_dir():info=plistlib.loads((bundle/'Info.plist').read_bytes())
        else:
            with zipfile.ZipFile(bundle) as archive:
                info_name=next(name for name in archive.namelist() if name.startswith('Payload/')
                    and name.count('/')==2 and name.endswith('/Info.plist'))
                info=plistlib.loads(archive.read(info_name))
        identifier=info['CFBundleIdentifier']
        options.write_text(identifier+': '+' '.join(launch_options)+'\n')
    else:
        options.unlink(missing_ok=True)
    run_token=uuid.uuid4().hex
    env=dict(os.environ,SIMCTL_CHILD_OLDNEWIOS_OBSERVATION_TOKEN=run_token,
             SIMCTL_CHILD_OLDNEWIOS_PROBE_APP=launch_name,
             SIMCTL_CHILD_OLDNEWIOS_PROBE_ASPECT=str(aspect),SIMCTL_CHILD_OLDNEWIOS_TRACE_CPU='1',
             SIMCTL_CHILD_OLDNEWIOS_TRACE_VIEWS='1')
    if record.get('local_music_fixture'):
        from imported_music_fixture import prepare
        env['SIMCTL_CHILD_OLDNEWIOS_IMPORT_AUDIO_FIXTURE']=str(prepare(documents))
    if record.get('target_inputs'):
        env['SIMCTL_CHILD_OLDNEWIOS_PROBE_TARGETS']=plistlib.dumps(record['target_inputs']).decode()
        point=documents/'ci-target-point.json'
        if point.exists():point.unlink()
        env['SIMCTL_CHILD_OLDNEWIOS_PROBE_TARGET_POINT']=str(point)
    widgets=documents/'widget-bitmaps'
    if record.get('trace_layout_trees',False):
        env['SIMCTL_CHILD_OLDNEWIOS_TRACE_LAYOUT_TREES']='1'
    else:
        env.pop('SIMCTL_CHILD_OLDNEWIOS_TRACE_LAYOUT_TREES',None)
    if widgets.exists():shutil.rmtree(widgets)
    env['SIMCTL_CHILD_OLDNEWIOS_WIDGET_CAPTURE_DIR']=str(widgets)
    if record.get('trace_startup',False):
        env['SIMCTL_CHILD_OLDNEWIOS_OBJC_STARTUP_TRACE']='1'
    else:
        env.pop('SIMCTL_CHILD_OLDNEWIOS_OBJC_STARTUP_TRACE',None)
    if record.get('trace_mutex',False):
        env['SIMCTL_CHILD_OLDNEWIOS_MUTEX_TRACE']='1'
    else:
        env.pop('SIMCTL_CHILD_OLDNEWIOS_MUTEX_TRACE',None)
    if record.get('trace_audio_route',False):
        env['SIMCTL_CHILD_OLDNEWIOS_AUDIO_ROUTE_TRACE']='1'
    network_access=record.get('network_access',False) if pass_index==1 else record.get('relaunch_network_access',record.get('network_access',False))
    env['SIMCTL_CHILD_OLDNEWIOS_PROBE_NETWORK']='1' if network_access else '0'
    if record.get('native_alert_choice'):
        env['SIMCTL_CHILD_OLDNEWIOS_NATIVE_ALERT_CHOICE']=record['native_alert_choice']
        env['SIMCTL_CHILD_OLDNEWIOS_NATIVE_ALERT_DELAY']=str(record.get('native_alert_delay',2))
    if record.get('resource_pack'):
        pack=ROOT/'resource-packs'/record['resource_pack']
        if not pack.is_file():raise RuntimeError('Original support resource fixture was not provisioned')
        env['SIMCTL_CHILD_OLDNEWIOS_CI_RESOURCE_PACK']=str(pack.resolve())
    else:
        env.pop('SIMCTL_CHILD_OLDNEWIOS_CI_RESOURCE_PACK',None)
    diagnostic_gpu=record.get('trace_gpu_state',False) and os.environ.get('OLDNEWIOS_DIAGNOSTIC_GPU_STATE')=='1'
    if diagnostic_gpu:
        env['SIMCTL_CHILD_OLDNEWIOS_GPU_STATE_TRACE']='1'
    if record.get('observe_guest_pcs'):
        env['SIMCTL_CHILD_OLDNEWIOS_OBSERVE_PCS']=','.join(record['observe_guest_pcs'])
    # Actual application runs do not warm up classes, queues or thread storage
    # with synthetic API checks before guest initialization.
    if filename=='Fruit Ninja.ipa':
        env['SIMCTL_CHILD_OLDNEWIOS_INVOCATION_SELFTEST']='1'
        env['SIMCTL_CHILD_OLDNEWIOS_WEB_SELFTEST']='1'
    if selection=='audio-timeline': env['SIMCTL_CHILD_OLDNEWIOS_AUDIO_SELFTEST']='1'
    if selection in ['audio-timeline','jetpack-navigation'] or filename=='Jetpack Joyride.ipa':
        env['SIMCTL_CHILD_OLDNEWIOS_CLEANUP_TRACE']='1'
    plans=json.loads((ROOT/'input-plan.json').read_text())
    actions=plans.get(filename, [])
    if filename=='PvZ.ipa':
        actions=[{'seconds':t,'start':[0.5,y]} for t,y in [(60,0.94),(420,0.94),(440,0.42),(540,0.94),(550,0.42)]]
    env['SIMCTL_CHILD_OLDNEWIOS_PROBE_INPUT']=json.dumps(actions)
    folder=REPORTS/Path(filename).stem
    if pass_index>1:folder=folder/f'relaunch-{pass_index}'
    folder.mkdir(parents=True,exist_ok=True)
    sandbox=documents/'touchHLE_sandbox'
    cached_indexes=[dict(path=str(path.relative_to(sandbox)),generation=path.read_text(errors='replace')[:64])
                    for path in sandbox.rglob('current') if 'OldNewiOSAssets' in path.parts] if sandbox.exists() else []
    (folder/'prelaunch-cache.json').write_text(json.dumps(dict(pass_index=pass_index,
        preserved_guest_sandbox=pass_index>1,asset_cache_indexes=cached_indexes),indent=2)+'\n')
    authorizations=[]
    for service in record.get('simulator_authorizations', []):
        assert service in {'media-library', 'microphone', 'camera', 'photos', 'motion'}
        for attempt in range(3):
            try:
                result=subprocess.run(['xcrun','simctl','privacy',device,'grant',service,IDENTIFIER],
                                      capture_output=True,text=True,timeout=30)
                receipt=dict(service=service,attempt=attempt+1,returncode=result.returncode,
                             stdout=result.stdout,stderr=result.stderr)
            except subprocess.TimeoutExpired as error:
                receipt=dict(service=service,attempt=attempt+1,returncode=None,error=str(error))
            receipt['scope']='Simulator preauthorized state; not a physical consent-button test.'
            authorizations.append(receipt)
            (folder/'simulator-authorizations.json').write_text(json.dumps(authorizations,indent=2)+'\n')
            if receipt['returncode']==0:break
            if attempt==2:raise RuntimeError('Simulator authorization failed for '+service)
            time.sleep(2)
    launch=fresh_launch(device,env,documents)
    remember_host(launch)
    (folder/'launch.txt').write_text(launch+'\n')
    print(filename,launch,flush=True)
    started=time.monotonic()
    pid=re.search(r':\s*(\d+)\s*$',launch)
    captures={t for t in [5,30,65,95,120,180,300,425,455,565,600,observation] if t <= observation}
    captures.update(action['seconds']+delay for action in actions for delay in [2,6] if action['seconds']+delay<=observation)
    if record.get('capture_seconds'):
        captures={t for t in record['capture_seconds'] if t<=observation}
        captures.add(observation)
    capture_attempts=[]
    for seconds in sorted(captures):
        elapsed=time.monotonic()-started
        # A slow capture must not cause a burst of mislabeled stale samples.
        if seconds<elapsed-2 and seconds!=observation:continue
        delay=seconds-(time.monotonic()-started)
        if delay>0:time.sleep(delay)
        target=folder/f'frame-{seconds}s.png'
        attempt=dict(planned_seconds=seconds,started_seconds=time.monotonic()-started,file=target.name)
        try:
            call('xcrun','simctl','io',device,'screenshot',str(target),timeout=max(20,min(60,int(record.get('capture_timeout',20)))))
            attempt['captured']=target.exists()
        except (OSError,subprocess.SubprocessError) as error:
            attempt.update(captured=False,error=str(error),stderr=error_text(error,'stderr'))
            print(filename,'capture failed; continue observing guest:',str(error),flush=True)
        finally:
            # Keep the failure reached while simctl was waiting, not only the
            # pre-capture log. Capture-service latency is not a game crash.
            for name in ['touchhle-host.log','touchHLE_log.txt']:
                path=documents/name
                if path.exists():shutil.copy2(path,folder/name)
            if widgets.exists():shutil.copytree(widgets,folder/'widget-bitmaps',dirs_exist_ok=True)
        attempt['completed_seconds']=time.monotonic()-started
        capture_attempts.append(attempt)
        (folder/'capture-attempts.json').write_text(json.dumps(capture_attempts,indent=2)+'\n')
        print(filename,'capture attempt',seconds,'seconds:',attempt['captured'],flush=True)
        captured=(folder/'touchhle-host.log').read_text(errors='replace') if (folder/'touchhle-host.log').exists() else ''
        if native_receipt(captured,True)['fatal_diagnostic']:
            print(filename,'fatal guest error captured; continuing other selected fixtures',flush=True)
            break
        if seconds in record.get('profile_seconds',[120,425]) and pid and os.environ.get('OLDNEWIOS_EXTERNAL_SAMPLE')=='1':
            try:
                result=subprocess.run(['sample',pid.group(1),'5','10','-file',str(folder/f'sample-{seconds}s.txt')],
                                      capture_output=True,text=True,timeout=15)
                status=result.stdout+'\n'+result.stderr
            except (OSError,subprocess.SubprocessError) as error:
                status='Optional profiler failed: '+str(error)
            (folder/f'sample-{seconds}s-status.txt').write_text(status)
    alive=False
    if pid:
        try: os.kill(int(pid.group(1)),0);alive=True
        except ProcessLookupError: pass
    log=(folder/'touchhle-host.log').read_text(errors='replace') if (folder/'touchhle-host.log').exists() else ''
    # Preserve bounded diagnosis in the job log even if artifact upload fails.
    if selection in ['audio-timeline','jetpack-navigation'] or filename in ['Fruit Ninja.ipa','Jetpack Joyride.ipa','AngryBirds5.1.0.ipa']:
        print('Native cleanup/tree observations:',flush=True)
        for line in log.splitlines():
            if any(marker in line for marker in ['[CI-TREE]','[CI-BAD-FREE]','[CI-OPERATION]','[CI-VIEW-REMOVE]','[VIEW-TREE]']):
                print(line,flush=True)
        print('Native final execution trace:\n'+log[-16000:],flush=True)
    expected=[]
    if filename=='Fruit Ninja.ipa':
        expected=['[CI-INVOCATION-TEST] all native iOS27 invocation checks passed']
        if (RUNTIME/'src/oldnewios_ci_web.rs').exists():
            expected.append('[CI-WEB-TEST] cancellation, reentrant delegate and retained-navigation lifetime passed')
    if selection=='audio-timeline':
        expected=['[CI-AUDIO-TEST] reset discontinuity and disposed-handle validation passed']
        if (RUNTIME/'src/oldnewios_ci_fs.rs').exists():
            expected.append('[CI-FS-TEST] missing-cache errors, stale-entry removal, O_CREAT recovery and directory preservation passed')
    receipt=native_receipt(log,alive,expected)
    receipt['javascript_exception_count']=log.count('[JAVASCRIPT-EXCEPTION]')
    if record.get('reject_javascript_exceptions',False) and receipt['javascript_exception_count']:
        receipt['execution_receipt_passed']=False
        receipt['script_validation_error']='Original JavaScript raised an exception; running frames are not a completed online page.'
    if not alive or receipt['fatal_diagnostic']:
        capture_native_failure(device,folder)
    identity=f'[CI-LAUNCH-IDENTITY] token={run_token} app={launch_name} glkit=0 filesystem=0'
    receipt['fresh_launch_identity']=identity in log
    receipt['observation_token']=run_token
    receipt['synthetic_suite_contamination']=any(tag in log for tag in ['[CI-GLKIT-TEST]','[CI-HOST-IMP-TEST]'])
    if record.get('observe_guest_pcs'):
        observed=re.findall(r'\[CI-INSTRUCTION-STATE\] pc=([0-9a-f]+) hit=(\d+)',log)
        wanted={int(pc,16) for pc in record['observe_guest_pcs']}
        reached={int(pc,16) for pc,_ in observed}
        receipt['sdk_observation']=dict(requested=len(wanted),reached=len(reached),
            samples=len(observed),unreached=[hex(pc) for pc in sorted(wanted-reached)],
            evidence_file='touchhle-host.log',
            scope='Read-only original SDK execution metadata; never a UI pass.')
    if not receipt['fresh_launch_identity'] or receipt['synthetic_suite_contamination']:
        receipt['execution_receipt_passed']=False
        receipt['harness_error']='Actual game launch identity missing or synthetic process/log reused; no game verdict'
    receipt['capture_attempts']=capture_attempts
    receipt['visual_evidence_available']=any(attempt['captured'] for attempt in capture_attempts)
    receipt['execution_receipt_passed'] &= receipt['visual_evidence_available']
    if record.get('required_final_content'):
        from content_check import final_content
        content = final_content(folder, capture_attempts, observation, record['required_final_content'])
        receipt['final_content'] = content
        receipt['execution_receipt_passed'] &= content['nonblank']
        print(filename, 'final content:', content, flush=True)
    # Check intermediate pages separately: a later modal can mask an empty tab.
    checks = record.get('light_content_checks', {}).get(str(pass_index), {})
    if checks:
        from content_check import final_content
        pages = {sec: final_content(folder, capture_attempts, int(sec), region)
                 for sec, region in checks.items()}
        receipt['light_content'] = pages
        receipt['execution_receipt_passed'] &= all(
            page['nonblank'] and not page['black_bar'] for page in pages.values())
        print(filename, 'light content:', pages, flush=True)
    receipt.update(app=filename,core_commit=core_commit,
                   observation_pass=pass_index,preserved_guest_sandbox=pass_index>1,
                   installation_mode="original-ipa" if record.get("install_original_ipa",False) else "original-payload-directory",
                   diagnostic_gl_errors=trace_gl,
                   diagnostic_gpu_state=diagnostic_gpu,
                   launch_options=launch_options,
                   simulator_authorizations=authorizations,
                   harness_commit=call('git','-C',str(ROOT/'source'),'rev-parse','HEAD'),
                   device=json.loads((REPORTS/'device.json').read_text()),
                   inputs_planned=actions,inputs_delivered=log.count('[CI-INPUT] down at'),network_access_requested=network_access)
    actual_network=re.search(r'entering emulator:[^\n]*\bnetwork=([01])\b',log)
    receipt['network_access']=bool(int(actual_network[1])) if actual_network else None
    receipt['network_access_matches_requested']=receipt['network_access'] is network_access
    receipt['execution_receipt_passed'] &= receipt['network_access_matches_requested']
    if record.get('target_inputs'):
        planned=record['target_inputs']
        queued=log.count('[CI-TARGET-INPUT]')
        native_action=('[CI-NATIVE-ALERT] public accessibility activation succeeded' in log or
                       '[CI-NATIVE-ALERT] public control action delivered' in log)
        receipt.update(target_inputs_planned=planned,target_inputs_queued=queued,
                       target_inputs_missed=log.count('[CI-TARGET-MISSED]'),native_alert_action=native_action)
        receipt['execution_receipt_passed'] &= (queued == len(planned) and receipt['target_inputs_missed'] == 0
                                                and receipt['inputs_delivered'] >= len(planned) and native_action)
    (folder/('result.json' if pass_index==1 else 'receipt.json')).write_text(json.dumps(receipt,indent=2)+'\n')
    stop_host()
    return receipt


def run():
    device=prepare_device()
    selection=os.environ.get('OLDNEWIOS_PROBE_SELECTION','all')
    cases=selected_cases(selection)
    if 'OLDNEWIOS_PROBE_CASES' in os.environ:
        requested=json.loads(os.environ['OLDNEWIOS_PROBE_CASES'])
        assert len(requested)==len(set(requested))
        assert set(requested)<=set(case[0] for case in cases)
        by_name={case[0]:case for case in cases}
        cases=[by_name[name] for name in requested]
    ensure_fixtures(cases)
    outcomes=[]
    core_commit=compiled_commit()
    for filename, aspect, observation in cases:
        try:
            receipt=run_case(device,filename,aspect,observation,selection,core_commit)
            record=next(item for item in json.loads((ROOT/'public-manifest.json').read_text()) if item['fixture']==filename)
            passes=int(record.get('observation_passes',1));assert 1<=passes<=3
            if passes>1:
                receipt['relaunch_results']=[]
                for pass_index in range(2,passes+1):
                    repeated=run_case(device,filename,aspect,observation,selection,core_commit,pass_index)
                    receipt['relaunch_results'].append(repeated)
                    receipt['execution_receipt_passed'] &= repeated['execution_receipt_passed']
                    (REPORTS/Path(filename).stem/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
        except Exception as error:
            folder=REPORTS/Path(filename).stem;folder.mkdir(exist_ok=True)
            # A launch/install timeout is infrastructure evidence. Retain any
            # actual process output before another case replaces its sandbox.
            try:
                data=Path(call('xcrun','simctl','get_app_container',device,IDENTIFIER,'data',timeout=20))
                for name in ['touchhle-host.log','touchHLE_log.txt']:
                    source=data/'Documents'/name
                    if source.exists():shutil.copy2(source,folder/name)
            except Exception as capture_error:
                (folder/'log-recovery-error.txt').write_text(str(capture_error)+'\n')
            receipt=dict(app=filename,core_commit=core_commit,execution_receipt_passed=False,
                         harness_stage='application observation infrastructure; inspect logs before assigning a game failure',
                         harness_error=str(error),harness_error_type=type(error).__name__,
                         harness_traceback=traceback.format_exc(),
                         stderr=error_text(error,'stderr'),stdout=error_text(error,'stdout'))
            (folder/'result.json').write_text(json.dumps(receipt,indent=2)+'\n')
            print(filename,'probe failed; continuing the rest of the batch:',receipt,flush=True)
        finally:
            stop_host()
        outcomes.append(receipt)
        (REPORTS/'results.json').write_text(json.dumps(outcomes,indent=2)+'\n')
    print('Native iOS27 captures complete; screenshots require visual review.',flush=True)
    if not all(item['execution_receipt_passed'] for item in outcomes):
        raise SystemExit('Native iOS27 execution regression: inspect each app result, logs and screenshots')

if __name__=='__main__':
    {'select':select,'instrument':instrument,'profiles-selftest':profiles_selftest,'glkit-selftest':lambda:synthetic_selftest('glkit'),
     'filesystem-selftest':lambda:synthetic_selftest('filesystem'),'run':run}[sys.argv[1]]()
