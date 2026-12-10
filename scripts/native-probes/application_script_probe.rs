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
    let script = Script::new(env).unwrap();
    script
        .configure(
            env,
            &plist::Value::Dictionary(plist::Dictionary::from_iter([
                (
                    "resources",
                    plist::Value::Dictionary(plist::Dictionary::new()),
                ),
                (
                    "storageNamespace",
                    plist::Value::String(format!("ci-document-{}", std::process::id())),
                ),
            ])),
        )
        .unwrap();
    script.evaluate(env, br#"
        itms.cookie={name:'ciRoundtrip',value:'one',domain:'apple.com',path:'/'};
        if(typeof itms.cookie!=='string'||itms.cookie.indexOf('ciRoundtrip=one')<0)throw new Error('object cookie setter/read contract');
        itms.cookie='ciString=two; Path=/; Domain=apple.com';
        if(itms.cookie.indexOf('ciString=two')<0)throw new Error('string cookie setter');
        itms.cookie={name:'ciRoundtrip',value:'deleted',domain:'apple.com',path:'/',expires:'Thu, 01 Jan 1970 00:00:00 GMT'};
        if(itms.cookie.indexOf('ciRoundtrip=')>=0)throw new Error('cookie expiry did not remove identity');
        if(Device.capacity('not-a-capacity')!==undefined)throw new Error('invented device capacity');
        var capacity=Device.capacity('totalDataCapacity');
        if(capacity!==undefined&&!(typeof capacity==='number'&&capacity>0))throw new Error('invalid native filesystem capacity');
        itms.recordEvent('ci-contract',{name:'native-document-contract'});itms.flushUnreportedEvents();
    "#, "oldnewios://native-cookie-and-capacity-contract", false).unwrap();
    script
        .evaluate(
            env,
            include_bytes!("document_contract.js"),
            "oldnewios://document-contract",
            false,
        )
        .unwrap();
    script
        .evaluate(env, b"var total=40;", "oldnewios://state-one", false)
        .unwrap();
    script
        .evaluate(
            env,
            b"total+=2;if(total!==42)throw new Error('lost state');",
            "oldnewios://state-two",
            false,
        )
        .unwrap();
    let error = script
        .evaluate(
            env,
            b"throw new Error('native-script-sentinel');",
            "oldnewios://error",
            false,
        )
        .unwrap_err();
    assert!(error.contains("native-script-sentinel"));
    script
        .evaluate(
            env,
            b"App.onLaunch=function(){total+=1;};",
            "oldnewios://launch",
            true,
        )
        .unwrap();
    script
        .evaluate(
            env,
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
    // Successful JS without a document is not falsely declared loaded.
    env.fs
        .write(root.join("index.js"), b"App.onLaunch=function(){};")
        .unwrap();
    () = msg![env;controller loadApplicationWithOptions:nil];
    assert!(!env.objc.borrow::<Controller>(controller).view.loaded);
    let previous = std::mem::take(&mut env.objc.borrow_mut::<ProbeDelegate>(delegate).error);
    release(env, previous);
    env.fs.write(root.join("index.js"),br#"var doc;App.onLaunch=function(){doc=new DOMParser().parseFromString('<document><stack><title>Actual document</title><button id="button">Press</button><input id="name" value="First"/></stack></document>','text/xml');doc.getElementById('button').addEventListener('select',function(){this.textContent='Pressed';});navigationDocument.pushDocument(doc);};"#).unwrap();
    () = msg![env;controller loadApplicationWithOptions:nil];
    assert_eq!(env.objc.borrow::<ProbeDelegate>(delegate).error, nil);
    assert!(env.objc.borrow::<Controller>(controller).view.loaded);
    let root_controller = env
        .objc
        .borrow::<Controller>(controller)
        .view
        .root_controller;
    assert_ne!(root_controller, nil);
    let view: id = msg![env;root_controller view];
    let views: id = msg![env;view subviews];
    let scroll: id = msg![env;views objectAtIndex:0u32];
    let controls: id = msg![env;scroll subviews];
    let count: u32 = msg![env;controls count];
    let button_class = env.objc.get_known_class("UIButton", &mut env.mem);
    let input_class = env.objc.get_known_class("UITextField", &mut env.mem);
    let mut button = nil;
    let mut input = nil;
    for index in 0..count {
        let control: id = msg![env;controls objectAtIndex:index];
        let is_button: bool = msg![env;control isKindOfClass:button_class];
        let is_input: bool = msg![env;control isKindOfClass:input_class];
        if is_button {
            button = control;
        }
        if is_input {
            input = control;
        }
    }
    assert_ne!(button, nil);
    assert_ne!(input, nil);
    () = msg![env;button sendActionsForControlEvents:(1u32<<6)];
    let text = ns_string::get_static_str(env, "中文 ABC");
    () = msg![env;input setText:text];
    () = msg![env;input sendActionsForControlEvents:(1u32<<17)];
    let active_script = env
        .objc
        .borrow::<Controller>(controller)
        .script
        .clone()
        .unwrap();
    active_script.evaluate(env,"if(doc.getElementById('button').textContent!=='Pressed')throw new Error('button event lost');if(doc.getElementById('name').getAttribute('value')!=='中文 ABC')throw new Error('Unicode input lost');".as_bytes(),"oldnewios://document-input-result",false).unwrap();
    document_view::update(env, controller);
    // A failed reload must not keep pumping the previous successful document.
    env.fs
        .write(&manifest[..], br#"{"main":"../outside.js"}"#)
        .unwrap();
    () = msg![env;controller loadApplicationWithOptions:nil];
    let state = env.objc.borrow::<Controller>(controller);
    assert!(!state.view.loaded);
    assert_eq!(state.view.root_controller, nil);
    assert!(state.script.is_none());
    assert!(!env
        .framework_state
        .private_media
        .controllers
        .contains(&controller));
    () = msg![env;controller setDelegate:nil];
    release(env, controller);
    release(env, delegate);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-APPLICATION-SCRIPT-TEST] native iOS27 XML DOM/events/CSS/navigation, JavaScript lifecycle/errors, real manifest reads, UIKit document controls and Unicode input event transport passed; original Music and physical keyboard remain separate");
}
