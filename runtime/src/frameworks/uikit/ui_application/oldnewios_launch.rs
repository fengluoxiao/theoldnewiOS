/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Application delegate launch callbacks, shared by all guest applications.
use crate::{
    objc::{id, msg, msg_class},
    Environment,
};

pub(crate) fn notify(env: &mut Environment, application: id, delegate: id) -> bool {
    let options: id = msg_class![env; NSDictionary dictionary];
    let mut will_accept = true;
    if env.objc.object_has_method_named(&env.mem, delegate, "application:willFinishLaunchingWithOptions:") {
        will_accept = msg![env; delegate application:application willFinishLaunchingWithOptions:options];
    }
    // A false return reports URL/activity handling. It does not cancel launch
    // or suppress the later callback, window creation or activation.
    let did_accept = if env.objc.object_has_method_named(&env.mem, delegate, "application:didFinishLaunchingWithOptions:") {
        msg![env; delegate application:application didFinishLaunchingWithOptions:options]
    } else {
        if env.objc.object_has_method_named(&env.mem, delegate, "applicationDidFinishLaunching:") {
            () = msg![env; delegate applicationDidFinishLaunching:application];
        }
        true
    };
    will_accept && did_accept
}
