/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UIApplication's process-local service. This is not FBSSystemService, and
//! does not gain permission to control other applications or the system UI.
use super::*;
use super::native_scene::{self,Session};
use crate::{mem::MutPtr,objc::oldnewios_layout::{GuestIvar,GuestLayout}};
use std::rc::Rc;

pub(super) const LAYOUT:GuestLayout=GuestLayout{size:12,ivars:&[
    GuestIvar{name:"_delegateQueue",encoding:"@\"NSObject<OS_dispatch_queue>\"",offset:4,size:4,alignment:2},
    GuestIvar{name:"_delegate",encoding:"@\"<FBSUIApplicationSystemServiceDelegate>\"",offset:8,size:4,alignment:2},
]};
#[derive(Default)]
struct Service {session:Option<Rc<Session>>}
impl HostObject for Service {}
fn ivar(this:id,offset:u32)->MutPtr<id>{(this.cast::<u8>()+offset).cast()}
fn initialize(env:&mut Environment,this:id,queue:id)->id {
    let Some(session)=native_scene::open(env) else{
        log!("[ORIGINAL-UI] FrontBoard init failed: no actual iOS27 host window/scene");
        release(env,this);return nil;
    };
    // The original owns the dispatch queue and assigns (does not retain or
    // weak-store) its delegate. Store these in actual ARM32 instance fields.
    retain(env,queue);
    let old=env.mem.read(ivar(this,4));env.mem.write(ivar(this,4),queue);release(env,old);
    env.objc.require_host_object_mut::<Service>(this).session=Some(session);
    this
}
fn session(env:&Environment,this:id)->Rc<Session>{
    env.objc.require_host_object::<Service>(this).session.as_ref().expect("Uninitialized FrontBoard service").clone()
}
fn snapshot(env:&mut Environment,this:id)->native_scene::Snapshot{
    let session=session(env,this);
    native_scene::snapshot(env,&session).expect("FrontBoard host scene is unavailable")
}
pub(super) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation FBSUIApplicationSystemService: NSObject
@guest_layout LAYOUT;
+ (id)allocWithZone:(NSZonePtr)_zone {
    env.objc.alloc_object(this,Box::<Service>::default(),&mut env.mem)
}
- (id)init {let queue=main_queue(env);initialize(env,this,queue.cast())}
- (id)initWithQueue:(id)queue {initialize(env,this,queue)}
- (id)delegate {env.mem.read(ivar(this,8))}
- (())setDelegate:(id)delegate {env.mem.write(ivar(this,8),delegate);}
- (i32)activeInterfaceOrientation {snapshot(env,this).interface_orientation}
- (f64)backgroundTimeRemaining {snapshot(env,this).background_remaining}
- (f32)currentBacklightLevel {snapshot(env,this).brightness}
- (())setCurrentBacklightLevel:(f32)level {
    let session=session(env,this);
    if !native_scene::set_backlight(env,&session,level){
        log!("[ORIGINAL-UI] FrontBoard backlight request rejected: {}",level);
    }
}
- (())dealloc {
    let queue=env.mem.read(ivar(this,4));env.mem.write(ivar(this,4),nil);release(env,queue);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
// Badge server, scheduled system wake, suspension, workspace and scene-client
// protocols still need separate transports. Do not silently report success.
