/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy scene transport records. The original UIKit subclasses keep their
//! compiled fields and overrides; no views, layout or launch result lives here.
//! Extensible settings and value/hash helpers execute the original BaseBoard.
use super::*;
use crate::{frameworks::core_graphics::{CGPoint,CGRect},mem::MutPtr,
    objc::{TrivialHostObject,oldnewios_layout::{GuestIvar,GuestLayout}}};

pub(super) const SCENE_LAYOUT:GuestLayout=GuestLayout{size:48,ivars:&[
    GuestIvar{name:"_frame",encoding:"{CGRect=\"origin\"{CGPoint=\"x\"f\"y\"f}\"size\"{CGSize=\"width\"f\"height\"f}}",offset:4,size:16,alignment:2},
    GuestIvar{name:"_level",encoding:"f",offset:20,size:4,alignment:2},
    GuestIvar{name:"_interfaceOrientation",encoding:"i",offset:24,size:4,alignment:2},
    GuestIvar{name:"_backgrounded",encoding:"c",offset:28,size:1,alignment:0},
    GuestIvar{name:"_occluded",encoding:"c",offset:29,size:1,alignment:0},
    GuestIvar{name:"_occludedHasBeenCalculated",encoding:"c",offset:30,size:1,alignment:0},
    GuestIvar{name:"_ignoreOcclusionReasons",encoding:"@\"NSSet\"",offset:32,size:4,alignment:2},
    GuestIvar{name:"_occlusions",encoding:"@\"NSArray\"",offset:36,size:4,alignment:2},
    GuestIvar{name:"_otherSettings",encoding:"@\"BSSettings\"",offset:40,size:4,alignment:2},
    GuestIvar{name:"_transientLocalSettings",encoding:"@\"BSSettings\"",offset:44,size:4,alignment:2},
]};
pub(super) const CLIENT_LAYOUT:GuestLayout=GuestLayout{size:24,ivars:&[
    GuestIvar{name:"_preferredLevel",encoding:"f",offset:4,size:4,alignment:2},
    GuestIvar{name:"_preferredInterfaceOrientation",encoding:"i",offset:8,size:4,alignment:2},
    GuestIvar{name:"_occlusions",encoding:"@\"NSSet\"",offset:12,size:4,alignment:2},
    GuestIvar{name:"_preferredSceneHostIdentifier",encoding:"@\"NSString\"",offset:16,size:4,alignment:2},
    GuestIvar{name:"_otherSettings",encoding:"@\"BSSettings\"",offset:20,size:4,alignment:2},
]};
fn field<T>(this:id,offset:u32)->MutPtr<T>{(this.cast::<u8>()+offset).cast()}
fn object(env:&Environment,this:id,offset:u32)->id{env.mem.read(field(this,offset))}
fn put_owned(env:&mut Environment,this:id,offset:u32,value:id){
    let old=object(env,this,offset);env.mem.write(field(this,offset),value);release(env,old);
}
fn copy_object(env:&mut Environment,value:id,mutable:bool)->id{
    if value==nil{return nil;}
    if mutable{msg![env;value mutableCopy]}else{msg![env;value copy]}
}
fn initialize(env:&mut Environment,this:id,source:id,client:bool)->id{
    retain(env,source);
    let class:id=msg![env;this class];let mutable:bool=msg![env;class _isMutable];
    if client{
        let level:f32=msg![env;source preferredLevel];let orientation:i32=msg![env;source preferredInterfaceOrientation];
        let occlusions:id=msg![env;source occlusions];let occlusions=copy_object(env,occlusions,false);
        let host:id=msg![env;source preferredSceneHostIdentifier];let host=copy_object(env,host,false);
        let other:id=msg![env;source otherSettings];let other=copy_object(env,other,mutable);
        env.mem.write(field(this,4),level);env.mem.write(field(this,8),orientation);
        put_owned(env,this,12,occlusions);put_owned(env,this,16,host);put_owned(env,this,20,other);
    }else{
        let frame:CGRect=if source==nil{CGRect::default()}else{msg![env;source frame]};
        let level:f32=msg![env;source level];let orientation:i32=msg![env;source interfaceOrientation];
        let backgrounded:bool=msg![env;source isBackgrounded];
        let reasons:id=msg![env;source ignoreOcclusionReasons];let reasons=copy_object(env,reasons,false);
        let occlusions:id=msg![env;source occlusions];let occlusions=copy_object(env,occlusions,false);
        let other:id=msg![env;source otherSettings];let other=copy_object(env,other,mutable);
        let transient:id=msg![env;source transientLocalSettings];let transient=copy_object(env,transient,mutable);
        env.mem.write(field(this,4),frame);env.mem.write(field(this,20),level);env.mem.write(field(this,24),orientation);
        env.mem.write(field::<u8>(this,28),backgrounded.into());env.mem.write(field::<u8>(this,29),0);env.mem.write(field::<u8>(this,30),0);
        put_owned(env,this,32,reasons);put_owned(env,this,36,occlusions);put_owned(env,this,40,other);put_owned(env,this,44,transient);
    }
    let other=object(env,this,if client{20}else{40});
    if other!=nil{()=msg![env;other setDescriptionProvider:this];}
    release(env,source);this
}
fn mutable_settings(env:&mut Environment,this:id,offset:u32)->id{
    let value=object(env,this,offset);
    if value!=nil{return value;}
    require_baseboard(env);
    let value:id=msg_class![env;BSMutableSettings new];
    if offset!=44{()=msg![env;value setDescriptionProvider:this];}
    put_owned(env,this,offset,value);value
}
fn copy_to(env:&mut Environment,this:id,name:&str,zone:NSZonePtr)->id{
    let class=env.objc.get_known_class(name,&mut env.mem);
    let result:id=msg![env;class allocWithZone:zone];msg![env;result initWithSettings:this]
}
fn mutable_copy(env:&mut Environment,this:id,zone:NSZonePtr)->id{
    let class:id=msg![env;this class];let result:id=msg![env;class allocWithZone:zone];msg![env;result initWithSettings:this]
}
fn set_collection(env:&mut Environment,this:id,offset:u32,value:id){
    let old=object(env,this,offset);
    let equal=old==value||(old!=nil&&value!=nil&&msg![env;old isEqual:value]);
    if equal{return;}
    let value=copy_object(env,value,false);put_owned(env,this,offset,value);
    if offset==36{env.mem.write(field::<u8>(this,30),0);}
}
fn normalized(env:&mut Environment,value:id,settings:bool)->id{
    if value==nil{return nil;}
    let empty=if settings{msg![env;value isEmpty]}else{let count:u32=msg![env;value count];count==0};
    if empty{nil}else{value}
}
fn equal_objects(env:&mut Environment,a:id,b:id)->bool{
    let f=function(env,"_BSEqualObjects");f.call_from_host(env,(a,b))
}
fn equal(env:&mut Environment,this:id,other:id,client:bool)->bool{
    if this==other{return true;}if other==nil{return false;}
    let class=env.objc.get_known_class(if client{"FBSSceneClientSettings"}else{"FBSSceneSettings"},&mut env.mem);
    let valid:bool=msg![env;other isKindOfClass:class];if !valid{return false;}
    require_baseboard(env);
    if !client{
        let a:CGRect=env.mem.read(field(this,4));let b:CGRect=env.mem.read(field(other,4));
        let f=function(env,"_BSRectEqualToRect");let same:bool=f.call_from_host(env,(a,b));if !same{return false;}
        if env.mem.read(field::<u8>(this,28))!=env.mem.read(field::<u8>(other,28)){return false;}
    }
    let (level,orientation)=if client{(4,8)}else{(20,24)};
    let a:f32=env.mem.read(field(this,level));let b:f32=env.mem.read(field(other,level));
    let f=function(env,"_BSFloatEqualToFloat");let same:bool=f.call_from_host(env,(a,b));if !same{return false;}
    if env.mem.read(field::<i32>(this,orientation))!=env.mem.read(field::<i32>(other,orientation)){return false;}
    for &(offset,settings)in if client{&[(12,false),(20,true)][..]}else{&[(32,false),(36,false),(40,true),(44,true)][..]}{
        let a=object(env,this,offset);let b=object(env,other,offset);
        let a=normalized(env,a,settings);let b=normalized(env,b,settings);
        if !equal_objects(env,a,b){return false;}
    }
    if client{let a=object(env,this,16);let b=object(env,other,16);equal_objects(env,a,b)}else{true}
}
fn hash(env:&mut Environment,this:id,client:bool)->u32{
    require_baseboard(env);
    let builder:id=msg_class![env;BSHashBuilder builder];retain(env,builder);
    if !client{let rect:CGRect=env.mem.read(field(this,4));let _:id=msg![env;builder appendRect:rect];}
    let level:f32=env.mem.read(field(this,if client{4}else{20}));let _:id=msg![env;builder appendCGFloat:level];
    let orientation:i32=env.mem.read(field(this,if client{8}else{24}));let _:id=msg![env;builder appendInteger:orientation];
    if !client{let backgrounded=env.mem.read(field::<u8>(this,28))!=0;let _:id=msg![env;builder appendBool:backgrounded];}
    for &(offset,settings)in if client{&[(12,false),(16,false),(20,true)][..]}else{&[(32,false),(36,false),(40,true),(44,true)][..]}{
        let value=object(env,this,offset);
        let value=if client&&offset==16{value}else{normalized(env,value,settings)};
        let _:id=msg![env;builder appendObject:value];
    }
    let hash:u32=msg![env;builder hash];release(env,builder);hash
}
fn occluded(env:&mut Environment,this:id)->bool{
    if env.mem.read(field::<u8>(this,30))!=0{return env.mem.read(field::<u8>(this,29))!=0;}
    let list=object(env,this,36);retain(env,list);let count:u32=msg![env;list count];
    let mut rectangles=Vec::new();
    for index in 0..count{let value:id=msg![env;list objectAtIndex:index];let rect:CGRect=msg![env;value CGRect];
        rectangles.push([rect.origin.x,rect.origin.y,rect.size.width,rect.size.height]);}
    release(env,list);
    // The original unions normalized occlusion rectangles, then tests the
    // unit rectangle (not the screen frame and not a hand-written region).
    let value=native_scene::occluded(&rectangles);
    env.mem.write(field::<u8>(this,29),value.into());env.mem.write(field::<u8>(this,30),1);value
}
fn description(env:&mut Environment,this:id,name:&str)->id{
    let text=format!("<{} {:?}; original ARM32 scene transport>",name,this);
    let text=ns_string::from_rust_string(env,text);autorelease(env,text)
}
pub(super) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation FBSSceneSettings: NSObject
@guest_layout SCENE_LAYOUT;
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::new(TrivialHostObject),&mut env.mem)}
+ (bool)_isMutable {false}
+ (id)settings {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithSettings:nil];autorelease(env,value)}
- (id)init {initialize(env,this,nil,false)}
- (id)initWithSettings:(id)settings {initialize(env,this,settings,false)}
- (CGRect)frame {env.mem.read(field(this,4))}
- (CGRect)bounds {let frame:CGRect=env.mem.read(field(this,4));CGRect{origin:CGPoint{x:0.0,y:0.0},size:frame.size}}
- (f32)level {env.mem.read(field(this,20))}
- (i32)interfaceOrientation {env.mem.read(field(this,24))}
- (bool)isBackgrounded {env.mem.read(field::<u8>(this,28))!=0}
- (bool)isOccluded {occluded(env,this)}
- (id)ignoreOcclusionReasons {object(env,this,32)}
- (bool)isIgnoringOcclusions {let reasons=object(env,this,32);let count:u32=msg![env;reasons count];count!=0}
- (id)occlusions {object(env,this,36)}
- (id)otherSettings {object(env,this,40)}
- (id)transientLocalSettings {object(env,this,44)}
// Independently verified original abstract description-provider defaults.
- (id)keyDescriptionForSetting:(u32)_key {nil}
- (id)valueDescriptionForFlag:(i32)_flag object:(id)_object ofSetting:(u32)_key {nil}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this);this}
- (id)mutableCopyWithZone:(NSZonePtr)zone {copy_to(env,this,"FBSMutableSceneSettings",zone)}
- (bool)isEqual:(id)other {equal(env,this,other,false)}
- (u32)hash {hash(env,this,false)}
- (id)description {description(env,this,"FBSSceneSettings")}
- (())dealloc {for offset in [32,36,40,44]{put_owned(env,this,offset,nil);}env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation FBSMutableSceneSettings: FBSSceneSettings
+ (bool)_isMutable {true}
- (())setFrame:(CGRect)frame {env.mem.write(field(this,4),frame);}
- (())setLevel:(f32)level {env.mem.write(field(this,20),level);}
- (())setInterfaceOrientation:(i32)orientation {env.mem.write(field(this,24),orientation);}
- (())setBackgrounded:(bool)value {env.mem.write(field::<u8>(this,28),value.into());}
- (())setOcclusions:(id)value {set_collection(env,this,36,value);}
- (id)ignoreOcclusionReasons {
    let value=object(env,this,32);
    if value==nil{let value:id=msg_class![env;NSMutableSet new];put_owned(env,this,32,value);value}else{value}
}
- (id)otherSettings {mutable_settings(env,this,40)}
- (id)transientLocalSettings {mutable_settings(env,this,44)}
- (id)copyWithZone:(NSZonePtr)zone {copy_to(env,this,"FBSSceneSettings",zone)}
- (id)mutableCopyWithZone:(NSZonePtr)zone {mutable_copy(env,this,zone)}
@end
@implementation FBSSceneClientSettings: NSObject
@guest_layout CLIENT_LAYOUT;
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::new(TrivialHostObject),&mut env.mem)}
+ (bool)_isMutable {false}
+ (id)settings {let value:id=msg![env;this alloc];let value:id=msg![env;value initWithSettings:nil];autorelease(env,value)}
- (id)init {initialize(env,this,nil,true)}
- (id)initWithSettings:(id)settings {initialize(env,this,settings,true)}
- (f32)preferredLevel {env.mem.read(field(this,4))}
- (i32)preferredInterfaceOrientation {env.mem.read(field(this,8))}
- (id)occlusions {object(env,this,12)}
- (id)preferredSceneHostIdentifier {object(env,this,16)}
- (id)otherSettings {object(env,this,20)}
- (id)keyDescriptionForSetting:(u32)_key {nil}
- (id)valueDescriptionForFlag:(i32)_flag object:(id)_object ofSetting:(u32)_key {nil}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this);this}
- (id)mutableCopyWithZone:(NSZonePtr)zone {copy_to(env,this,"FBSMutableSceneClientSettings",zone)}
- (bool)isEqual:(id)other {equal(env,this,other,true)}
- (u32)hash {hash(env,this,true)}
- (id)description {description(env,this,"FBSSceneClientSettings")}
- (())dealloc {for offset in [12,16,20]{put_owned(env,this,offset,nil);}env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation FBSMutableSceneClientSettings: FBSSceneClientSettings
+ (bool)_isMutable {true}
- (())setPreferredLevel:(f32)value {env.mem.write(field(this,4),value);}
- (())setPreferredInterfaceOrientation:(i32)value {env.mem.write(field(this,8),value);}
- (())setPreferredSceneHostIdentifier:(id)value {let value=copy_object(env,value,false);put_owned(env,this,16,value);}
- (())setOcclusions:(id)value {set_collection(env,this,12,value);}
- (id)otherSettings {mutable_settings(env,this,20)}
- (id)copyWithZone:(NSZonePtr)zone {copy_to(env,this,"FBSSceneClientSettings",zone)}
- (id)mutableCopyWithZone:(NSZonePtr)zone {mutable_copy(env,this,zone)}
@end
};
