/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Original content ownership with live backdrop sampling in the compositor.
use super::UIViewHostObject;
pub(crate) mod settings;
use crate::{
    frameworks::core_graphics::CGRect,
    objc::{
        id, impl_HostObject_with_superclass, msg, msg_class, msg_super, nil, objc_classes, release, retain,
        ClassExports, NSZonePtr,
    },
    Environment,
};
#[derive(Default)]
struct Backdrop {
    superclass: UIViewHostObject,
    content: id,
    style: i32,
    input_settings: id,
    autosizes: bool,
    group:id,
}
impl_HostObject_with_superclass!(Backdrop);
fn content(env: &mut Environment, this: id) -> id {
    let content = env.objc.borrow::<Backdrop>(this).content;
    if content != nil {
        return content;
    }
    let bounds: CGRect = msg![env;this bounds];
    let content: id = msg_class![env;UIView alloc];
    let content: id = msg![env;content initWithFrame:bounds];
    () = msg![env;content setAutoresizingMask:18u32];
    env.objc.borrow_mut::<Backdrop>(this).content = content;
    () = msg![env;this addSubview:content];
    release(env, content); // superview owns it, stored pointer is non-owning
    content
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation _UIBackdropView:UIView
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Backdrop>::default(),&mut env.mem)}
    - (id)initWithFrame:(CGRect)frame{
        msg![env;this initWithFrame:frame settings:nil]
    }
    - (id)initWithSettings:(id)settings {
        let frame=CGRect::default();
        msg![env;this initWithFrame:frame settings:settings]
    }
    - (id)initWithFrame:(CGRect)frame settings:(id)settings {
        msg![env;this initWithFrame:frame autosizesToFitSuperview:false settings:settings]
    }
    - (id)initWithFrame:(CGRect)frame autosizesToFitSuperview:(bool)autosizes settings:(id)settings {
        let this:id=msg_super![env;this initWithFrame:frame];
        if this==nil {return nil;}
        content(env,this);
        ()=msg![env;this setAutosizesToFitSuperview:autosizes];
        if autosizes {()=msg![env;this setAutoresizingMask:18u32];}
        ()=msg![env;this setInputSettings:settings];
        ()=msg![env;this setOpaque:false];
        ()=msg![env;this setUserInteractionEnabled:false];
        this
    }
    - (id)initWithStyle:(i32)style {msg![env;this initWithPrivateStyle:style]}
    - (id)initWithFrame:(CGRect)frame style:(i32)style {
        msg![env;this initWithFrame:frame privateStyle:style]
    }
    - (id)initWithPrivateStyle:(i32)style{
        let frame=CGRect::default();msg![env;this initWithFrame:frame privateStyle:style]
    }
    - (id)initWithFrame:(CGRect)frame privateStyle:(i32)style{
        let this:id=msg![env;this initWithFrame:frame autosizesToFitSuperview:false settings:nil];
        if this==nil {return nil;}
        let settings:id=msg_class![env;_UIBackdropViewSettings settingsForStyle:style];
        ()=msg![env;this setInputSettings:settings];env.objc.borrow_mut::<Backdrop>(this).style=style;this
    }
    - (id)contentView{content(env,this)}
    - (i32)style{env.objc.borrow::<Backdrop>(this).style}
    - (())setStyle:(i32)style {let settings:id=msg_class![env;_UIBackdropViewSettings settingsForStyle:style];()=msg![env;this setInputSettings:settings];env.objc.borrow_mut::<Backdrop>(this).style=style;}
    - (id)groupName{env.objc.borrow::<Backdrop>(this).group}
    - (())setGroupName:(id)value{let copied:id=msg![env;value copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Backdrop>(this).group,copied);release(env,old);let layer:id=msg![env;this layer];let group=if value==nil{None}else{Some(crate::frameworks::foundation::ns_string::to_rust_string(env,value).into_owned())};env.objc.borrow_mut::<crate::frameworks::core_animation::ca_layer::CALayerHostObject>(layer).effects.group=group;}
    - (id)inputSettings {env.objc.borrow::<Backdrop>(this).input_settings}
    - (())setInputSettings:(id)settings {
        retain(env,settings);
        let previous=std::mem::replace(&mut env.objc.borrow_mut::<Backdrop>(this).input_settings,settings);
        release(env,previous);
        if settings!=nil && env.objc.object_has_method_named(&env.mem,settings,"style") {
            let style:i32=msg![env;settings style];
            env.objc.borrow_mut::<Backdrop>(this).style=style;
        }
        let parameters=if settings==nil{None}else{Some(crate::frameworks::uikit::ui_image::oldnewios_effects::parameters(env,settings,true,true))};
        let layer:id=msg![env;this layer];crate::frameworks::core_animation::ca_layer::oldnewios_effects::set_backdrop(env,layer,parameters);
        ()=msg![env;this setNeedsLayout];
    }
    - (())applySettings:(id)settings {()=msg![env;this setInputSettings:settings];}
    - (())transitionToSettings:(id)settings {()=msg![env;this applySettings:settings];}
    - (bool)autosizesToFitSuperview {env.objc.borrow::<Backdrop>(this).autosizes}
    - (())setAutosizesToFitSuperview:(bool)value {env.objc.borrow_mut::<Backdrop>(this).autosizes=value;}
    - (())layoutSubviews{
        ()=msg_super![env;this layoutSubviews];
        let content=content(env,this);let bounds:CGRect=msg![env;this bounds];
        ()=msg![env;content setFrame:bounds];
    }
    - (())dealloc {
        let h=env.objc.borrow::<Backdrop>(this);let(settings,group)=(h.input_settings,h.group);
        release(env,settings);release(env,group);
        ()=msg_super![env;this dealloc];
    }
    @end
};
