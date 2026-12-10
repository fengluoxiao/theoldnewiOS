#[derive(Default)]
struct ProbeDelegate {
    error: id,
}
impl HostObject for ProbeDelegate {}
fn probe_manifest(env: &Environment) -> String {
    env.fs
        .home_directory()
        .join("Library/Caches/ci-application-script/manifest.json")
        .as_str()
        .to_owned()
}
pub(super) const PROBE_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation _CIResourceApplicationDelegate:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<ProbeDelegate>::default(),&mut env.mem)}
    - (id)bundledUpdatableAssetsManifestURL {
        let path=probe_manifest(env);let path=ns_string::from_rust_string(env,path);
        let url:id=msg_class![env;NSURL fileURLWithPath:path];release(env,path);url
    }
    - (())application:(id)_application didFailToLoadWithError:(id)error {
        retain(env,error);let old=std::mem::replace(&mut env.objc.borrow_mut::<ProbeDelegate>(this).error,error);release(env,old);
    }
    - (())dealloc {let error=env.objc.borrow::<ProbeDelegate>(this).error;release(env,error);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
pub(crate) fn ci_verify_script(env: &mut Environment) {
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let script = Script::new().unwrap();
    script
        .evaluate(b"var total=40;", "oldnewios://state-one", false)
        .unwrap();
    script
        .evaluate(
            b"total+=2;if(total!==42)throw new Error('lost state');",
            "oldnewios://state-two",
            false,
        )
        .unwrap();
    let error = script
        .evaluate(
            b"throw new Error('native-script-sentinel');",
            "oldnewios://error",
            false,
        )
        .unwrap_err();
    assert!(error.contains("native-script-sentinel"));
    script
        .evaluate(
            b"App.onLaunch=function(){total+=1;};",
            "oldnewios://launch",
            true,
        )
        .unwrap();
    script
        .evaluate(
            b"if(total!==43)throw new Error('launch was not called');",
            "oldnewios://launch-result",
            false,
        )
        .unwrap();
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let manifest = probe_manifest(env);
    let root = GuestPath::new(&manifest).parent().unwrap().to_owned();
    env.fs.create_dir_all(&root).unwrap();
    env.fs
        .write(&manifest[..], br#"{"main":"index.js"}"#)
        .unwrap();
    env.fs
        .write(
            root.join("index.js"),
            b"throw new Error('resource-script-reached');",
        )
        .unwrap();
    let delegate: id = msg_class![env;_CIResourceApplicationDelegate new];
    let controller: id = msg_class![env;SKUIApplicationController alloc];
    let controller: id = msg![env;controller initWithClientContextClass:nil];
    () = msg![env;controller setDelegate:delegate];
    () = msg![env;controller loadApplicationWithOptions:nil];
    let error = env.objc.borrow::<ProbeDelegate>(delegate).error;
    assert_ne!(error, nil);
    let description: id = msg![env;error localizedDescription];
    assert!(ns_string::to_rust_string(env, description).contains("resource-script-reached"));
    let options: id = msg![env;controller options];
    let reload: bool = msg![env;options supportsFullApplicationReload];
    assert!(reload);
    // A script that evaluates successfully must still report absent view bindings.
    env.fs
        .write(root.join("index.js"), b"App.onLaunch=function(){};")
        .unwrap();
    () = msg![env;controller loadApplicationWithOptions:nil];
    let error = env.objc.borrow::<ProbeDelegate>(delegate).error;
    let description: id = msg![env;error localizedDescription];
    assert!(ns_string::to_rust_string(env, description).contains("document/view bindings"));
    () = msg![env;controller setDelegate:nil];
    release(env, controller);
    release(env, delegate);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-APPLICATION-SCRIPT-TEST] native iOS27 JavaScript state, exceptions, lifecycle, real guest manifest/script reads and failure delegate passed; no Music interface claimed");
}
