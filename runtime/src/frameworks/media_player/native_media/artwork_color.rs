/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Local artwork analysis uses public host Core Image measurements. This is
//! a compatible contrast palette, not a claim to reproduce Apple's private
//! image-analysis algorithm. Nonzero algorithms retain the reference fallback.
use super::*;
pub(crate) mod palette;
#[derive(Default)]
struct Analyzer{image:id,algorithm:i32,result:id}
impl HostObject for Analyzer{}
#[derive(Default)]
struct Analysis{colors:[id;3],light:[bool;3]}
impl HostObject for Analysis{}
fn set_color(env:&mut Environment,this:id,index:usize,color:id){retain(env,color);let old=std::mem::replace(&mut env.objc.borrow_mut::<Analysis>(this).colors[index],color);release(env,old);}
fn copy_as(env:&mut Environment,this:id,class:id)->id{
    let colors=env.objc.borrow::<Analysis>(this).colors;let light=env.objc.borrow::<Analysis>(this).light;
    let copy:id=msg![env;class new];for(i,color)in colors.into_iter().enumerate(){set_color(env,copy,i,color);}env.objc.borrow_mut::<Analysis>(copy).light=light;copy
}
fn fallback(env:&mut Environment)->id{
    let result:id=msg_class![env;MPArtworkColorAnalysis new];
    let background:id=msg_class![env;UIColor whiteColor];let primary:id=msg_class![env;UIColor blackColor];let secondary:id=msg_class![env;UIColor darkGrayColor];
    for(i,color)in [background,primary,secondary].into_iter().enumerate(){set_color(env,result,i,color);}
    env.objc.borrow_mut::<Analysis>(result).light=[true,false,false];result
}
/// Returns an owned result, including the reference's real fallback result if
/// the image is absent/unreadable or the requested algorithm is unsupported.
pub(super) fn analyze_image(env:&mut Environment,image:id,algorithm:i32)->id{
    if image==nil||algorithm!=0{return fallback(env);}
    let cg:crate::frameworks::core_graphics::cg_image::CGImageRef=msg![env;image CGImage];
    if cg==nil{return fallback(env);}
    let source=cg_image::borrow_image(&env.objc,cg);let(w,h)=source.dimensions();let mut rgb=[0.0f32;3];
    #[cfg(target_os="ios")]
    let ok=unsafe{
        extern "C"{fn oldnewios_image_average(input:*const u8,w:u32,h:u32,length:usize,rgb:*mut f32)->i32;}
        oldnewios_image_average(source.pixels().as_ptr(),w,h,source.pixels().len(),rgb.as_mut_ptr())!=0
    };
    #[cfg(not(target_os="ios"))]
    let ok={let _=(source,&mut rgb);false};
    if !ok{return fallback(env);}
    let p=palette::select(rgb);let result:id=msg_class![env;MPArtworkColorAnalysis new];
    for(i,rgb)in [p.background,p.primary,p.secondary].into_iter().enumerate(){
        let color:id=msg_class![env;UIColor colorWithRed:(rgb[0]) green:(rgb[1]) blue:(rgb[2]) alpha:1.0f32];
        set_color(env,result,i,color);env.objc.borrow_mut::<Analysis>(result).light[i]=palette::luminance(rgb)>0.5;
    }
    log!("[ARTWORK-ANALYSIS] algorithm={} native={}x{} complete",algorithm,w,h);
    result
}
fn result(env:&mut Environment,this:id)->id{
    let h=env.objc.borrow::<Analyzer>(this);let(image,algorithm,cached)=(h.image,h.algorithm,h.result);
    if cached!=nil{return cached;}
    let value=analyze_image(env,image,algorithm);env.objc.borrow_mut::<Analyzer>(this).result=value;value
}
fn encode(env:&mut Environment,this:id,coder:id){
    for(index,(color,light))in [("backgroundColor","backgroundColorLight"),("primaryTextColor","primaryTextColorLight"),("secondaryTextColor","secondaryTextColorLight")].into_iter().enumerate(){
        let h=env.objc.borrow::<Analysis>(this);let(value,flag)=(h.colors[index],h.light[index]);
        let color=ns_string::get_static_str(env,color);let light=ns_string::get_static_str(env,light);
        ()=msg![env;coder encodeObject:value forKey:color];()=msg![env;coder encodeBool:flag forKey:light];
    }
}
fn decode(env:&mut Environment,this:id,coder:id){
    let class=env.objc.get_known_class("UIColor",&mut env.mem);
    for(index,(color,light))in [("backgroundColor","backgroundColorLight"),("primaryTextColor","primaryTextColorLight"),("secondaryTextColor","secondaryTextColorLight")].into_iter().enumerate(){
        let color=ns_string::get_static_str(env,color);let light=ns_string::get_static_str(env,light);
        let value:id=msg![env;coder decodeObjectOfClass:class forKey:color];let flag:bool=msg![env;coder decodeBoolForKey:light];
        set_color(env,this,index,value);env.objc.borrow_mut::<Analysis>(this).light[index]=flag;
    }
}
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation MPArtworkColorAnalyzer:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Analyzer>::default(),&mut env.mem)}
- (id)initWithImage:(id)image algorithm:(i32)algorithm{retain(env,image);let h=env.objc.borrow_mut::<Analyzer>(this);let(old,result)=(h.image,h.result);h.image=image;h.algorithm=algorithm;h.result=nil;release(env,old);release(env,result);this}
- (id)image{env.objc.borrow::<Analyzer>(this).image}
- (i32)algorithm{env.objc.borrow::<Analyzer>(this).algorithm}
- (id)_fallbackColorAnalysis{let value=fallback(env);autorelease(env,value)}
- (())analyzeWithCompletionHandler:(ConstVoidPtr)block{
    if block.is_null(){return;}let block=crate::libc::blocks::copy(env,block);retain(env,this);
    let value=result(env,this);retain(env,value);let invoke:u32=env.mem.read(block.cast::<u32>()+3);
    // Verified ARM32 block ABI: (block, analyzer, analysis), no error argument.
    let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,this,value));
    release(env,value);crate::libc::blocks::release_block(env,block);release(env,this);
}
- (())dealloc{let h=env.objc.borrow::<Analyzer>(this);let(image,result)=(h.image,h.result);release(env,image);release(env,result);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPArtworkColorAnalysis:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Analysis>::default(),&mut env.mem)}
+ (bool)supportsSecureCoding{true}
- (id)backgroundColor{env.objc.borrow::<Analysis>(this).colors[0]}
- (id)primaryTextColor{env.objc.borrow::<Analysis>(this).colors[1]}
- (id)secondaryTextColor{env.objc.borrow::<Analysis>(this).colors[2]}
- (bool)isBackgroundColorLight{env.objc.borrow::<Analysis>(this).light[0]}
- (bool)isPrimaryTextColorLight{env.objc.borrow::<Analysis>(this).light[1]}
- (bool)isSecondaryTextColorLight{env.objc.borrow::<Analysis>(this).light[2]}
- (id)copyWithZone:(NSZonePtr)_zone{retain(env,this)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone{let class=env.objc.get_known_class("MPMutableArtworkColorAnalysis",&mut env.mem);copy_as(env,this,class)}
- (id)_copyWithClass:(id)class{copy_as(env,this,class)}
- (id)initWithCoder:(id)coder{decode(env,this,coder);this}
- (())encodeWithCoder:(id)coder{encode(env,this,coder);}
- (())dealloc{let colors=env.objc.borrow::<Analysis>(this).colors;for color in colors{release(env,color);}env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation MPMutableArtworkColorAnalysis:MPArtworkColorAnalysis
- (id)copyWithZone:(NSZonePtr)_zone{let class=env.objc.get_known_class("MPArtworkColorAnalysis",&mut env.mem);copy_as(env,this,class)}
- (())setBackgroundColor:(id)color{set_color(env,this,0,color);}
- (())setPrimaryTextColor:(id)color{set_color(env,this,1,color);}
- (())setSecondaryTextColor:(id)color{set_color(env,this,2,color);}
- (())setBackgroundColorLight:(bool)value{env.objc.borrow_mut::<Analysis>(this).light[0]=value;}
- (())setPrimaryTextColorLight:(bool)value{env.objc.borrow_mut::<Analysis>(this).light[1]=value;}
- (())setSecondaryTextColorLight:(bool)value{env.objc.borrow_mut::<Analysis>(this).light[2]=value;}
@end
};
