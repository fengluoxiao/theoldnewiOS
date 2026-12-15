/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Preserve old API values and forward control rendering/geometry to UIKit.
use super::*;
use crate::objc::retain;
mod native;

#[derive(Default)]
pub(super) struct State {
    images: [Vec<(u32,id)>;3],
    tints: [Vec<(u32,id)>;3],
    values: [id;2],
    views: [id;2],
    order:Vec<(usize,u32,bool)>,
    native:native::Cache,
}
fn lookup(entries: &[(u32,id)], state: u32, fallback: bool) -> id {
    entries.iter().find(|(key,_)|*key==state)
        .or_else(||if fallback {entries.iter().find(|(key,_)|*key==0)}else{None})
        .map_or(nil,|(_,value)|*value)
}
pub(super) fn image(env: &mut Environment, this: id, kind: usize, state: u32, fallback: bool) -> id {
    lookup(&env.objc.borrow::<UISliderHostObject>(this).style.images[kind],state,fallback)
}
pub(super) fn current(env: &mut Environment, this: id, kind: usize) -> id {
    let state:u32=msg![env;this state];image(env,this,kind,state,true)
}
pub(super) fn set(env: &mut Environment, this: id, kind: usize, value: id, state: u32, tint: bool) {
    retain(env,value);
    let style=&mut env.objc.borrow_mut::<UISliderHostObject>(this).style;
    let entries=if tint{&mut style.tints[kind]}else{&mut style.images[kind]};
    let old=if let Some(index)=entries.iter().position(|(key,_)|*key==state){entries.remove(index).1}else{nil};
    if value!=nil {entries.push((state,value));}
    style.order.retain(|&v|v!=(kind,state,tint));style.order.push((kind,state,tint));release(env,old);
    ()=msg![env;this setNeedsLayout];
}
pub(super) fn set_states(env: &mut Environment, this: id, kind: usize, value: id, mut states: u32, tint: bool) {
    // UIKit's private plural entry processes individual state bits, with zero
    // selecting Normal. It is not a bitset of (1 << UIControlState) indices.
    if states==0 {set(env,this,kind,value,0,tint);return;}
    while states!=0 {let state=states&states.wrapping_neg();set(env,this,kind,value,state,tint);states&=!state;}
}
pub(super) fn tint(env: &Environment, this: id, kind: usize) -> id {
    lookup(&env.objc.borrow::<UISliderHostObject>(this).style.tints[kind],0,false)
}
pub(super) fn value_image(env: &Environment, this: id, side: usize) -> id {
    env.objc.borrow::<UISliderHostObject>(this).style.values[side]
}
pub(super) fn set_value_image(env: &mut Environment, this: id, side: usize, image: id) {
    retain(env,image);
    let old=std::mem::replace(&mut env.objc.borrow_mut::<UISliderHostObject>(this).style.values[side],image);
    release(env,old);()=msg![env;this setNeedsLayout];
}
pub(super) fn init(env: &mut Environment, this: id) {
    if env.objc.borrow::<UISliderHostObject>(this).style.views[0]!=nil {return;}
    for side in 0..2 {
        let view:id=msg_class![env;UIImageView new];
        env.objc.borrow_mut::<UISliderHostObject>(this).style.views[side]=view;
        ()=msg![env;this addSubview:view];
    }
}
pub(super) fn track(env: &mut Environment, this: id, bounds: CGRect) -> CGRect {
    let value:f32=msg![env;this value];
    let result=native::measurement(env,this,bounds,value,CGSize::default(),None);native::rectangle(result.as_ref(),"track").unwrap_or_default()
}
pub(super) fn thumb(env: &mut Environment, this: id, bounds:CGRect,track: CGRect, value: f32) -> CGRect {
    let result=native::measurement(env,this,bounds,value,CGSize::default(),Some(track));native::rectangle(result.as_ref(),"thumb").unwrap_or_default()
}
pub(super) fn value_rect(env: &mut Environment, this: id, bounds: CGRect, side: usize) -> CGRect {
    let value:f32=msg![env;this value];let result=native::measurement(env,this,bounds,value,CGSize::default(),None);
    native::rectangle(result.as_ref(),if side==0{"minimumValue"}else{"maximumValue"}).unwrap_or_default()
}
pub(super) fn fitting(env: &mut Environment, this: id, proposed: CGSize) -> CGSize {
    let bounds:CGRect=msg![env;this bounds];
    let value:f32=msg![env;this value];let result=native::measurement(env,this,bounds,value,proposed,None);native::fitting(result.as_ref()).unwrap_or_default()
}
pub(super) fn layout(env: &mut Environment, this: id) {
    let h=env.objc.borrow::<UISliderHostObject>(this);
    let (left,right,thumb_view,views)=(h.track_left,h.track_right,h.thumb,h.style.views);
    if left==nil{return;}
    let bounds:CGRect=msg![env;this bounds];
    let value:f32=msg![env;this value];
    // Keep guest subclass geometry overrides in the actual dispatch path.
    let track:CGRect=msg![env;this trackRectForBounds:bounds];
    let thumb:CGRect=msg![env;this thumbRectForBounds:bounds trackRect:track value:value];
    let minimum:CGRect=msg![env;this minimumValueImageRectForBounds:bounds];let maximum:CGRect=msg![env;this maximumValueImageRectForBounds:bounds];
    let image=native::render(env,this,bounds,[track,thumb,minimum,maximum]);
    ()=msg![env;left setImage:image];()=msg![env;left setFrame:bounds];
    for view in [right,thumb_view,views[0],views[1]]{()=msg![env;view setHidden:true];}
}
pub(super) fn touch_value(env: &mut Environment, this: id, x: f32) -> f32 {
    let bounds:CGRect=msg![env;this bounds];let track:CGRect=msg![env;this trackRectForBounds:bounds];
    let minimum:f32=msg![env;this minimumValue];let maximum:f32=msg![env;this maximumValue];
    let a:CGRect=msg![env;this thumbRectForBounds:bounds trackRect:track value:minimum];let b:CGRect=msg![env;this thumbRectForBounds:bounds trackRect:track value:maximum];
    let a=a.origin.x+a.size.width*0.5;let b=b.origin.x+b.size.width*0.5;
    let fraction=if b!=a{((x-a)/(b-a)).clamp(0.0,1.0)}else{0.0};minimum+fraction*(maximum-minimum)
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    native::dispose(env,this);
    let state=std::mem::take(&mut env.objc.borrow_mut::<UISliderHostObject>(this).style);
    for entries in state.images.into_iter().chain(state.tints){for(_,value)in entries{release(env,value);}}
    for value in state.values.into_iter().chain(state.views){release(env,value);}
}
