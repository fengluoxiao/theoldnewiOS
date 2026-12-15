/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy MPVolumeSlider retains its real UISlider/guest-subclass hierarchy,
//! while system media-volume changes use public host MPVolumeView controls.
use super::*;
use crate::frameworks::uikit::ui_view::ui_control::{ui_slider::UISliderHostObject,UIControlEventValueChanged};
use crate::frameworks::uikit::ui_geometry::UIEdgeInsets;
use crate::objc::{impl_HostObject_with_superclass,msg_super};
#[derive(Default)]
struct VolumeSlider {superclass:UISliderHostObject,style:i32,player:id,delegate:MutPtr<id>,category:id,insets:UIEdgeInsets}
impl_HostObject_with_superclass!(VolumeSlider);
fn initialize(env:&mut Environment,this:id,style:i32)->id {
    env.objc.borrow_mut::<VolumeSlider>(this).style=style;
    let slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,this);
    env.framework_state.media_player.native_media.volume_sliders.push(slot);
    crate::frameworks::celestial::prepare_volume(env);
    let value=crate::frameworks::celestial::output_volume().unwrap_or(0.0);
    // A host-originated update bypasses the public volume-setting override.
    ()=msg![env;this _onNativeSystemVolume:value];
    let action=env.objc.register_host_selector("_onNativeVolumeValueChanged:".into(),&mut env.mem);
    ()=msg![env;this addTarget:this action:action forControlEvents:UIControlEventValueChanged];
    this
}
pub(crate) fn system_changed(env:&mut Environment,value:f32) {
    let slots=env.framework_state.media_player.native_media.volume_sliders.clone();
    for slot in slots {
        let slider=crate::objc::weak::objc_loadWeakRetained(env,slot);
        if slider==nil{continue;}
        let tracking:bool=msg![env;slider isTracking];
        if !tracking {()=msg![env;slider _onNativeSystemVolume:value];}
        release(env,slider);
    }
}
pub(crate) const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation MPVolumeSlider:UISlider
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<VolumeSlider>::default(),&mut env.mem)}
- (id)initWithFrame:(CGRect)frame{msg![env;this initWithFrame:frame style:0i32]}
- (id)initWithFrame:(CGRect)frame style:(i32)style{let this:id=msg_super![env;this initWithFrame:frame];if this==nil{return nil;}initialize(env,this,style)}
- (i32)style{env.objc.borrow::<VolumeSlider>(this).style}
- (id)player{env.objc.borrow::<VolumeSlider>(this).player}
- (())setPlayer:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<VolumeSlider>(this).player,value);release(env,old);}
- (id)volumeAudioCategory{env.objc.borrow::<VolumeSlider>(this).category}
- (())setVolumeAudioCategory:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<VolumeSlider>(this).category,value);release(env,old);}
- (UIEdgeInsets)hitRectInsets{env.objc.borrow::<VolumeSlider>(this).insets}
- (())setHitRectInsets:(UIEdgeInsets)value{env.objc.borrow_mut::<VolumeSlider>(this).insets=value;}
- (CGRect)hitRect{let b:CGRect=msg![env;this bounds];let i=env.objc.borrow::<VolumeSlider>(this).insets;CGRect{origin:CGPoint{x:b.origin.x+i.left,y:b.origin.y+i.top},size:CGSize{width:b.size.width-i.left-i.right,height:b.size.height-i.top-i.bottom}}}
- (())setValue:(f32)value animated:(bool)animated{if value.is_finite(){let tracking:bool=msg![env;this isTracking];if !tracking{let _=crate::frameworks::celestial::set_output_volume(env,value.clamp(0.0,1.0));}()=msg_super![env;this setValue:value animated:animated];}}
- (())_onNativeVolumeValueChanged:(id)_sender{let value:f32=msg![env;this value];let _=crate::frameworks::celestial::set_output_volume(env,value);}
- (())_onNativeSystemVolume:(f32)value{()=msg_super![env;this setValue:value];}
- (())dealloc{let h=env.objc.borrow::<VolumeSlider>(this);let(player,category,delegate)=(h.player,h.category,h.delegate);release(env,player);release(env,category);if !delegate.is_null(){crate::objc::weak::objc_destroyWeak(env,delegate);env.mem.free(delegate.cast());}()=msg_super![env;this dealloc];}
@end
};
