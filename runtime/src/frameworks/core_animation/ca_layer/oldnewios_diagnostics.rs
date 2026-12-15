/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Read-only model-layer geometry, without dispatching guest property getters.
use super::*;

#[derive(Debug)]
pub(crate) struct Geometry {
    pub frame: CGRect,
    pub bounds: CGRect,
    pub hidden: bool,
    pub alpha: CGFloat,
    pub bitmap: bool,
    pub image: bool,
    pub dirty: bool,
    pub background: Option<[CGFloat; 4]>,
    pub z: CGFloat,
    pub opaque: bool,
    pub mask: id,
}

pub(crate) fn snapshot(env: &Environment, layer: id) -> Geometry {
    let h = env.objc.borrow::<CALayerHostObject>(layer);
    Geometry {
        frame: h.superlayer_to_layer_transform().apply_to_rect(h.bounds),
        bounds: h.bounds,
        hidden: h.hidden,
        alpha: h.opacity,
        bitmap: h.cg_context.is_some(),
        image: h.contents != nil || h.presented_pixels.is_some(),
        dirty: h.needs_display,
        background: h.background_color.map(|color| [color.r, color.g, color.b, color.a]),
        z: h.z_position,
        opaque: h.opaque,
        mask: h.mask,
    }
}

pub(crate) fn links(env: &Environment, layer: id) -> (id, id, Vec<id>) {
    let h = env.objc.borrow::<CALayerHostObject>(layer);
    let mut children=h.sublayers.clone();
    if h.mask!=nil {children.push(h.mask);}
    (h.delegate, h.superlayer, children)
}
