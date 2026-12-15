/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
use super::*;
fn owner(env: &mut Environment, layer: id) -> id {
    // Original UIView instances have real UIKit ivars, not UIViewHostObject.
    // CALayer must call their original layoutSublayersOfLayer: delegate.
    if crate::frameworks::original_ui::enabled(env) { return nil; }
    let delegate = env.objc.borrow::<CALayerHostObject>(layer).delegate;
    if delegate == nil {
        return nil;
    }
    let class = env.objc.get_known_class("UIView", &mut env.mem);
    let isa = ObjC::read_isa(delegate, &env.mem);
    if env.objc.class_is_subclass_of(isa, class) {
        delegate
    } else {
        nil
    }
}
pub(super) fn needs(env: &mut Environment, layer: id) -> bool {
    let view = owner(env, layer);
    env.objc.borrow::<CALayerHostObject>(layer).needs_layout
        || (view != nil && crate::frameworks::uikit::ui_view::oldnewios_layout::needs(env, view))
}
pub(super) fn invalidate(env: &mut Environment, layer: id) {
    let view = owner(env, layer);
    if view != nil {
        crate::frameworks::uikit::ui_view::oldnewios_layout::invalidate(env, view);
    } else {
        env.objc.borrow_mut::<CALayerHostObject>(layer).needs_layout = true;
    }
}
pub(super) fn layout(env: &mut Environment, layer: id) {
    if !needs(env, layer) || env.objc.borrow::<CALayerHostObject>(layer).layout_active {
        return;
    }
    retain(env, layer);
    let view = owner(env, layer);
    let h = env.objc.borrow_mut::<CALayerHostObject>(layer);
    h.layout_active = true;
    h.needs_layout = false;
    if view != nil {
        () = msg![env;view layoutIfNeeded];
    } else {
        () = msg![env;layer layoutSublayers];
    }
    env.objc
        .borrow_mut::<CALayerHostObject>(layer)
        .layout_active = false;
    release(env, layer);
}
