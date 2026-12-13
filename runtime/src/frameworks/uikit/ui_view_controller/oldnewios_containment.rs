/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UIKit containment ownership and balanced manual appearance transitions.
use super::*;
use crate::frameworks::foundation::ns_array;
use crate::frameworks::core_graphics::CGSize;

#[derive(Default)]
pub(super) struct State {
    children: Vec<id>,
    frames: Vec<Transition>,
    serial: u64,
    target: Option<(bool, bool)>,
    preferred_content_size: CGSize,
    trait_overrides: Vec<(id,id)>,
}
pub(super) fn trait_override(env:&Environment,this:id,child:id)->id {
    env.objc.borrow::<UIViewControllerHostObject>(this).containment.trait_overrides.iter()
        .find(|(key,_)|*key==child).map_or(nil,|(_,value)|*value)
}
pub(super) fn set_trait_override(env:&mut Environment,this:id,child:id,traits:id) {
    let previous=trait_override(env,this,child);if previous==traits{return;}
    let owned:id=msg![env;traits copy];
    let values=&mut env.objc.borrow_mut::<UIViewControllerHostObject>(this).containment.trait_overrides;
    values.retain(|(key,_)|*key!=child);if owned!=nil{values.push((child,owned));}release(env,previous);
    let view=env.objc.borrow::<UIViewControllerHostObject>(child).view;
    if view!=nil{()=msg![env;view setNeedsLayout];}
}
pub(super) fn preferred_size(env:&Environment,this:id)->CGSize {
    env.objc.borrow::<UIViewControllerHostObject>(this).containment.preferred_content_size
}
pub(super) fn set_preferred_size(env:&mut Environment,this:id,size:CGSize) {
    if preferred_size(env,this)==size{return;}
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"preferredContentSize");
    ()=msg![env;this willChangeValueForKey:key];
    env.objc.borrow_mut::<UIViewControllerHostObject>(this).containment.preferred_content_size=size;
    ()=msg![env;this didChangeValueForKey:key];
    let parent=env.objc.borrow::<UIViewControllerHostObject>(this).parent_view_controller;
    if parent!=nil {()=msg![env;parent preferredContentSizeDidChangeForChildContentContainer:this];}
}
pub(super) fn content_scroll_view(env:&mut Environment,this:id)->id {
    // Inspect the already loaded hierarchy. A measurement request must not
    // recursively load another controller or guess between independent lists.
    let root=env.objc.borrow::<UIViewControllerHostObject>(this).view;
    if root==nil{return nil;}
    let class=env.objc.get_known_class("UIScrollView",&mut env.mem);
    let mut pending=vec![root];let mut found=Vec::new();
    while let Some(view)=pending.pop(){
        let scroll:bool=msg![env;view isKindOfClass:class];
        if scroll{found.push(view);continue;}
        let children:id=msg![env;view subviews];let count:u32=msg![env;children count];
        for index in 0..count{let child:id=msg![env;children objectAtIndex:index];pending.push(child);}
    }
    if found.len()==1{found[0]}else{nil}
}
struct Transition {
    serial: u64,
    forwarded: Vec<id>,
}
pub(super) fn children(env: &mut Environment, this: id) -> id {
    let children = env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .containment
        .children
        .clone();
    for &child in &children {
        retain(env, child);
    }
    let array = ns_array::from_vec(env, children);
    autorelease(env, array)
}
pub(super) fn add(env: &mut Environment, this: id, child: id) {
    assert_ne!(child, nil, "A child view controller must not be nil");
    let mut ancestor = this;
    while ancestor != nil {
        assert_ne!(
            ancestor, child,
            "View controller containment must not form a cycle"
        );
        ancestor = env
            .objc
            .borrow::<UIViewControllerHostObject>(ancestor)
            .parent_view_controller;
    }
    if env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .containment
        .children
        .contains(&child)
    {
        return;
    }
    retain(env, child);
    let previous = env
        .objc
        .borrow::<UIViewControllerHostObject>(child)
        .parent_view_controller;
    if previous != nil && previous != this {
        remove(env, child);
    }
    () = msg![env;child willMoveToParentViewController:this];
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(child)
        .parent_view_controller = this;
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .containment
        .children
        .push(child);
    // The container sends didMove after installing the child's view.
}
pub(super) fn remove(env: &mut Environment, this: id) {
    let parent = env
        .objc
        .borrow::<UIViewControllerHostObject>(this)
        .parent_view_controller;
    if parent == nil {
        return;
    }
    set_trait_override(env,parent,this,nil);
    retain(env, this);
    () = msg![env;this willMoveToParentViewController:nil];
    let children = &mut env
        .objc
        .borrow_mut::<UIViewControllerHostObject>(parent)
        .containment
        .children;
    let owned = children
        .iter()
        .position(|&child| child == this)
        .map(|i| children.remove(i));
    env.objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .parent_view_controller = nil;
    () = msg![env;this didMoveToParentViewController:nil];
    if owned.is_some() {
        release(env, this);
    }
    release(env, this);
}
pub(super) fn begin(env: &mut Environment, this: id, appearing: bool, animated: bool) {
    retain(env, this);
    let (serial, notify) = {
        let state = &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment;
        let notify = state.frames.is_empty() || state.target.is_none_or(|t| t.0 != appearing);
        state.serial += 1;
        let serial = state.serial;
        state.frames.push(Transition {
            serial,
            forwarded: Vec::new(),
        });
        state.target = Some((appearing, animated));
        (serial, notify)
    };
    if notify {
        if appearing {
            let _: id = msg![env;this view];
            () = msg![env;this viewWillAppear:animated];
        } else {
            () = msg![env;this viewWillDisappear:animated];
        }
    }
    let forwards: bool = msg![env;this shouldAutomaticallyForwardAppearanceMethods];
    let legacy: bool =
        msg![env;this automaticallyForwardAppearanceAndRotationMethodsToChildViewControllers];
    if forwards && legacy {
        let children = env
            .objc
            .borrow::<UIViewControllerHostObject>(this)
            .containment
            .children
            .clone();
        for &child in &children {
            retain(env, child);
        }
        for child in children {
            // Callbacks may synchronously finish or replace this transition.
            let present = env
                .objc
                .borrow::<UIViewControllerHostObject>(this)
                .containment
                .frames
                .iter()
                .any(|f| f.serial == serial);
            if !present {
                release(env, child);
                continue;
            }
            env.objc
                .borrow_mut::<UIViewControllerHostObject>(this)
                .containment
                .frames
                .iter_mut()
                .find(|f| f.serial == serial)
                .unwrap()
                .forwarded
                .push(child);
            () = msg![env;child beginAppearanceTransition:appearing animated:animated];
        }
    }
    release(env, this);
}
pub(super) fn end(env: &mut Environment, this: id) {
    let Some(frame) = env
        .objc
        .borrow_mut::<UIViewControllerHostObject>(this)
        .containment
        .frames
        .pop()
    else {
        return;
    };
    retain(env, this);
    let target = {
        let state = &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment;
        if state.frames.is_empty() {
            state.target.take()
        } else {
            None
        }
    };
    if let Some((appearing, animated)) = target {
        if appearing {
            () = msg![env;this viewDidAppear:animated];
        } else {
            () = msg![env;this viewDidDisappear:animated];
        }
    }
    for child in frame.forwarded {
        () = msg![env;child endAppearanceTransition];
        release(env, child);
    }
    release(env, this);
}
pub(super) fn dispose(env: &mut Environment, this: id) {
    let state = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UIViewControllerHostObject>(this)
            .containment,
    );
    for (_,traits) in state.trait_overrides {release(env,traits);}
    for frame in state.frames {
        for child in frame.forwarded {
            release(env, child);
        }
    }
    for child in state.children {
        if env
            .objc
            .borrow::<UIViewControllerHostObject>(child)
            .parent_view_controller
            == this
        {
            env.objc
                .borrow_mut::<UIViewControllerHostObject>(child)
                .parent_view_controller = nil;
        }
        release(env, child);
    }
}
