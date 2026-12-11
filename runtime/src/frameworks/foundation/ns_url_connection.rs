/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! OLDNEWIOS_NATIVE_URL_CONNECTION: real transport with guest queue ownership.
use super::native_http;
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstVoidPtr, MutPtr, MutVoidPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};

#[derive(Default)]
pub(super) struct Connection {
    request: id,
    delegate: id,
    queue: id,
    started: bool,
    pub(super) cancelled: bool,
}
impl HostObject for Connection {}
#[derive(Default)]
struct Completion {
    request: id,
    block: ConstVoidPtr,
}
impl HostObject for Completion {}
fn cancelled(env: &Environment, this: id) -> bool {
    env.objc.borrow::<Connection>(this).cancelled
}
fn supports(env: &mut Environment, object: id, selector: &str) -> bool {
    object != nil && env.objc.object_has_method_named(&env.mem, object, selector)
}
fn enqueue(env: &mut Environment, target: id, queue: id, selector: &str) {
    let selector = env
        .objc
        .register_host_selector(selector.into(), &mut env.mem);
    if queue == nil {
        () = msg![env;target performSelector:selector withObject:nil afterDelay:0.0f64];
    } else {
        let operation: id = msg_class![env;NSInvocationOperation alloc];
        let operation: id = msg![env;operation initWithTarget:target selector:selector object:nil];
        () = msg![env;queue addOperation:operation];
        release(env, operation);
    }
}
fn deliver(env: &mut Environment, this: id) {
    if cancelled(env, this) {
        return;
    }
    let host = env.objc.borrow::<Connection>(this);
    let (request, delegate) = (host.request, host.delegate);
    let (response, data, error) = native_http::perform(env, request, this);
    if cancelled(env, this) {
        return;
    }
    if error != nil {
        if supports(env, delegate, "connection:didFailWithError:") {
            () = msg![env;delegate connection:this didFailWithError:error];
        }
        return;
    }
    if supports(env, delegate, "connection:didReceiveResponse:") {
        () = msg![env;delegate connection:this didReceiveResponse:response];
    }
    if cancelled(env, this) {
        return;
    }
    if data != nil && supports(env, delegate, "connection:didReceiveData:") {
        () = msg![env;delegate connection:this didReceiveData:data];
    }
    if cancelled(env, this) {
        return;
    }
    if supports(env, delegate, "connectionDidFinishLoading:") {
        () = msg![env;delegate connectionDidFinishLoading:this];
    }
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSURLConnection:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Connection>::default(),&mut env.mem)}
+ (bool)canHandleRequest:(id)request {
    let url:id=msg![env;request URL];let scheme:id=msg![env;url scheme];
    if scheme==nil {return false;}
    let scheme=super::ns_string::to_rust_string(env,scheme);
    scheme.eq_ignore_ascii_case("http") || scheme.eq_ignore_ascii_case("https")
}
+ (id)connectionWithRequest:(id)request delegate:(id)delegate {
    let value:id=msg![env;this alloc];
    let value:id=msg![env;value initWithRequest:request delegate:delegate];autorelease(env,value)
}
+ (id)sendSynchronousRequest:(id)request returningResponse:(MutPtr<id>)out_response error:(MutPtr<id>)out_error {
    let (response,data,error)=native_http::perform(env,request,nil);
    if !out_response.is_null() {env.mem.write(out_response,response);}
    if !out_error.is_null() {env.mem.write(out_error,error);}
    data
}
+ (())sendAsynchronousRequest:(id)request queue:(id)queue completionHandler:(MutVoidPtr)handler {
    if handler.is_null() {return;}
    let block=crate::libc::blocks::copy(env,handler.cast_const());
    let request:id=msg![env;request copy];
    let class=env.objc.get_known_class("_OldNewiOSURLCompletion",&mut env.mem);
    let target=env.objc.alloc_object(class,Box::new(Completion{request,block}),&mut env.mem);
    let destination=if queue==nil {msg_class![env;NSOperationQueue new]}else{queue};
    enqueue(env,target,destination,"deliver:");
    release(env,target);if queue==nil {release(env,destination);}
}
- (id)initWithRequest:(id)request delegate:(id)delegate {
    msg![env;this initWithRequest:request delegate:delegate startImmediately:true]
}
- (id)initWithRequest:(id)request delegate:(id)delegate startImmediately:(bool)start {
    if request==nil {release(env,this);return nil;}
    let request:id=msg![env;request copy];retain(env,delegate);
    let h=env.objc.borrow_mut::<Connection>(this);
    let old=(h.request,h.delegate);h.request=request;h.delegate=delegate;h.cancelled=false;
    release(env,old.0);release(env,old.1);
    if start {()=msg![env;this start];}this
}
- (id)originalRequest {env.objc.borrow::<Connection>(this).request}
- (id)currentRequest {env.objc.borrow::<Connection>(this).request}
- (id)delegateQueue {env.objc.borrow::<Connection>(this).queue}
- (())setDelegateQueue:(id)queue {
    retain(env,queue);let old=std::mem::replace(&mut env.objc.borrow_mut::<Connection>(this).queue,queue);release(env,old);
}
- (())start {
    let h=env.objc.borrow_mut::<Connection>(this);
    if h.started || h.cancelled {return;}h.started=true;let queue=h.queue;
    enqueue(env,this,queue,"_oldnewios_deliver");
}
- (())_oldnewios_deliver {deliver(env,this)}
- (())cancel {env.objc.borrow_mut::<Connection>(this).cancelled=true;}
- (())dealloc {
    let h=env.objc.borrow::<Connection>(this);let (request,delegate,queue)=(h.request,h.delegate,h.queue);
    release(env,request);release(env,delegate);release(env,queue);env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation _OldNewiOSURLCompletion:NSObject
- (())deliver:(id)_argument {
    let h=env.objc.borrow::<Completion>(this);let (request,block)=(h.request,h.block);
    let (response,data,error)=native_http::perform(env,request,nil);
    let address:u32=env.mem.read(block.cast::<u32>()+3);
    if address!=0 {let _:()=GuestFunction::from_addr_with_thumb_bit(address).call_from_host(env,(block,response,data,error));}
}
- (())dealloc {
    let h=env.objc.borrow::<Completion>(this);let (request,block)=(h.request,h.block);
    release(env,request);crate::libc::blocks::release_block(env,block);env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
