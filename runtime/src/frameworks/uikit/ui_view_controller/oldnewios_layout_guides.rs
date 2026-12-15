/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy layout-support objects describe real bars in the child's coordinates.
use super::*;
use crate::frameworks::{core_graphics::{CGFloat,CGPoint},uikit::ui_geometry::UIEdgeInsets};

#[derive(Default)]
pub(super) struct State {
    top: id,
    bottom: id,
    adjustment: UIEdgeInsets,
}
fn bar_length(env:&mut Environment,view:id,bar:id,top:bool)->CGFloat {
    if bar==nil{return 0.0;}
    let hidden:bool=msg![env;bar isHidden];if hidden{return 0.0;}
    let parent:id=msg![env;bar superview];if parent==nil{return 0.0;}
    let bounds:CGRect=msg![env;bar bounds];
    let edge=CGPoint{x:bounds.origin.x,y:bounds.origin.y+if top{bounds.size.height}else{0.0}};
    let point:CGPoint=msg![env;bar convertPoint:edge toView:view];
    let bounds:CGRect=msg![env;view bounds];
    if top{(point.y-bounds.origin.y).clamp(0.0,bounds.size.height.max(0.0))}
    else{(bounds.origin.y+bounds.size.height-point.y).clamp(0.0,bounds.size.height.max(0.0))}
}
pub(crate) fn update(env:&mut Environment,controller:id) {
    let h=env.objc.borrow::<UIViewControllerHostObject>(controller);
    let (view,top,bottom,adjustment)=(h.view,h.guides.top,h.guides.bottom,h.guides.adjustment);
    if view==nil||(top==nil&&bottom==nil){return;}
    let bounds:CGRect=msg![env;view bounds];
    let nav:id=msg![env;controller navigationController];
    let mut top_length=0.0f32;let mut bottom_length=0.0f32;
    let app:id=msg_class![env;UIApplication sharedApplication];
    let status:CGRect=msg![env;app statusBarFrame];
    let window:id=msg![env;view window];
    if window!=nil&&status.size.height>0.0{
        let edge=CGPoint{x:status.origin.x,y:status.origin.y+status.size.height};
        let edge:CGPoint=msg![env;window convertPoint:edge toView:view];
        top_length=(edge.y-bounds.origin.y).clamp(0.0,bounds.size.height.max(0.0));
    }
    if nav!=nil {
        let bar:id=msg![env;nav navigationBar];top_length=top_length.max(bar_length(env,view,bar,true));
        let hidden:bool=msg![env;nav isToolbarHidden];
        if !hidden{let bar:id=msg![env;nav toolbar];bottom_length=bar_length(env,view,bar,false);}
    }
    let tabs:id=msg![env;controller tabBarController];
    if tabs!=nil{let bar:id=msg![env;tabs tabBar];bottom_length=bottom_length.max(bar_length(env,view,bar,false));}
    let top_length=(top_length+adjustment.top).clamp(0.0,bounds.size.height.max(0.0));
    let bottom_length=(bottom_length+adjustment.bottom).clamp(0.0,bounds.size.height.max(0.0));
    for (guide,length,y) in [(top,top_length,bounds.origin.y),(bottom,bottom_length,bounds.origin.y+bounds.size.height-bottom_length)] {
        if guide==nil{continue;}
        let frame=CGRect{origin:CGPoint{x:bounds.origin.x,y},size:CGSize{width:bounds.size.width,height:length}};
        ()=msg![env;guide setFrame:frame];
        let parent:id=msg![env;guide superview];if parent!=view{()=msg![env;view addSubview:guide];}
    }
}
pub(super) fn guide(env:&mut Environment,controller:id,top:bool)->id {
    let h=&env.objc.borrow::<UIViewControllerHostObject>(controller).guides;
    let mut value=if top{h.top}else{h.bottom};
    if value==nil {
        value=msg_class![env;_OldNewiOSLayoutSupport new];
        ()=msg![env;value setUserInteractionEnabled:false];
        let h=&mut env.objc.borrow_mut::<UIViewControllerHostObject>(controller).guides;
        if top{h.top=value;}else{h.bottom=value;}
    }
    update(env,controller);value
}
pub(super) fn adjustment(env:&Environment,controller:id)->UIEdgeInsets {
    env.objc.borrow::<UIViewControllerHostObject>(controller).guides.adjustment
}
pub(super) fn set_adjustment(env:&mut Environment,controller:id,value:UIEdgeInsets) {
    if adjustment(env,controller)==value{return;}
    env.objc.borrow_mut::<UIViewControllerHostObject>(controller).guides.adjustment=value;
    update(env,controller);
    let view=env.objc.borrow::<UIViewControllerHostObject>(controller).view;
    if view!=nil{()=msg![env;view setNeedsLayout];}
}
pub(super) fn dispose(env:&mut Environment,controller:id) {
    let state=std::mem::take(&mut env.objc.borrow_mut::<UIViewControllerHostObject>(controller).guides);
    release(env,state.top);release(env,state.bottom);
}
pub(crate) const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation _OldNewiOSLayoutSupport:UIView
- (CGFloat)length{let bounds:CGRect=msg![env;this bounds];bounds.size.height}
@end
};
