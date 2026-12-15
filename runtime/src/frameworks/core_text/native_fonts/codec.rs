/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Typed CF attributes. Non-plist values cannot be silently replaced or lost.
use super::*;
use std::collections::HashSet;

pub(super) struct FontLease(u64);
impl Drop for FontLease {
    fn drop(&mut self){if cfg!(target_os="ios"){unsafe{ffi::oldnewios_ct_release(self.0);}}}
}
pub(super) struct Encoded {
    pub(super) tree:Value,
    pub(super) leases:Vec<FontLease>,
}

pub(super) fn node(kind:&str,value:Value)->Value {
    Value::Dictionary(plist::Dictionary::from_iter([
        ("type",Value::String(kind.into())),("value",value),
    ]))
}
fn is(env:&mut Environment,value:id,name:&str)->bool {
    let class=env.objc.get_known_class(name,&mut env.mem);
    msg![env;value isKindOfClass:class]
}
pub(super) fn encode(env:&mut Environment,value:id)->Result<Value,String> {
    let encoded=encode_owned(env,value)?;
    if !encoded.leases.is_empty(){return Err("font handle attributes require an owned text transport".into());}
    Ok(encoded.tree)
}
pub(super) fn encode_owned(env:&mut Environment,value:id)->Result<Encoded,String> {
    let mut leases=Vec::new();
    let tree=encode_inner(env,value,&mut HashSet::new(),0,&mut leases)?;
    Ok(Encoded{tree,leases})
}
fn encode_inner(env:&mut Environment,value:id,active:&mut HashSet<id>,depth:u32,leases:&mut Vec<FontLease>)->Result<Value,String> {
    if value==nil || depth>64 || !active.insert(value){return Err("nil, cyclic or deeply nested attribute".into());}
    retain(env,value);
    let result=(|| {
        if let Some((handle,FONT))=object(env,value) {
            if is_zero(env,value){return Err("zero-point font cannot be shaped by native CoreText".into());}
            if !cfg!(target_os="ios"){return Err("font handles require an iOS host".into());}
            // Guest snapshots may be released before the native constructor
            // consumes all runs. A native +1 spans that entire transaction.
            let owned=unsafe{ffi::oldnewios_ct_retain(handle)};
            leases.push(FontLease(owned));
            return Ok(node("native-font",Value::Integer(handle.into())));
        }
        if let Some(color)=env.objc.get_host_object(value).and_then(|object|object.as_any().downcast_ref::<
            crate::frameworks::core_graphics::cg_color::CGColorHostObject>()) {
            return Ok(node("cgcolor",Value::Array([color.r,color.g,color.b,color.a].map(|v|Value::Real(v as f64)).to_vec())));
        }
        if is(env,value,"UIColor") {
            let color:id=msg![env;value CGColor];
            let (r,g,b,a)=crate::frameworks::core_graphics::cg_color::to_rgba(&env.objc,color);
            return Ok(node("uicolor",Value::Array([r,g,b,a].map(|v|Value::Real(v as f64)).to_vec())));
        }
        if is(env,value,"NSParagraphStyle"){return paragraph(env,value,active,depth,leases);}
        if require(env,value,DESCRIPTOR).is_some() {
            let attrs=copy_tree(env,value,0,None,0).ok_or("descriptor attributes unavailable")?;
            return Ok(node("descriptor",attrs));
        }
        if is(env,value,"NSString") {
            return Ok(node("scalar",Value::String(to_rust_string(env,value).into_owned())));
        }
        if is(env,value,"NSNumber") || is(env,value,"NSDate") {
            return Ok(node("scalar",crate::frameworks::foundation::ns_property_list_serialization::serialize_plist(env,value)));
        }
        if is(env,value,"NSData") {
            let bytes=crate::frameworks::foundation::ns_data::to_rust_slice(env,value).to_vec();
            return Ok(node("scalar",Value::Data(bytes)));
        }
        if is(env,value,"NSArray") {
            let count:u32=msg![env;value count];let mut snapshot=Vec::new();
            for index in 0..count {let child:id=msg![env;value objectAtIndex:index];retain(env,child);snapshot.push(child);}
            let result=snapshot.iter().map(|&child|encode_inner(env,child,active,depth+1,leases)).collect::<Result<Vec<_>,_>>();
            for child in snapshot {release(env,child);}
            return result.map(|values|node("array",Value::Array(values)));
        }
        if is(env,value,"NSDictionary") {
            let keys:id=msg![env;value allKeys];retain(env,keys);
            let count:u32=msg![env;keys count];let mut snapshot=Vec::new();
            for index in 0..count {
                let key:id=msg![env;keys objectAtIndex:index];let child:id=msg![env;value objectForKey:key];
                retain(env,key);retain(env,child);snapshot.push((key,child));
            }
            release(env,keys);
            let result=(|| {
                let mut strings=true;
                for &(key,_)in &snapshot{if !is(env,key,"NSString"){strings=false;break;}}
                if !strings {
                    let mut pairs=Vec::new();
                    for &(key,child)in &snapshot{pairs.push(Value::Array(vec![
                        encode_inner(env,key,active,depth+1,leases)?,encode_inner(env,child,active,depth+1,leases)?]));}
                    return Ok(node("pairs",Value::Array(pairs)));
                }
                let mut dictionary=plist::Dictionary::new();
                for &(key,child) in &snapshot {
                    if !is(env,key,"NSString"){return Err("font attribute key is not a string".into());}
                    let name=to_rust_string(env,key).into_owned();
                    dictionary.insert(name,encode_inner(env,child,active,depth+1,leases)?);
                }
                Ok(node("dictionary",Value::Dictionary(dictionary)))
            })();
            for (key,child)in snapshot{release(env,key);release(env,child);}return result;
        }
        if is(env,value,"NSURL") {
            let string:id=msg![env;value absoluteString];return Ok(node("url",Value::String(to_rust_string(env,string).into_owned())));
        }
        if is(env,value,"NSCharacterSet") {
            let data:id=msg![env;value bitmapRepresentation];
            return Ok(node("charset",Value::Data(crate::frameworks::foundation::ns_data::to_rust_slice(env,data).to_vec())));
        }
        let descriptor=env.objc.get_known_class("UIFontDescriptor",&mut env.mem);
        let is_descriptor:bool=msg![env;value isKindOfClass:descriptor];
        if is_descriptor {
            let attrs:id=msg![env;value fontAttributes];return Ok(node("descriptor",encode_inner(env,attrs,active,depth+1,leases)?));
        }
        if is(env,value,"NSValue") {
            let encoding:ConstPtr<u8>=msg![env;value objCType];
            if env.mem.cstr_at_utf8(encoding).ok()==Some("{CGAffineTransform=ffffff}") {
                let bytes=env.mem.alloc(24);()=msg![env;value getValue:bytes];
                let result=env.mem.bytes_at(bytes.cast(),24).to_vec();env.mem.free(bytes);
                return Ok(node("scalar",Value::Data(result)));
            }
        }
        Err(format!("unsupported font attribute class {}",env.objc.get_class_name(ObjC::read_isa(value,&env.mem))))
    })();
    active.remove(&value);release(env,value);result
}
pub(super) fn decode(env:&mut Environment,tree:&Value)->Result<id,String> { decode_inner(env,tree,0) }
fn decode_inner(env:&mut Environment,tree:&Value,depth:u32)->Result<id,String> {
    if depth>64{return Err("native attribute nesting limit".into());}
    let dictionary=tree.as_dictionary().ok_or("native attribute is not a node")?;
    let kind=dictionary.get("type").and_then(Value::as_string).ok_or("native attribute type absent")?;
    let value=dictionary.get("value").ok_or("native attribute value absent")?;
    match kind {
        "font-description"=>{
            let fields=value.as_dictionary().ok_or("native font description is not a dictionary")?;
            let attrs=fields.get("attributes").ok_or("native font has no attributes")?;
            let size=fields.get("size").and_then(Value::as_real).ok_or("native font has no size")? as f32;
            let values=fields.get("matrix").and_then(Value::as_array).ok_or("native font has no matrix")?;
            let mut matrix=[0.0;6];if values.len()!=6{return Err("native font matrix length".into());}
            for (to,from)in matrix.iter_mut().zip(values){*to=from.as_real().ok_or("native matrix component")? as f32;}
            let descriptor=create(env,5,0,0,Some(attrs),0.0,None,0,0,DESCRIPTOR);
            let result=if let Some(base)=require(env,descriptor,DESCRIPTOR){create(env,0,base,0,None,size,Some(matrix),0,0,FONT)}else{nil};
            release(env,descriptor);Ok(result)
        }
        "cgcolor"|"uicolor"=>{
            let values=value.as_array().ok_or("native color has no components")?;
            if values.len()!=4{return Err("native color component count".into());}
            let mut rgba=[0.0;4];for (to,from)in rgba.iter_mut().zip(values){*to=from.as_real().ok_or("native color component")? as f32;}
            let color=crate::frameworks::core_graphics::cg_color::from_rgba(env,(rgba[0],rgba[1],rgba[2],rgba[3]));
            if kind=="cgcolor"{return Ok(color);}
            let result:id=msg_class![env;UIColor colorWithCGColor:color];retain(env,result);release(env,color);Ok(result)
        }
        "paragraph"=>decode_paragraph(env,value,depth+1),
        "scalar"=> {
            if !matches!(value,Value::String(_)|Value::Integer(_)|Value::Real(_)|Value::Boolean(_)|Value::Data(_)|Value::Date(_)){
                return Err("non-scalar in native scalar node".into());
            }
            Ok(deserialize_plist(env,value,0))
        }
        "url"|"charset"=>{
            let input=deserialize_plist(env,value,0);
            let result:id=if kind=="url"{msg_class![env;NSURL URLWithString:input]}
                else{msg_class![env;NSCharacterSet characterSetWithBitmapRepresentation:input]};
            retain(env,result);release(env,input);Ok(result)
        }
        "descriptor"=>Ok(create(env,5,0,0,Some(value),0.0,None,0,0,DESCRIPTOR)),
        "array"=>{
            let values=value.as_array().ok_or("native array node has no array")?;
            let result:id=msg_class![env;NSMutableArray new];
            let outcome=(||{
                for value in values{let child=decode_inner(env,value,depth+1)?;()=msg![env;result addObject:child];release(env,child);}
                Ok(msg![env;result copy])
            })();release(env,result);outcome
        }
        "dictionary"=>{
            let values=value.as_dictionary().ok_or("native dictionary node has no dictionary")?;
            let result:id=msg_class![env;NSMutableDictionary new];
            let outcome=(||{
                for (key,value)in values {
                    let child=decode_inner(env,value,depth+1)?;
                    let key=crate::frameworks::foundation::ns_string::from_rust_string(env,key.clone());
                    ()=msg![env;result setObject:child forKey:key];release(env,child);release(env,key);
                }
                Ok(msg![env;result copy])
            })();release(env,result);outcome
        }
        "pairs"=>{
            let pairs=value.as_array().ok_or("native keyed pairs are not an array")?;
            let result:id=msg_class![env;NSMutableDictionary new];
            let outcome=(||{
                for pair in pairs {
                    let pair=pair.as_array().ok_or("native keyed pair is not an array")?;
                    if pair.len()!=2{return Err("native keyed pair length".into());}
                    let key=decode_inner(env,&pair[0],depth+1)?;
                    let child=match decode_inner(env,&pair[1],depth+1){Ok(child)=>child,Err(error)=>{release(env,key);return Err(error);}};
                    ()=msg![env;result setObject:child forKey:key];release(env,child);release(env,key);
                }
                Ok(msg![env;result copy])
            })();release(env,result);outcome
        }
        _=>Err(format!("unknown native attribute node {kind}")),
    }
}

fn paragraph(env:&mut Environment,value:id,active:&mut HashSet<id>,depth:u32,leases:&mut Vec<FontLease>)->Result<Value,String> {
    let mut fields=plist::Dictionary::new();
    macro_rules! float_field {($name:ident)=>{{let v:f32=msg![env;value $name];fields.insert(stringify!($name).into(),Value::Real(v as f64));}};}
    macro_rules! integer_field {($name:ident)=>{{let v:i32=msg![env;value $name];fields.insert(stringify!($name).into(),Value::Integer(v.into()));}};}
    integer_field!(alignment);integer_field!(lineBreakMode);integer_field!(baseWritingDirection);
    float_field!(firstLineHeadIndent);float_field!(headIndent);float_field!(tailIndent);float_field!(defaultTabInterval);
    float_field!(lineHeightMultiple);float_field!(maximumLineHeight);float_field!(minimumLineHeight);float_field!(lineSpacing);
    float_field!(paragraphSpacing);float_field!(paragraphSpacingBefore);float_field!(hyphenationFactor);
    let stops:id=msg![env;value tabStops];retain(env,stops);
    let result=(|| {
        let count:u32=msg![env;stops count];let mut tabs=Vec::new();
        for index in 0..count {
            let tab:id=msg![env;stops objectAtIndex:index];retain(env,tab);
            let alignment:i32=msg![env;tab alignment];let location:f32=msg![env;tab location];
            let options:id=msg![env;tab options];let options=encode_inner(env,options,active,depth+1,leases);
            release(env,tab);
            tabs.push(Value::Dictionary(plist::Dictionary::from_iter([("alignment",Value::Integer(alignment.into())),
                ("location",Value::Real(location as f64)),("options",options?)])));
        }
        fields.insert("tabStops".into(),Value::Array(tabs));Ok(node("paragraph",Value::Dictionary(fields)))
    })();release(env,stops);result
}
fn decode_paragraph(env:&mut Environment,value:&Value,depth:u32)->Result<id,String> {
    let fields=value.as_dictionary().ok_or("native paragraph fields")?;
    let result:id=msg_class![env;NSMutableParagraphStyle new];
    let outcome=(|| {
        for (name,value)in fields {
            macro_rules! float_set {($setter:ident)=>{{let v=value.as_real().ok_or("paragraph float")? as f32;()=msg![env;result $setter:v];}};}
            macro_rules! int_set {($setter:ident)=>{{let v=value.as_signed_integer().ok_or("paragraph integer")? as i32;()=msg![env;result $setter:v];}};}
            match name.as_str() {
                "alignment"=>int_set!(setAlignment),"lineBreakMode"=>int_set!(setLineBreakMode),"baseWritingDirection"=>int_set!(setBaseWritingDirection),
                "firstLineHeadIndent"=>float_set!(setFirstLineHeadIndent),"headIndent"=>float_set!(setHeadIndent),"tailIndent"=>float_set!(setTailIndent),
                "defaultTabInterval"=>float_set!(setDefaultTabInterval),"lineHeightMultiple"=>float_set!(setLineHeightMultiple),
                "maximumLineHeight"=>float_set!(setMaximumLineHeight),"minimumLineHeight"=>float_set!(setMinimumLineHeight),"lineSpacing"=>float_set!(setLineSpacing),
                "paragraphSpacing"=>float_set!(setParagraphSpacing),"paragraphSpacingBefore"=>float_set!(setParagraphSpacingBefore),"hyphenationFactor"=>float_set!(setHyphenationFactor),
                "tabStops"=>{
                    let tabs=value.as_array().ok_or("native tab stops")?;let array:id=msg_class![env;NSMutableArray new];
                    let outcome:Result<(),String>=(||{
                        for tab in tabs {
                            let tab=tab.as_dictionary().ok_or("native tab")?;
                            let alignment=tab.get("alignment").and_then(Value::as_signed_integer).ok_or("native tab alignment")? as i32;
                            let location=tab.get("location").and_then(Value::as_real).ok_or("native tab location")? as f32;
                            let options=decode_inner(env,tab.get("options").ok_or("native tab options")?,depth+1)?;
                            let value:id=msg_class![env;NSTextTab alloc];
                            let value:id=msg![env;value initWithTextAlignment:alignment location:location options:options];release(env,options);
                            ()=msg![env;array addObject:value];release(env,value);
                        }
                        ()=msg![env;result setTabStops:array];Ok(())
                    })();release(env,array);outcome?;
                }
                _=>return Err("unsupported native paragraph field".into()),
            }
        }
        Ok(())
    })();
    if let Err(error)=outcome{release(env,result);return Err(error);}Ok(result)
}
