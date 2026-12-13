/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Deliver inherited UIKit traits before a view's first dependent layout.
use super::UIViewHostObject;
use crate::{objc::{id,msg,nil,release,retain},Environment};

pub(super) fn collection(env:&mut Environment,view:id)->id {
    let h=env.objc.borrow::<UIViewHostObject>(view);
    let (controller,parent)=(h.view_controller,h.superview);
    if controller!=nil {msg![env;controller traitCollection]}
    else if parent!=nil {msg![env;parent traitCollection]}
    else {super::super::oldnewios_traits::resolved(env)}
}

pub(super) fn update(env:&mut Environment,view:id) {
    let current:id=msg![env;view traitCollection];
    let h=env.objc.borrow::<UIViewHostObject>(view);
    let (previous,controller)=(h.trait_snapshot,h.view_controller);
    if previous!=nil && msg![env;previous isEqual:current]{return;}
    retain(env,current);
    env.objc.borrow_mut::<UIViewHostObject>(view).trait_snapshot=current;
    // Store first: callbacks may request another layout or replace a root.
    retain(env,controller);
    if controller!=nil {()=msg![env;controller traitCollectionDidChange:previous];}
    ()=msg![env;view traitCollectionDidChange:previous];
    super::oldnewios_layout::invalidate(env,view);
    release(env,controller);release(env,previous);
}
