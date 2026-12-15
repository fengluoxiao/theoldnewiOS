/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Stateful slider artwork uses the common UIImageView/native cap renderer.
use super::*;
use crate::objc::retain;

#[derive(Default)]
pub(super) struct State {
    images: [Vec<(u32,id)>;3],
    tints: [Vec<(u32,id)>;3],
    values: [id;2],
    views: [id;2],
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
    if value!=nil {entries.push((state,value));}release(env,old);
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
fn size(env: &mut Environment, image: id) -> CGSize {
    if image==nil {CGSize::default()}else{msg![env;image size]}
}
fn thumb_size(env: &mut Environment, this: id) -> CGSize {
    let image=current(env,this,2);
    if image==nil {CGSize{width:THUMB_SIZE,height:THUMB_SIZE}}else{size(env,image)}
}
pub(super) fn track(env: &mut Environment, this: id, bounds: CGRect) -> CGRect {
    let thumb=thumb_size(env,this);
    let min=value_image(env,this,0);let max=value_image(env,this,1);
    let left=if min==nil{0.0}else{size(env,min).width+4.0};
    let right=if max==nil{0.0}else{size(env,max).width+4.0};
    let min=current(env,this,0);let max=current(env,this,1);
    let height=if min!=nil{size(env,min).height}else if max!=nil{size(env,max).height}else{TRACK_HEIGHT};
    CGRect{origin:CGPoint{x:bounds.origin.x+left+thumb.width*0.5,y:bounds.origin.y+(bounds.size.height-height)*0.5},
        size:CGSize{width:(bounds.size.width-left-right-thumb.width).max(0.0),height}}
}
pub(super) fn thumb(env: &mut Environment, this: id, track: CGRect, value: f32) -> CGRect {
    let h=env.objc.borrow::<UISliderHostObject>(this);
    let fraction=normalized(value,h.minimum_value,h.maximum_value);
    let size=thumb_size(env,this);
    CGRect{origin:CGPoint{x:track.origin.x+track.size.width*fraction-size.width*0.5,
                          y:track.origin.y+(track.size.height-size.height)*0.5},size}
}
pub(super) fn value_rect(env: &mut Environment, this: id, bounds: CGRect, side: usize) -> CGRect {
    let image=value_image(env,this,side);if image==nil{return CGRect::default();}
    let size=size(env,image);
    CGRect{origin:CGPoint{x:bounds.origin.x+if side==0{0.0}else{bounds.size.width-size.width},
                          y:bounds.origin.y+(bounds.size.height-size.height)*0.5},size}
}
pub(super) fn fitting(env: &mut Environment, this: id, proposed: CGSize) -> CGSize {
    let mut height=31.0f32.max(thumb_size(env,this).height);
    for side in 0..2{let image=value_image(env,this,side);height=height.max(size(env,image).height);}
    let bounds:CGRect=msg![env;this bounds];
    CGSize{width:if proposed.width>0.0&&proposed.width.is_finite(){proposed.width}else{bounds.size.width},height}
}
fn configure(env: &mut Environment, view: id, image: id, tint: id, kind: usize) {
    ()=msg![env;view setImage:image];
    let layer:id=msg![env;view layer];
    if image!=nil {
        let clear:id=msg_class![env;UIColor clearColor];()=msg![env;view setBackgroundColor:clear];
        ()=msg![env;layer setCornerRadius:0.0f32];()=msg![env;layer setBorderWidth:0.0f32];
    }else{
        let color=if tint!=nil{tint}else{match kind{
            0=>msg_class![env;UIColor colorWithRed:0.0f32 green:0.478f32 blue:1.0f32 alpha:1.0f32],
            1=>msg_class![env;UIColor colorWithWhite:0.78f32 alpha:1.0f32],
            _=>msg_class![env;UIColor colorWithWhite:0.85f32 alpha:1.0f32],
        }};
        ()=msg![env;view setBackgroundColor:color];
        let radius=if kind==2{THUMB_RADIUS}else{TRACK_HEIGHT*0.5};
        ()=msg![env;layer setCornerRadius:radius];()=msg![env;layer setBorderWidth:0.5f32];
    }
}
pub(super) fn layout(env: &mut Environment, this: id) {
    let h=env.objc.borrow::<UISliderHostObject>(this);
    let (left,right,thumb_view,value,views)=(h.track_left,h.track_right,h.thumb,h.value,h.style.views);
    if left==nil{return;}
    let bounds:CGRect=msg![env;this bounds];
    // Keep guest subclass geometry overrides in the actual dispatch path.
    let track:CGRect=msg![env;this trackRectForBounds:bounds];
    let thumb:CGRect=msg![env;this thumbRectForBounds:bounds trackRect:track value:value];
    let center=thumb.origin.x+thumb.size.width*0.5;
    let state:u32=msg![env;this state];
    for (kind,view) in [(0,left),(1,right),(2,thumb_view)] {
        let image=current(env,this,kind);
        let tint=lookup(&env.objc.borrow::<UISliderHostObject>(this).style.tints[kind],state,true);
        configure(env,view,image,tint,kind);
        let frame=if kind==2{thumb}else{
            let height=if image==nil{TRACK_HEIGHT}else{size(env,image).height};
            let x=if kind==0{track.origin.x}else{center};
            let width=if kind==0{center-track.origin.x}else{track.origin.x+track.size.width-center};
            CGRect{origin:CGPoint{x,y:track.origin.y+(track.size.height-height)*0.5},size:CGSize{width:width.max(0.0),height}}
        };
        ()=msg![env;view setFrame:frame];
    }
    for side in 0..2 {
        let view=views[side];let image=value_image(env,this,side);
        ()=msg![env;view setImage:image];()=msg![env;view setHidden:(image==nil)];
        let frame:CGRect=if side==0{msg![env;this minimumValueImageRectForBounds:bounds]}else{msg![env;this maximumValueImageRectForBounds:bounds]};
        ()=msg![env;view setFrame:frame];
    }
}
pub(super) fn touch_value(env: &mut Environment, this: id, x: f32) -> f32 {
    let bounds:CGRect=msg![env;this bounds];let track:CGRect=msg![env;this trackRectForBounds:bounds];
    let h=env.objc.borrow::<UISliderHostObject>(this);
    let fraction=if track.size.width>0.0{((x-track.origin.x)/track.size.width).clamp(0.0,1.0)}else{0.0};
    h.minimum_value+fraction*(h.maximum_value-h.minimum_value)
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    let state=std::mem::take(&mut env.objc.borrow_mut::<UISliderHostObject>(this).style);
    for entries in state.images.into_iter().chain(state.tints){for(_,value)in entries{release(env,value);}}
    for value in state.values.into_iter().chain(state.views){release(env,value);}
}
