/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Artwork catalogs preserve weak data sources and deliver real asynchronous
//! representations. Image, color and focus requests share this loading path.
use super::*;
pub(crate) mod requests;

struct Catalog {
    image: id,
    destination: MutPtr<id>,
    configuration: ConstVoidPtr,
    fitting: CGSize,
    scale: f32,
    cache_identifier: id,
    context: id,
    analyses: HashMap<i32,id>,
    token:id,
    data_source:MutPtr<id>,
    loading:u32,
    generation:u64,
}
impl Default for Catalog {
    fn default() -> Self { Self {image:nil,destination:MutPtr::null(),configuration:ConstVoidPtr::null(),fitting:CGSize::default(),scale:1.0,cache_identifier:nil,context:nil,analyses:HashMap::new(),token:nil,data_source:MutPtr::null(),loading:0,generation:0} }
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
    if !valid{return false;}
    let a:id=msg![env;this token];let b:id=msg![env;other token];
    a==b||(a!=nil&&msg![env;a isEqual:b])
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
- (id)initWithToken:(id)token dataSource:(id)source{
    retain(env,token);let slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,source);
    let h=env.objc.borrow_mut::<Catalog>(this);let old=h.token;let previous=h.data_source;h.token=token;h.data_source=slot;
    release(env,old);if !previous.is_null(){crate::objc::weak::objc_destroyWeak(env,previous);env.mem.free(previous.cast());}this
}
- (id)token{let h=env.objc.borrow::<Catalog>(this);if h.token!=nil{h.token}else{h.image}}
- (id)dataSource{let slot=env.objc.borrow::<Catalog>(this).data_source;if slot.is_null(){nil}else{let source=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,source)}}
- (id)bestImageFromDisk{env.objc.borrow::<Catalog>(this).image}
- (bool)hasImageOnDisk{env.objc.borrow::<Catalog>(this).image!=nil}
- (bool)isLoadingRepresentation{env.objc.borrow::<Catalog>(this).loading!=0}
- (id)visualIdenticalityIdentifier{msg![env;this token]}
- (bool)isArtworkVisuallyIdenticalToCatalog:(id)other{equal(env,this,other)}
- (bool)isEqual:(id)other{equal(env,this,other)}
- (u32)hash{let token:id=msg![env;this token];msg![env;token hash]}
- (CGSize)fittingSize{env.objc.borrow::<Catalog>(this).fitting}
- (())setFittingSize:(CGSize)size{let h=env.objc.borrow_mut::<Catalog>(this);if h.fitting==size{return;}h.fitting=size;h.generation=h.generation.wrapping_add(1);requests::refresh(env,this);}
- (f32)destinationScale{env.objc.borrow::<Catalog>(this).scale}
- (())setDestinationScale:(f32)scale{if scale.is_finite()&&scale>0.0{let h=env.objc.borrow_mut::<Catalog>(this);if h.scale==scale{return;}h.scale=scale;h.generation=h.generation.wrapping_add(1);requests::refresh(env,this);}}
- (CGSize)scaledFittingSize{let h=env.objc.borrow::<Catalog>(this);CGSize{width:h.fitting.width*h.scale,height:h.fitting.height*h.scale}}
- (id)destination{let slot=env.objc.borrow::<Catalog>(this).destination;if slot.is_null(){nil}else{let value=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,value)}}
- (())setDestination:(id)value{set_destination(env,this,value);requests::request(env,this,ConstVoidPtr::null(),-1,0);}
- (ConstVoidPtr)configurationBlock{env.objc.borrow::<Catalog>(this).configuration}
- (())setConfigurationBlock:(ConstVoidPtr)block{set_configuration(env,this,block);requests::refresh(env,this);}
- (())setDestination:(id)value configurationBlock:(ConstVoidPtr)block{set_configuration(env,this,block);set_destination(env,this,value);requests::request(env,this,ConstVoidPtr::null(),-1,0);}
- (())requestImageWithCompletionHandler:(ConstVoidPtr)block {
    requests::request(env,this,block,0,0);
}
- (())requestFocusRegionsWithCompletionHandler:(ConstVoidPtr)block{requests::request(env,this,block,2,0);}
- (id)existingColorAnalysisWithAlgorithm:(i32)algorithm{let key=if algorithm==0{0}else{1};env.objc.borrow::<Catalog>(this).analyses.get(&key).copied().unwrap_or(nil)}
- (())requestColorAnalysisWithAlgorithm:(i32)algorithm completionHandler:(ConstVoidPtr)block{
    requests::request(env,this,block,1,algorithm);
}
- (id)cacheIdentifier{env.objc.borrow::<Catalog>(this).cache_identifier}
- (id)requestingContext{env.objc.borrow::<Catalog>(this).context}
- (())setCacheIdentifier:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Catalog>(this).cache_identifier,value);release(env,old);}
- (())setRequestingContext:(id)value{retain(env,value);let old=std::mem::replace(&mut env.objc.borrow_mut::<Catalog>(this).context,value);release(env,old);}
- (())setCacheIdentifier:(id)value forRequestingContext:(id)context{()=msg![env;this setCacheIdentifier:value];()=msg![env;this setRequestingContext:context];}
- (())dealloc {
    let h=env.objc.borrow::<Catalog>(this);let(image,slot,block,cache,context)=(h.image,h.destination,h.configuration,h.cache_identifier,h.context);
    let analyses=h.analyses.values().copied().collect::<Vec<_>>();for result in analyses{release(env,result);}
    let h=env.objc.borrow::<Catalog>(this);let(token,source)=(h.token,h.data_source);release(env,token);
    if !source.is_null(){crate::objc::weak::objc_destroyWeak(env,source);env.mem.free(source.cast());}
    if !slot.is_null(){crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
    if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,image);release(env,cache);release(env,context);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
