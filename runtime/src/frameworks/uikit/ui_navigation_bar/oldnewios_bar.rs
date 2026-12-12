/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Present the navigation items supplied by the original application.
use super::*;
use crate::frameworks::{core_graphics::CGPoint, foundation::ns_string};
use crate::Environment;

pub(super) fn invalidate_item(env: &mut Environment, item: id) {
    let bar = env
        .objc
        .borrow::<UINavigationItemHostObject>(item)
        .owner_bar;
    if bar != nil {
        () = msg![env;bar setNeedsLayout];
    }
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    let h = env.objc.borrow_mut::<UINavigationBarHostObject>(this);
    let views = std::mem::take(&mut h.owned_item_views);
    let label = std::mem::replace(&mut h.title_label, nil);
    let items = h.items;
    // Clear weak item links before the bar's storage disappears.
    let count: u32 = msg![env;items count];
    for i in 0..count {
        let item: id = msg![env;items objectAtIndex:i];
        let h = env.objc.borrow_mut::<UINavigationItemHostObject>(item);
        if h.owner_bar == this {
            h.owner_bar = nil;
        }
    }
    for view in views {
        release(env, view);
    }
    release(env, label);
}
pub(super) fn set_items(env: &mut Environment, this: id, items: id) {
    let copied: id = msg_class![env;NSMutableArray alloc];
    let copied: id = msg![env;copied initWithArray:items];
    let old = std::mem::replace(
        &mut env.objc.borrow_mut::<UINavigationBarHostObject>(this).items,
        copied,
    );
    let count: u32 = msg![env;old count];
    for index in 0..count {
        let item: id = msg![env;old objectAtIndex:index];
        let h = env.objc.borrow_mut::<UINavigationItemHostObject>(item);
        if h.owner_bar == this {
            h.owner_bar = nil;
        }
    }
    release(env, old);
}
fn side(env: &mut Environment, item: id, right: bool) -> Vec<id> {
    let list: id = if right {
        msg![env;item rightBarButtonItems]
    } else {
        msg![env;item leftBarButtonItems]
    };
    let count: u32 = msg![env;list count];
    if count != 0 {
        return (0..count).map(|i| msg![env;list objectAtIndex:i]).collect();
    }
    let single: id = if right {
        msg![env;item rightBarButtonItem]
    } else {
        msg![env;item leftBarButtonItem]
    };
    if single == nil {
        vec![]
    } else {
        vec![single]
    }
}
fn item_view(env: &mut Environment, item: id) -> id {
    let custom: id = msg![env;item customView];
    // This runtime renders ordinary items as UIControl instances; retain that
    // control's action dispatch when it has an image subview.
    if custom != nil {
        let target: id = msg![env;item target];
        if target == nil {
            return custom;
        }
    }
    item
}
pub(super) fn layout(env: &mut Environment, this: id) {
    let bounds: CGRect = msg![env;this bounds];
    let item: id = msg![env;this topItem];
    let old = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UINavigationBarHostObject>(this)
            .owned_item_views,
    );
    let mut views = Vec::new();
    let h = env.objc.borrow::<UINavigationBarHostObject>(this);
    let (background, style, attrs) = (h.bar_tint_color, h.bar_style, h.title_text_attributes);
    let background = if background != nil {
        background
    } else if style == 0 {
        msg_class![env;UIColor whiteColor]
    } else {
        msg_class![env;UIColor blackColor]
    };
    () = msg![env;this setBackgroundColor:background];
    let mut left = bounds.origin.x + 8.0;
    let mut right = bounds.origin.x + bounds.size.width - 8.0;
    if item != nil {
        env.objc
            .borrow_mut::<UINavigationItemHostObject>(item)
            .owner_bar = this;
        for is_right in [false, true] {
            for button in side(env, item, is_right) {
                let view = item_view(env, button);
                let explicit: f32 = msg![env;button width];
                let fit: CGSize = msg![env;view sizeThatFits:(bounds.size)];
                let width = if explicit > 0.0 {
                    explicit
                } else if fit.width.is_finite() {
                    fit.width.max(24.0)
                } else {
                    24.0
                };
                let x = if is_right {
                    right -= width;
                    right
                } else {
                    left
                };
                let frame = CGRect {
                    origin: CGPoint {
                        x,
                        y: bounds.origin.y,
                    },
                    size: CGSize {
                        width,
                        height: bounds.size.height,
                    },
                };
                () = msg![env;view setFrame:frame];
                let parent: id = msg![env;view superview];
                if parent != this {
                    () = msg![env;this addSubview:view];
                }
                retain(env, view);
                views.push(view);
                if is_right {
                    right -= 8.0;
                } else {
                    left += width + 8.0;
                }
            }
        }
    }
    let custom: id = msg![env;item titleView];
    let stored_label = env
        .objc
        .borrow::<UINavigationBarHostObject>(this)
        .title_label;
    let title_view = if custom != nil {
        custom
    } else {
        let label = if stored_label != nil {
            stored_label
        } else {
            let label: id = msg_class![env;UILabel new];
            env.objc
                .borrow_mut::<UINavigationBarHostObject>(this)
                .title_label = label;
            () = msg![env;label setTextAlignment:1i32];
            let clear: id = msg_class![env;UIColor clearColor];
            () = msg![env;label setBackgroundColor:clear];
            label
        };
        let text: id = msg![env;item title];
        () = msg![env;label setText:text];
        let key = ns_string::get_static_str(env, "NSFont");
        let font: id = msg![env;attrs objectForKey:key];
        let font = if font == nil {
            msg_class![env;UIFont boldSystemFontOfSize:17.0f32]
        } else {
            font
        };
        () = msg![env;label setFont:font];
        let key = ns_string::get_static_str(env, "NSColor");
        let color: id = msg![env;attrs objectForKey:key];
        let color = if color != nil {
            color
        } else if style == 0 {
            msg_class![env;UIColor blackColor]
        } else {
            msg_class![env;UIColor whiteColor]
        };
        () = msg![env;label setTextColor:color];
        label
    };
    if stored_label != nil && stored_label != title_view {
        () = msg![env;stored_label removeFromSuperview];
    }
    let available = (right - left).max(0.0);
    let fit: CGSize =
        msg![env;title_view sizeThatFits:(CGSize{width:available,height:bounds.size.height})];
    let width = fit.width.max(0.0).min(available);
    let height = fit.height.max(0.0).min(bounds.size.height);
    let x = (bounds.origin.x + (bounds.size.width - width) / 2.0)
        .max(left)
        .min((right - width).max(left));
    let frame = CGRect {
        origin: CGPoint {
            x,
            y: bounds.origin.y + (bounds.size.height - height) / 2.0,
        },
        size: CGSize { width, height },
    };
    () = msg![env;title_view setFrame:frame];
    let parent: id = msg![env;title_view superview];
    if parent != this {
        () = msg![env;this addSubview:title_view];
    }
    retain(env, title_view);
    views.push(title_view);
    for view in old {
        if !views.contains(&view) {
            () = msg![env;view removeFromSuperview];
        }
        release(env, view);
    }
    env.objc
        .borrow_mut::<UINavigationBarHostObject>(this)
        .owned_item_views = views;
}
