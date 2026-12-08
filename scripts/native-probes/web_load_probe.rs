//! CI-only UIWebView callback ordering, replacement, cancellation and lifetime.
use crate::{Environment, objc::{id, nil, msg, msg_class, objc_classes, release, retain, ClassExports}};
use crate::frameworks::{core_graphics::{CGRect,CGPoint,CGSize},foundation::ns_string};
use std::sync::atomic::{AtomicBool,AtomicI32,AtomicU32,Ordering::SeqCst};
static START:AtomicU32=AtomicU32::new(0);
static FINISH:AtomicU32=AtomicU32::new(0);
static FAIL:AtomicU32=AtomicU32::new(0);
static CODE:AtomicI32=AtomicI32::new(0);
static CANCEL_ON_START:AtomicBool=AtomicBool::new(false);
pub const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation OldNewIOSCIWebDelegate: NSObject
- (())webViewDidStartLoad:(id)view {
    START.fetch_add(1,SeqCst);
    if CANCEL_ON_START.swap(false,SeqCst) { ()=msg![env; view stopLoading]; }
}
- (())webViewDidFinishLoad:(id)_view { FINISH.fetch_add(1,SeqCst); }
- (())webView:(id)_view didFailLoadWithError:(id)error {
    assert!(error!=nil);
    let code:i32=msg![env; error code];
    let domain:id=msg![env; error domain];
    assert_eq!(&*ns_string::to_rust_string(env,domain),"NSURLErrorDomain");
    CODE.store(code,SeqCst);FAIL.fetch_add(1,SeqCst);
}
@end
};
fn pending(env:&Environment,view:id)->id {
    crate::frameworks::uikit::ui_view::ui_web_view::ci_pending_timer(env,view)
}
pub fn run(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    for counter in [&START,&FINISH,&FAIL] {counter.store(0,SeqCst);}
    let pool:id=msg_class![env; NSAutoreleasePool new];
    let delegate:id=msg_class![env; OldNewIOSCIWebDelegate new];
    let view:id=msg_class![env; UIWebView alloc];
    let frame=CGRect{origin:CGPoint{x:0.0,y:0.0},size:CGSize{width:320.0,height:480.0}};
    let view:id=msg![env; view initWithFrame:frame];
    ()=msg![env; view setDelegate:delegate];
    let string=ns_string::from_rust_string(env,"https://example.invalid/".into());
    let url:id=msg_class![env; NSURL URLWithString:string];
    let request:id=msg_class![env; NSURLRequest requestWithURL:url];
    assert!(!env.options.network_access);
    ()=msg![env; view loadRequest:request];
    assert_eq!(START.load(SeqCst),0);assert_eq!(FAIL.load(SeqCst),0);
    let loading:bool=msg![env; view isLoading];assert!(loading);
    let old=pending(env,view);let old=retain(env,old);
    ()=msg![env; view loadRequest:request];
    let valid:bool=msg![env; old isValid];assert!(!valid);
    ()=msg![env; old fire];
    assert_eq!(START.load(SeqCst),0);release(env,old);
    let timer=pending(env,view);assert!(timer!=nil);
    ()=msg![env; timer fire];
    assert_eq!(START.load(SeqCst),1);assert_eq!(FAIL.load(SeqCst),1);
    assert_eq!(CODE.load(SeqCst),-1009);assert_eq!(FINISH.load(SeqCst),0);
    let loading:bool=msg![env; view isLoading];assert!(!loading);
    eprintln!("[CI-WEB-TEST] asynchronous offline failure, NSError and replaced-navigation suppression passed");
    ()=msg![env; view loadRequest:request];
    ()=msg![env; view stopLoading];
    let timer=pending(env,view);()=msg![env; timer fire];
    assert_eq!(START.load(SeqCst),1);assert_eq!(FAIL.load(SeqCst),2);
    assert_eq!(CODE.load(SeqCst),-999);
    CANCEL_ON_START.store(true,SeqCst);
    ()=msg![env; view loadRequest:request];
    let timer=pending(env,view);()=msg![env; timer fire];
    assert_eq!(START.load(SeqCst),2);assert_eq!(FAIL.load(SeqCst),2);
    let timer=pending(env,view);assert!(timer!=nil);()=msg![env; timer fire];
    assert_eq!(FAIL.load(SeqCst),3);assert_eq!(CODE.load(SeqCst),-999);
    assert_eq!(FINISH.load(SeqCst),0);
    ()=msg![env; view setDelegate:nil];
    for object in [string,view,delegate,pool] {release(env,object);}
    env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-WEB-TEST] cancellation, reentrant delegate and retained-navigation lifetime passed");
}
