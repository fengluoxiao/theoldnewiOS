/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! StoreKitUI application options. Defaults, mutability and ARM32 signatures
//! follow the original 13F69 interface; this does not implement application UI.
use crate::objc::{
    id, msg, msg_class, nil, objc_classes, retain, ClassExports, HostObject, NSZonePtr,
};
use crate::Environment;

#[derive(Clone, Copy)]
struct Options {
    requires_local_bootstrap: bool,
    supports_reload: bool,
    tab_style: i32,
}
impl Default for Options {
    fn default() -> Self {
        Self {
            requires_local_bootstrap: false,
            supports_reload: true,
            tab_style: 0,
        }
    }
}
impl HostObject for Options {}

fn copy_options(env: &mut Environment, source: id, mutable: bool) -> id {
    let values = *env.objc.borrow::<Options>(source);
    let copy: id = if mutable {
        msg_class![env; SKUIMutableApplicationControllerOptions new]
    } else {
        msg_class![env; SKUIApplicationControllerOptions new]
    };
    *env.objc.borrow_mut::<Options>(copy) = values;
    copy
}
pub(super) const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation SKUIApplicationControllerOptions: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this, Box::<Options>::default(), &mut env.mem)
    }
    - (bool)requiresLocalBootstrapScript { env.objc.borrow::<Options>(this).requires_local_bootstrap }
    - (bool)supportsFullApplicationReload { env.objc.borrow::<Options>(this).supports_reload }
    - (i32)tabBarControllerStyle { env.objc.borrow::<Options>(this).tab_style }
    - (id)copyWithZone:(NSZonePtr)_zone { retain(env, this) }
    - (id)mutableCopyWithZone:(NSZonePtr)_zone { copy_options(env, this, true) }
    - (u32)hash {
        let value = env.objc.borrow::<Options>(this);
        (value.tab_style as u32).wrapping_mul(100).wrapping_add(
            u32::from(value.requires_local_bootstrap) | if value.supports_reload { 10 } else { 0 })
    }
    - (bool)isEqual:(id)other {
        if this == other { return true; }
        if other == nil { return false; }
        let base = env.objc.get_known_class("SKUIApplicationControllerOptions", &mut env.mem);
        let same_kind: bool = msg![env; other isKindOfClass:base];
        if !same_kind { return false; }
        let a = env.objc.borrow::<Options>(this);
        let b = env.objc.borrow::<Options>(other);
        a.requires_local_bootstrap == b.requires_local_bootstrap && a.supports_reload == b.supports_reload && a.tab_style == b.tab_style
    }
    @end
    @implementation SKUIMutableApplicationControllerOptions: SKUIApplicationControllerOptions
    - (())setRequiresLocalBootstrapScript:(bool)value { env.objc.borrow_mut::<Options>(this).requires_local_bootstrap = value; }
    - (())setSupportsFullApplicationReload:(bool)value { env.objc.borrow_mut::<Options>(this).supports_reload = value; }
    - (())setTabBarControllerStyle:(i32)value { env.objc.borrow_mut::<Options>(this).tab_style = value; }
    - (id)copyWithZone:(NSZonePtr)_zone { copy_options(env, this, false) }
    @end
};
