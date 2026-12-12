/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Native JavaScriptCore with interpreter-owned Objective-C exports/callbacks.
use crate::frameworks::{
    core_graphics::cg_geometry::{CGPoint, CGRect, CGSize},
    foundation::NSRange,
};
use crate::{
    abi::{CallFromHost, GuestFunction},
    dyld::{export_c_func, FunctionExports, HostDylib},
    frameworks::foundation::{ns_string, NSUInteger},
    libc::blocks,
    mem::{ConstVoidPtr, MutVoidPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
use plist::{Dictionary, Value as Wire};
use std::collections::{HashMap, HashSet};
use std::rc::Rc;
mod c_api;
mod exports;
#[cfg(target_os = "ios")]
mod native;
mod public_api;

#[derive(Default)]
pub struct State {
    contexts: HashMap<(id, u64), id>,
    current: HashMap<usize, Vec<(id, id, id, id)>>,
    callback_temporaries: HashMap<usize, Vec<(id, id, id, Vec<(id, u64)>)>>,
    return_pins: HashMap<usize, Vec<Vec<(id, u64)>>>,
    c_api: c_api::State,
    metadata: HashMap<(id, bool), Rc<crate::objc::js_export::Exports>>,
}
#[derive(Default)]
struct VM {
    native: usize,
    owners: HashMap<id, crate::mem::MutPtr<id>>,
}
impl HostObject for VM {}
impl Drop for VM {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        if self.native != 0 {
            unsafe { native::oldnewios_jsc_vm_close(self.native as *mut std::ffi::c_void); }
        }
    }
}
#[derive(Default)]
struct Context {
    vm: id,
    token: u64,
    handler: ConstVoidPtr,
    exports: HashMap<id, Rc<crate::objc::js_export::Exports>>,
    c_values: Vec<u32>,
}
impl HostObject for Context {}
#[derive(Default)]
struct Value {
    context: id,
    token: u64,
}
impl HostObject for Value {}
#[derive(Default)]
struct Managed {
    context: id,
    vm: id,
    context_token: u64,
    token: u64,
}
impl HostObject for Managed {}
fn dict(items: impl IntoIterator<Item = (&'static str, Wire)>) -> Dictionary {
    items.into_iter().map(|(k, v)| (k.to_owned(), v)).collect()
}
fn integer(value: u64) -> Wire {
    Wire::Integer(value.into())
}
fn tagged(kind: &str) -> Wire {
    Wire::Dictionary(dict([("kind", Wire::String(kind.to_owned()))]))
}
fn token(value: &Dictionary, key: &str) -> u64 {
    value
        .get(key)
        .and_then(Wire::as_unsigned_integer)
        .unwrap_or(0)
}
fn text<'a>(value: &'a Dictionary, key: &str) -> &'a str {
    value.get(key).and_then(Wire::as_string).unwrap_or("")
}
fn wrap(env: &mut Environment, context: id, token: u64) -> id {
    if token == 0 {
        return nil;
    }
    let class = env.objc.get_known_class("JSValue", &mut env.mem);
    retain(env, context);
    env.objc
        .alloc_object(class, Box::new(Value { context, token }), &mut env.mem)
}
fn request(
    env: &mut Environment,
    vm: id,
    context: u64,
    operation: &str,
    mut fields: Dictionary,
) -> Result<Dictionary, String> {
    if operation != "ownerRelease" {
        let dead: Vec<_> = env
            .objc
            .borrow::<VM>(vm)
            .owners
            .iter()
            .filter(|&(_, slot)| env.mem.read(*slot) == nil)
            .map(|(&owner, &slot)| (owner, slot))
            .collect();
        for (owner, slot) in dead {
            env.objc.borrow_mut::<VM>(vm).owners.remove(&owner);
            crate::objc::weak::objc_destroyWeak(env, slot);
            env.mem.free(slot.cast());
            let _ = request(
                env,
                vm,
                0,
                "ownerRelease",
                dict([("owner", integer(owner.to_bits() as u64))]),
            );
        }
    }
    fields.insert("operation".into(), Wire::String(operation.into()));
    fields.insert("context".into(), integer(context));
    #[cfg(target_os = "ios")]
    {
        native::request(env, vm, fields)
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (env, vm, fields);
        Err("JavaScriptCore requires the native iOS host".into())
    }
}
fn command(env: &mut Environment, context: id, operation: &str, fields: Dictionary) -> Dictionary {
    if context == nil {
        return Dictionary::new();
    }
    let host = env.objc.borrow::<Context>(context);
    let (vm, token) = (host.vm, host.token);
    match request(env, vm, token, operation, fields) {
        Ok(result) => result,
        Err(error) => {
            log!("[JAVASCRIPT-BRIDGE] {} failed: {}", operation, error);
            // Keep bridge failures as real JS exceptions. Returning an empty
            // handle must never silently make a failed evaluation successful.
            let fields = dict([(
                "value",
                Wire::Dictionary(dict([
                    ("kind", Wire::String("error".into())),
                    ("value", Wire::String(error)),
                ])),
            )]);
            if let Ok(value) = request(env, vm, token, "make", fields) {
                let handle = token_value(&value);
                let _ = request(
                    env,
                    vm,
                    token,
                    "setException",
                    dict([("value", handle_wire(handle))]),
                );
                let _ = request(
                    env,
                    vm,
                    token,
                    "release",
                    dict([("target", integer(handle))]),
                );
            }
            Dictionary::new()
        }
    }
}
fn token_value(value: &Dictionary) -> u64 {
    token(value, "value")
}
fn handle_wire(value: u64) -> Wire {
    if value == 0 {
        tagged("undefined")
    } else {
        Wire::Dictionary(dict([
            ("kind", Wire::String("handle".into())),
            ("id", integer(value)),
        ]))
    }
}
fn value_command(
    env: &mut Environment,
    value: id,
    operation: &str,
    mut fields: Dictionary,
) -> (id, Dictionary) {
    let h = env.objc.borrow::<Value>(value);
    let (context, token) = (h.context, h.token);
    fields.insert("target".into(), integer(token));
    (context, command(env, context, operation, fields))
}
fn result_value(env: &mut Environment, context: id, result: Dictionary) -> id {
    let value = wrap(env, context, token_value(&result));
    autorelease(env, value)
}
fn make(env: &mut Environment, context: id, wire: Wire) -> id {
    let result = command(env, context, "make", dict([("value", wire)]));
    result_value(env, context, result)
}
fn kind(env: &mut Environment, value: id, kind: &str) -> bool {
    value_command(env, value, "type", Dictionary::new())
        .1
        .get(kind)
        .and_then(Wire::as_boolean)
        .unwrap_or(false)
}
fn string(env: &mut Environment, text: &str) -> id {
    let value = ns_string::from_rust_string(env, text.to_owned());
    autorelease(env, value)
}
fn as_string(env: &mut Environment, object: id) -> String {
    if object == nil {
        String::new()
    } else {
        ns_string::to_rust_string(env, object).into_owned()
    }
}
fn is(env: &mut Environment, object: id, name: &str) -> bool {
    // Class objects are exported constructors, never Foundation instances.
    if env.objc.try_get_class_name(object).is_some() {
        return false;
    }
    let class = env.objc.get_known_class(name, &mut env.mem);
    msg![env;object isKindOfClass:class]
}
fn to_wire(
    env: &mut Environment,
    context: id,
    object: id,
    seen: &mut HashSet<id>,
) -> Result<Wire, String> {
    if object == nil {
        return Ok(tagged("objc_nil"));
    }
    if let Some(value) = env
        .objc
        .get_host_object(object)
        .and_then(|o| o.as_any().downcast_ref::<Value>())
    {
        if env.objc.borrow::<Context>(value.context).vm != env.objc.borrow::<Context>(context).vm {
            return Err("A JSValue cannot cross JavaScript virtual machines".into());
        }
        return Ok(handle_wire(value.token));
    }
    if is(env, object, "NSNull") {
        return Ok(tagged("null"));
    }
    if is(env, object, "NSBlock") {
        let owned = blocks::copy(env, object.cast_const().cast());
        let block = owned.cast_mut().cast();
        let flags: u32 = env.mem.read(owned.cast::<u32>() + 1);
        if flags & (1 << 30) == 0 {
            blocks::release_block(env, owned);
            return Err("An exported Objective-C block requires an ABI signature".into());
        }
        let descriptor: u32 = env.mem.read(owned.cast::<u32>() + 4);
        let offset = if flags & (1 << 25) != 0 { 16 } else { 8 };
        let pointer: u32 = env
            .mem
            .read(crate::mem::ConstPtr::<u32>::from_bits(descriptor + offset));
        let signature = env
            .mem
            .cstr_at_utf8(crate::mem::ConstPtr::from_bits(pointer))
            .map_err(|_| "JavaScript bridge string is not valid UTF-8".to_owned())?
            .to_owned();
        crate::objc::oldnewios_signature::encoding::block_types(&signature)?;
        if env
            .objc
            .borrow::<Context>(context)
            .exports
            .contains_key(&block)
        {
            blocks::release_block(env, owned);
        } else {
            env.objc.borrow_mut::<Context>(context).exports.insert(
                block,
                Rc::new(crate::objc::js_export::Exports {
                    name: "Block".into(),
                    block: Some(signature),
                    ..Default::default()
                }),
            );
        }
        return Ok(Wire::Dictionary(dict([
            ("kind", Wire::String("proxy".into())),
            ("id", integer(block.to_bits() as u64)),
            ("name", Wire::String("Block".into())),
            ("class", Wire::Boolean(false)),
            ("callable", Wire::Boolean(true)),
            ("methods", Wire::Array(Vec::new())),
            ("properties", Wire::Dictionary(Dictionary::new())),
        ])));
    }
    if is(env, object, "NSString") {
        return Ok(Wire::Dictionary(dict([
            ("kind", Wire::String("string".into())),
            ("value", Wire::String(as_string(env, object))),
        ])));
    }
    if is(env, object, "NSNumber") {
        let value: f64 = msg![env;object doubleValue];
        let ptr: crate::mem::ConstPtr<u8> = msg![env;object objCType];
        let boolean = env
            .mem
            .cstr_at_utf8(ptr)
            .is_ok_and(|s| s == "B" || s == "c");
        return Ok(Wire::Dictionary(dict([
            (
                "kind",
                Wire::String(if boolean { "bool" } else { "number" }.into()),
            ),
            (
                "value",
                if boolean {
                    Wire::Boolean(value != 0.0)
                } else {
                    Wire::Real(value)
                },
            ),
        ])));
    }
    if is(env, object, "NSDate") {
        let seconds: f64 = msg![env;object timeIntervalSince1970];
        return Ok(Wire::Dictionary(dict([
            ("kind", Wire::String("date".into())),
            ("value", Wire::Real(seconds * 1000.0)),
        ])));
    }
    if is(env, object, "NSArray") || is(env, object, "NSDictionary") {
        if !seen.insert(object) {
            return Ok(Wire::Dictionary(dict([
                ("kind", Wire::String("link".into())),
                ("id", integer(object.to_bits() as u64)),
            ])));
        }
        if seen.len() > 4096 {
            return Err("Foundation graph exceeds bridge nesting bound".into());
        }
        let array = is(env, object, "NSArray");
        let value = if array {
            let count: NSUInteger = msg![env;object count];
            let mut values = Vec::new();
            for index in 0..count {
                let item: id = msg![env;object objectAtIndex:index];
                values.push(to_wire(env, context, item, seen)?);
            }
            Wire::Array(values)
        } else {
            let keys: id = msg![env;object allKeys];
            let count: NSUInteger = msg![env;keys count];
            let mut values = Dictionary::new();
            for index in 0..count {
                let key: id = msg![env;keys objectAtIndex:index];
                let item: id = msg![env;object objectForKey:key];
                values.insert(as_string(env, key), to_wire(env, context, item, seen)?);
            }
            Wire::Dictionary(values)
        };
        return Ok(Wire::Dictionary(dict([
            (
                "kind",
                Wire::String(if array { "array" } else { "dictionary" }.into()),
            ),
            ("id", integer(object.to_bits() as u64)),
            ("value", value),
        ])));
    }
    let existing = env
        .objc
        .borrow::<Context>(context)
        .exports
        .get(&object)
        .cloned();
    let description = if let Some(existing) = existing {
        existing
    } else {
        let is_class = env.objc.try_get_class_name(object).is_some();
        let class = if is_class {
            object
        } else {
            crate::objc::ObjC::read_isa(object, &env.mem)
        };
        let key = (class, is_class);
        let cached = env
            .framework_state
            .javascript_core
            .metadata
            .get(&key)
            .cloned();
        let description = if let Some(cached) = cached {
            cached
        } else {
            let parsed = Rc::new(crate::objc::js_export::exports(env, object));
            env.framework_state
                .javascript_core
                .metadata
                .insert(key, parsed.clone());
            parsed
        };
        retain(env, object);
        env.objc
            .borrow_mut::<Context>(context)
            .exports
            .insert(object, description.clone());
        description
    };
    Ok(Wire::Dictionary(dict([
        ("kind", Wire::String("proxy".into())),
        ("id", integer(object.to_bits() as u64)),
        ("name", Wire::String(description.name.clone())),
        ("class", Wire::Boolean(description.class)),
        (
            "ancestry",
            Wire::Array(
                description
                    .ancestry
                    .iter()
                    .cloned()
                    .map(Wire::String)
                    .collect(),
            ),
        ),
        (
            "methods",
            Wire::Array(
                description
                    .methods
                    .keys()
                    .map(|k| Wire::String(k.clone()))
                    .collect(),
            ),
        ),
        (
            "properties",
            Wire::Dictionary(
                description
                    .properties
                    .iter()
                    .map(|(k, p)| (k.clone(), Wire::Boolean(p.set.is_some())))
                    .collect(),
            ),
        ),
    ])))
}
fn wire(env: &mut Environment, context: id, object: id) -> Wire {
    match to_wire(env, context, object, &mut HashSet::new()) {
        Ok(wire) => wire,
        Err(error) => {
            log!("[JAVASCRIPT-BRIDGE] {}", error);
            Wire::Dictionary(dict([
                ("kind", Wire::String("error".into())),
                ("value", Wire::String(error)),
            ]))
        }
    }
}
fn from_wire(env: &mut Environment, context: id, value: &Wire) -> id {
    let Some(value) = value.as_dictionary() else {
        return nil;
    };
    match text(value, "kind") {
        "undefined" => nil,
        "null" => {
            let value: id = msg_class![env;NSNull null];
            retain(env, value)
        }
        "guest" => retain(env, id::from_bits(token(value, "id") as u32)),
        "handle" => wrap(env, context, token(value, "id")),
        "string" => ns_string::from_rust_string(env, text(value, "value").to_owned()),
        "bool" => {
            let boolean = value
                .get("value")
                .and_then(Wire::as_boolean)
                .unwrap_or(false);
            let result: id = msg_class![env;NSNumber numberWithBool:boolean];
            retain(env, result)
        }
        "number" => {
            let number = value.get("value").and_then(Wire::as_real).unwrap_or(0.0);
            let result: id = msg_class![env;NSNumber numberWithDouble:number];
            retain(env, result)
        }
        "date" => {
            let seconds = value.get("value").and_then(Wire::as_real).unwrap_or(0.0) / 1000.0;
            let date: id = msg_class![env;NSDate dateWithTimeIntervalSince1970:seconds];
            retain(env, date)
        }
        "array" => {
            let array: id = msg_class![env;NSMutableArray new];
            for item in value
                .get("value")
                .and_then(Wire::as_array)
                .into_iter()
                .flatten()
            {
                let mut object = from_wire(env, context, item);
                if object == nil {
                    object = msg_class![env;NSNull null];
                    retain(env, object);
                }
                () = msg![env;array addObject:object];
                release(env, object);
            }
            array
        }
        "dictionary" => {
            let result: id = msg_class![env;NSMutableDictionary new];
            for (key, item) in value
                .get("value")
                .and_then(Wire::as_dictionary)
                .into_iter()
                .flatten()
            {
                let object = from_wire(env, context, item);
                let key = ns_string::from_rust_string(env, key.clone());
                if object != nil {
                    () = msg![env;result setObject:object forKey:key];
                    release(env, object);
                }
                release(env, key);
            }
            result
        }
        _ => nil,
    }
}
fn object_value(env: &mut Environment, value: id) -> id {
    let (context, result) = value_command(
        env,
        value,
        "convert",
        dict([("conversion", Wire::String("object".into()))]),
    );
    let value = result
        .get("object")
        .map(|value| from_wire(env, context, value))
        .unwrap_or(nil);
    autorelease(env, value)
}
fn arguments(env: &mut Environment, context: id, array: id) -> Vec<Wire> {
    if array == nil {
        return Vec::new();
    }
    let count: NSUInteger = msg![env;array count];
    (0..count)
        .map(|index| {
            let object: id = msg![env;array objectAtIndex:index];
            wire(env, context, object)
        })
        .collect()
}
fn notify_exception(env: &mut Environment, context: id) {
    let handler = env.objc.borrow::<Context>(context).handler;
    let result = command(env, context, "exception", Dictionary::new());
    let value = wrap(env, context, token_value(&result));
    if value != nil {
        let description: id = msg![env;value toString];
        let description = as_string(env, description);
        log!("[JAVASCRIPT-EXCEPTION] {}", description);
        if handler.is_null() {
            release(env, value);
            return;
        }
        let owned = blocks::copy(env, handler);
        let invoke: u32 = env.mem.read(owned.cast::<u32>() + 3);
        if invoke != 0 {
            let _: () = GuestFunction::from_addr_with_thumb_bit(invoke)
                .call_from_host(env, (owned, context, value));
        }
        blocks::release_block(env, owned);
        release(env, value);
    }
}
pub const DYLIB: HostDylib = HostDylib {
    path: "/System/Library/Frameworks/JavaScriptCore.framework/JavaScriptCore",
    aliases: &["/System/Library/PrivateFrameworks/JavaScriptCore.framework/JavaScriptCore"],
    class_exports: &[CLASSES],
    constant_exports: &[],
    function_exports: &[FUNCTIONS, c_api::FUNCTIONS],
};
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation JSVirtualMachine:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<VM>::default(),&mut env.mem)}
- (id)init {
    #[cfg(target_os="ios")] {env.objc.borrow_mut::<VM>(this).native=unsafe{native::oldnewios_jsc_vm_create()as usize};}
    this
}
- (())addManagedReference:(id)value withOwner:(id)owner {managed_reference(env,this,value,owner,true);}
- (())removeManagedReference:(id)value withOwner:(id)owner {managed_reference(env,this,value,owner,false);}
- (())dealloc {
    let owners=std::mem::take(&mut env.objc.borrow_mut::<VM>(this).owners);
    for(_,slot)in owners{crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
    env.objc.dealloc_object(this,&mut env.mem)
}
@end
@implementation JSContext:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Context>::default(),&mut env.mem)}
+ (id)currentContext {env.framework_state.javascript_core.current.get(&env.current_thread).and_then(|s|s.last()).map(|&(c,_,_,_)|c).unwrap_or(nil)}
+ (id)currentThis {env.framework_state.javascript_core.current.get(&env.current_thread).and_then(|s|s.last()).map(|&(_,t,_,_)|t).unwrap_or(nil)}
+ (id)currentArguments {env.framework_state.javascript_core.current.get(&env.current_thread).and_then(|s|s.last()).map(|&(_,_,a,_)|a).unwrap_or(nil)}
+ (id)currentCallee {env.framework_state.javascript_core.current.get(&env.current_thread).and_then(|s|s.last()).map(|&(_,_,_,c)|c).unwrap_or(nil)}
+ (id)contextWithJSGlobalContextRef:(MutVoidPtr)context {let value=context.cast();retain(env,value);autorelease(env,value)}
- (id)init {let vm:id=msg_class![env;JSVirtualMachine new];let result:id=msg![env;this initWithVirtualMachine:vm];release(env,vm);result}
- (id)initWithVirtualMachine:(id)vm {
    if vm==nil{return nil;}
    match request(env,vm,0,"context",Dictionary::new()) {
        Ok(result)=>{let token=token_value(&result);retain(env,vm);let h=env.objc.borrow_mut::<Context>(this);h.vm=vm;h.token=token;env.framework_state.javascript_core.contexts.insert((vm,token),this);log!("[JAVASCRIPT-CONTEXT] created native VM context {}",token);this},
        Err(error)=>{log!("[JAVASCRIPT-CONTEXT] creation failed: {}",error);release(env,this);nil}
    }
}
- (id)virtualMachine {env.objc.borrow::<Context>(this).vm}
- (MutVoidPtr)JSGlobalContextRef {this.cast()}
- (id)evaluateScript:(id)script {msg![env;this evaluateScript:script withSourceURL:nil]}
- (id)evaluateScript:(id)script withSourceURL:(id)url {
    let script=as_string(env,script);let url=if url==nil{"oldnewios://script".into()}else{let text:id=msg![env;url absoluteString];as_string(env,text)};
    log!("[JAVASCRIPT-EVALUATE] {} bytes from {}",script.len(),url);
    let result=command(env,this,"evaluate",dict([("script",Wire::String(script)),("url",Wire::String(url))]));
    notify_exception(env,this);result_value(env,this,result)
}
- (id)globalObject {let result=command(env,this,"global",Dictionary::new());result_value(env,this,result)}
- (id)objectForKeyedSubscript:(id)key {let object:id=msg![env;this globalObject];msg![env;object objectForKeyedSubscript:key]}
- (())setObject:(id)object forKeyedSubscript:(id)key {let global:id=msg![env;this globalObject];()=msg![env;global setObject:object forKeyedSubscript:key];}
- (id)exception {let result=command(env,this,"exception",Dictionary::new());result_value(env,this,result)}
- (())setException:(id)value {let value=wire(env,this,value);command(env,this,"setException",dict([("value",value)]));}
- (ConstVoidPtr)exceptionHandler {env.objc.borrow::<Context>(this).handler}
- (())setExceptionHandler:(ConstVoidPtr)handler {
    let handler=if handler.is_null(){handler}else{blocks::copy(env,handler)};
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Context>(this).handler,handler);
    if !old.is_null(){blocks::release_block(env,old);}
}
- (id)name {let result=command(env,this,"name",Dictionary::new());string(env,text(&result,"text"))}
- (())setName:(id)name {let name=as_string(env,name);command(env,this,"setName",dict([("name",Wire::String(name))]));}
- (())_setDebuggerRunLoop:(id)_loop {}
- (())_setRemoteInspectionEnabled:(bool)_enabled {}
- (())dealloc {
    c_api::clear_context(env,this);
    let h=env.objc.borrow_mut::<Context>(this);let(vm,token,handler)=(h.vm,h.token,h.handler);let objects=std::mem::take(&mut h.exports);
    if vm!=nil {let _=request(env,vm,token,"contextRelease",Dictionary::new());env.framework_state.javascript_core.contexts.remove(&(vm,token));}
    for(object,_)in objects{release(env,object);}
    if !handler.is_null(){blocks::release_block(env,handler);}release(env,vm);env.objc.dealloc_object(this,&mut env.mem)
}
@end
@implementation JSValue:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Value>::default(),&mut env.mem)}
+ (id)valueWithObject:(id)object inContext:(id)context {let value=wire(env,context,object);make(env,context,value)}
+ (id)valueWithBool:(bool)value inContext:(id)context {make(env,context,Wire::Dictionary(dict([("kind",Wire::String("bool".into())),("value",Wire::Boolean(value))])))}
+ (id)valueWithDouble:(f64)value inContext:(id)context {make(env,context,Wire::Dictionary(dict([("kind",Wire::String("number".into())),("value",Wire::Real(value))])))}
+ (id)valueWithInt32:(i32)value inContext:(id)context {msg_class![env;JSValue valueWithDouble:(value as f64) inContext:context]}
+ (id)valueWithUInt32:(u32)value inContext:(id)context {msg_class![env;JSValue valueWithDouble:(value as f64) inContext:context]}
+ (id)valueWithUndefinedInContext:(id)context {make(env,context,tagged("undefined"))}
+ (id)valueWithNullInContext:(id)context {make(env,context,tagged("null"))}
+ (id)valueWithNewArrayInContext:(id)context {make(env,context,Wire::Dictionary(dict([("kind",Wire::String("array".into())),("value",Wire::Array(Vec::new()))])))}
+ (id)valueWithNewObjectInContext:(id)context {make(env,context,Wire::Dictionary(dict([("kind",Wire::String("dictionary".into())),("value",Wire::Dictionary(Dictionary::new()))])))}
+ (id)valueWithNewErrorFromMessage:(id)message inContext:(id)context {let text=as_string(env,message);make(env,context,Wire::Dictionary(dict([("kind",Wire::String("error".into())),("value",Wire::String(text))])))}
+ (id)valueWithJSValueRef:(MutVoidPtr)value inContext:(id)context {c_api::objc_value(env,value,context)}
+ (id)valueWithNewRegularExpressionFromPattern:(id)pattern flags:(id)flags inContext:(id)context {let pattern=as_string(env,pattern);let flags=as_string(env,flags);let result=command(env,context,"regexp",dict([("pattern",Wire::String(pattern)),("flags",Wire::String(flags))]));notify_exception(env,context);result_value(env,context,result)}
+ (id)valueWithPoint:(CGPoint)value inContext:(id)context {public_api::geometry(env,context,&[("x",value.x as f64),("y",value.y as f64)])}
+ (id)valueWithSize:(CGSize)value inContext:(id)context {public_api::geometry(env,context,&[("width",value.width as f64),("height",value.height as f64)])}
+ (id)valueWithRect:(CGRect)value inContext:(id)context {public_api::geometry(env,context,&[("x",value.origin.x as f64),("y",value.origin.y as f64),("width",value.size.width as f64),("height",value.size.height as f64)])}
+ (id)valueWithRange:(NSRange)value inContext:(id)context {public_api::geometry(env,context,&[("location",value.location as f64),("length",value.length as f64)])}
- (id)initWithValue:(MutVoidPtr)value inContext:(id)context {let source=c_api::objc_value(env,value,context);if source==nil{release(env,this);return nil;}let(_,result)=value_command(env,source,"clone",Dictionary::new());retain(env,context);*env.objc.borrow_mut::<Value>(this)=Value{context,token:token_value(&result)};this}
- (id)context {env.objc.borrow::<Value>(this).context}
- (MutVoidPtr)JSValueRef {c_api::value_ref(env,this)}
- (id)toObject {object_value(env,this)}
- (id)toObjectOfClass:(id)class {
    let name=env.objc.try_get_class_name(class).unwrap_or("").to_owned();
    match name.as_str(){"NSString"=>msg![env;this toString],"NSNumber"=>msg![env;this toNumber],"NSDate"=>msg![env;this toDate],_=>object_value(env,this)}
}
- (id)toDate {let(_,result)=value_command(env,this,"convert",dict([("conversion",Wire::String("date".into()))]));if result.get("null").and_then(Wire::as_boolean)==Some(true){return nil;}let seconds=result.get("number").and_then(Wire::as_real).unwrap_or(f64::NAN)/1000.0;msg_class![env;NSDate dateWithTimeIntervalSince1970:seconds]}
- (CGPoint)toPoint {CGPoint{x:public_api::field(env,this,"x")as f32,y:public_api::field(env,this,"y")as f32}}
- (CGSize)toSize {CGSize{width:public_api::field(env,this,"width")as f32,height:public_api::field(env,this,"height")as f32}}
- (CGRect)toRect {CGRect{origin:CGPoint{x:public_api::field(env,this,"x")as f32,y:public_api::field(env,this,"y")as f32},size:CGSize{width:public_api::field(env,this,"width")as f32,height:public_api::field(env,this,"height")as f32}}}
- (NSRange)toRange {NSRange{location:js_u32(public_api::field(env,this,"location")),length:js_u32(public_api::field(env,this,"length"))}}
- (id)toArray {object_value(env,this)}
- (id)toDictionary {object_value(env,this)}
- (id)toString {let(_,result)=value_command(env,this,"convert",dict([("conversion",Wire::String("string".into()))]));string(env,text(&result,"text"))}
- (id)description {msg![env;this toString]}
- (f64)toDouble {value_command(env,this,"convert",dict([("conversion",Wire::String("number".into()))])).1.get("number").and_then(Wire::as_real).unwrap_or(f64::NAN)}
- (id)toNumber {let value:f64=msg![env;this toDouble];msg_class![env;NSNumber numberWithDouble:value]}
- (i32)toInt32 {let value:f64=msg![env;this toDouble];js_u32(value)as i32}
- (u32)toUInt32 {let value:f64=msg![env;this toDouble];js_u32(value)}
- (bool)toBool {value_command(env,this,"convert",dict([("conversion",Wire::String("bool".into()))])).1.get("bool").and_then(Wire::as_boolean).unwrap_or(false)}
- (bool)isUndefined {kind(env,this,"undefined")}
- (bool)isNull {kind(env,this,"null")}
- (bool)isBoolean {kind(env,this,"bool")}
- (bool)isNumber {kind(env,this,"number")}
- (bool)isString {kind(env,this,"string")}
- (bool)isObject {kind(env,this,"object")}
- (bool)isArray {kind(env,this,"array")}
- (bool)isDate {kind(env,this,"date")}
- (id)valueForProperty:(id)property {let name=as_string(env,property);let(c,r)=value_command(env,this,"get",dict([("name",Wire::String(name))]));result_value(env,c,r)}
- (id)objectForKeyedSubscript:(id)key {msg![env;this valueForProperty:key]}
- (id)objectAtIndexedSubscript:(u32)index {let key=string(env,&index.to_string());msg![env;this valueForProperty:key]}
- (id)valueAtIndex:(u32)index {msg![env;this objectAtIndexedSubscript:index]}
- (())setValue:(id)value forProperty:(id)property {let c=env.objc.borrow::<Value>(this).context;let value=wire(env,c,value);let name=as_string(env,property);value_command(env,this,"set",dict([("name",Wire::String(name)),("value",value)]));}
- (())setObject:(id)value forKeyedSubscript:(id)key {()=msg![env;this setValue:value forProperty:key];}
- (())setObject:(id)value atIndexedSubscript:(u32)index {let key=string(env,&index.to_string());()=msg![env;this setValue:value forProperty:key];}
- (())setValue:(id)value atIndex:(u32)index {()=msg![env;this setObject:value atIndexedSubscript:index];}
- (())defineProperty:(id)property descriptor:(id)descriptor {let context=env.objc.borrow::<Value>(this).context;let name=as_string(env,property);let value=wire(env,context,descriptor);value_command(env,this,"define",dict([("name",Wire::String(name)),("value",value)]));notify_exception(env,context);}
- (bool)hasProperty:(id)property {let name=as_string(env,property);value_command(env,this,"has",dict([("name",Wire::String(name))])).1.get("bool").and_then(Wire::as_boolean).unwrap_or(false)}
- (bool)deleteProperty:(id)property {let name=as_string(env,property);value_command(env,this,"delete",dict([("name",Wire::String(name))])).1.get("bool").and_then(Wire::as_boolean).unwrap_or(false)}
- (id)callWithArguments:(id)args {call(env,this,"call",None,args)}
- (id)constructWithArguments:(id)args {call(env,this,"construct",None,args)}
- (id)invokeMethod:(id)method withArguments:(id)args {let name=as_string(env,method);call(env,this,"invoke",Some(name),args)}
- (bool)isStrictEqualToObject:(id)object {let c=env.objc.borrow::<Value>(this).context;let value=wire(env,c,object);value_command(env,this,"strictEqual",dict([("value",value)])).1.get("bool").and_then(Wire::as_boolean).unwrap_or(false)}
- (bool)isEqualToObject:(id)object {msg![env;this isStrictEqualToObject:object]}
- (bool)isEqualWithTypeCoercionToObject:(id)object {public_api::compare(env,this,object,"equal")}
- (bool)isInstanceOf:(id)object {public_api::compare(env,this,object,"instance")}
- (())dealloc {let h=env.objc.borrow::<Value>(this);let(context,token)=(h.context,h.token);command(env,context,"release",dict([("target",integer(token))]));release(env,context);env.objc.dealloc_object(this,&mut env.mem)}
@end
@implementation JSManagedValue:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Managed>::default(),&mut env.mem)}
+ (id)managedValueWithValue:(id)value {managed(env,value)}
+ (id)managedValueWithValue:(id)value andOwner:(id)owner {let result=managed(env,value);if result!=nil{let context=env.objc.borrow::<Managed>(result).context;let vm=env.objc.borrow::<Context>(context).vm;managed_reference(env,vm,result,owner,true);}result}
- (id)initWithValue:(id)value {
    if value==nil{return this;}
    let(context,result)=value_command(env,value,"managed",Dictionary::new());let h=env.objc.borrow::<Context>(context);let(vm,context_token)=(h.vm,h.token);retain(env,vm);
    *env.objc.borrow_mut::<Managed>(this)=Managed{context,vm,context_token,token:token_value(&result)};this
}
- (id)value {
    let h=env.objc.borrow::<Managed>(this);let(c,t,ct,vm)=(h.context,h.token,h.context_token,h.vm);
    if c==nil||!env.objc.get_host_object(c).and_then(|o|o.as_any().downcast_ref::<Context>()).is_some_and(|h|h.token==ct&&h.vm==vm){return nil;}
    let result=command(env,c,"managedGet",dict([("target",integer(t))]));result_value(env,c,result)
}
- (())dealloc {let h=env.objc.borrow::<Managed>(this);let(vm,c,t)=(h.vm,h.context_token,h.token);if vm!=nil{let _=request(env,vm,c,"release",dict([("target",integer(t))]));release(env,vm);}env.objc.dealloc_object(this,&mut env.mem)}
@end
};
fn js_u32(value: f64) -> u32 {
    if !value.is_finite() || value == 0.0 {
        0
    } else {
        value.trunc().rem_euclid(4294967296.0) as u32
    }
}
fn call(env: &mut Environment, value: id, operation: &str, name: Option<String>, args: id) -> id {
    let context = env.objc.borrow::<Value>(value).context;
    let args = arguments(env, context, args);
    let mut fields = dict([("arguments", Wire::Array(args))]);
    if let Some(name) = name {
        fields.insert("name".into(), Wire::String(name));
    }
    let (context, result) = value_command(env, value, operation, fields);
    notify_exception(env, context);
    result_value(env, context, result)
}
fn managed(env: &mut Environment, value: id) -> id {
    if value == nil {
        return nil;
    }
    let (context, result) = value_command(env, value, "managed", Dictionary::new());
    let token = token_value(&result);
    let h = env.objc.borrow::<Context>(context);
    let (vm, context_token) = (h.vm, h.token);
    let class = env.objc.get_known_class("JSManagedValue", &mut env.mem);
    retain(env, vm);
    let result = env.objc.alloc_object(
        class,
        Box::new(Managed {
            context,
            vm,
            context_token,
            token,
        }),
        &mut env.mem,
    );
    autorelease(env, result)
}
fn managed_reference(env: &mut Environment, vm: id, value: id, owner: id, add: bool) {
    if value == nil || owner == nil {
        return;
    }
    // WebKit accepts arbitrary ObjC graph nodes. A JSValue only represents
    // such a node when it wraps an exported ObjC object.
    let Some(owner) = external_object(env, vm, owner) else { return };
    let mut fields = dict([("owner", integer(owner.to_bits() as u64))]);
    let managed = env.objc.get_host_object(value)
        .and_then(|h| h.as_any().downcast_ref::<Managed>())
        .map(|h| (h.vm, h.token));
    if let Some((expected, token)) = managed {
        if expected != vm || token == 0 {
            log!("[JAVASCRIPT-BRIDGE] invalid or cross-VM managed reference");
            return;
        }
        fields.insert("target".into(), integer(token));
    } else {
        let Some(object) = external_object(env, vm, value) else { return };
        if add { watch_external(env, vm, object); }
        fields.insert("object".into(), integer(object.to_bits() as u64));
    }
    if add { watch_external(env, vm, owner); }
    let _ = request(
        env,
        vm,
        0,
        if add { "managedAdd" } else { "managedRemove" },
        fields,
    );
}
fn external_object(env: &mut Environment, vm: id, object: id) -> Option<id> {
    let Some(value) = env.objc.get_host_object(object)
        .and_then(|h| h.as_any().downcast_ref::<Value>()) else { return Some(object) };
    if env.objc.borrow::<Context>(value.context).vm != vm {
        return None;
    }
    let (_, result) = value_command(env, object, "guestIdentity", Dictionary::new());
    let guest = id::from_bits(token(&result, "id") as u32);
    (guest != nil).then_some(guest)
}
fn watch_external(env: &mut Environment, vm: id, object: id) {
    if let Some(&slot) = env.objc.borrow::<VM>(vm).owners.get(&object) {
        if env.mem.read(slot) != nil { return; }
        // A zeroed weak slot can already have had its guest address reused.
        env.objc.borrow_mut::<VM>(vm).owners.remove(&object);
        crate::objc::weak::objc_destroyWeak(env, slot);
        env.mem.free(slot.cast());
        let _ = request(env,vm,0,"ownerRelease",dict([("owner",integer(object.to_bits() as u64))]));
    }
    let slot = env.mem.alloc_and_write(nil);
    crate::objc::weak::objc_storeWeak(env, slot, object);
    env.objc.borrow_mut::<VM>(vm).owners.insert(object, slot);
}
fn JSContextGetGlobalContext(_env: &mut Environment, context: MutVoidPtr) -> MutVoidPtr {
    context
}
fn JSRemoteInspectorGetInspectionEnabledByDefault(_env: &mut Environment) -> bool {
    false
}
fn JSRemoteInspectorSetInspectionEnabledByDefault(_env: &mut Environment, _enabled: bool) {}
fn JSRemoteInspectorSetLogToSystemConsole(_env: &mut Environment, _enabled: bool) {}
const FUNCTIONS: FunctionExports = &[
    export_c_func!(JSContextGetGlobalContext(_)),
    export_c_func!(JSRemoteInspectorGetInspectionEnabledByDefault()),
    export_c_func!(JSRemoteInspectorSetInspectionEnabledByDefault(_)),
    export_c_func!(JSRemoteInspectorSetLogToSystemConsole(_)),
];
