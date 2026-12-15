/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Value model for backdrop effects. Guest categories/subclasses supply presets;
//! explicit parameters are preserved instead of guessing private style values.
use super::*;
use crate::objc::{autorelease, HostObject};
use std::collections::HashMap;
#[derive(Clone)]
struct Settings {style:i32, scalars:HashMap<&'static str,f32>,flags:HashMap<&'static str,bool>,objects:HashMap<&'static str,id>}
impl Default for Settings {
    fn default()->Self {Self{style:0,scalars:HashMap::from([("saturationDeltaFactor",1.0),("scale",1.0)]),flags:HashMap::from([("usesGrayscaleTintView",true)]),objects:HashMap::new()}}
}
impl HostObject for Settings {}
fn scalar(env:&Environment,this:id,key:&'static str)->f32{*env.objc.borrow::<Settings>(this).scalars.get(key).unwrap_or(&0.0)}
fn flag(env:&Environment,this:id,key:&'static str)->bool{*env.objc.borrow::<Settings>(this).flags.get(key).unwrap_or(&false)}
fn object(env:&Environment,this:id,key:&'static str)->id{*env.objc.borrow::<Settings>(this).objects.get(key).unwrap_or(&nil)}
fn set_object(env:&mut Environment,this:id,key:&'static str,value:id){retain(env,value);let old=env.objc.borrow_mut::<Settings>(this).objects.insert(key,value).unwrap_or(nil);release(env,old);}
fn copy_model(env:&mut Environment,this:id,model:id){
    if model==nil||model==this{return;}
    if env.objc.object_has_method_named(&env.mem,model,"blurRadius"){let value:f32=msg![env;model blurRadius];env.objc.borrow_mut::<Settings>(this).scalars.insert("blurRadius",value);}
    if env.objc.object_has_method_named(&env.mem,model,"saturationDeltaFactor"){let value:f32=msg![env;model saturationDeltaFactor];env.objc.borrow_mut::<Settings>(this).scalars.insert("saturationDeltaFactor",value);}
    if env.objc.object_has_method_named(&env.mem,model,"scale"){let value:f32=msg![env;model scale];env.objc.borrow_mut::<Settings>(this).scalars.insert("scale",value);}
    if env.objc.object_has_method_named(&env.mem,model,"grayscaleTintLevel"){let value:f32=msg![env;model grayscaleTintLevel];env.objc.borrow_mut::<Settings>(this).scalars.insert("grayscaleTintLevel",value);}
    if env.objc.object_has_method_named(&env.mem,model,"grayscaleTintAlpha"){let value:f32=msg![env;model grayscaleTintAlpha];env.objc.borrow_mut::<Settings>(this).scalars.insert("grayscaleTintAlpha",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorTintAlpha"){let value:f32=msg![env;model colorTintAlpha];env.objc.borrow_mut::<Settings>(this).scalars.insert("colorTintAlpha",value);}
    if env.objc.object_has_method_named(&env.mem,model,"darkeningTintAlpha"){let value:f32=msg![env;model darkeningTintAlpha];env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintAlpha",value);}
    if env.objc.object_has_method_named(&env.mem,model,"darkeningTintHue"){let value:f32=msg![env;model darkeningTintHue];env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintHue",value);}
    if env.objc.object_has_method_named(&env.mem,model,"darkeningTintSaturation"){let value:f32=msg![env;model darkeningTintSaturation];env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintSaturation",value);}
    if env.objc.object_has_method_named(&env.mem,model,"darkeningTintBrightness"){let value:f32=msg![env;model darkeningTintBrightness];env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintBrightness",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorBurnTintLevel"){let value:f32=msg![env;model colorBurnTintLevel];env.objc.borrow_mut::<Settings>(this).scalars.insert("colorBurnTintLevel",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorBurnTintAlpha"){let value:f32=msg![env;model colorBurnTintAlpha];env.objc.borrow_mut::<Settings>(this).scalars.insert("colorBurnTintAlpha",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorOffsetAlpha"){let value:f32=msg![env;model colorOffsetAlpha];env.objc.borrow_mut::<Settings>(this).scalars.insert("colorOffsetAlpha",value);}
    if env.objc.object_has_method_named(&env.mem,model,"usesGrayscaleTintView"){let value:bool=msg![env;model usesGrayscaleTintView];env.objc.borrow_mut::<Settings>(this).flags.insert("usesGrayscaleTintView",value);}
    if env.objc.object_has_method_named(&env.mem,model,"usesColorTintView"){let value:bool=msg![env;model usesColorTintView];env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorTintView",value);}
    if env.objc.object_has_method_named(&env.mem,model,"usesDarkeningTintView"){let value:bool=msg![env;model usesDarkeningTintView];env.objc.borrow_mut::<Settings>(this).flags.insert("usesDarkeningTintView",value);}
    if env.objc.object_has_method_named(&env.mem,model,"usesColorBurnTintView"){let value:bool=msg![env;model usesColorBurnTintView];env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorBurnTintView",value);}
    if env.objc.object_has_method_named(&env.mem,model,"usesColorOffset"){let value:bool=msg![env;model usesColorOffset];env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorOffset",value);}
    if env.objc.object_has_method_named(&env.mem,model,"appliesTintAndBlurSettings"){let value:bool=msg![env;model appliesTintAndBlurSettings];env.objc.borrow_mut::<Settings>(this).flags.insert("appliesTintAndBlurSettings",value);}
    if env.objc.object_has_method_named(&env.mem,model,"requiresColorStatistics"){let value:bool=msg![env;model requiresColorStatistics];env.objc.borrow_mut::<Settings>(this).flags.insert("requiresColorStatistics",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorTint"){let value:id=msg![env;model colorTint];set_object(env,this,"colorTint",value);}
    if env.objc.object_has_method_named(&env.mem,model,"legibleColor"){let value:id=msg![env;model legibleColor];set_object(env,this,"legibleColor",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorOffsetMatrix"){let value:id=msg![env;model colorOffsetMatrix];set_object(env,this,"colorOffsetMatrix",value);}
    if env.objc.object_has_method_named(&env.mem,model,"grayscaleTintMaskImage"){let value:id=msg![env;model grayscaleTintMaskImage];set_object(env,this,"grayscaleTintMaskImage",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorTintMaskImage"){let value:id=msg![env;model colorTintMaskImage];set_object(env,this,"colorTintMaskImage",value);}
    if env.objc.object_has_method_named(&env.mem,model,"darkeningTintMaskImage"){let value:id=msg![env;model darkeningTintMaskImage];set_object(env,this,"darkeningTintMaskImage",value);}
    if env.objc.object_has_method_named(&env.mem,model,"colorBurnTintMaskImage"){let value:id=msg![env;model colorBurnTintMaskImage];set_object(env,this,"colorBurnTintMaskImage",value);}
}
fn preset(env:&mut Environment,style:i32,quality:i32)->id {
    // 2010 is the reference UIKit UltraLight style, not an application ID.
    // Other styles retain explicit parameters without invented private presets.
    let class=if style==2010{"_UIBackdropViewSettingsUltraLight"}else{"_UIBackdropViewSettings"};
    let class=env.objc.get_known_class(class,&mut env.mem);
    let settings:id=msg![env;class alloc];let settings:id=msg![env;settings initWithDefaultValuesForGraphicsQuality:quality];
    env.objc.borrow_mut::<Settings>(settings).style=style;
    if style!=2010{log!("[BACKDROP-SETTINGS] style {} has no preset; explicit model parameters remain available",style);}
    autorelease(env,settings)
}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation _UIBackdropViewSettings:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Settings>::default(),&mut env.mem)}
+ (id)settingsForPrivateStyle:(i32)style graphicsQuality:(i32)quality{preset(env,style,quality)}
+ (id)settingsForPrivateStyle:(i32)style{preset(env,style,100)}
+ (id)settingsForStyle:(i32)style graphicsQuality:(i32)quality{preset(env,style,quality)}
+ (id)settingsForStyle:(i32)style{preset(env,style,100)}
- (id)initWithDefaultValues{()=msg![env;this setDefaultValues];this}
- (id)initWithDefaultValuesForGraphicsQuality:(i32)_quality{msg![env;this initWithDefaultValues]}
- (())setDefaultValues{let old=std::mem::take(env.objc.borrow_mut::<Settings>(this));for (_,v)in old.objects{release(env,v);}}
- (())restoreDefaultValues{()=msg![env;this setDefaultValues];}
- (())setValuesFromModel:(id)model{copy_model(env,this,model);}
- (id)copyWithZone:(NSZonePtr)_zone{let class:id=msg![env;this class];let copy:id=msg![env;class new];copy_model(env,copy,this);let style:i32=msg![env;this style];()=msg![env;copy setStyle:style];copy}
- (i32)style{env.objc.borrow::<Settings>(this).style}
- (())setStyle:(i32)value{env.objc.borrow_mut::<Settings>(this).style=value;}
- (i32)blurHardEdges{scalar(env,this,"blurHardEdges") as i32}
- (())setBlurHardEdges:(i32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("blurHardEdges",value as f32);}
- (f32)blurRadius{scalar(env,this,"blurRadius")}
- (())setBlurRadius:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("blurRadius",value);}
- (f32)saturationDeltaFactor{scalar(env,this,"saturationDeltaFactor")}
- (())setSaturationDeltaFactor:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("saturationDeltaFactor",value);}
- (f32)scale{scalar(env,this,"scale")}
- (())setScale:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("scale",value);}
- (f32)grayscaleTintLevel{scalar(env,this,"grayscaleTintLevel")}
- (())setGrayscaleTintLevel:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("grayscaleTintLevel",value);}
- (f32)grayscaleTintAlpha{scalar(env,this,"grayscaleTintAlpha")}
- (())setGrayscaleTintAlpha:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("grayscaleTintAlpha",value);}
- (f32)colorTintAlpha{scalar(env,this,"colorTintAlpha")}
- (())setColorTintAlpha:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("colorTintAlpha",value);}
- (f32)darkeningTintAlpha{scalar(env,this,"darkeningTintAlpha")}
- (())setDarkeningTintAlpha:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintAlpha",value);}
- (f32)darkeningTintHue{scalar(env,this,"darkeningTintHue")}
- (())setDarkeningTintHue:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintHue",value);}
- (f32)darkeningTintSaturation{scalar(env,this,"darkeningTintSaturation")}
- (())setDarkeningTintSaturation:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintSaturation",value);}
- (f32)darkeningTintBrightness{scalar(env,this,"darkeningTintBrightness")}
- (())setDarkeningTintBrightness:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("darkeningTintBrightness",value);}
- (f32)colorBurnTintLevel{scalar(env,this,"colorBurnTintLevel")}
- (())setColorBurnTintLevel:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("colorBurnTintLevel",value);}
- (f32)colorBurnTintAlpha{scalar(env,this,"colorBurnTintAlpha")}
- (())setColorBurnTintAlpha:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("colorBurnTintAlpha",value);}
- (f32)colorOffsetAlpha{scalar(env,this,"colorOffsetAlpha")}
- (())setColorOffsetAlpha:(f32)value{env.objc.borrow_mut::<Settings>(this).scalars.insert("colorOffsetAlpha",value);}
- (bool)usesGrayscaleTintView{flag(env,this,"usesGrayscaleTintView")}
- (())setUsesGrayscaleTintView:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("usesGrayscaleTintView",value);}
- (bool)usesColorTintView{flag(env,this,"usesColorTintView")}
- (())setUsesColorTintView:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorTintView",value);}
- (bool)usesDarkeningTintView{flag(env,this,"usesDarkeningTintView")}
- (())setUsesDarkeningTintView:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("usesDarkeningTintView",value);}
- (bool)usesColorBurnTintView{flag(env,this,"usesColorBurnTintView")}
- (())setUsesColorBurnTintView:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorBurnTintView",value);}
- (bool)usesColorOffset{flag(env,this,"usesColorOffset")}
- (())setUsesColorOffset:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("usesColorOffset",value);}
- (bool)appliesTintAndBlurSettings{flag(env,this,"appliesTintAndBlurSettings")}
- (())setAppliesTintAndBlurSettings:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("appliesTintAndBlurSettings",value);}
- (bool)requiresColorStatistics{flag(env,this,"requiresColorStatistics")}
- (())setRequiresColorStatistics:(bool)value{env.objc.borrow_mut::<Settings>(this).flags.insert("requiresColorStatistics",value);}
- (id)colorTint{object(env,this,"colorTint")}
- (())setColorTint:(id)value{set_object(env,this,"colorTint",value);}
- (id)legibleColor{object(env,this,"legibleColor")}
- (())setLegibleColor:(id)value{set_object(env,this,"legibleColor",value);}
- (id)colorOffsetMatrix{object(env,this,"colorOffsetMatrix")}
- (())setColorOffsetMatrix:(id)value{set_object(env,this,"colorOffsetMatrix",value);}
- (id)grayscaleTintMaskImage{object(env,this,"grayscaleTintMaskImage")}
- (())setGrayscaleTintMaskImage:(id)value{set_object(env,this,"grayscaleTintMaskImage",value);}
- (id)colorTintMaskImage{object(env,this,"colorTintMaskImage")}
- (())setColorTintMaskImage:(id)value{set_object(env,this,"colorTintMaskImage",value);}
- (id)darkeningTintMaskImage{object(env,this,"darkeningTintMaskImage")}
- (())setDarkeningTintMaskImage:(id)value{set_object(env,this,"darkeningTintMaskImage",value);}
- (id)colorBurnTintMaskImage{object(env,this,"colorBurnTintMaskImage")}
- (())setColorBurnTintMaskImage:(id)value{set_object(env,this,"colorBurnTintMaskImage",value);}
- (())dealloc{let old=std::mem::take(env.objc.borrow_mut::<Settings>(this));for (_,v)in old.objects{release(env,v);}env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation _UIBackdropViewSettingsUltraLight:_UIBackdropViewSettings
- (())setDefaultValues{
    // The high-quality reference preset; caller categories then supply their
    // exact blur/tint overrides (including the Now Playing settings).
    let old=std::mem::take(env.objc.borrow_mut::<Settings>(this));for(_,v)in old.objects{release(env,v);}
    let h=env.objc.borrow_mut::<Settings>(this);h.style=2010;
    h.scalars.insert("blurRadius",20.0);h.scalars.insert("saturationDeltaFactor",1.8);
    h.scalars.insert("grayscaleTintLevel",0.97);
}
@end
};
