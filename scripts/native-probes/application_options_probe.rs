// Native-host guest API contract check. Default/hash ABI source is the exact
// original ARMv7 cache; this does not claim native iOS27 private-class parity.
pub(crate) fn ci_verify_options(env:&mut Environment) {
    use crate::objc::release;
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let pool:id=msg_class![env;NSAutoreleasePool new];
    let options:id=msg_class![env;SKUIMutableApplicationControllerOptions new];
    let local:bool=msg![env;options requiresLocalBootstrapScript];
    let reload:bool=msg![env;options supportsFullApplicationReload];
    let style:i32=msg![env;options tabBarControllerStyle];
    assert_eq!((local,reload,style),(false,true,0));
    let hash:u32=msg![env;options hash];assert_eq!(hash,10);
    ()=msg![env;options setRequiresLocalBootstrapScript:true];
    ()=msg![env;options setSupportsFullApplicationReload:false];
    ()=msg![env;options setTabBarControllerStyle:2i32];
    let snapshot:id=msg![env;options copy];assert_ne!(snapshot,options);
    let equal:bool=msg![env;options isEqual:snapshot];assert!(equal);
    let hash:u32=msg![env;snapshot hash];assert_eq!(hash,201);
    ()=msg![env;options setTabBarControllerStyle:3i32];
    let style:i32=msg![env;snapshot tabBarControllerStyle];assert_eq!(style,2);
    let equal:bool=msg![env;options isEqual:snapshot];assert!(!equal);
    let immutable_copy:id=msg![env;snapshot copy];assert_eq!(immutable_copy,snapshot);
    let mutable:id=msg![env;snapshot mutableCopy];assert_ne!(mutable,snapshot);
    let mutable_class=env.objc.get_known_class("SKUIMutableApplicationControllerOptions",&mut env.mem);
    let is_mutable:bool=msg![env;mutable isKindOfClass:mutable_class];assert!(is_mutable);
    ()=msg![env;mutable setRequiresLocalBootstrapScript:false];
    let source_local:bool=msg![env;snapshot requiresLocalBootstrapScript];assert!(source_local);
    let equal:bool=msg![env;snapshot isEqual:nil];assert!(!equal);
    release(env,mutable);release(env,immutable_copy);release(env,snapshot);release(env,options);
    ()=msg![env;pool drain];env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-STOREKIT-OPTIONS-TEST] original ARM32 defaults/BOOL/int/hash contract, immutable copy and independent mutable copies passed on native iOS27 host; application controller/script/UI remain unimplemented");
}
