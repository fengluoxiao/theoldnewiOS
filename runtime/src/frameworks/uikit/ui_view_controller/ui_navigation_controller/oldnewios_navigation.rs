/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Navigation bars belong to their controller's real view hierarchy.
use super::*;
use crate::frameworks::core_graphics::{CGPoint, CGSize};
use crate::Environment;

pub(super) fn replace_bar_class(env: &mut Environment, this: id, class: id) {
    let h = env
        .objc
        .borrow_mut::<UINavigationControllerHostObject>(this);
    if h.navigation_bar_class == class {
        return;
    }
    h.navigation_bar_class = class;
    let old = std::mem::replace(&mut h.navigation_bar, nil);
    if old != nil {
        () = msg![env;old removeFromSuperview];
        release(env, old);
    }
    layout(env, this);
}

pub(super) fn layout(env: &mut Environment, this: id) {
    // Do not call -view from a loadView/layout callback.
    let h = env.objc.borrow::<UINavigationControllerHostObject>(this);
    let (view, stack, hidden, toolbar_hidden) = (
        h.superclass.view,
        h.navigation_stack.clone(),
        h.navigation_bar_hidden,
        h.toolbar_hidden,
    );
    if view == nil {
        return;
    }
    let bounds: CGRect = msg![env;view bounds];
    let bar: id = msg![env;this navigationBar];
    let fit: CGSize = msg![env;bar sizeThatFits:(bounds.size)];
    let height = if fit.height.is_finite() && fit.height > 0.0 {
        fit.height
    } else {
        44.0
    };
    let frame = CGRect {
        origin: bounds.origin,
        size: CGSize {
            width: bounds.size.width,
            height,
        },
    };
    () = msg![env;bar setFrame:frame];
    () = msg![env;bar setHidden:hidden];
    let parent: id = msg![env;bar superview];
    if parent != view {
        () = msg![env;view addSubview:bar];
    }

    let mut items = Vec::new();
    for &controller in &stack {
        let item: id = msg![env;controller navigationItem];
        retain(env, item);
        items.push(item);
    }
    let existing: id = msg![env;bar items];
    let count: u32 = msg![env;existing count];
    let equal = count as usize == items.len()
        && items.iter().enumerate().all(|(index, &item)| {
            let stored: id = msg![env;existing objectAtIndex:(index as u32)];
            stored == item
        });
    let items = ns_array::from_vec(env, items);
    if !equal {
        () = msg![env;bar setItems:items animated:false];
    }
    release(env, items);
    if let Some(&top) = stack.last() {
        let child: id = msg![env;top view];
        let edges: NSUInteger = msg![env;top edgesForExtendedLayout];
        let translucent: bool = msg![env;bar isTranslucent];
        let opaque: bool = msg![env;top extendedLayoutIncludesOpaqueBars];
        let inset = if hidden || (edges & 1 != 0 && (translucent || opaque)) {
            0.0
        } else {
            height
        };
        let bottom = if toolbar_hidden { 0.0 } else { 44.0 };
        let frame = CGRect {
            origin: CGPoint {
                x: bounds.origin.x,
                y: bounds.origin.y + inset,
            },
            size: CGSize {
                width: bounds.size.width,
                height: (bounds.size.height - inset - bottom).max(0.0),
            },
        };
        () = msg![env;child setFrame:frame];
        let parent: id = msg![env;child superview];
        if parent != view {
            () = msg![env;view addSubview:child];
        }
    }
    () = msg![env;view bringSubviewToFront:bar];
    if !toolbar_hidden {
        let toolbar: id = msg![env;this toolbar];
        let frame = CGRect {
            origin: CGPoint {
                x: bounds.origin.x,
                y: bounds.origin.y + (bounds.size.height - 44.0).max(0.0),
            },
            size: CGSize {
                width: bounds.size.width,
                height: 44.0,
            },
        };
        () = msg![env;toolbar setFrame:frame];
        let parent: id = msg![env;toolbar superview];
        if parent != view {
            () = msg![env;view addSubview:toolbar];
        }
        () = msg![env;view bringSubviewToFront:toolbar];
    }
}
