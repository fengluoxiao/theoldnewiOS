/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use crate::objc::{msg_class,ObjC};
use std::time::{Duration,Instant};
#[derive(Default)]
pub struct State {pub(super) controllers:Vec<id>,pumping:bool}
#[derive(Default)]
pub(super) struct Timing {
    pub next:Option<Instant>,pub first_resume:Option<Instant>,pub last_resume:Option<Instant>,
    pub last_update:Option<Instant>,pub last_draw:Option<Instant>,pub update_delta:f64,pub draw_delta:f64,
}
pub(super) fn reset_deadline(env:&mut Environment,controller:id) {
    let h=env.objc.borrow_mut::<GLKViewControllerHostObject>(controller);
    h.timing.next=None;
    if !h.paused {h.timing.last_resume=Some(Instant::now());}
}
pub(super) fn time(env:&Environment,controller:id,kind:u32)->f64 {
    let h=env.objc.borrow::<GLKViewControllerHostObject>(controller);
    match kind {
        0=>h.timing.update_delta,1=>h.timing.draw_delta,
        2=>h.timing.first_resume.map_or(0.0,|i|i.elapsed().as_secs_f64()),
        _=>h.timing.last_resume.map_or(0.0,|i|i.elapsed().as_secs_f64()),
    }
}
pub(super) fn pump(env:&mut Environment)->Option<Instant> {
    if env.framework_state.gl_kit.pumping {return None;}
    env.framework_state.gl_kit.pumping=true;
    let controllers=env.framework_state.gl_kit.controllers.clone();
    for &controller in &controllers {retain(env,controller);}
    let mut next:Option<Instant>=None;
    for controller in controllers {
        let due=tick(env,controller);
        if let Some(due)=due {next=Some(next.map_or(due,|n|n.min(due)));}
        release(env,controller);
    }
    env.framework_state.gl_kit.pumping=false;
    next
}
fn tick(env:&mut Environment,controller:id)->Option<Instant> {
    let h=env.objc.borrow::<GLKViewControllerHostObject>(controller);
    if h.paused {return None;}
    let (fps,deadline)=(h.preferred_frames_per_second.clamp(1,60),h.timing.next);
    let view=env.objc.borrow::<UIViewControllerHostObject>(controller).view;
    if view==nil {return None;}
    let window:id=msg![env;view window];if window==nil {return None;}
    let hidden:bool=msg![env;view isHidden];let window_hidden:bool=msg![env;window isHidden];
    if hidden || window_hidden {return None;}
    let class=env.objc.get_known_class("GLKView",&mut env.mem);
    let is_glk:bool=msg![env;view isKindOfClass:class];if !is_glk {return None;}
    let now=Instant::now();if deadline.is_some_and(|d|d>now) {return deadline;}
    if !drawable::bind(env,view) {return Some(now+Duration::from_secs_f64(1.0/fps as f64));}
    retain(env,view);
    let delegate=env.objc.borrow::<GLKViewHostObject>(view).delegate;
    if delegate==nil {()=msg![env;view setDelegate:controller];}
    ()=msg![env;view setEnableSetNeedsDisplay:false];
    {
        let h=env.objc.borrow_mut::<GLKViewControllerHostObject>(controller);
        h.timing.first_resume.get_or_insert(now);h.timing.last_resume.get_or_insert(now);
        h.timing.update_delta=h.timing.last_update.map_or(0.0,|i|now.duration_since(i).as_secs_f64());
        h.timing.last_update=Some(now);
    }
    if let Some(selector)=env.objc.lookup_selector("update") {
        let responds:bool=msg![env;controller respondsToSelector:selector];
        if responds {()=msg![env;controller update];}
    }
    let delegate=env.objc.borrow::<GLKViewControllerHostObject>(controller).delegate;
    if delegate!=nil {
        if let Some(selector)=env.objc.lookup_selector("glkViewControllerUpdate:") {
            let responds:bool=msg![env;delegate respondsToSelector:selector];
            if responds {()=msg![env;delegate glkViewControllerUpdate:controller];}
        }
    }
    let view_alive=ObjC::read_isa(view,&env.mem)!=nil
        && env.objc.borrow::<UIViewControllerHostObject>(controller).view==view
        && !env.objc.borrow::<GLKViewControllerHostObject>(controller).paused;
    if view_alive {
        let draw_time=Instant::now();
        {
            let h=env.objc.borrow_mut::<GLKViewControllerHostObject>(controller);
            h.timing.draw_delta=h.timing.last_draw.map_or(0.0,|i|draw_time.duration_since(i).as_secs_f64());
        }
        if drawable::display(env,view) {
            let h=env.objc.borrow_mut::<GLKViewControllerHostObject>(controller);
            h.frames_displayed=h.frames_displayed.saturating_add(1);h.timing.last_draw=Some(draw_time);
        }
    }
    release(env,view);
    let due=(now+Duration::from_secs_f64(1.0/fps as f64)).max(Instant::now());
    env.objc.borrow_mut::<GLKViewControllerHostObject>(controller).timing.next=Some(due);
    Some(due)
}
