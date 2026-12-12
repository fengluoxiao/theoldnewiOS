/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Observe the public host's actual route; guest network denial remains offline.
use crate::{
    objc::{id, msg, msg_class, nil, objc_classes, ClassExports, HostObject, NSZonePtr},
    Environment,
};
#[derive(Default)]
struct Observer {
    flags: u32,
    users: u32,
}
impl HostObject for Observer {}
#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_network_route_flags() -> u32;
}
fn route(env: &mut Environment) -> u32 {
    if !env.options.network_access {
        return 0;
    }
    #[cfg(target_os = "ios")]
    return env.on_parent_stack_in_coroutine(|_, _| unsafe { oldnewios_network_route_flags() });
    #[cfg(not(target_os = "ios"))]
    0
}
fn network_type(flags: u32) -> i32 {
    // The old API uses 1000 for Wi-Fi. Public reachability cannot identify
    // cellular radio technology, so keep that legacy classification unknown.
    if flags & 2 != 0 && flags & 0x40000 == 0 {
        1000
    } else {
        0
    }
}
fn shared(env: &mut Environment) -> id {
    let existing = env
        .framework_state
        .private_media
        .itunes_store
        .network_observer;
    if existing != nil {
        return existing;
    }
    let value: id = msg_class![env;ISNetworkObserver new];
    env.framework_state
        .private_media
        .itunes_store
        .network_observer = value;
    reload(env, value);
    value
}
fn reload(env: &mut Environment, this: id) {
    let flags = route(env);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Observer>(this).flags, flags);
    if old != flags {
        let center: id = msg_class![env;NSNotificationCenter defaultCenter];
        let name = crate::frameworks::foundation::ns_string::get_static_str(
            env,
            "ISNetworkTypeChangedNotification",
        );
        () = msg![env;center postNotificationName:name object:this];
    }
}
pub(super) fn pump(env: &mut Environment) {
    if env.current_thread != 0 {
        return;
    }
    let state = &mut env.framework_state.private_media.itunes_store;
    let observer = state.network_observer;
    if observer == nil
        || state
            .network_poll
            .is_some_and(|t| t.elapsed().as_secs() < 1)
    {
        return;
    }
    state.network_poll = Some(std::time::Instant::now());
    reload(env, observer);
}
pub(super) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation ISNetworkObserver:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Observer>::default(),&mut env.mem)}
+ (id)sharedInstance {shared(env)}
+ (bool)isLikelyToReachRemoteServerWithReachabilityFlags:(u32)flags {flags&2!=0 && flags&4==0}
- (u32)networkReachabilityFlags {env.objc.borrow::<Observer>(this).flags}
- (u32)_currentNetworkReachabilityFlags {route(env)}
- (i32)networkType {network_type(env.objc.borrow::<Observer>(this).flags)}
- (bool)isWiFiEnabled {let flags=env.objc.borrow::<Observer>(this).flags;flags&2!=0 && flags&0x40000==0}
- (())reloadNetworkType {reload(env,this);}
- (())beginUsingNetwork {let h=env.objc.borrow_mut::<Observer>(this);h.users=h.users.saturating_add(1);}
- (())endUsingNetwork {let h=env.objc.borrow_mut::<Observer>(this);h.users=h.users.saturating_sub(1);}
- (bool)isUsingNetwork {env.objc.borrow::<Observer>(this).users!=0}
@end
};
