//! Actual public iOS audio values and notifications through guest private API.
use crate::{
    frameworks::foundation::ns_string,
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
static EVENTS: AtomicU32 = AtomicU32::new(0);
extern "C" {
    fn oldnewios_ci_native_output_volume() -> f32;
    fn oldnewios_ci_native_audio_server_lost();
    fn oldnewios_ci_native_cocoa_error_domain() -> *const std::ffi::c_char;
}
pub const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation _CIAudioSystemListener: NSObject
    - (())changed:(id)_notification {
        EVENTS.fetch_add(1, SeqCst);
    }
    @end
};
pub fn run(env: &mut Environment) {
    verify_weak_string_lookup(env);
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let controller: id = msg_class![env; AVSystemController sharedAVSystemController];
    let same: id = msg_class![env; AVSystemController sharedAVSystemController];
    assert_eq!(controller, same);
    assert_ne!(controller, nil);
    let out = env.mem.alloc_and_write(0.0f32);
    let guard = env.mem.alloc(8).cast::<u32>();
    env.mem.write(guard, 0x55aa55aau32);
    env.mem.write(guard + 1, 0xa55aa55au32);
    let name = guard.cast::<id>();
    let ok: bool = msg![env; controller getActiveCategoryVolume:out andName:name];
    assert!(ok);
    let expected = unsafe { oldnewios_ci_native_output_volume() };
    assert!((env.mem.read(out) - expected).abs() < 0.00001);
    let session: id = msg_class![env; AVAudioSession sharedInstance];
    let public_volume: f32 = msg![env; session outputVolume];
    assert_eq!(
        public_volume, expected,
        "public and private clients use the same host service"
    );
    assert_eq!(env.mem.read(name + 1).to_bits(), 0xa55aa55a);
    let category = ns_string::get_static_str(env, "Ringtone");
    env.mem.write(out, -99.0f32);
    let ok: bool = msg![env; controller getVolume:out forCategory:category];
    assert!(
        !ok,
        "an inaccessible category must not impersonate media volume"
    );
    assert_eq!(env.mem.read(out), -99.0f32);
    let key = ns_string::get_static_str(env, "AVSystemController_IAmTheiPodAppAttribute");
    let value: id = msg_class![env; NSNumber numberWithBool:true];
    let ok: bool = msg![env; controller setAttribute:value forKey:key error:name];
    assert!(!ok, "a guest cannot acquire a host system-app identity");
    let error = env.mem.read(name);
    assert_ne!(error, nil);
    let code: i32 = msg![env; error code];
    assert_eq!(code, -4);
    assert_eq!(env.mem.read(name + 1).to_bits(), 0xa55aa55a);
    let ok: bool = msg![env; controller setVolumeTo:(0.2f32) forCategory:category];
    assert!(!ok);
    assert_eq!(unsafe { oldnewios_ci_native_output_volume() }, expected);
    let listener: id = msg_class![env; _CIAudioSystemListener new];
    let center: id = msg_class![env; NSNotificationCenter defaultCenter];
    let notification =
        ns_string::get_static_str(env, "AVController_ServerConnectionDiedNotification");
    let selector = env.objc.lookup_selector("changed:").unwrap();
    () = msg![env; center addObserver:listener selector:selector name:notification object:nil];
    EVENTS.store(0, SeqCst);
    unsafe {
        oldnewios_ci_native_audio_server_lost();
    }
    assert_eq!(
        EVENTS.load(SeqCst),
        0,
        "native audio callbacks never execute guest code"
    );
    crate::frameworks::celestial::pump(env);
    assert_eq!(EVENTS.load(SeqCst), 1);
    crate::frameworks::celestial::pump(env);
    assert_eq!(EVENTS.load(SeqCst), 1, "events drain once");
    () = msg![env; center removeObserver:listener];
    release(env, listener);
    env.mem.free(out.cast());
    env.mem.free(guard.cast());
    () = msg![env; pool drain];
    eprintln!("[CI-MEDIA-SERVICES-TEST] native iOS27 AVAudioSession volume matches ARM32 Celestial out pointers; owned singleton, unsupported privileges/categories and queued native-to-guest notifications passed");
}

fn verify_weak_string_lookup(env: &mut Environment) {
    use crate::abi::CallFromHost;
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let symbol = env.mem.alloc_and_write_cstr(b"NSCocoaErrorDomain");
    let function = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, "_MSVWeakLinkStringConstant")
        .unwrap();
    let expected = unsafe { std::ffi::CStr::from_ptr(oldnewios_ci_native_cocoa_error_domain()) }
        .to_str()
        .unwrap();
    let imported = crate::dyld::Dyld::resolve_host_data(env, "_NSCocoaErrorDomain").unwrap();
    let imported: id = env.mem.read(imported.cast());
    for name in [
        "Foundation",
        "/System/Library/Frameworks/Foundation.framework/Foundation",
        "UIKit",
    ] {
        let framework = ns_string::from_rust_string(env, name.to_owned());
        let value: id = function.call_from_host(env, (symbol.cast_const(), framework));
        assert_eq!(
            value, imported,
            "canonical object and dependency scope: {name}"
        );
        assert_eq!(ns_string::to_rust_string(env, value), expected);
        release(env, framework);
    }
    let absent = ns_string::get_static_str(env, "_CIAbsentFramework");
    let value: id = function.call_from_host(env, (symbol.cast_const(), absent));
    assert_eq!(value, nil, "an unknown root cannot leak a global constant");
    let library = ns_string::get_static_str(env, "Foundation");
    let missing = env.mem.alloc_and_write_cstr(b"_CIAbsentStringConstant");
    let value: id = function.call_from_host(env, (missing.cast_const(), library));
    assert_eq!(value, nil);
    env.mem.free(symbol.cast());
    env.mem.free(missing.cast());
    () = msg![env;pool drain];
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-MEDIA-WEAK-STRING-TEST] actual iOS27 public NSString value, ARM32 MediaServices signature, canonical imported object, framework/dependency scopes and missing-name nil behavior passed");
}
