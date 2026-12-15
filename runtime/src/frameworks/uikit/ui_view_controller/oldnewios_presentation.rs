/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Presentation objects and noninteractive transition contexts describe the
//! actual guest window, views and animation lifecycle. No replacement pages.
use super::*;
use crate::{abi::{CallFromHost,GuestFunction},libc::blocks,mem::{ConstVoidPtr,MutPtr}};
use std::time::Instant;
#[derive(Default)]
pub(super) struct State{pub presentation:id,pub transition:id,pub delegate:MutPtr<id>}
#[derive(Default)]
struct Presentation{presented:MutPtr<id>,presenting:MutPtr<id>,delegate:MutPtr<id>}
impl HostObject for Presentation{}
struct Transition{from:MutPtr<id>,to:MutPtr<id>,container:id,started:Instant,duration:f64,dismissing:bool,done:bool,cancelled:bool,animator:id,started_animation:bool,initial:[CGRect;2],completions:Vec<ConstVoidPtr>,zero:Vec<ConstVoidPtr>}
impl Default for Transition{fn default()->Self{Self{from:MutPtr::null(),to:MutPtr::null(),container:nil,started:Instant::now(),duration:0.0,dismissing:false,done:false,cancelled:false,animator:nil,started_animation:false,initial:[CGRect::default();2],completions:Vec::new(),zero:Vec::new()}}}
impl HostObject for Transition{}
fn weak(env:&mut Environment,value:id)->MutPtr<id>{let slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,value);slot}
fn read(env:&mut Environment,slot:MutPtr<id>)->id{if slot.is_null(){nil}else{let value=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,value)}}
fn destroy(env:&mut Environment,slot:MutPtr<id>){if !slot.is_null(){crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}}
fn invoke(env:&mut Environment,block:ConstVoidPtr,context:id){if block.is_null(){return;}let invoke:u32=env.mem.read(block.cast::<u32>()+3);let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,context));}
pub(super) fn presentation(env:&mut Environment,controller:id)->id{
    let h=env.objc.borrow::<UIViewControllerHostObject>(controller);if h.presentation.presentation!=nil{return h.presentation.presentation;}
    let presenter=h.presenting_view_controller;let delegate=h.presentation.delegate;if presenter==nil{return nil;}
    let delegate=read(env,delegate);
    let value=if delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"presentationControllerForPresentedViewController:presentingViewController:sourceViewController:"){
        msg![env;delegate presentationControllerForPresentedViewController:controller presentingViewController:presenter sourceViewController:presenter]
    }else{nil};
    let value=if value!=nil{retain(env,value)}else{let value:id=msg_class![env;UIPresentationController alloc];msg![env;value initWithPresentedViewController:controller presentingViewController:presenter]};
    env.objc.borrow_mut::<UIViewControllerHostObject>(controller).presentation.presentation=value;value
}
pub(super) fn coordinator(env:&mut Environment,controller:id)->id{
    let mut current=controller;let mut seen=std::collections::HashSet::new();while current!=nil&&seen.insert(current){
        let h=env.objc.borrow::<UIViewControllerHostObject>(current);let value=h.presentation.transition;
        if value!=nil&&!env.objc.borrow::<Transition>(value).done{return value;}
        current=msg![env;current parentViewController];
    }nil
}
fn set_transition(env:&mut Environment,controller:id,value:id){retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<UIViewControllerHostObject>(controller).presentation.transition,value);release(env,old);}
pub(super) fn begin(env:&mut Environment,presenter:id,modal:id,container:id,animated:bool,dismissing:bool){
    let class=env.objc.get_known_class("ONViewControllerTransition",&mut env.mem);
    let from=weak(env,if dismissing{modal}else{presenter});let to=weak(env,if dismissing{presenter}else{modal});retain(env,container);
    let a=if dismissing{modal}else{presenter};let b=if dismissing{presenter}else{modal};let av:id=msg![env;a view];let bv:id=msg![env;b view];
    let initial=[msg![env;av frame],msg![env;bv frame]];
    let transition=env.objc.alloc_object(class,Box::new(Transition{from,to,container,dismissing,initial,..Default::default()}),&mut env.mem);
    set_transition(env,presenter,transition);set_transition(env,modal,transition);
    env.framework_state.uikit.pending_modal.transitions.push(transition);
    if animated{
        let slot=env.objc.borrow::<UIViewControllerHostObject>(modal).presentation.delegate;let delegate=read(env,slot);retain(env,delegate);
        let animator=if dismissing&&delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"animationControllerForDismissedController:"){msg![env;delegate animationControllerForDismissedController:modal]}
        else if !dismissing&&delegate!=nil&&env.objc.object_has_method_named(&env.mem,delegate,"animationControllerForPresentedController:presentingController:sourceController:"){msg![env;delegate animationControllerForPresentedController:modal presentingController:presenter sourceController:presenter]}else{nil};
        retain(env,animator);env.objc.borrow_mut::<Transition>(transition).animator=animator;
        if animator!=nil{let duration:f64=msg![env;animator transitionDuration:transition];if duration.is_finite()&&duration>=0.0{env.objc.borrow_mut::<Transition>(transition).duration=duration;}}
        release(env,delegate);
        if animator==nil{log!("[HOST-TRANSITION] no guest animator; preserving presentation without a synthetic animation");}
    }
    let pc=presentation(env,modal);retain(env,pc);
    if dismissing{()=msg![env;pc dismissalTransitionWillBegin];}else{()=msg![env;pc presentationTransitionWillBegin];}
    release(env,pc);
}
pub(super) fn animate(env:&mut Environment,modal:id,_dismissing:bool){
    let transition=coordinator(env,modal);if transition==nil{return;}let h=env.objc.borrow_mut::<Transition>(transition);let animator=h.animator;if h.started_animation{return;}h.started_animation=true;h.started=Instant::now();
    if animator==nil{retain(env,transition);finish(env,transition,true);release(env,transition);return;}
    retain(env,animator);retain(env,transition);()=msg![env;animator animateTransition:transition];release(env,transition);release(env,animator);
}
pub(super) fn complete_block(env:&mut Environment,controller:id,block:ConstVoidPtr){
    let transition=coordinator(env,controller);if transition==nil{blocks::invoke(env,block.cast_mut().cast());}
    else{let block=blocks::copy(env,block);env.objc.borrow_mut::<Transition>(transition).zero.push(block);}
}
fn finish(env:&mut Environment,value:id,completed:bool){
    let h=env.objc.borrow_mut::<Transition>(value);if h.done{return;}h.done=true;
    h.cancelled=!completed;let(from,to,dismissing,animator,completions,zero)=(h.from,h.to,h.dismissing,h.animator,std::mem::take(&mut h.completions),std::mem::take(&mut h.zero));
    let from=read(env,from);let to=read(env,to);retain(env,from);retain(env,to);
    let(presenter,modal)=if dismissing{(to,from)}else{(from,to)};
    if modal!=nil{
        let pc=presentation(env,modal);retain(env,pc);
        if dismissing&&completed{
            let view:id=msg![env;modal view];()=msg![env;view removeFromSuperview];()=msg![env;modal endAppearanceTransition];
            ()=msg![env;pc dismissalTransitionDidEnd:true];
            env.objc.borrow_mut::<UIViewControllerHostObject>(modal).presenting_view_controller=nil;
            if presenter!=nil&&env.objc.borrow::<UIViewControllerHostObject>(presenter).presented_view_controller==modal{env.objc.borrow_mut::<UIViewControllerHostObject>(presenter).presented_view_controller=nil;release(env,modal);}
            let old=std::mem::replace(&mut env.objc.borrow_mut::<UIViewControllerHostObject>(modal).presentation.presentation,nil);release(env,old);
        }else if dismissing{()=msg![env;modal beginAppearanceTransition:true animated:true];()=msg![env;modal endAppearanceTransition];()=msg![env;pc dismissalTransitionDidEnd:false];}
        else if completed{()=msg![env;modal endAppearanceTransition];()=msg![env;pc presentationTransitionDidEnd:true];}
        else{let view:id=msg![env;modal view];()=msg![env;view removeFromSuperview];()=msg![env;modal beginAppearanceTransition:false animated:true];()=msg![env;modal endAppearanceTransition];()=msg![env;pc presentationTransitionDidEnd:false];env.objc.borrow_mut::<UIViewControllerHostObject>(modal).presenting_view_controller=nil;if presenter!=nil&&env.objc.borrow::<UIViewControllerHostObject>(presenter).presented_view_controller==modal{env.objc.borrow_mut::<UIViewControllerHostObject>(presenter).presented_view_controller=nil;release(env,modal);}}
        release(env,pc);
    }
    for controller in [from,to]{if controller!=nil&&env.objc.borrow::<UIViewControllerHostObject>(controller).presentation.transition==value{set_transition(env,controller,nil);}}
    if animator!=nil&&env.objc.object_has_method_named(&env.mem,animator,"animationEnded:"){()=msg![env;animator animationEnded:completed];}
    for block in completions{invoke(env,block,value);blocks::release_block(env,block);}for block in zero{blocks::invoke(env,block.cast_mut().cast());blocks::release_block(env,block);}
    release(env,from);release(env,to);
}
pub(crate) fn flush(env:&mut Environment){
    let transitions=env.framework_state.uikit.pending_modal.transitions.clone();for &t in &transitions{retain(env,t);}
    for t in transitions{let h=env.objc.borrow::<Transition>(t);if !h.done&&h.animator==nil{finish(env,t,true);}if env.objc.borrow::<Transition>(t).done{let list=&mut env.framework_state.uikit.pending_modal.transitions;if let Some(i)=list.iter().position(|&v|v==t){list.remove(i);release(env,t);}}release(env,t);}
}
pub(super) fn dismiss(env:&mut Environment,controller:id,animated:bool){
    super::oldnewios_modal::forget(env,controller);
    let h=env.objc.borrow::<UIViewControllerHostObject>(controller);let modal=h.presented_view_controller;let presenter=h.presenting_view_controller;
    if modal==nil{if presenter!=nil{dismiss(env,presenter,animated);}return;}
    if coordinator(env,modal)!=nil{flush(env);if coordinator(env,modal)!=nil{return;}}
    let view:id=msg![env;modal view];let container:id=msg![env;view superview];
    begin(env,controller,modal,container,animated,true);()=msg![env;modal beginAppearanceTransition:false animated:animated];animate(env,modal,true);
}
pub(super) fn dispose(env:&mut Environment,controller:id){let state=std::mem::take(&mut env.objc.borrow_mut::<UIViewControllerHostObject>(controller).presentation);release(env,state.presentation);release(env,state.transition);destroy(env,state.delegate);}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation UIPresentationController:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Presentation>::default(),&mut env.mem)}
- (id)initWithPresentedViewController:(id)presented presentingViewController:(id)presenting{let a=weak(env,presented);let b=weak(env,presenting);let h=env.objc.borrow_mut::<Presentation>(this);h.presented=a;h.presenting=b;this}
- (id)presentedViewController{let slot=env.objc.borrow::<Presentation>(this).presented;read(env,slot)}
- (id)presentingViewController{let slot=env.objc.borrow::<Presentation>(this).presenting;read(env,slot)}
- (id)presentedView{let c:id=msg![env;this presentedViewController];msg![env;c view]}
- (id)containerView{let view:id=msg![env;this presentedView];let window:id=msg![env;view window];if window!=nil{return window;}let c:id=msg![env;this presentingViewController];let view:id=msg![env;c view];msg![env;view window]}
- (CGRect)frameOfPresentedViewInContainerView{let container:id=msg![env;this containerView];msg![env;container bounds]}
- (UIModalPresentationStyle)presentationStyle{let c:id=msg![env;this presentedViewController];msg![env;c modalPresentationStyle]}
- (bool)shouldPresentInFullscreen{let style:UIModalPresentationStyle=msg![env;this presentationStyle];style==0}
- (bool)shouldRemovePresentersView{false}
- (id)delegate{let slot=env.objc.borrow::<Presentation>(this).delegate;read(env,slot)}
- (())setDelegate:(id)value{let slot=env.objc.borrow::<Presentation>(this).delegate;if slot.is_null(){let slot=weak(env,value);env.objc.borrow_mut::<Presentation>(this).delegate=slot;}else{crate::objc::weak::objc_storeWeak(env,slot,value);}}
- (())containerViewWillLayoutSubviews{let view:id=msg![env;this presentedView];let frame:CGRect=msg![env;this frameOfPresentedViewInContainerView];()=msg![env;view setFrame:frame];}
- (())containerViewDidLayoutSubviews{}
- (())presentationTransitionWillBegin{}
- (())presentationTransitionDidEnd:(bool)_completed{}
- (())dismissalTransitionWillBegin{}
- (())dismissalTransitionDidEnd:(bool)_completed{}
- (())dealloc{let h=env.objc.borrow::<Presentation>(this);let slots=[h.presented,h.presenting,h.delegate];for slot in slots{destroy(env,slot);}env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation ONViewControllerTransition:NSObject
- (f64)transitionDuration{env.objc.borrow::<Transition>(this).duration}
- (bool)isAnimated{env.objc.borrow::<Transition>(this).duration>0.0}
- (bool)isInteractive{false}
- (bool)initiallyInteractive{false}
- (bool)isCancelled{env.objc.borrow::<Transition>(this).cancelled}
- (bool)transitionWasCancelled{env.objc.borrow::<Transition>(this).cancelled}
- (())completeTransition:(bool)completed{retain(env,this);finish(env,this,completed);release(env,this);}
- (CGRect)initialFrameForViewController:(id)controller{let h=env.objc.borrow::<Transition>(this);let(a,b,initial)=(h.from,h.to,h.initial);let a=read(env,a);let b=read(env,b);if controller==a{initial[0]}else if controller==b{initial[1]}else{CGRect::default()}}
- (CGRect)finalFrameForViewController:(id)controller{let h=env.objc.borrow::<Transition>(this);let to=h.to;let dismissing=h.dismissing;let to=read(env,to);if controller==to&&!dismissing{let pc=presentation(env,controller);msg![env;pc frameOfPresentedViewInContainerView]}else{let view:id=msg![env;controller view];msg![env;view frame]}}
- (f64)percentComplete{let h=env.objc.borrow::<Transition>(this);if h.done||h.duration==0.0{1.0}else{(h.started.elapsed().as_secs_f64()/h.duration).clamp(0.0,1.0)}}
- (f64)completionVelocity{1.0}
- (i32)completionCurve{0}
- (id)containerView{env.objc.borrow::<Transition>(this).container}
- (id)viewControllerForKey:(id)key{let name=to_rust_string(env,key).into_owned();let h=env.objc.borrow::<Transition>(this);let slot=match name.as_str(){"UITransitionContextFromViewController"=>h.from,"UITransitionContextToViewController"=>h.to,_=>MutPtr::null()};read(env,slot)}
- (id)viewForKey:(id)key{let name=to_rust_string(env,key).into_owned();let name=match name.as_str(){"UITransitionContextFromView"=>"UITransitionContextFromViewController","UITransitionContextToView"=>"UITransitionContextToViewController",_=>return nil};let key=get_static_str(env,name);let c:id=msg![env;this viewControllerForKey:key];msg![env;c view]}
- (bool)animateAlongsideTransition:(ConstVoidPtr)animation completion:(ConstVoidPtr)completion{
    if env.objc.borrow::<Transition>(this).done{return false;}
    let animation=blocks::copy(env,animation);let completion=blocks::copy(env,completion);if !completion.is_null(){env.objc.borrow_mut::<Transition>(this).completions.push(completion);}
    let duration=env.objc.borrow::<Transition>(this).duration;
    let context=crate::mem::MutVoidPtr::null();()=msg_class![env;UIView beginAnimations:nil context:context];()=msg_class![env;UIView setAnimationDuration:duration];invoke(env,animation,this);()=msg_class![env;UIView commitAnimations];blocks::release_block(env,animation);true
}
- (bool)animateAlongsideTransitionInView:(id)_view animation:(ConstVoidPtr)animation completion:(ConstVoidPtr)completion{msg![env;this animateAlongsideTransition:animation completion:completion]}
- (())dealloc{let h=env.objc.borrow_mut::<Transition>(this);let(a,b,c,animator)=(h.from,h.to,h.container,h.animator);let blocks=std::mem::take(&mut h.completions);let zero=std::mem::take(&mut h.zero);for block in blocks.into_iter().chain(zero){crate::libc::blocks::release_block(env,block);}destroy(env,a);destroy(env,b);release(env,c);release(env,animator);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
