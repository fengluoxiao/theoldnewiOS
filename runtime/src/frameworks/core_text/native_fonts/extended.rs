/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! The public font factory, fallback, feature and glyph-outline families used
//! below original UIKit/UIFoundation. All font decisions remain in CoreText.
use super::*;

fn named(env:&mut Environment,value:id)->Option<Value> {
    (value!=nil).then(||codec::node("scalar",Value::String(to_rust_string(env,value).into_owned())))
}
fn CTFontCreateWithNameAndOptions(env:&mut Environment,name:id,size:f32,pointer:ConstVoidPtr,options:u32)->id {
    let Some(tree)=named(env,name)else{return nil;};let matrix=matrix(env,pointer);
    create(env,16,0,0,Some(&tree),size,matrix,options,0,FONT)
}
fn CTFontCreateWithFontDescriptorAndOptions(env:&mut Environment,descriptor:id,size:f32,pointer:ConstVoidPtr,options:u32)->id {
    let matrix=matrix(env,pointer);
    with_descriptor(env,descriptor,|env,base|create(env,17,base,0,None,size,matrix,options,0,FONT))
}
fn CTFontCreateCopyWithFamily(env:&mut Environment,font:id,size:f32,pointer:ConstVoidPtr,family:id)->id {
    let Some(base)=require(env,font,FONT)else{return nil;};retain(env,font);
    let result=(|| {
        let Some(tree)=named(env,family)else{return nil;};let matrix=matrix(env,pointer);let zero=is_zero(env,font);
        create_with_zero(env,18,base,0,Some(&tree),size,matrix,0,0,FONT,zero)
    })();release(env,font);result
}
fn CTFontDescriptorCreateCopyWithFamily(env:&mut Environment,descriptor:id,family:id)->id {
    retain(env,descriptor);
    let result=named(env,family).map_or(nil,|tree|
        with_descriptor(env,descriptor,|env,base|create(env,19,base,0,Some(&tree),0.0,None,0,0,DESCRIPTOR)));
    release(env,descriptor);result
}
fn CTFontDescriptorCreateCopyWithSymbolicTraits(env:&mut Environment,descriptor:id,traits:u32,mask:u32)->id {
    with_descriptor(env,descriptor,|env,base|create(env,20,base,0,None,0.0,None,traits,mask,DESCRIPTOR))
}
fn CTFontDescriptorCreateCopyWithVariation(env:&mut Environment,descriptor:id,identifier:id,value:f32)->id {
    if !value.is_finite(){return nil;}retain(env,descriptor);
    let result=(|| {
        let Some(identifier)=attributes(env,identifier)else{return nil;};
        let tree=codec::node("dictionary",Value::Dictionary(plist::Dictionary::from_iter([
            ("identifier",identifier),("value",codec::node("scalar",Value::Real(value as f64)))])));
        with_descriptor(env,descriptor,|env,base|create(env,21,base,0,Some(&tree),0.0,None,0,0,DESCRIPTOR))
    })();release(env,descriptor);result
}
fn CTFontDescriptorCreateCopyWithFeature(env:&mut Environment,descriptor:id,feature:id,selector:id)->id {
    retain(env,descriptor);retain(env,feature);retain(env,selector);
    let tree=(||Some(codec::node("dictionary",Value::Dictionary(plist::Dictionary::from_iter([
        ("feature",attributes(env,feature)?),("selector",attributes(env,selector)?)])))))();
    let result=tree.map_or(nil,|tree|with_descriptor(env,descriptor,|env,base|create(env,22,base,0,Some(&tree),0.0,None,0,0,DESCRIPTOR)));
    release(env,selector);release(env,feature);release(env,descriptor);result
}
fn CTFontCreateForString(env:&mut Environment,font:id,string:id,range:CFRange)->id {
    let Some(base)=require(env,font,FONT)else{return nil;};
    if string==nil || range.location<0 || range.length<0{return nil;}
    retain(env,font);retain(env,string);
    let result=(|| {
        let count:u32=msg![env;string length];let Some(end)=range.location.checked_add(range.length)else{return nil;};
        if end as u32>count{return nil;}
        let Some(length)=count.checked_mul(2)else{return nil;};
        let output=env.mem.alloc(length);let full=NSRange{location:0,length:count};
        ()=msg![env;string getCharacters:(output.cast::<u16>()) range:full];
        let data=env.mem.bytes_at(output.cast(),length).to_vec();env.mem.free(output);
        let tree=codec::node("dictionary",Value::Dictionary(plist::Dictionary::from_iter([
            ("text",codec::node("scalar",Value::Data(data))),
            ("location",codec::node("scalar",Value::Integer(range.location.into()))),
            ("length",codec::node("scalar",Value::Integer(range.length.into())))])));
        let zero=is_zero(env,font);create_with_zero(env,23,base,0,Some(&tree),0.0,None,0,0,FONT,zero)
    })();release(env,string);release(env,font);result
}
macro_rules! font_copy {($name:ident,$op:expr)=>{fn $name(env:&mut Environment,font:id)->id{copy_value(env,font,$op,None,0)}};}
font_copy!(CTFontCopyCharacterSet,9);font_copy!(CTFontCopySupportedLanguages,10);
font_copy!(CTFontCopyVariationAxes,11);font_copy!(CTFontCopyVariation,12);
font_copy!(CTFontCopyFeatures,13);font_copy!(CTFontCopyFeatureSettings,14);
fn CTFontGetStringEncoding(env:&mut Environment,font:id)->u32 {metric(env,font,13)as u32}
fn CTFontCopyDefaultCascadeListForLanguages(env:&mut Environment,font:id,languages:id)->id {
    retain(env,font);
    let result=(|| {
        let tree=if languages==nil{None}else{let Some(tree)=attributes(env,languages)else{return nil;};Some(tree)};
        let mut bytes=Vec::new();
        if tree.as_ref().is_some_and(|tree|plist::to_writer_binary(&mut bytes,tree).is_err()){return nil;}
        copy_value(env,font,15,tree.as_ref().map(|_|bytes.as_slice()),0)
    })();release(env,font);result
}
fn CTFontCopyLocalizedName(env:&mut Environment,font:id,key:id,language:MutPtr<id>)->id {
    if !language.is_null(){env.mem.write(language,nil);}
    let Some(key)=named(env,key)else{return nil;};
    let Some(key)=key.as_dictionary().and_then(|d|d.get("value")).and_then(Value::as_string)else{return nil;};
    let dictionary=copy_value(env,font,16,Some(key.as_bytes()),0);
    if dictionary==nil{return nil;}
    let name_key=crate::frameworks::foundation::ns_string::get_static_str(env,"name");
    let language_key=crate::frameworks::foundation::ns_string::get_static_str(env,"language");
    let result:id=msg![env;dictionary objectForKey:name_key];retain(env,result);
    if !language.is_null(){let value:id=msg![env;dictionary objectForKey:language_key];retain(env,value);env.mem.write(language,value);}
    release(env,dictionary);result
}
fn CTFontGetLigatureCaretPositions(env:&mut Environment,font:id,glyph:u16,positions:MutPtr<f32>,capacity:i32)->i32 {
    let Some(handle)=require(env,font,FONT)else{return 0;};
    if capacity<0 || !cfg!(target_os="ios"){return 0;}
    let Some(bytes)=(capacity as u32).checked_mul(4)else{return 0;};
    if !positions.is_null()&&env.mem.get_bytes_fallible(positions.cast_const().cast(),bytes).is_none(){return 0;}
    let mut output=vec![0.0;if positions.is_null(){0}else{capacity as usize}];
    extern "C" {fn oldnewios_ct_ligature(font:u64,glyph:u16,capacity:u32,out:*mut f32)->i64;}
    let count=unsafe{oldnewios_ct_ligature(handle,glyph,capacity as u32,if positions.is_null(){std::ptr::null_mut()}else{output.as_mut_ptr()})};
    let Ok(count)=i32::try_from(count)else{return 0;};if count<0{return 0;}
    let zero=is_zero(env,font);
    for (index,value)in output.into_iter().take(count as usize).enumerate(){env.mem.write(positions+index as u32,if zero{0.0}else{value});}count
}
fn CTFontGetOpticalBoundsForGlyphs(env:&mut Environment,font:id,glyphs:ConstPtr<u16>,rects:MutPtr<CGRect>,count:i32,options:u32)->CGRect {
    if require(env,font,FONT).is_none(){return CGRect::default();}
    let Some((_,values))=api::glyph_metrics(env,font,0,glyphs,count,2,options)else{return CGRect::default();};
    let mut chunks=values.chunks_exact(4);let Some(v)=chunks.next()else{return CGRect::default();};
    let total=CGRect{origin:CGPoint{x:v[0],y:v[1]},size:CGSize{width:v[2],height:v[3]}};
    if !rects.is_null(){for (index,v)in chunks.enumerate(){env.mem.write(rects+index as u32,CGRect{origin:CGPoint{x:v[0],y:v[1]},size:CGSize{width:v[2],height:v[3]}});}}total
}
fn CTFontCreatePathForGlyph(env:&mut Environment,font:id,glyph:u16,pointer:ConstVoidPtr)->id {
    let Some(handle)=require(env,font,FONT)else{return nil;};let matrix=matrix(env,pointer);
    if !cfg!(target_os="ios"){return nil;}
    extern "C" {fn oldnewios_ct_font_path(font:u64,glyph:u16,matrix:*const f32,zero:u32,length:*mut u32)->*mut std::ffi::c_void;}
    let mut length=0;let data=unsafe{oldnewios_ct_font_path(handle,glyph,matrix.as_ref().map_or(std::ptr::null(),|m|m.as_ptr()),u32::from(is_zero(env,font)),&mut length)};
    if data.is_null(){return nil;}
    let tree=unsafe{Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(data.cast::<u8>(),length as usize))).ok()};
    unsafe{ffi::oldnewios_ct_free(data);}
    let Some(tree)=tree else{return nil;};let Some(values)=tree.as_array()else{return nil;};
    let Some(values)=values.iter().map(|v|v.as_real().or_else(||v.as_signed_integer().map(|v|v as f64))).collect::<Option<Vec<_>>>()else{return nil;};
    crate::frameworks::core_graphics::cg_path::oldnewios_text_path_create(env,&values)
}
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTFontCreateWithNameAndOptions(_,_,_,_)),export_c_func!(CTFontCreateWithFontDescriptorAndOptions(_,_,_,_)),
    export_c_func!(CTFontCreateCopyWithFamily(_,_,_,_)),export_c_func!(CTFontDescriptorCreateCopyWithFamily(_,_)),
    export_c_func!(CTFontDescriptorCreateCopyWithSymbolicTraits(_,_,_)),export_c_func!(CTFontDescriptorCreateCopyWithVariation(_,_,_)),
    export_c_func!(CTFontDescriptorCreateCopyWithFeature(_,_,_)),export_c_func!(CTFontCreateForString(_,_,_)),
    export_c_func!(CTFontCopyCharacterSet(_)),export_c_func!(CTFontCopySupportedLanguages(_)),
    export_c_func!(CTFontCopyVariationAxes(_)),export_c_func!(CTFontCopyVariation(_)),export_c_func!(CTFontCopyFeatures(_)),export_c_func!(CTFontCopyFeatureSettings(_)),
    export_c_func!(CTFontGetStringEncoding(_)),export_c_func!(CTFontCopyDefaultCascadeListForLanguages(_,_)),export_c_func!(CTFontCopyLocalizedName(_,_,_)),
    export_c_func!(CTFontGetLigatureCaretPositions(_,_,_,_)),export_c_func!(CTFontGetOpticalBoundsForGlyphs(_,_,_,_,_)),export_c_func!(CTFontCreatePathForGlyph(_,_,_)),
];
