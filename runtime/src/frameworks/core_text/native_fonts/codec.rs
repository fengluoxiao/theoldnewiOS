/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Typed CF attributes. Non-plist values cannot be silently replaced or lost.
use super::*;
use std::collections::HashSet;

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
    encode_inner(env,value,&mut HashSet::new(),0)
}
fn encode_inner(env:&mut Environment,value:id,active:&mut HashSet<id>,depth:u32)->Result<Value,String> {
    if value==nil || depth>64 || !active.insert(value){return Err("nil, cyclic or deeply nested attribute".into());}
    retain(env,value);
    let result=(|| {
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
            let result=snapshot.iter().map(|&child|encode_inner(env,child,active,depth+1)).collect::<Result<Vec<_>,_>>();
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
                let mut dictionary=plist::Dictionary::new();
                for &(key,child) in &snapshot {
                    if !is(env,key,"NSString"){return Err("font attribute key is not a string".into());}
                    let name=to_rust_string(env,key).into_owned();
                    dictionary.insert(name,encode_inner(env,child,active,depth+1)?);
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
            let attrs:id=msg![env;value fontAttributes];return Ok(node("descriptor",encode_inner(env,attrs,active,depth+1)?));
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
        _=>Err(format!("unknown native attribute node {kind}")),
    }
}
