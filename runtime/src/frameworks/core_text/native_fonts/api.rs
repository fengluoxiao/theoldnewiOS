/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Legacy scalar/struct ABI to native font services. CF Create/Copy results own
//! one reference; borrowed getters keep their normal legacy ownership rules.
use super::*;

pub(crate) fn CTFontDescriptorCreateWithAttributes(env:&mut Environment,attrs:id)->id {
    let tree=if attrs==nil{codec::node("dictionary",Value::Dictionary(plist::Dictionary::new()))}
        else{let Some(tree)=attributes(env,attrs)else{return nil;};tree};
    create(env,5,0,0,Some(&tree),0.0,None,0,0,DESCRIPTOR)
}
pub(crate) fn CTFontDescriptorCreateWithTextStyle(env:&mut Environment,style:id,category:id,language:id)->id {
    if style==nil{return nil;}
    let mut values=plist::Dictionary::new();
    for (key,value)in[("style",style),("category",category),("language",language)] {
        if value!=nil {values.insert(key.into(),codec::node("scalar",Value::String(to_rust_string(env,value).into_owned())));}
    }
    let tree=codec::node("dictionary",Value::Dictionary(values));create(env,6,0,0,Some(&tree),0.0,None,0,0,DESCRIPTOR)
}
pub(crate) fn CTFontCreateWithFontDescriptor(env:&mut Environment,descriptor:id,size:f32,pointer:ConstVoidPtr)->id {
    let matrix=matrix(env,pointer);
    with_descriptor(env,descriptor,|env,base|create(env,0,base,0,None,size,matrix,0,0,FONT))
}
pub(crate) fn CTFontCreateWithName(env:&mut Environment,name:id,size:f32,pointer:ConstVoidPtr)->id {
    if name==nil{return nil;}
    let tree=codec::node("scalar",Value::String(to_rust_string(env,name).into_owned()));let matrix=matrix(env,pointer);
    create(env,1,0,0,Some(&tree),size,matrix,0,0,FONT)
}
pub(crate) fn CTFontCreateUIFontForLanguage(env:&mut Environment,kind:i32,size:f32,language:id)->id {
    let tree=if language==nil{None}else{Some(codec::node("scalar",Value::String(to_rust_string(env,language).into_owned())))};
    create(env,2,0,0,tree.as_ref(),size,None,kind as u32,0,FONT)
}
pub(crate) fn CTFontCreateCopyWithAttributes(env:&mut Environment,font:id,size:f32,pointer:ConstVoidPtr,attributes:id)->id {
    let Some(base)=require(env,font,FONT)else{return nil;};
    let matrix=matrix(env,pointer);let zero=is_zero(env,font);
    if attributes==nil{return create_with_zero(env,3,base,0,None,size,matrix,0,0,FONT,zero);}
    retain(env,font);
    let result=with_descriptor(env,attributes,|env,secondary|create(env,3,base,secondary,None,size,matrix,0,0,FONT));
    release(env,font);result
}
pub(crate) fn CTFontCreateCopyWithSymbolicTraits(env:&mut Environment,font:id,size:f32,pointer:ConstVoidPtr,traits:u32,mask:u32)->id {
    let Some(base)=require(env,font,FONT)else{return nil;};let matrix=matrix(env,pointer);
    let zero=is_zero(env,font);create_with_zero(env,4,base,0,None,size,matrix,traits,mask,FONT,zero)
}
pub(crate) fn CTFontCreateWithGraphicsFont(env:&mut Environment,font:id,size:f32,pointer:ConstVoidPtr,attributes:id)->id {
    let Some(base)=require(env,font,GRAPHICS)else{return nil;};
    let matrix=matrix(env,pointer);
    if attributes==nil{return create(env,10,base,0,None,size,matrix,0,0,FONT);}
    retain(env,font);
    let result=with_descriptor(env,attributes,|env,secondary|create(env,10,base,secondary,None,size,matrix,0,0,FONT));
    release(env,font);result
}
pub(crate) fn CTFontDescriptorCreateCopyWithAttributes(env:&mut Environment,descriptor:id,attrs:id)->id {
    retain(env,descriptor);
    let result=if let Some(tree)=attributes(env,attrs){with_descriptor(env,descriptor,|env,base|create(env,11,base,0,Some(&tree),0.0,None,0,0,DESCRIPTOR))}else{nil};
    release(env,descriptor);result
}
pub(crate) fn CTFontDescriptorCreateWithNameAndSize(env:&mut Environment,name:id,size:f32)->id {
    let mut attrs=plist::Dictionary::new();
    if name!=nil{attrs.insert("NSFontNameAttribute".into(),codec::node("scalar",Value::String(to_rust_string(env,name).into_owned())));}
    attrs.insert("NSFontSizeAttribute".into(),codec::node("scalar",Value::Real(size as f64)));
    create(env,5,0,0,Some(&codec::node("dictionary",Value::Dictionary(attrs))),0.0,None,0,0,DESCRIPTOR)
}
pub(crate) fn CTFontDescriptorCreateMatchingFontDescriptor(env:&mut Environment,descriptor:id,keys:id)->id {
    let tree=if keys==nil{None}else{let array:id=msg![env;keys allObjects];let Some(tree)=attributes(env,array)else{return nil;};Some(tree)};
    with_descriptor(env,descriptor,|env,base|create(env,7,base,0,tree.as_ref(),0.0,None,0,0,DESCRIPTOR))
}
pub(crate) fn CTFontDescriptorCreateMatchingFontDescriptors(env:&mut Environment,descriptor:id,keys:id)->id {
    let tree=if keys==nil{None}else{let array:id=msg![env;keys allObjects];let Some(tree)=attributes(env,array)else{return nil;};Some(tree)};
    let bytes=tree.map(|tree|{let mut bytes=Vec::new();plist::to_writer_binary(&mut bytes,&tree).map(|()|bytes)}).transpose();
    let Ok(bytes)=bytes else{return nil;};
    with_descriptor(env,descriptor,|env,base|copy_descriptor_value(env,base,2,bytes.as_deref()))
}
pub(crate) fn CTFontDescriptorCopyAttributes(env:&mut Environment,descriptor:id)->id {
    with_descriptor(env,descriptor,|env,base|copy_descriptor_value(env,base,0,None))
}
pub(crate) fn CTFontDescriptorCopyAttribute(env:&mut Environment,descriptor:id,key:id)->id {
    if key==nil{return nil;}let key=to_rust_string(env,key).into_owned();
    if require(env,descriptor,FONT).is_some(){return copy_value(env,descriptor,1,Some(key.as_bytes()),0);}
    with_descriptor(env,descriptor,|env,base|copy_descriptor_value(env,base,1,Some(key.as_bytes())))
}
pub(crate) fn CTFontCopyAttribute(env:&mut Environment,font:id,key:id)->id {CTFontDescriptorCopyAttribute(env,font,key)}
pub(crate) fn CTFontCopyFontDescriptor(env:&mut Environment,font:id)->id {descriptor(env,font)}
pub(crate) fn CTFontCopyGraphicsFont(env:&mut Environment,font:id,attributes:MutPtr<id>)->id {
    if !attributes.is_null(){
        let d=if let Some(base)=require(env,font,FONT){create(env,15,base,0,None,0.0,None,0,0,DESCRIPTOR)}else{nil};
        env.mem.write(attributes,d);
    }
    copy_graphics(env,font)
}
macro_rules! metric_api {($name:ident,$index:expr,$result:ty)=>{pub(crate) fn $name(env:&mut Environment,font:id)->$result{metric(env,font,$index)as $result}};}
metric_api!(CTFontGetSize,0,f32);metric_api!(CTFontGetAscent,1,f32);metric_api!(CTFontGetDescent,2,f32);
metric_api!(CTFontGetLeading,3,f32);metric_api!(CTFontGetCapHeight,4,f32);metric_api!(CTFontGetXHeight,5,f32);
metric_api!(CTFontGetUnderlinePosition,6,f32);metric_api!(CTFontGetUnderlineThickness,7,f32);metric_api!(CTFontGetSlantAngle,8,f32);
metric_api!(CTFontGetGlyphCount,9,i32);metric_api!(CTFontGetUnitsPerEm,10,u32);metric_api!(CTFontGetSymbolicTraits,11,u32);
pub(crate) fn CTFontGetMatrix(env:&mut Environment,font:id)->CGAffineTransform {
    let [a,b,c,d,tx,ty]=geometry(env,font,0);CGAffineTransform{a,b,c,d,tx,ty}
}
pub(crate) fn CTFontGetBoundingBox(env:&mut Environment,font:id)->CGRect {
    let [x,y,width,height,_,_]=geometry(env,font,1);CGRect{origin:CGPoint{x,y},size:CGSize{width,height}}
}
macro_rules! copy_api {($name:ident,$op:expr)=>{pub(crate) fn $name(env:&mut Environment,font:id)->id{copy_value(env,font,$op,None,0)}};}
copy_api!(CTFontCopyFamilyName,2);copy_api!(CTFontCopyPostScriptName,3);copy_api!(CTFontCopyFullName,4);
copy_api!(CTFontCopyDisplayName,5);copy_api!(CTFontCopyTraits,6);
pub(crate) fn CTFontCopyName(env:&mut Environment,font:id,key:id)->id {
    if key==nil{return nil;}let key=to_rust_string(env,key).into_owned();copy_value(env,font,8,Some(key.as_bytes()),0)
}
pub(crate) fn CTFontCopyTable(env:&mut Environment,font:id,table:u32,options:u32)->id {
    let Some(handle)=require(env,font,FONT)else{return nil;};
    decode_value(env,copy_raw_tree_with_options(handle,FONT,7,None,table,options))
}
pub(crate) fn CTFontGetTypeID(env:&mut Environment)->i32 {env.objc.get_known_class(FONT_CLASS,&mut env.mem).to_bits()as i32}
pub(crate) fn CTFontDescriptorGetTypeID(env:&mut Environment)->i32 {env.objc.get_known_class(DESCRIPTOR_CLASS,&mut env.mem).to_bits()as i32}
pub(crate) fn CTFontSwapDefaultSize(env:&mut Environment,size:f32)->f32 {
    let thread=env.current_thread as usize;
    let state=&mut env.framework_state.core_text.default_sizes;
    let previous=state.get(&thread).copied().unwrap_or(12.0);
    if size==12.0{state.remove(&thread);}else{state.insert(thread,size);}previous
}
pub(crate) fn CTFontGetGlyphsForCharacters(env:&mut Environment,font:id,chars:ConstPtr<u16>,glyphs:MutPtr<u16>,count:i32)->bool {
    let Some((handle,kind))=object(env,font)else{return false;};
    if !matches!(kind,FONT|GRAPHICS) || count<0{return false;}
    let count=count as u32;let Some(bytes)=count.checked_mul(2)else{return false;};
    if count>0 && (env.mem.get_bytes_fallible(chars.cast(),bytes).is_none() || env.mem.get_bytes_fallible(glyphs.cast_const().cast(),bytes).is_none()){return false;}
    let input:Vec<u16>=(0..count).map(|i|env.mem.read(chars+i)).collect();let mut output=vec![0u16;count as usize];
    #[cfg(target_os="ios")]
    let success=unsafe{ffi::oldnewios_ct_characters(handle,kind,input.as_ptr(),output.as_mut_ptr(),count)!=0};
    #[cfg(not(target_os="ios"))]
    let success={let _=(handle,kind,input);false};
    for (i,value)in output.into_iter().enumerate(){env.mem.write(glyphs+i as u32,value);}success
}
fn glyph_metrics(env:&mut Environment,font:id,orientation:i32,glyphs:ConstPtr<u16>,count:i32,boxes:bool)->Option<(f64,Vec<f32>)> {
    let (handle,kind)=object(env,font)?;
    if !matches!(kind,FONT|GRAPHICS) || count<0 || !(0..=2).contains(&orientation){return None;}
    let count=count as u32;let bytes=count.checked_mul(2)?;
    if count>0 && env.mem.get_bytes_fallible(glyphs.cast(),bytes).is_none(){return None;}
    let input:Vec<u16>=(0..count).map(|i|env.mem.read(glyphs+i)).collect();
    let length=if boxes{count.checked_add(u32::from(kind==FONT))?.checked_mul(4)?}else{count.checked_mul(2)?};
    let mut output=vec![0.0;length as usize];
    #[cfg(target_os="ios")]
    let total=unsafe{ffi::oldnewios_ct_glyph_metrics(handle,kind,orientation,input.as_ptr(),count,u32::from(boxes),output.as_mut_ptr())};
    #[cfg(not(target_os="ios"))]
    let total={let _=(handle,kind,input);f64::NAN};
    if !total.is_finite(){return None;}
    if kind==FONT && is_zero(env,font){output.fill(0.0);return Some((0.0,output));}
    Some((total,output))
}
pub(crate) fn CTFontGetAdvancesForGlyphs(env:&mut Environment,font:id,orientation:i32,glyphs:ConstPtr<u16>,advances:MutPtr<CGSize>,count:i32)->f64 {
    let Some((total,values))=glyph_metrics(env,font,orientation,glyphs,count,false)else{return 0.0;};
    if !advances.is_null(){for (i,v)in values.chunks_exact(2).enumerate(){env.mem.write(advances+i as u32,CGSize{width:v[0],height:v[1]});}}total
}
pub(crate) fn CTFontGetBoundingRectsForGlyphs(env:&mut Environment,font:id,orientation:i32,glyphs:ConstPtr<u16>,rects:MutPtr<CGRect>,count:i32)->CGRect {
    let Some((_,values))=glyph_metrics(env,font,orientation,glyphs,count,true)else{return CGRect::default();};
    let mut values=values.chunks_exact(4);let Some(v)=values.next()else{return CGRect::default();};
    let total=CGRect{origin:CGPoint{x:v[0],y:v[1]},size:CGSize{width:v[2],height:v[3]}};
    if !rects.is_null(){for (i,v)in values.enumerate(){env.mem.write(rects+i as u32,CGRect{origin:CGPoint{x:v[0],y:v[1]},size:CGSize{width:v[2],height:v[3]}});}}total
}
pub(crate) fn CTFontGetGlyphWithName(env:&mut Environment,font:id,name:id)->u16 {
    let Some((handle,kind))=object(env,font)else{return 0;};if !matches!(kind,FONT|GRAPHICS)||name==nil{return 0;}
    let name=to_rust_string(env,name).into_owned();
    #[cfg(target_os="ios")]
    unsafe{ffi::oldnewios_ct_named_glyph(handle,kind,name.as_ptr(),name.len())}
    #[cfg(not(target_os="ios"))]
    {let _=(handle,kind,name);0}
}
pub(crate) fn CGFontCreateWithFontName(env:&mut Environment,name:id)->id {
    if name==nil{return nil;}let tree=codec::node("scalar",Value::String(to_rust_string(env,name).into_owned()));
    create(env,8,0,0,Some(&tree),0.0,None,0,0,GRAPHICS)
}
pub(crate) fn CGFontCreateWithDataProvider(env:&mut Environment,provider:id)->id {
    if provider==nil{return nil;}let bytes=crate::frameworks::core_graphics::cg_data_provider::borrow_bytes(env,provider).to_vec();
    create(env,9,0,0,Some(&codec::node("scalar",Value::Data(bytes))),0.0,None,0,0,GRAPHICS)
}
pub(crate) fn CGFontCreateCopyWithVariations(env:&mut Environment,font:id,variations:id)->id {
    let Some(base)=require(env,font,GRAPHICS)else{return nil;};
    let tree=if variations==nil{None}else{let Some(tree)=attributes(env,variations)else{return nil;};Some(tree)};
    create(env,12,base,0,tree.as_ref(),0.0,None,0,0,GRAPHICS)
}
pub(crate) fn CGFontGetGlyphAdvances(env:&mut Environment,font:id,glyphs:ConstPtr<u16>,count:u32,advances:MutPtr<i32>)->bool {
    let Ok(count)=count.try_into()else{return false;};let Some((_,values))=glyph_metrics(env,font,1,glyphs,count,false)else{return false;};
    if !advances.is_null(){for (i,v)in values.chunks_exact(2).enumerate(){env.mem.write(advances+i as u32,v[0]as i32);}}true
}
pub(crate) fn CGFontGetGlyphBBoxes(env:&mut Environment,font:id,glyphs:ConstPtr<u16>,count:u32,rects:MutPtr<CGRect>)->bool {
    let Ok(count)=count.try_into()else{return false;};let Some((_,values))=glyph_metrics(env,font,1,glyphs,count,true)else{return false;};
    if !rects.is_null(){for (i,v)in values.chunks_exact(4).enumerate(){env.mem.write(rects+i as u32,CGRect{origin:CGPoint{x:v[0],y:v[1]},size:CGSize{width:v[2],height:v[3]}});}}true
}
metric_api!(CGFontGetNumberOfGlyphs,9,i32);metric_api!(CGFontGetUnitsPerEm,10,i32);
metric_api!(CGFontGetAscent,1,i32);metric_api!(CGFontGetDescent,2,i32);metric_api!(CGFontGetLeading,3,i32);
metric_api!(CGFontGetCapHeight,4,i32);metric_api!(CGFontGetXHeight,5,i32);metric_api!(CGFontGetItalicAngle,8,f32);metric_api!(CGFontGetStemV,12,f32);
pub(crate) fn CGFontGetTypeID(env:&mut Environment)->u32{env.objc.get_known_class(GRAPHICS_CLASS,&mut env.mem).to_bits()}
pub(crate) fn CGFontGetGlyphsForUnichars(env:&mut Environment,font:id,chars:ConstPtr<u16>,glyphs:MutPtr<u16>,count:u32)->bool {
    let Ok(count)=count.try_into()else{return false;};CTFontGetGlyphsForCharacters(env,font,chars,glyphs,count)
}
pub(crate) fn CGFontGetGlyphWithGlyphName(env:&mut Environment,font:id,name:id)->u16{CTFontGetGlyphWithName(env,font,name)}
copy_api!(CGFontCopyPostScriptName,3);copy_api!(CGFontCopyFullName,4);copy_api!(CGFontCopyTableTags,9);
pub(crate) fn CGFontCopyTableForTag(env:&mut Environment,font:id,tag:u32)->id{copy_value(env,font,7,None,tag)}
pub(crate) fn CGFontCopyGlyphNameForGlyph(env:&mut Environment,font:id,glyph:u16)->id{copy_value(env,font,10,None,glyph as u32)}
pub(crate) fn CGFontGetFontBBox(env:&mut Environment,font:id)->CGRect{CTFontGetBoundingBox(env,font)}
pub(crate) fn CTFontDrawGlyphs(env:&mut Environment,font:id,glyphs:ConstPtr<u16>,positions:ConstPtr<CGPoint>,count:u32,context:id) {
    crate::frameworks::core_graphics::cg_context::native_text::ct_draw(env,font,glyphs,positions,count,context);
}

// Existing CoreText font exports are routed here by the integration patch.
// This list contains only additions, so there cannot be two resolvers for one
// export whose order accidentally revives the old circular implementation.
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTFontCreateWithName(_,_,_)),export_c_func!(CTFontCreateUIFontForLanguage(_,_,_)),
    export_c_func!(CTFontCreateCopyWithAttributes(_,_,_,_)),export_c_func!(CTFontCreateCopyWithSymbolicTraits(_,_,_,_,_)),
    export_c_func!(CTFontDescriptorCreateCopyWithAttributes(_,_)),export_c_func!(CTFontDescriptorCreateWithNameAndSize(_,_)),
    export_c_func!(CTFontDescriptorCreateMatchingFontDescriptor(_,_)),export_c_func!(CTFontDescriptorCreateMatchingFontDescriptors(_,_)),
    export_c_func!(CTFontDescriptorCopyAttributes(_)),export_c_func!(CTFontDescriptorCopyAttribute(_,_)),
    export_c_func!(CTFontCopyAttribute(_,_)),export_c_func!(CTFontCopyFontDescriptor(_)),
    export_c_func!(CTFontGetCapHeight(_)),export_c_func!(CTFontGetXHeight(_)),export_c_func!(CTFontGetUnderlinePosition(_)),
    export_c_func!(CTFontGetUnderlineThickness(_)),export_c_func!(CTFontGetSlantAngle(_)),export_c_func!(CTFontGetGlyphCount(_)),
    export_c_func!(CTFontGetUnitsPerEm(_)),export_c_func!(CTFontGetSymbolicTraits(_)),export_c_func!(CTFontGetMatrix(_)),export_c_func!(CTFontGetBoundingBox(_)),
    export_c_func!(CTFontCopyFamilyName(_)),export_c_func!(CTFontCopyPostScriptName(_)),export_c_func!(CTFontCopyFullName(_)),
    export_c_func!(CTFontCopyDisplayName(_)),export_c_func!(CTFontCopyTraits(_)),export_c_func!(CTFontCopyName(_,_)),export_c_func!(CTFontCopyTable(_,_,_)),
    export_c_func!(CTFontGetTypeID()),export_c_func!(CTFontDescriptorGetTypeID()),export_c_func!(CTFontSwapDefaultSize(_)),
    export_c_func!(CTFontGetAdvancesForGlyphs(_,_,_,_,_)),export_c_func!(CTFontGetBoundingRectsForGlyphs(_,_,_,_,_)),export_c_func!(CTFontGetGlyphWithName(_,_)),
    export_c_func!(CTFontDrawGlyphs(_,_,_,_,_)),
];
