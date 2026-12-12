/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! C and Objective-C JavaScriptCore share one VM and opaque guest references.
use super::*;
use crate::mem::{ConstPtr, MutPtr};
#[derive(Default)]
pub(super) struct State {
    strings: HashMap<u32, JSString>,
    values: HashMap<u32, CValue>,
    identity: HashMap<(id, u64), u32>,
    names: HashMap<u32, (u32, Vec<MutVoidPtr>)>,
}
struct JSString {
    references: u32,
    text: id,
    characters: MutPtr<u16>,
    length: u32,
}
struct CValue {
    context: id,
    managed: u64,
    protected: u32,
}
fn state(env: &mut Environment) -> &mut State {
    &mut env.framework_state.javascript_core.c_api
}
fn string_create(env: &mut Environment, text: id) -> MutVoidPtr {
    let length: u32 = msg![env;text length];
    let characters = env.mem.alloc(length.saturating_mul(2).max(2)).cast::<u16>();
    () = msg![env;text getCharacters:characters];
    retain(env, text);
    let token = env.mem.alloc_and_write(0u32).cast();
    state(env).strings.insert(
        token.to_bits(),
        JSString {
            references: 1,
            text,
            characters,
            length,
        },
    );
    token
}
fn string_object(env: &mut Environment, string: MutVoidPtr) -> id {
    state(env)
        .strings
        .get(&string.to_bits())
        .map(|v| v.text)
        .unwrap_or(nil)
}
fn native_value(env: &mut Environment, value: MutVoidPtr) -> id {
    let Some(value) = state(env).values.get(&value.to_bits()) else {
        return nil;
    };
    let (context, managed) = (value.context, value.managed);
    let result = command(
        env,
        context,
        "managedGet",
        dict([("target", integer(managed))]),
    );
    result_value(env, context, result)
}
pub(super) fn value_ref(env: &mut Environment, value: id) -> MutVoidPtr {
    if value == nil {
        return MutVoidPtr::null();
    }
    let (context, identity) = value_command(env, value, "identity", Dictionary::new());
    let identity = token(&identity, "id");
    let existing = state(env).identity.get(&(context, identity)).copied();
    if let Some(existing) = existing {
        if native_value(env, MutVoidPtr::from_bits(existing)) != nil {
            return MutVoidPtr::from_bits(existing);
        }
    }
    let (_, managed) = value_command(env, value, "managed", Dictionary::new());
    let managed = token_value(&managed);
    let reference = env.mem.alloc_and_write(0u32).cast();
    state(env).values.insert(
        reference.to_bits(),
        CValue {
            context,
            managed,
            protected: 0,
        },
    );
    state(env)
        .identity
        .insert((context, identity), reference.to_bits());
    env.objc
        .borrow_mut::<Context>(context)
        .c_values
        .push(reference.to_bits());
    reference
}
pub(super) fn objc_value(env: &mut Environment, value: MutVoidPtr, context: id) -> id {
    let value = native_value(env, value);
    if value == nil {
        return nil;
    }
    let wire = wire(env, context, value);
    make(env, context, wire)
}
pub(super) fn clear_context(env: &mut Environment, context: id) {
    let values = std::mem::take(&mut env.objc.borrow_mut::<Context>(context).c_values);
    state(env)
        .identity
        .retain(|&(owner, _), _| owner != context);
    for token in values {
        if let Some(value) = state(env).values.remove(&token) {
            command(
                env,
                context,
                "release",
                dict([("target", integer(value.managed))]),
            );
        }
        env.mem.free(MutVoidPtr::from_bits(token));
    }
}
fn exception(env: &mut Environment, context: id, result: &Dictionary, out: MutPtr<MutVoidPtr>) {
    if out.is_null() {
        return;
    }
    let object = wrap(env, context, token(result, "exception"));
    let value = value_ref(env, object);
    release(env, object);
    env.mem.write(out, value);
}
fn JSStringCreateWithCFString(env: &mut Environment, text: id) -> MutVoidPtr {
    string_create(env, text)
}
fn JSStringCreateWithUTF8CString(env: &mut Environment, text: ConstPtr<u8>) -> MutVoidPtr {
    let value = env.mem.cstr_at_utf8(text).unwrap_or("").to_owned();
    let value = ns_string::from_rust_string(env, value);
    let string = string_create(env, value);
    release(env, value);
    string
}
fn JSStringRetain(env: &mut Environment, string: MutVoidPtr) -> MutVoidPtr {
    if let Some(value) = state(env).strings.get_mut(&string.to_bits()) {
        value.references += 1;
    }
    string
}
fn JSStringRelease(env: &mut Environment, string: MutVoidPtr) {
    let Some(value) = state(env).strings.get_mut(&string.to_bits()) else {
        return;
    };
    value.references -= 1;
    if value.references != 0 {
        return;
    }
    let value = state(env).strings.remove(&string.to_bits()).unwrap();
    release(env, value.text);
    env.mem.free(value.characters.cast());
    env.mem.free(string);
}
fn JSStringGetLength(env: &mut Environment, string: MutVoidPtr) -> u32 {
    state(env)
        .strings
        .get(&string.to_bits())
        .map(|v| v.length)
        .unwrap_or(0)
}
fn JSStringGetCharactersPtr(env: &mut Environment, string: MutVoidPtr) -> ConstPtr<u16> {
    state(env)
        .strings
        .get(&string.to_bits())
        .map(|v| v.characters.cast_const())
        .unwrap_or(ConstPtr::null())
}
fn JSGlobalContextRetain(env: &mut Environment, context: MutVoidPtr) -> MutVoidPtr {
    retain(env, context.cast());
    context
}
fn JSGlobalContextRelease(env: &mut Environment, context: MutVoidPtr) {
    release(env, context.cast());
}
fn JSGarbageCollect(env: &mut Environment, context: MutVoidPtr) {
    command(env, context.cast(), "collect", Dictionary::new());
}
fn JSEvaluateScript(
    env: &mut Environment,
    context: MutVoidPtr,
    script: MutVoidPtr,
    receiver: MutVoidPtr,
    url: MutVoidPtr,
    line: i32,
    out: MutPtr<MutVoidPtr>,
) -> MutVoidPtr {
    let context = context.cast();
    let script = string_object(env, script);
    let script = as_string(env, script);
    let url = string_object(env, url);
    let url = as_string(env, url);
    let receiver = native_value(env, receiver);
    let receiver = wire(env, context, receiver);
    let result = command(
        env,
        context,
        "evaluateC",
        dict([
            ("script", Wire::String(script)),
            ("url", Wire::String(url)),
            ("line", Wire::Integer(line.into())),
            ("this", receiver),
        ]),
    );
    exception(env, context, &result, out);
    let value = wrap(env, context, token_value(&result));
    let reference = value_ref(env, value);
    release(env, value);
    reference
}
fn JSValueProtect(env: &mut Environment, context: MutVoidPtr, reference: MutVoidPtr) {
    let Some(value) = state(env).values.get(&reference.to_bits()) else {
        return;
    };
    let (c, managed) = (value.context, value.managed);
    if env.objc.borrow::<Context>(c).vm != env.objc.borrow::<Context>(context.cast()).vm {
        return;
    }
    let value = state(env).values.get_mut(&reference.to_bits()).unwrap();
    value.protected += 1;
    if value.protected == 1 {
        let vm = env.objc.borrow::<Context>(c).vm;
        let caller = env.objc.borrow::<Context>(context.cast()).vm;
        if caller != vm {
            return;
        }
        command(
            env,
            c,
            "managedAdd",
            dict([
                ("target", integer(managed)),
                (
                    "owner",
                    integer((1u64 << 32) | u64::from(reference.to_bits())),
                ),
            ]),
        );
        retain(env, c);
    }
}
fn JSValueUnprotect(env: &mut Environment, _context: MutVoidPtr, reference: MutVoidPtr) {
    let Some(value) = state(env).values.get_mut(&reference.to_bits()) else {
        return;
    };
    if value.protected == 0 {
        return;
    }
    value.protected -= 1;
    if value.protected != 0 {
        return;
    }
    let (c, managed) = (value.context, value.managed);
    command(
        env,
        c,
        "managedRemove",
        dict([
            ("target", integer(managed)),
            (
                "owner",
                integer((1u64 << 32) | u64::from(reference.to_bits())),
            ),
        ]),
    );
    release(env, c);
}
fn JSObjectMake(
    env: &mut Environment,
    context: MutVoidPtr,
    class: MutVoidPtr,
    _private: MutVoidPtr,
) -> MutVoidPtr {
    if !class.is_null() {
        log!("[JAVASCRIPT-C-API] custom JSClass requires callback metadata");
        return MutVoidPtr::null();
    }
    let context: id = context.cast();
    let value: id = msg_class![env;JSValue valueWithNewObjectInContext:context];
    value_ref(env, value)
}
fn JSObjectSetProperty(
    env: &mut Environment,
    context: MutVoidPtr,
    object: MutVoidPtr,
    name: MutVoidPtr,
    value: MutVoidPtr,
    attributes: u32,
    out: MutPtr<MutVoidPtr>,
) {
    let c = context.cast();
    let object = native_value(env, object);
    let target = env.objc.borrow::<Value>(object).token;
    let name = string_object(env, name);
    let name = as_string(env, name);
    let value = native_value(env, value);
    let value = wire(env, c, value);
    let result = command(
        env,
        c,
        "setC",
        dict([
            ("target", integer(target)),
            ("name", Wire::String(name)),
            ("value", value),
            ("attributes", integer(attributes as u64)),
        ]),
    );
    exception(env, c, &result, out);
}
fn JSObjectGetProperty(
    env: &mut Environment,
    context: MutVoidPtr,
    object: MutVoidPtr,
    name: MutVoidPtr,
    out: MutPtr<MutVoidPtr>,
) -> MutVoidPtr {
    let c = context.cast();
    let object = native_value(env, object);
    let target = env.objc.borrow::<Value>(object).token;
    let name = string_object(env, name);
    let name = as_string(env, name);
    let result = command(
        env,
        c,
        "getC",
        dict([("target", integer(target)), ("name", Wire::String(name))]),
    );
    exception(env, c, &result, out);
    let value = wrap(env, c, token_value(&result));
    let reference = value_ref(env, value);
    release(env, value);
    reference
}
fn JSValueMakeBoolean(env: &mut Environment, context: MutVoidPtr, boolean: bool) -> MutVoidPtr {
    let context: id = context.cast();
    let value: id = msg_class![env;JSValue valueWithBool:boolean inContext:context];
    value_ref(env, value)
}
fn JSValueToStringCopy(
    env: &mut Environment,
    context: MutVoidPtr,
    value: MutVoidPtr,
    out: MutPtr<MutVoidPtr>,
) -> MutVoidPtr {
    let c = context.cast();
    let value = native_value(env, value);
    let result = if value != nil {
        value_command(env, value, "toStringC", Dictionary::new()).1
    } else {
        Dictionary::new()
    };
    exception(env, c, &result, out);
    if token(&result, "exception") != 0 {
        return MutVoidPtr::null();
    }
    let object = ns_string::from_rust_string(env, text(&result, "text").to_owned());
    let string = string_create(env, object);
    release(env, object);
    string
}
fn JSObjectCopyPropertyNames(
    env: &mut Environment,
    _context: MutVoidPtr,
    object: MutVoidPtr,
) -> MutVoidPtr {
    let object = native_value(env, object);
    let (_, result) = value_command(env, object, "names", Dictionary::new());
    let mut names = Vec::new();
    for name in result
        .get("names")
        .and_then(Wire::as_array)
        .into_iter()
        .flatten()
    {
        let text = ns_string::from_rust_string(env, name.as_string().unwrap_or("").to_owned());
        names.push(string_create(env, text));
        release(env, text);
    }
    let array = env.mem.alloc_and_write(0u32).cast();
    state(env).names.insert(array.to_bits(), (1, names));
    array
}
fn JSPropertyNameArrayRetain(env: &mut Environment, array: MutVoidPtr) -> MutVoidPtr {
    if let Some((references, _)) = state(env).names.get_mut(&array.to_bits()) {
        *references += 1;
    }
    array
}
fn JSPropertyNameArrayGetCount(env: &mut Environment, array: MutVoidPtr) -> u32 {
    state(env)
        .names
        .get(&array.to_bits())
        .map(|(_, v)| v.len() as u32)
        .unwrap_or(0)
}
fn JSPropertyNameArrayGetNameAtIndex(
    env: &mut Environment,
    array: MutVoidPtr,
    index: u32,
) -> MutVoidPtr {
    state(env)
        .names
        .get(&array.to_bits())
        .and_then(|(_, v)| v.get(index as usize))
        .copied()
        .unwrap_or(MutVoidPtr::null())
}
fn JSPropertyNameArrayRelease(env: &mut Environment, array: MutVoidPtr) {
    let Some((references, _)) = state(env).names.get_mut(&array.to_bits()) else {
        return;
    };
    *references -= 1;
    if *references != 0 {
        return;
    }
    let (_, names) = state(env).names.remove(&array.to_bits()).unwrap();
    for name in names {
        JSStringRelease(env, name);
    }
    env.mem.free(array);
}
pub(super) const FUNCTIONS: FunctionExports = &[
    export_c_func!(JSStringCreateWithCFString(_)),
    export_c_func!(JSStringCreateWithUTF8CString(_)),
    export_c_func!(JSStringRetain(_)),
    export_c_func!(JSStringRelease(_)),
    export_c_func!(JSStringGetLength(_)),
    export_c_func!(JSStringGetCharactersPtr(_)),
    export_c_func!(JSGlobalContextRetain(_)),
    export_c_func!(JSGlobalContextRelease(_)),
    export_c_func!(JSGarbageCollect(_)),
    export_c_func!(JSEvaluateScript(_, _, _, _, _, _)),
    export_c_func!(JSValueProtect(_, _)),
    export_c_func!(JSValueUnprotect(_, _)),
    export_c_func!(JSObjectMake(_, _, _)),
    export_c_func!(JSObjectSetProperty(_, _, _, _, _, _)),
    export_c_func!(JSObjectGetProperty(_, _, _, _)),
    export_c_func!(JSValueMakeBoolean(_, _)),
    export_c_func!(JSValueToStringCopy(_, _, _)),
    export_c_func!(JSObjectCopyPropertyNames(_, _)),
    export_c_func!(JSPropertyNameArrayRetain(_)),
    export_c_func!(JSPropertyNameArrayRelease(_)),
    export_c_func!(JSPropertyNameArrayGetCount(_)),
    export_c_func!(JSPropertyNameArrayGetNameAtIndex(_, _)),
];
