/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Deferred view layout shared by all guest UIKit controls.
use super::UIViewHostObject;
use crate::frameworks::core_graphics::CGRect;
use crate::objc::{id, msg, nil, release, retain, ObjC};
use crate::Environment;

/// Distribute the parent's size delta among the flexible springs/strut.
/// Fixed margins retain their old lengths. Zero-length flexible segments
/// share equally, so a child installed in a zero-sized parent can grow.
fn resize_axis(origin: f32, size: f32, old: f32, new: f32, mask: u32) -> (f32, f32) {
    let delta = new - old;
    if delta == 0.0 || mask & 7 == 0 {
        return (origin, size);
    }
    let lengths = [origin, size, old - origin - size];
    let mut weights = [0.0; 3];
    let mut total = 0.0;
    let mut count = 0;
    for i in 0..3 {
        if mask & (1 << i) != 0 {
            weights[i] = lengths[i].max(0.0);
            total += weights[i];
            count += 1;
        }
    }
    if total == 0.0 {
        for i in 0..3 {
            if mask & (1 << i) != 0 {
                weights[i] = 1.0;
            }
        }
        total = count as f32;
    }
    (
        origin + delta * weights[0] / total,
        (size + delta * weights[1] / total).max(0.0),
    )
}

pub(crate) fn resize_subviews(env: &mut Environment, view: id, old: CGRect, new: CGRect) {
    if old.size == new.size
        || !env
            .objc
            .borrow::<UIViewHostObject>(view)
            .autoresizes_subviews
    {
        return;
    }
    let children = env.objc.borrow::<UIViewHostObject>(view).subviews.clone();
    // A child's setFrame implementation may remove a sibling during resize.
    let mut snapshots = Vec::new();
    for child in children {
        retain(env, child);
        let frame: CGRect = msg![env;child frame];
        let mask = env.objc.borrow::<UIViewHostObject>(child).autoresizing_mask;
        snapshots.push((child, frame, mask));
    }
    for (child, mut frame, mask) in snapshots {
        if env.objc.borrow::<UIViewHostObject>(child).superview == view {
            (frame.origin.x, frame.size.width) = resize_axis(
                frame.origin.x,
                frame.size.width,
                old.size.width,
                new.size.width,
                mask,
            );
            (frame.origin.y, frame.size.height) = resize_axis(
                frame.origin.y,
                frame.size.height,
                old.size.height,
                new.size.height,
                mask >> 3,
            );
            let current: CGRect = msg![env;child frame];
            if current != frame {
                () = msg![env;child setFrame:frame];
            }
        }
        release(env, child);
    }
}

pub(crate) fn invalidate(env: &mut Environment, view: id) {
    env.objc.borrow_mut::<UIViewHostObject>(view).needs_layout = true;
    env.framework_state.uikit.ui_view.layout_pending = true;
}
pub(crate) fn needs(env: &Environment, view: id) -> bool {
    env.objc.borrow::<UIViewHostObject>(view).needs_layout
}

pub(crate) fn display_subtree(env: &mut Environment, view: id) {
    retain(env, view);
    let layer = env.objc.borrow::<UIViewHostObject>(view).layer;
    () = msg![env; layer displayIfNeeded];
    // Drawing guest code can change this subtree. Snapshot after the parent
    // finishes and retain each child until its own draw callback has returned.
    let children = env.objc.borrow::<UIViewHostObject>(view).subviews.clone();
    for &child in &children {
        retain(env, child);
    }
    for child in children {
        () = msg![env; child recursivelyForceDisplayIfNeeded];
        release(env, child);
    }
    release(env, view);
}

pub(crate) fn geometry_changed(env: &mut Environment, view: id) {
    invalidate(env, view);
    let class = ObjC::read_isa(view, &env.mem);
    let base = env.objc.get_known_class("UIView", &mut env.mem);
    let draw_rect = env.objc.lookup_selector("drawRect:").unwrap();
    let draw_layer = env.objc.lookup_selector("drawLayer:inContext:").unwrap();
    if env
        .objc
        .class_overrides_method_of_superclass(class, draw_rect, base)
        || env
            .objc
            .class_overrides_method_of_superclass(class, draw_layer, base)
    {
        () = msg![env; view setNeedsDisplay];
    }
}

pub(crate) fn layout_subtree(env: &mut Environment, view: id) {
    if view == nil {
        return;
    }
    let active = env.objc.borrow::<UIViewHostObject>(view).layout_active;
    if active {
        return;
    }
    // A callback may remove this view or a sibling from its parent. Retain
    // snapshots only for this traversal; do not keep a second owning view tree.
    retain(env, view);
    super::oldnewios_traits::update(env,view);
    let dirty=env.objc.borrow::<UIViewHostObject>(view).needs_layout;
    if dirty {
        {
            let host = env.objc.borrow_mut::<UIViewHostObject>(view);
            host.needs_layout = false;
            host.layout_active = true;
        }
        let controller = env.objc.borrow::<UIViewHostObject>(view).view_controller;
        retain(env, controller);
        if controller != nil {
            () = msg![env; controller viewWillLayoutSubviews];
        }
        () = msg![env; view layoutSubviews];
        // The will/layout callbacks can replace a controller's root view.
        // Only complete this ownership's layout if the association survived.
        if controller != nil
            && env.objc.borrow::<UIViewHostObject>(view).view_controller == controller
        {
            () = msg![env; controller viewDidLayoutSubviews];
        }
        release(env, controller);
        env.objc.borrow_mut::<UIViewHostObject>(view).layout_active = false;
    }
    let children = env.objc.borrow::<UIViewHostObject>(view).subviews.clone();
    for &child in &children {
        retain(env, child);
    }
    for child in children {
        layout_subtree(env, child);
        release(env, child);
    }
    // A previously measured table may become visible without changing its own
    // geometry. Dispatch display lifecycle after the enclosing hierarchy has
    // settled, including when this particular view's layout was already clean.
    let class=env.objc.get_known_class("UITableView",&mut env.mem);
    if env.objc.class_is_subclass_of(ObjC::read_isa(view,&env.mem),class){
        super::ui_table_view::oldnewios_reuse::layout_display(env,view);
    }
    release(env, view);
}

pub(crate) fn flush(env: &mut Environment) {
    if !std::mem::take(&mut env.framework_state.uikit.ui_view.layout_pending) {
        return;
    }
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    for &window in &windows {
        retain(env, window);
    }
    for window in windows {
        let hidden: bool = msg![env; window isHidden];
        if !hidden {
            layout_subtree(env, window);
        }
        release(env, window);
    }
    super::oldnewios_trace::after_layout(env);
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::frameworks::core_graphics::{
        cg_bitmap_context, cg_color_space, cg_context, cg_image,
    };
    use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
    use crate::mem::Ptr;
    use crate::objc::msg_class;

    #[test]
    fn oldnewios_deferred_text_layout_renders_and_resizes_without_manual_callbacks() {
        let mut env = Environment::new_without_app(
            Default::default(),
            crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
        )
        .unwrap();
        let env = &mut env;
        let pool: id = msg_class![env; NSAutoreleasePool new];
        let window: id = msg_class![env; UIWindow alloc];
        let rect = CGRect {
            origin: CGPoint { x: 0.0, y: 0.0 },
            size: CGSize {
                width: 320.0,
                height: 480.0,
            },
        };
        let window: id = msg![env; window initWithFrame:rect];
        () = msg![env; window makeKeyAndVisible];
        let field: id = msg_class![env; UITextField alloc];
        let mut field_rect = CGRect {
            origin: CGPoint { x: 10.0, y: 100.0 },
            size: CGSize {
                width: 160.0,
                height: 30.0,
            },
        };
        let field: id = msg![env; field initWithFrame:field_rect];
        () = msg![env; window addSubview:field];
        crate::frameworks::uikit::ui_view::ui_control::ui_text_field::handle_text(
            env,
            field,
            "Player".into(),
        );
        let children: id = msg![env; field subviews];
        let label: id = msg![env; children objectAtIndex:0u32];
        let before: CGRect = msg![env; label bounds];
        assert_eq!({ before.size.width }, 0.0);
        let references = env.objc.get_refcount(field);
        flush(env);
        let bounds: CGRect = msg![env; label bounds];
        assert_eq!(bounds.size, field_rect.size);
        let space = cg_color_space::CGColorSpaceCreateDeviceRGB(env);
        let context = cg_bitmap_context::CGBitmapContextCreate(
            env,
            Ptr::null(),
            160,
            30,
            8,
            640,
            space,
            cg_image::kCGImageByteOrder32Big | cg_image::kCGImageAlphaPremultipliedLast,
        );
        cg_color_space::CGColorSpaceRelease(env, space);
        let layer: id = msg![env; label layer];
        () = msg![env; label drawLayer:layer inContext:context];
        let image = cg_bitmap_context::CGBitmapContextCreateImage(env, context);
        assert!(
            cg_image::borrow_image(&env.objc, image)
                .pixels()
                .chunks_exact(4)
                .any(|pixel| pixel[3] > 0 && pixel[0] < 128 && pixel[1] < 128 && pixel[2] < 128),
            "committed text must produce visible glyph pixels"
        );
        cg_image::CGImageRelease(env, image);
        cg_context::CGContextRelease(env, context);
        field_rect.size = CGSize {
            width: 240.0,
            height: 36.0,
        };
        () = msg![env; field setFrame:field_rect];
        let unchanged: CGRect = msg![env; label bounds];
        assert_eq!(unchanged.size, bounds.size, "layout must remain deferred");
        flush(env);
        let resized: CGRect = msg![env; label bounds];
        assert_eq!(resized.size, field_rect.size);
        flush(env);
        assert_eq!(
            env.objc.get_refcount(field),
            references,
            "layout snapshots must not retain views"
        );
        release(env, field);
        release(env, window);
        release(env, pool);
    }
}
