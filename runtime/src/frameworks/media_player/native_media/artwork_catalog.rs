/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Static local artwork catalogs. Only real decoded images become catalogs;
//! Remote data-source loading is not fabricated. Local color analysis uses
//! the same native measurements and result cache as the analyzer API.
use super::*;

struct Catalog {
    image: id,
    destination: MutPtr<id>,
    configuration: ConstVoidPtr,
    fitting: CGSize,
    scale: f32,
    cache_identifier: id,
    context: id,
    analyses: HashMap<i32,id>,
}
impl Default for Catalog {
    fn default() -> Self { Self {image:nil,destination:MutPtr::null(),configuration:ConstVoidPtr::null(),fitting:CGSize::default(),scale:1.0,cache_identifier:nil,context:nil,analyses:HashMap::new()} }
}
impl HostObject for Catalog {}

pub(super) fn for_media(env:&mut Environment,media:id)->id {
    let art:id=msg![env;media artwork];
    if art==nil {return nil;}
    let bounds:CGRect=msg![env;art bounds];
    let ratio=(1024.0/bounds.size.width.max(bounds.size.height)).min(1.0);
    let size=CGSize{width:bounds.size.width*ratio,height:bounds.size.height*ratio};
    let image:id=msg![env;art imageWithSize:size];
    if image==nil {return nil;}
    msg_class![env;MPArtworkCatalog staticArtworkCatalogWithImage:image]
}
fn set_configuration(env:&mut Environment,this:id,block:ConstVoidPtr) {
    let block=if block.is_null(){block}else{crate::libc::blocks::copy(env,block)};
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Catalog>(this).configuration,block);
    if !old.is_null(){crate::libc::blocks::release_block(env,old);}
}
fn set_destination(env:&mut Environment,this:id,destination:id) {
    let mut slot=env.objc.borrow::<Catalog>(this).destination;
    if slot.is_null(){slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,destination);env.objc.borrow_mut::<Catalog>(this).destination=slot;}
    else {crate::objc::weak::objc_storeWeak(env,slot,destination);}
}
fn configure(env:&mut Environment,this:id) {
    let h=env.objc.borrow::<Catalog>(this);
    let (block,slot,image)=(h.configuration,h.destination,h.image);
    if block.is_null()||slot.is_null(){return;}
    // Both references survive arbitrary reentry from the guest block.
    let destination=crate::objc::weak::objc_loadWeakRetained(env,slot);
    if destination==nil{return;}
    let block=crate::libc::blocks::copy(env,block);retain(env,image);
    let invoke:u32=env.mem.read(block.cast::<u32>()+3);
    let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,destination,image));
    crate::libc::blocks::release_block(env,block);release(env,image);release(env,destination);
}
fn equal(env:&mut Environment,this:id,other:id)->bool {
    if this==other{return true;}
    let class=env.objc.get_known_class("MPArtworkCatalog",&mut env.mem);
    let valid:bool=msg![env;other isKindOfClass:class];
    valid && env.objc.borrow::<Catalog>(this).image==env.objc.borrow::<Catalog>(other).image
}
fn color_analysis(env:&mut Environment,this:id,algorithm:i32)->id{
    let h=env.objc.borrow::<Catalog>(this);let image=h.image;
    // Nonzero algorithms share the reference fallback; cap cache cardinality
    // without changing the requested algorithm passed to native analysis.
    let key=if algorithm==0{0}else{1};
    if let Some(&result)=h.analyses.get(&key){return result;}
    let result=super::artwork_color::analyze_image(env,image,algorithm);
    env.objc.borrow_mut::<Catalog>(this).analyses.insert(key,result);result
}
pub(crate) const CLASSES:ClassExports=objc_classes! {
(env,this,_cmd);
@implementation MPArtworkCatalog:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Catalog>::default(),&mut env.mem)}
+ (id)staticArtworkCatalogWithImage:(id)image {
    if image==nil{return nil;}
    let existing:id=msg![env;image artworkCatalog];if existing!=nil{return existing;}
    let catalog:id=msg![env;this new];retain(env,image);
    env.objc.borrow_mut::<Catalog>(catalog).image=image;
    ()=msg![env;image setArtworkCatalog:catalog];autorelease(env,catalog)
}
- (id)token{env.objc.borrow::<Catalog>(this).image}
- (id)bestImageFromDisk{env.objc.borrow::<Catalog>(this).image}
- (bool)hasImageOnDisk{env.objc.borrow::<Catalog>(this).image!=nil}
- (bool)isLoadingRepresentation{false}
- (id)visualIdenticalityIdentifier{env.objc.borrow::<Catalog>(this).image}
- (bool)isArtworkVisuallyIdenticalToCatalog:(id)other{equal(env,this,other)}
- (bool)isEqual:(id)other{equal(env,this,other)}
- (u32)hash{let image=env.objc.borrow::<Catalog>(this).image;msg![env;image hash]}
- (CGSize)fittingSize{env.objc.borrow::<Catalog>(this).fitting}
- (())setFittingSize:(CGSize)size{env.objc.borrow_mut::<Catalog>(this).fitting=size;}
- (f32)destinationScale{env.objc.borrow::<Catalog>(this).scale}
- (())setDestinationScale:(f32)scale{if scale.is_finite()&&scale>0.0{env.objc.borrow_mut::<Catalog>(this).scale=scale;}}
- (CGSize)scaledFittingSize{let h=env.objc.borrow::<Catalog>(this);CGSize{width:h.fitting.width*h.scale,height:h.fitting.height*h.scale}}
- (id)destination{let slot=env.objc.borrow::<Catalog>(this).destination;if slot.is_null(){nil}else{let value=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,value)}}
- (())setDestination:(id)value{set_destination(env,this,value);configure(env,this);}
- (ConstVoidPtr)configurationBlock{env.objc.borrow::<Catalog>(this).configuration}
- (())setConfigurationBlock:(ConstVoidPtr)block{set_configuration(env,this,block);}
- (())setDestination:(id)value configurationBlock:(ConstVoidPtr)block{set_configuration(env,this,block);set_destination(env,this,value);configure(env,this);}
- (())requestImageWithCompletionHandler:(ConstVoidPtr)block {
    if !block.is_null(){let block=crate::libc::blocks::copy(env,block);let image=env.objc.borrow::<Catalog>(this).image;retain(env,image);
        let invoke:u32=env.mem.read(block.cast::<u32>()+3);let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,image));
        release(env,image);crate::libc::blocks::release_block(env,block);}
}
- (id)existingColorAnalysisWithAlgorithm:(i32)algorithm{let key=if algorithm==0{0}else{1};env.objc.borrow::<Catalog>(this).analyses.get(&key).copied().unwrap_or(nil)}
- (())requestColorAnalysisWithAlgorithm:(i32)algorithm completionHandler:(ConstVoidPtr)block{
    if block.is_null(){return;}
    let block=crate::libc::blocks::copy(env,block);retain(env,this);let result=color_analysis(env,this,algorithm);retain(env,result);
    let invoke:u32=env.mem.read(block.cast::<u32>()+3);
    // Unlike MPArtworkColorAnalyzer this callback receives analysis only.
    let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,result));
    release(env,result);crate::libc::blocks::release_block(env,block);release(env,this);
}
- (id)cacheIdentifier{env.objc.borrow::<Catalog>(this).cache_identifier}
- (id)requestingContext{env.objc.borrow::<Catalog>(this).context}
- (())setCacheIdentifier:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Catalog>(this).cache_identifier,value);release(env,old);}
- (())setRequestingContext:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Catalog>(this).context,value);release(env,old);}
- (())setCacheIdentifier:(id)value forRequestingContext:(id)context{()=msg![env;this setCacheIdentifier:value];()=msg![env;this setRequestingContext:context];}
- (())dealloc {
    let h=env.objc.borrow::<Catalog>(this);let(image,slot,block,cache,context)=(h.image,h.destination,h.configuration,h.cache_identifier,h.context);
    let analyses=h.analyses.values().copied().collect::<Vec<_>>();for result in analyses{release(env,result);}
    if !slot.is_null(){crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
    if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,image);release(env,cache);release(env,context);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
