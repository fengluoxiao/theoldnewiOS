/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Legacy navigation palettes are real edge containers in the view hierarchy.
use super::*;
use crate::{
    frameworks::{
        core_graphics::{CGPoint, CGSize},
        uikit::{ui_geometry::UIEdgeInsets, ui_view::UIViewHostObject},
    },
    Environment,
};
use std::collections::HashMap;

#[derive(Default)]
pub(super) struct State {
    palettes: HashMap<u32, id>,
}
#[derive(Default)]
struct Palette {
    superclass: UIViewHostObject,
    owner: id,
    edge: u32,
    size: CGSize,
    attached: bool,
    pinned: bool,
    pinning_hidden: bool,
    visible_when_hidden: bool,
    above: bool,
    explicit_hidden: bool,
    insets: UIEdgeInsets,
    background: id,
}
impl_HostObject_with_superclass!(Palette);
fn invalidate(env: &mut Environment, palette: id) {
    () = msg![env;palette _oldnewios_updatePaletteVisibility];
    let owner = env.objc.borrow::<Palette>(palette).owner;
    if owner != nil {
        let view = env
            .objc
            .borrow::<UINavigationControllerHostObject>(owner)
            .superclass
            .view;
        if view != nil {
            () = msg![env;view setNeedsLayout];
        }
    }
    () = msg![env;palette setNeedsLayout];
}
pub(super) fn existing(env: &Environment, owner: id, edge: u32) -> id {
    env.objc
        .borrow::<UINavigationControllerHostObject>(owner)
        .palettes
        .palettes
        .get(&edge)
        .copied()
        .unwrap_or(nil)
}
pub(super) fn get(env: &mut Environment, owner: id, edge: u32, size: CGSize) -> id {
    if !matches!(edge, 1 | 2 | 4 | 8) {
        return nil;
    }
    let mut value = existing(env, owner, edge);
    if value == nil {
        value = msg_class![env;_UINavigationControllerPalette alloc];
        value = msg![env;value _initWithNavigationController:owner forEdge:edge];
        env.objc
            .borrow_mut::<UINavigationControllerHostObject>(owner)
            .palettes
            .palettes
            .insert(edge, value);
    }
    () = msg![env;value _setSize:size];
    value
}
pub(super) fn attach(env: &mut Environment, owner: id, palette: id, pinned: bool) {
    if palette == nil {
        return;
    }
    let h = env.objc.borrow::<Palette>(palette);
    let (edge, previous) = (h.edge, h.owner);
    retain(env, palette);
    if previous != nil && previous != owner {
        detach(env, previous, palette);
        if existing(env, previous, edge) == palette {
            env.objc
                .borrow_mut::<UINavigationControllerHostObject>(previous)
                .palettes
                .palettes
                .remove(&edge);
            release(env, palette);
        }
    }
    let stored = existing(env, owner, edge);
    if stored != palette {
        retain(env, palette);
        env.objc
            .borrow_mut::<UINavigationControllerHostObject>(owner)
            .palettes
            .palettes
            .insert(edge, palette);
        if stored != nil {
            let h = env.objc.borrow_mut::<Palette>(stored);
            h.attached = false;
            h.owner = nil;
            () = msg![env;stored removeFromSuperview];
            release(env, stored);
        }
    }
    let h = env.objc.borrow_mut::<Palette>(palette);
    h.owner = owner;
    h.pinned = pinned;
    h.attached = true;
    invalidate(env, palette);
    oldnewios_navigation::layout(env, owner);
    release(env, palette);
}
pub(super) fn detach(env: &mut Environment, owner: id, palette: id) {
    if palette == nil {
        return;
    }
    if env.objc.borrow::<Palette>(palette).owner != owner {
        return;
    }
    env.objc.borrow_mut::<Palette>(palette).attached = false;
    () = msg![env;palette removeFromSuperview];
    let view = env
        .objc
        .borrow::<UINavigationControllerHostObject>(owner)
        .superclass
        .view;
    if view != nil {
        () = msg![env;view setNeedsLayout];
    }
}
pub(super) fn dispose(env: &mut Environment, owner: id) {
    let state = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UINavigationControllerHostObject>(owner)
            .palettes,
    );
    for palette in state.palettes.into_values() {
        env.objc.borrow_mut::<Palette>(palette).owner = nil;
        () = msg![env;palette removeFromSuperview];
        release(env, palette);
    }
}
pub(super) fn layout(
    env: &mut Environment,
    owner: id,
    bounds: CGRect,
    bar_height: f32,
    toolbar_height: f32,
) -> UIEdgeInsets {
    let h = env.objc.borrow::<UINavigationControllerHostObject>(owner);
    let view = h.superclass.view;
    let values = h.palettes.palettes.values().copied().collect::<Vec<_>>();
    let mut space = UIEdgeInsets::default();
    for palette in values {
        let h = env.objc.borrow::<Palette>(palette);
        let (edge, size, attached, pinned, hidden) = (
            h.edge,
            h.size,
            h.attached,
            h.pinned,
            h.explicit_hidden || (h.pinning_hidden && !h.visible_when_hidden),
        );
        if !attached {
            continue;
        }
        let width = if matches!(edge, 1 | 4) {
            bounds.size.width
        } else {
            size.width.max(0.0)
        };
        let height = if matches!(edge, 2 | 8) {
            bounds.size.height
        } else {
            size.height.max(0.0)
        };
        let frame = CGRect {
            origin: CGPoint {
                x: bounds.origin.x
                    + if edge == 8 {
                        (bounds.size.width - width).max(0.0)
                    } else {
                        0.0
                    },
                y: bounds.origin.y
                    + if edge == 4 {
                        (bounds.size.height - toolbar_height - height).max(0.0)
                    } else if edge == 1 {
                        bar_height
                    } else {
                        0.0
                    },
            },
            size: CGSize { width, height },
        };
        () = msg![env;palette setFrame:frame];
        let parent: id = msg![env;palette superview];
        if parent != view {
            () = msg![env;view addSubview:palette];
        }
        () = msg![env;palette _oldnewios_updatePaletteVisibility];
        if pinned && !hidden {
            match edge {
                1 => space.top += height,
                2 => space.left += width,
                4 => space.bottom += height,
                8 => space.right += width,
                _ => {}
            }
        }
    }
    space
}
pub(super) fn raise(env: &mut Environment, owner: id) {
    let h = env.objc.borrow::<UINavigationControllerHostObject>(owner);
    let (view, bar, values) = (
        h.superclass.view,
        h.navigation_bar,
        h.palettes.palettes.values().copied().collect::<Vec<_>>(),
    );
    for &palette in &values {
        let h = env.objc.borrow::<Palette>(palette);
        let (attached, above) = (h.attached, h.above);
        if attached && !above {
            () = msg![env;view bringSubviewToFront:palette];
        }
    }
    if bar != nil {
        () = msg![env;view bringSubviewToFront:bar];
    }
    for palette in values {
        let h = env.objc.borrow::<Palette>(palette);
        if h.attached && h.above {
            () = msg![env;view bringSubviewToFront:palette];
        }
    }
}
fn background(env: &mut Environment, this: id) -> id {
    let mut value = env.objc.borrow::<Palette>(this).background;
    if value == nil {
        value = msg_class![env;UIView new];
        env.objc.borrow_mut::<Palette>(this).background = value;
        () = msg![env;this insertSubview:value atIndex:0i32];
        () = msg![env;value setUserInteractionEnabled:false];
        () = msg![env;this setNeedsLayout];
    }
    value
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation _UINavigationControllerPalette:UIView
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Palette>::default(),&mut env.mem)}
- (id)_initWithNavigationController:(id)owner forEdge:(u32)edge {
    let this:id=msg_super![env;this initWithFrame:(CGRect::default())];
    let h=env.objc.borrow_mut::<Palette>(this);h.owner=owner;h.edge=edge;this
}
- (id)navController{env.objc.borrow::<Palette>(this).owner}
- (u32)boundaryEdge{env.objc.borrow::<Palette>(this).edge}
- (CGSize)_size{env.objc.borrow::<Palette>(this).size}
- (())_setSize:(CGSize)size{let h=env.objc.borrow_mut::<Palette>(this);if h.size==size{return;}h.size=size;invalidate(env,this);}
- (bool)isAttached{env.objc.borrow::<Palette>(this).attached}
- (bool)isPinned{env.objc.borrow::<Palette>(this).pinned}
- (())setPinned:(bool)value{env.objc.borrow_mut::<Palette>(this).pinned=value;invalidate(env,this);}
- (())_setAttached:(bool)value didComplete:(bool)_complete{env.objc.borrow_mut::<Palette>(this).attached=value;invalidate(env,this);}
- (bool)isVisibleWhenPinningBarIsHidden{env.objc.borrow::<Palette>(this).visible_when_hidden}
- (())setVisibleWhenPinningBarIsHidden:(bool)value{env.objc.borrow_mut::<Palette>(this).visible_when_hidden=value;invalidate(env,this);}
- (bool)_isPalettePinningBarHidden{env.objc.borrow::<Palette>(this).pinning_hidden}
- (())_setPalettePinningBarHidden:(bool)value{env.objc.borrow_mut::<Palette>(this).pinning_hidden=value;invalidate(env,this);}
- (bool)paletteIsHidden{let h=env.objc.borrow::<Palette>(this);!h.attached||h.explicit_hidden||(h.pinning_hidden&&!h.visible_when_hidden)}
- (())setHidden:(bool)value {env.objc.borrow_mut::<Palette>(this).explicit_hidden=value;invalidate(env,this);}
- (())_oldnewios_updatePaletteVisibility {
    let h=env.objc.borrow::<Palette>(this);let hidden=!h.attached||h.explicit_hidden||(h.pinning_hidden&&!h.visible_when_hidden);
    ()=msg_super![env;this setHidden:hidden];
}
- (bool)paletteIsAboveBar{env.objc.borrow::<Palette>(this).above}
- (())setPaletteIsAboveBar:(bool)value{env.objc.borrow_mut::<Palette>(this).above=value;invalidate(env,this);}
- (UIEdgeInsets)preferredContentInsets{env.objc.borrow::<Palette>(this).insets}
- (())setPreferredContentInsets:(UIEdgeInsets)value{env.objc.borrow_mut::<Palette>(this).insets=value;invalidate(env,this);}
- (id)_backgroundView{background(env,this)}
- (())_setBackgroundView:(id)value {
    retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Palette>(this).background,value);
    if old!=nil{()=msg![env;old removeFromSuperview];}release(env,old);
    if value!=nil{()=msg![env;this insertSubview:value atIndex:0i32];}invalidate(env,this);
}
- (())setFrame:(CGRect)frame isAnimating:(bool)_animated{()=msg![env;this setFrame:frame];}
- (())layoutSubviews{()=msg_super![env;this layoutSubviews];let value=env.objc.borrow::<Palette>(this).background;if value!=nil{let bounds:CGRect=msg![env;this bounds];()=msg![env;value setFrame:bounds];}}
- (())dealloc{let value=env.objc.borrow::<Palette>(this).background;release(env,value);()=msg_super![env;this dealloc];}
@end
};
