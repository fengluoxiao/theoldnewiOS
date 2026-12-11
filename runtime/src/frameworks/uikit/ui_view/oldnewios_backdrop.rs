/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy backdrop content ownership. Blur sampling is not implemented here;
//! original guest labels/controls remain in their real content view hierarchy.
use super::UIViewHostObject;
use crate::{
    frameworks::core_graphics::CGRect,
    objc::{
        id, impl_HostObject_with_superclass, msg, msg_class, msg_super, nil, objc_classes, release,
        ClassExports, NSZonePtr,
    },
    Environment,
};
#[derive(Default)]
struct Backdrop {
    superclass: UIViewHostObject,
    content: id,
    style: i32,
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
        let this:id=msg_super![env;this initWithFrame:frame];
        content(env,this);this
    }
    - (id)initWithPrivateStyle:(i32)style{
        let frame=CGRect::default();let this:id=msg![env;this initWithFrame:frame];
        env.objc.borrow_mut::<Backdrop>(this).style=style;this
    }
    - (id)initWithFrame:(CGRect)frame privateStyle:(i32)style{
        let this:id=msg![env;this initWithFrame:frame];
        env.objc.borrow_mut::<Backdrop>(this).style=style;this
    }
    - (id)contentView{content(env,this)}
    - (i32)style{env.objc.borrow::<Backdrop>(this).style}
    - (())layoutSubviews{
        ()=msg_super![env;this layoutSubviews];
        let content=content(env,this);let bounds:CGRect=msg![env;this bounds];
        ()=msg![env;content setFrame:bounds];
    }
    @end
};
