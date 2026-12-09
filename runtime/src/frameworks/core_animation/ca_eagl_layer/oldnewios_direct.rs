//! Shared eligibility for EAGL presentation and the UIKit compositor.
use super::*;

pub(super) fn find(env: &mut Environment) -> id {
    let screen: id = msg_class![env; UIScreen mainScreen];
    let screen_bounds: CGRect = msg![env; screen bounds];
    let eagl: Class = msg_class![env; CAEAGLLayer class];
    let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
    let mut candidate = nil;
    let mut covered = false;
    for window in windows {
        if msg![env; window isHidden] { continue; }
        let root: id = msg![env; window layer];
        visit(env, root, eagl, screen_bounds, true, &mut candidate, &mut covered);
    }
    if covered { nil } else { candidate }
}

fn same_rect(a: CGRect, b: CGRect) -> bool {
    [a.origin.x-b.origin.x,a.origin.y-b.origin.y,
        a.size.width-b.size.width,a.size.height-b.size.height].iter()
        .all(|value| value.is_finite() && value.abs()<0.01)
}

fn visit(env: &mut Environment, layer: id, eagl: Class, screen: CGRect,
    ancestors_cover: bool, candidate: &mut id, covered: &mut bool) {
    let (children, bounds, clean, hidden, opaque, paints) = {
        let host = env.objc.borrow::<CALayerHostObject>(layer);
        let paints = host.contents != nil || host.cg_context.is_some()
            || host.needs_display || host.background_pattern_cg_image != nil
            || host.background_color.is_some_and(|color| color.a>0.0)
            || (host.border_width>0.0 && host.border_color.is_some_and(|color| color.a>0.0));
        (host.sublayers.clone(),host.bounds,
            host.opacity==1.0 && host.affine_transform.is_identity()
                && host.corner_radius==0.0 && host.mask==nil,
            host.hidden || host.opacity<=0.0,host.opaque,paints)
    };
    if hidden { return; }
    let frame: CGRect = msg![env; layer convertRect:bounds toLayer:nil];
    let full = ancestors_cover && clean && same_rect(frame,screen);
    let is_eagl: bool = msg![env; layer isKindOfClass:eagl];
    if is_eagl && opaque && full {
        // An opaque fullscreen surface covers everything painted before it.
        *candidate=layer;*covered=false;
    } else if *candidate!=nil && (is_eagl || paints) {
        // Text, controls and other content above GL must be composited.
        *covered=true;
    }
    for child in children {
        visit(env,child,eagl,screen,full,candidate,covered);
    }
}
