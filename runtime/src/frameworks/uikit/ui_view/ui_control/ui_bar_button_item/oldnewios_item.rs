use super::*;
use crate::Environment;

pub(super) fn bind(env: &mut Environment, item: id, target: id, action: Option<SEL>) {
    let h = env.objc.borrow::<UIBarButtonItemHostObject>(item);
    let (old, old_action) = (h.target, h.action);
    if old == target && old_action == action {
        return;
    }
    retain(env, target);
    if let Some(sel) = old_action.filter(|s| old != nil && !s.is_null()) {
        () = msg![env; item removeTarget:old action:sel forControlEvents:UIControlEventTouchUpInside];
    }
    let h = env.objc.borrow_mut::<UIBarButtonItemHostObject>(item);
    h.target = target;
    h.action = action;
    if let Some(sel) = action.filter(|s| target != nil && !s.is_null()) {
        () = msg![env; item addTarget:target action:sel forControlEvents:UIControlEventTouchUpInside];
    }
    release(env, old);
}

fn update(env: &mut Environment, item: id) {
    let h = env.objc.borrow::<UIBarButtonItemHostObject>(item);
    let (custom, image, label) = (h.custom_view, h.image_view, h.label);
    for (view, hidden) in [
        (custom, false),
        (image, custom != nil),
        (label, custom != nil || image != nil),
    ] {
        if view != nil {
            let parent: id = msg![env; view superview];
            if parent != item {
                () = msg![env; item addSubview:view];
            }
            if view != custom {
                () = msg![env; view setHidden:hidden];
            }
        }
    }
    () = msg![env; item setNeedsLayout];
    let bar: id = msg![env; item superview];
    if bar != nil {
        () = msg![env; bar setNeedsLayout];
    }
}

pub(super) fn set_custom(env: &mut Environment, item: id, view: id) {
    let old = env
        .objc
        .borrow::<UIBarButtonItemHostObject>(item)
        .custom_view;
    if old == view {
        return;
    }
    retain(env, view);
    env.objc
        .borrow_mut::<UIBarButtonItemHostObject>(item)
        .custom_view = view;
    if old != nil {
        let parent: id = msg![env; old superview];
        if parent == item {
            () = msg![env; old removeFromSuperview];
        }
        release(env, old);
    }
    update(env, item);
}

pub(super) fn set_image(env: &mut Environment, item: id, image: id) {
    let h = env.objc.borrow::<UIBarButtonItemHostObject>(item);
    let (old, view) = (h.image, h.image_view);
    if old == image {
        return;
    }
    retain(env, image);
    env.objc.borrow_mut::<UIBarButtonItemHostObject>(item).image = image;
    if image == nil {
        env.objc
            .borrow_mut::<UIBarButtonItemHostObject>(item)
            .image_view = nil;
        if view != nil {
            () = msg![env; view removeFromSuperview];
            release(env, view);
        }
    } else if view == nil {
        let view: id = msg_class![env; UIImageView alloc];
        let view: id = msg![env; view initWithImage:image];
        env.objc
            .borrow_mut::<UIBarButtonItemHostObject>(item)
            .image_view = view;
    } else {
        () = msg![env; view setImage:image];
    }
    release(env, old);
    update(env, item);
}

pub(super) fn set_title(env: &mut Environment, item: id, title: id) {
    let value: id = if title == nil {
        nil
    } else {
        msg![env; title copy]
    };
    let h = env.objc.borrow_mut::<UIBarButtonItemHostObject>(item);
    let old = std::mem::replace(&mut h.title, value);
    let mut label = h.label;
    if label == nil && value != nil {
        label = msg_class![env; UILabel new];
        () = msg![env; label setTextAlignment:UITextAlignmentCenter];
        env.objc.borrow_mut::<UIBarButtonItemHostObject>(item).label = label;
    }
    if label != nil {
        () = msg![env; label setText:value];
    }
    release(env, old);
    update(env, item);
}
