/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! OS_OBJECT_USE_OBJC facades. Public queue/semaphore handles are real guest
//! objects; scheduler keys stay private and are never treated as NSObject*.
use super::*;
use crate::objc::{id, msg, nil, objc_classes, ClassExports, HostObject};
use std::collections::HashSet;

#[derive(Clone, Copy)]
enum Kind { Queue(u32), Semaphore(u32), Attribute(bool) }
struct Object { kind: Kind, label: ConstVoidPtr, context:MutVoidPtr, finalizer:GuestFunction }
impl HostObject for Object {}
#[derive(Default)]
pub(super) struct Objects {
    queues: HashMap<u32,id>,
    attributes: HashMap<bool,id>,
    targets: HashMap<u32,u32>,
    target_faces: HashMap<u32,MutVoidPtr>,
    specific_destructors: HashMap<(u32,u32),GuestFunction>,
}
fn object(env: &Environment, value: MutVoidPtr) -> Option<&Object> {
    env.objc.get_host_object(value.cast())?.as_any().downcast_ref::<Object>()
}
pub(crate) fn queue_key(env: &Environment, value: MutVoidPtr) -> MutVoidPtr {
    match object(env,value).map(|o|o.kind) {
        Some(Kind::Queue(key)) => MutVoidPtr::from_bits(key),
        Some(_) => panic!("A non-queue dispatch object was used as a queue"),
        // Internal code can pass its private key without constructing a face.
        None => value,
    }
}
pub(super) fn semaphore_key(env: &Environment, value: MutVoidPtr) -> MutVoidPtr {
    match object(env,value).map(|o|o.kind) {
        Some(Kind::Semaphore(key)) => MutVoidPtr::from_bits(key),
        Some(_) => panic!("A non-semaphore dispatch object was used as a semaphore"),
        None => value,
    }
}
pub(super) fn queue_face(env: &mut Environment, key: MutVoidPtr) -> MutVoidPtr {
    let key=queue_key(env,key).to_bits();
    assert!(key!=0,"A dispatch queue must not be NULL");
    if let Some(&value)=env.libc_state.dispatch.objects.queues.get(&key) { return value.cast(); }
    let name=match key {
        MAIN_QUEUE_PTR=>"com.apple.main-thread".into(),
        GLOBAL_QUEUE_PTR=>"com.apple.root.default-qos".into(),
        _=>env.libc_state.dispatch.named_queues.get(&key)
            .cloned().expect("Unknown dispatch queue scheduler key"),
    };
    let label=env.mem.alloc_and_write_cstr(name.as_bytes()).cast_const().cast();
    let class=env.objc.get_known_class("OS_dispatch_queue",&mut env.mem);
    let value=env.objc.alloc_object(class,Box::new(Object{kind:Kind::Queue(key),label,
        context:MutVoidPtr::null(),finalizer:GuestFunction::null_ptr()}),&mut env.mem);
    // Root queues are immortal. For a named queue this is a weak identity
    // index; its +1 belongs to Create, pending jobs or a targeting queue.
    env.libc_state.dispatch.objects.queues.insert(key,value);
    value.cast()
}
pub(super) fn created_queue(env: &mut Environment, key: MutVoidPtr) -> MutVoidPtr {
    queue_face(env,key)
}
pub(super) fn retained_queue(env:&mut Environment,key:MutVoidPtr)->MutVoidPtr{
    let face=queue_face(env,key);retain_dispatch(env,face);face
}
pub(super) fn semaphore_face(env: &mut Environment, key: MutVoidPtr) -> MutVoidPtr {
    if key.is_null(){return key;}
    let class=env.objc.get_known_class("OS_dispatch_semaphore",&mut env.mem);
    env.objc.alloc_object(class,Box::new(Object{kind:Kind::Semaphore(key.to_bits()),label:ConstVoidPtr::null(),
        context:MutVoidPtr::null(),finalizer:GuestFunction::null_ptr()}),&mut env.mem).cast()
}
fn attribute_face(env: &mut Environment, concurrent: bool) -> MutVoidPtr {
    if let Some(&value)=env.libc_state.dispatch.objects.attributes.get(&concurrent){return value.cast();}
    let class=env.objc.get_known_class("OS_dispatch_queue_attr",&mut env.mem);
    let value=env.objc.alloc_object(class,Box::new(Object{kind:Kind::Attribute(concurrent),label:ConstVoidPtr::null(),
        context:MutVoidPtr::null(),finalizer:GuestFunction::null_ptr()}),&mut env.mem);
    env.libc_state.dispatch.objects.attributes.insert(concurrent,value);value.cast()
}
pub(super) fn concurrent_attribute(env: &Environment, attr: i32) -> bool {
    if attr==0{return false;}
    if attr==DISPATCH_QUEUE_CONCURRENT{return true;}
    match object(env,MutVoidPtr::from_bits(attr as u32)).map(|o|o.kind) {
        Some(Kind::Attribute(concurrent))=>concurrent,
        _=>panic!("Invalid dispatch queue attributes"),
    }
}
pub(super) fn qos_attribute(env: &mut Environment, attr: MutVoidPtr, qos: u32) -> MutVoidPtr {
    if attr.is_null()&&qos==0{return attr;}
    let concurrent=concurrent_attribute(env,attr.to_bits() as i32);
    // QoS remains a scheduling hint. Preserve the functional serial/concurrent
    // distinction instead of turning every non-NULL attribute into concurrent.
    attribute_face(env,concurrent)
}
pub(super) fn label(env: &mut Environment, queue: MutVoidPtr) -> ConstVoidPtr {
    let queue=if queue.is_null(){super::dispatch_get_current_queue(env)}else{queue};
    let face=queue_face(env,queue);
    object(env,face).unwrap().label
}
pub(super) fn retain_dispatch(env: &mut Environment, value: MutVoidPtr) {
    let kind=object(env,value).map(|o|o.kind);
    match kind {
        Some(Kind::Queue(MAIN_QUEUE_PTR|GLOBAL_QUEUE_PTR)|Kind::Attribute(_))=>{},
        Some(Kind::Semaphore(key))=>{
            super::oldnewios_semaphore::retain(env,MutVoidPtr::from_bits(key));
            env.objc.increment_refcount(value.cast());
        },
        Some(Kind::Queue(_))=>env.objc.increment_refcount(value.cast()),
        None=>super::oldnewios_semaphore::retain(env,value),
    }
}
pub(super) fn release_dispatch(env: &mut Environment, value: MutVoidPtr) {
    let kind=object(env,value).map(|o|o.kind);
    match kind {
        Some(Kind::Queue(MAIN_QUEUE_PTR|GLOBAL_QUEUE_PTR)|Kind::Attribute(_))=>return,
        Some(Kind::Semaphore(key))=>super::oldnewios_semaphore::release(env,MutVoidPtr::from_bits(key)),
        Some(Kind::Queue(_))=>{},
        None=>{super::oldnewios_semaphore::release(env,value);return;},
    }
    if env.objc.decrement_refcount(value.cast()) {
        let mut destructors=Vec::new();
        let (target,worker)=if let Some(Kind::Queue(key))=kind {
            let state=&mut env.libc_state.dispatch;
            state.objects.queues.remove(&key);state.objects.targets.remove(&key);
            state.named_queues.remove(&key);state.concurrent_queues.remove(&key);
            for (&(queue,specific),&context) in &state.queue_specifics {
                if queue==key {
                    if let Some(&function)=state.objects.specific_destructors.get(&(queue,specific)) {
                        destructors.push((function,MutVoidPtr::from_bits(context)));
                    }
                }
            }
            state.queue_specifics.retain(|(queue,_),_|*queue!=key);
            state.objects.specific_destructors.retain(|(queue,_),_|*queue!=key);
            (state.objects.target_faces.remove(&key),state.worker_queues.remove(&key))
        }else{(None,None)};
        let object=object(env,value).unwrap();
        let (label,context,finalizer)=(object.label,object.context,object.finalizer);
        if !context.is_null()&&finalizer!=GuestFunction::null_ptr(){destructors.push((finalizer,context));}
        if !label.is_null(){env.mem.free(label.cast_mut());}
        env.objc.dealloc_object(value.cast(),&mut env.mem);
        if let Some(worker)=worker{crate::objc::release(env,worker);}
        // Destructors/finalizers run asynchronously after all submitted work.
        // Schedule before dropping the target lease, which may be its last +1.
        let destination=target.unwrap_or(MutVoidPtr::from_bits(GLOBAL_QUEUE_PTR));
        for (function,context) in destructors {
            super::oldnewios_main::function_on(env,destination,context,function,false);
        }
        if let Some(target)=target{release_dispatch(env,target);}
    }
}
fn mutable_object(env:&mut Environment,value:MutVoidPtr)->&mut Object {
    env.objc.require_host_object_mut::<Object>(value.cast())
}
pub(super) fn set_context(env:&mut Environment,value:MutVoidPtr,context:MutVoidPtr){
    mutable_object(env,value).context=context;
}
pub(super) fn context(env:&Environment,value:MutVoidPtr)->MutVoidPtr {
    object(env,value).expect("Invalid dispatch object").context
}
pub(super) fn set_finalizer(env:&mut Environment,value:MutVoidPtr,function:GuestFunction){
    mutable_object(env,value).finalizer=function;
}
pub(super) fn set_specific(env:&mut Environment,queue:MutVoidPtr,key:ConstVoidPtr,
    context:MutVoidPtr,destructor:GuestFunction) {
    assert!(!key.is_null(),"Dispatch specific key must not be NULL");
    let key=(queue_key(env,queue).to_bits(),key.to_bits());
    let state=&mut env.libc_state.dispatch;
    let previous=state.queue_specifics.remove(&key);
    let previous_destructor=state.objects.specific_destructors.remove(&key);
    if !context.is_null(){
        state.queue_specifics.insert(key,context.to_bits());
        if destructor!=GuestFunction::null_ptr(){state.objects.specific_destructors.insert(key,destructor);}
    }
    if let (Some(context),Some(function))=(previous,previous_destructor){
        super::oldnewios_main::function_on(env,MutVoidPtr::from_bits(GLOBAL_QUEUE_PTR),
            MutVoidPtr::from_bits(context),function,false);
    }
}

pub(super) struct Domain {pub main:bool,pub concurrent:bool,pub key:u32}
pub(super) fn domain(env: &Environment, queue: MutVoidPtr) -> Domain {
    let mut key=queue_key(env,queue).to_bits();
    assert_ne!(key,0,"A dispatch queue must not be NULL");
    let mut serial=None;let mut visited=HashSet::new();
    loop {
        assert!(visited.insert(key),"Dispatch target queue cycle");
        if key==MAIN_QUEUE_PTR{return Domain{main:true,concurrent:false,key};}
        if key!=GLOBAL_QUEUE_PTR&&!env.libc_state.dispatch.concurrent_queues.contains(&key){serial=Some(key);}
        match env.libc_state.dispatch.objects.targets.get(&key){Some(&target)=>key=target,None=>break}
    }
    Domain{main:false,concurrent:serial.is_none(),key:serial.unwrap_or(key)}
}
pub(crate) fn is_on_queue(env:&Environment,actual:MutVoidPtr,expected:MutVoidPtr)->bool {
    let mut actual=queue_key(env,actual).to_bits();let expected=queue_key(env,expected).to_bits();
    let mut visited=HashSet::new();
    while visited.insert(actual) {
        if actual==expected{return true;}
        match env.libc_state.dispatch.objects.targets.get(&actual){Some(&next)=>actual=next,None=>break}
    }
    false
}
pub(super) fn set_target(env: &mut Environment, value: MutVoidPtr, target: MutVoidPtr) {
    let key=queue_key(env,value).to_bits();
    assert!(key!=0&&key!=MAIN_QUEUE_PTR&&key!=GLOBAL_QUEUE_PTR,"Cannot retarget a root dispatch queue");
    let target=if target.is_null(){GLOBAL_QUEUE_PTR}else{queue_key(env,target).to_bits()};
    let previous=env.libc_state.dispatch.objects.targets.insert(key,target);
    let mut current=key;let mut visited=HashSet::new();
    while let Some(&next)=env.libc_state.dispatch.objects.targets.get(&current) {
        if !visited.insert(current) {
            if let Some(previous)=previous{env.libc_state.dispatch.objects.targets.insert(key,previous);}
            else{env.libc_state.dispatch.objects.targets.remove(&key);}
            panic!("Dispatch target queue cycle");
        }
        current=next;
    }
    let lease=retained_queue(env,MutVoidPtr::from_bits(target));
    let old=env.libc_state.dispatch.objects.target_faces.insert(key,lease);
    if let Some(old)=old{release_dispatch(env,old);}
}
pub(super) fn specific(env: &mut Environment, queue: MutVoidPtr, key: ConstVoidPtr) -> MutVoidPtr {
    let mut queue=queue_key(env,queue).to_bits();let mut visited=HashSet::new();
    while visited.insert(queue) {
        if let Some(&value)=env.libc_state.dispatch.queue_specifics.get(&(queue,key.to_bits())){return MutVoidPtr::from_bits(value);}
        match env.libc_state.dispatch.objects.targets.get(&queue){Some(&target)=>queue=target,None=>break}
    }
    MutVoidPtr::null()
}

pub(crate) const CONSTANTS: ConstantExports=&[
    ("__dispatch_queue_attr_concurrent",HostConstant::Custom(|env|attribute_face(env,true).cast_const())),
];
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation OS_dispatch_object: NSObject
- (id)retain {retain_dispatch(env,this.cast());this}
- (())release {release_dispatch(env,this.cast());}
- (u32)retainCount {
    match object(env,this.cast()).unwrap().kind {
        Kind::Queue(MAIN_QUEUE_PTR|GLOBAL_QUEUE_PTR)|Kind::Attribute(_)=>u32::MAX,
        _=>env.objc.get_refcount(this).get(),
    }
}
- (id)description {
    let object=object(env,this.cast()).unwrap();
    let text=match object.kind {
        Kind::Queue(key)=>format!("<dispatch queue {:?} key={:#x}>",this,key),
        Kind::Semaphore(key)=>format!("<dispatch semaphore {:?} backing={:#x}>",this,key),
        Kind::Attribute(concurrent)=>format!("<dispatch queue attributes concurrent={}>",concurrent),
    };
    let text=crate::frameworks::foundation::ns_string::from_rust_string(env,text);
    crate::objc::autorelease(env,text)
}
@end
@implementation OS_dispatch_queue: OS_dispatch_object
@end
@implementation OS_dispatch_semaphore: OS_dispatch_object
@end
@implementation OS_dispatch_queue_attr: OS_dispatch_object
@end
};
