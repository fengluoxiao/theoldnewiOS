/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! JSExport calls use declared protocols and NSInvocation's ARM32 ABI.
use super::*;
use crate::{
    mem::{ConstPtr, MutPtr},
    objc::{
        js_export::Method,
        oldnewios_signature::{
            self,
            encoding::{self, Kind, Type},
        },
        ObjC,
    },
};

fn converted(env: &mut Environment, context: id, handle: u64, conversion: &str) -> Dictionary {
    command(
        env,
        context,
        "convert",
        dict([
            ("target", integer(handle)),
            ("conversion", Wire::String(conversion.into())),
        ]),
    )
}
fn number(env: &mut Environment, context: id, handle: u64) -> f64 {
    converted(env, context, handle, "number")
        .get("number")
        .and_then(Wire::as_real)
        .unwrap_or(f64::NAN)
}
fn object(env: &mut Environment, context: id, handle: u64) -> id {
    let result = converted(env, context, handle, "object");
    result
        .get("object")
        .map(|wire| from_wire(env, context, wire))
        .unwrap_or(nil)
}
fn argument(
    env: &mut Environment,
    context: id,
    handle: u64,
    ty: &Type,
    owned: &mut Vec<id>,
    buffers: &mut Vec<MutVoidPtr>,
) -> Result<Vec<u8>, String> {
    Ok(match ty.kind {
        Kind::Object => {
            let value = if ty.encoding.contains("JSValue") {
                let alias = command(env, context, "clone", dict([("target", integer(handle))]));
                wrap(env, context, token_value(&alias))
            } else if ty.encoding.contains("NSString") {
                let result = converted(env, context, handle, "string");
                ns_string::from_rust_string(env, text(&result, "text").to_owned())
            } else {
                object(env, context, handle)
            };
            owned.push(value);
            value.to_bits().to_le_bytes().to_vec()
        }
        Kind::Signed | Kind::Unsigned => {
            let value = number(env, context, handle);
            let bits = if ty.size == 8 {
                if ty.kind == Kind::Signed {
                    value as i64 as u64
                } else {
                    value as u64
                }
            } else {
                u64::from(js_u32(value))
            };
            bits.to_le_bytes()[..ty.size as usize].to_vec()
        }
        Kind::Float => {
            let value = number(env, context, handle);
            if ty.size == 4 {
                (value as f32).to_le_bytes().to_vec()
            } else {
                value.to_le_bytes().to_vec()
            }
        }
        Kind::CString => {
            let result = converted(env, context, handle, "string");
            let value = text(&result, "text");
            let pointer = env.mem.alloc_and_write_cstr(value.as_bytes());
            buffers.push(pointer.cast());
            pointer.to_bits().to_le_bytes().to_vec()
        }
        Kind::Aggregate => aggregate_argument(env, context, handle, ty)?,
        Kind::Pointer if ty.encoding == "#" => {
            let value = object(env, context, handle);
            owned.push(value);
            value.to_bits().to_le_bytes().to_vec()
        }
        Kind::Pointer if ty.encoding == ":" => {
            let result = converted(env, context, handle, "string");
            let selector = env
                .objc
                .register_host_selector(text(&result, "text").to_owned(), &mut env.mem);
            selector.to_bits().to_le_bytes().to_vec()
        }
        _ => {
            return Err(format!(
                "JSExport argument type {} is not supported",
                ty.encoding
            ))
        }
    })
}
fn structure_fields(ty: &Type) -> Option<Vec<(&'static str, usize, bool)>> {
    let name = ty.encoding.trim_start_matches(|c| "rnNoORV".contains(c));
    if name.starts_with("{CGPoint=") {
        Some(vec![("x", 0, false), ("y", 4, false)])
    } else if name.starts_with("{CGSize=") {
        Some(vec![("width", 0, false), ("height", 4, false)])
    } else if name.starts_with("{CGRect=") {
        Some(vec![
            ("x", 0, false),
            ("y", 4, false),
            ("width", 8, false),
            ("height", 12, false),
        ])
    } else if name.starts_with("{_NSRange=") || name.starts_with("{NSRange=") {
        Some(vec![("location", 0, true), ("length", 4, true)])
    } else {
        None
    }
}
fn aggregate_argument(
    env: &mut Environment,
    context: id,
    handle: u64,
    ty: &Type,
) -> Result<Vec<u8>, String> {
    let fields = structure_fields(ty).ok_or_else(|| {
        format!(
            "JSExport aggregate type {} has no JavaScriptCore conversion",
            ty.encoding
        )
    })?;
    let result = converted(env, context, handle, "object");
    let wire = result.get("object").and_then(Wire::as_dictionary);
    let entries = wire
        .and_then(|w| w.get("value"))
        .and_then(Wire::as_dictionary)
        .ok_or("Expected a geometry dictionary")?;
    let mut result = vec![0; ty.size as usize];
    for (name, offset, unsigned) in fields {
        let field = entries
            .get(name)
            .and_then(Wire::as_dictionary)
            .and_then(|w| w.get("value"))
            .and_then(Wire::as_real)
            .unwrap_or(0.0);
        let bytes = if unsigned {
            js_u32(field).to_le_bytes()
        } else {
            (field as f32).to_le_bytes()
        };
        result
            .get_mut(offset..offset + 4)
            .ok_or("Invalid aggregate size")?
            .copy_from_slice(&bytes);
    }
    Ok(result)
}
fn result_wire(
    env: &mut Environment,
    context: id,
    ty: &Type,
    bytes: &[u8],
) -> Result<Wire, String> {
    Ok(match ty.kind {
        Kind::Void => tagged("undefined"),
        Kind::Object => {
            let object = id::from_bits(u32::from_le_bytes(bytes.try_into().unwrap()));
            if object == nil {
                tagged("objc_nil_return")
            } else {
                to_wire(env, context, object, &mut HashSet::new())?
            }
        }
        Kind::Signed | Kind::Unsigned | Kind::Float => {
            let value = if ty.kind == Kind::Float {
                if ty.size == 4 {
                    f32::from_le_bytes(bytes.try_into().unwrap()) as f64
                } else {
                    f64::from_le_bytes(bytes.try_into().unwrap())
                }
            } else {
                let mut word = [0u8; 8];
                if ty.kind == Kind::Signed && bytes.last().unwrap() & 128 != 0 {
                    word.fill(255);
                }
                word[..bytes.len()].copy_from_slice(bytes);
                if ty.kind == Kind::Signed {
                    i64::from_le_bytes(word) as f64
                } else {
                    u64::from_le_bytes(word) as f64
                }
            };
            Wire::Dictionary(dict([
                (
                    "kind",
                    Wire::String(
                        if ty.encoding == "B" || ty.encoding == "c" {
                            "bool"
                        } else {
                            "number"
                        }
                        .into(),
                    ),
                ),
                (
                    "value",
                    if ty.encoding == "B" || ty.encoding == "c" {
                        Wire::Boolean(value != 0.0)
                    } else {
                        Wire::Real(value)
                    },
                ),
            ]))
        }
        Kind::Aggregate => {
            let fields = structure_fields(ty).ok_or_else(|| {
                format!(
                    "JSExport result aggregate {} has no JavaScriptCore conversion",
                    ty.encoding
                )
            })?;
            let mut values = Dictionary::new();
            for (name, offset, unsigned) in fields {
                let field: [u8; 4] = bytes
                    .get(offset..offset + 4)
                    .ok_or("Invalid result aggregate size")?
                    .try_into()
                    .unwrap();
                let value = if unsigned {
                    u32::from_le_bytes(field) as f64
                } else {
                    f32::from_le_bytes(field) as f64
                };
                values.insert(
                    name.into(),
                    Wire::Dictionary(dict([
                        ("kind", Wire::String("number".into())),
                        ("value", Wire::Real(value)),
                    ])),
                );
            }
            Wire::Dictionary(dict([
                ("kind", Wire::String("dictionary".into())),
                ("value", Wire::Dictionary(values)),
            ]))
        }
        Kind::CString => {
            let pointer = ConstPtr::<u8>::from_bits(u32::from_le_bytes(bytes.try_into().unwrap()));
            if pointer.is_null() {
                tagged("null")
            } else {
                Wire::Dictionary(dict([
                    ("kind", Wire::String("string".into())),
                    (
                        "value",
                        Wire::String(
                            env.mem
                                .cstr_at_utf8(pointer)
                                .map_err(|_| {
                                    "JavaScript bridge string is not valid UTF-8".to_owned()
                                })?
                                .to_owned(),
                        ),
                    ),
                ]))
            }
        }
        Kind::Pointer if ty.encoding == "#" => to_wire(
            env,
            context,
            id::from_bits(u32::from_le_bytes(bytes.try_into().unwrap())),
            &mut HashSet::new(),
        )?,
        _ => {
            return Err(format!(
                "JSExport result type {} is not supported",
                ty.encoding
            ))
        }
    })
}
fn method(env: &mut Environment, target: id, selector: &str) -> Result<Method, String> {
    let sel = env
        .objc
        .register_host_selector(selector.into(), &mut env.mem);
    let class = ObjC::read_isa(target, &env.mem);
    oldnewios_signature::lookup(env, class, sel)
        .map(|types| Method {
            selector: selector.into(),
            types,
        })
        .ok_or_else(|| {
            format!(
                "Exported selector {} has no method implementation",
                selector
            )
        })
}
fn invoke(
    env: &mut Environment,
    context: id,
    target: id,
    method: &Method,
    args: &[u64],
) -> Result<Wire, String> {
    let types = encoding::method_types(&method.types)?;
    let encoding = env.mem.alloc_and_write_cstr(method.types.as_bytes());
    let signature: id = msg_class![env;NSMethodSignature signatureWithObjCTypes:(encoding.cast::<std::ffi::c_void>())];
    env.mem.free(encoding.cast());
    retain(env, signature);
    let invocation: id = msg_class![env;NSInvocation invocationWithMethodSignature:signature];
    retain(env, invocation);
    release(env, signature);
    let selector = env
        .objc
        .register_host_selector(method.selector.clone(), &mut env.mem);
    () = msg![env;invocation setTarget:target];
    () = msg![env;invocation setSelector:selector];
    let mut owned = Vec::new();
    let mut buffers = Vec::new();
    let result = (|| {
        for (index, ty) in types[3..].iter().enumerate() {
            let handle = args.get(index).copied().unwrap_or(0);
            let bytes = argument(env, context, handle, ty, &mut owned, &mut buffers)?;
            let pointer = env.mem.alloc(ty.size.max(1));
            env.mem
                .bytes_at_mut(pointer.cast(), ty.size)
                .copy_from_slice(&bytes);
            let index = (index + 2) as NSUInteger;
            () = msg![env;invocation setArgument:pointer atIndex:index];
            env.mem.free(pointer);
        }
        () = msg![env;invocation invoke];
        let ret = &types[0];
        let pointer = env.mem.alloc(ret.size.max(1));
        if ret.size != 0 {
            () = msg![env;invocation getReturnValue:pointer];
        }
        let bytes = env
            .mem
            .bytes_at(pointer.cast_const().cast(), ret.size)
            .to_vec();
        env.mem.free(pointer);
        let result =
            result_wire(env, context, ret, &bytes).and_then(|wire| pin_return(env, context, wire));
        // JSCore consumes the +1 result from Objective-C ownership families.
        if ret.kind == Kind::Object
            && ["alloc", "new", "copy", "mutableCopy", "init"]
                .iter()
                .any(|family| {
                    method.selector.strip_prefix(*family).is_some_and(|rest| {
                        rest.is_empty() || !rest.as_bytes()[0].is_ascii_lowercase()
                    })
                })
        {
            release(
                env,
                id::from_bits(u32::from_le_bytes(bytes.try_into().unwrap())),
            );
        }
        result
    })();
    for object in owned {
        release(env, object);
    }
    for pointer in buffers {
        env.mem.free(pointer);
    }
    release(env, invocation);
    result
}
fn invoke_block(
    env: &mut Environment,
    context: id,
    block: id,
    signature: &str,
    args: &[u64],
) -> Result<Wire, String> {
    use crate::abi::{extend_stack_for_args, write_next_arg};
    use crate::cpu::Cpu;
    let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
    if invoke == 0 {
        return Err("Objective-C block has no invocation function".into());
    }
    let types = encoding::block_types(signature)?;
    let result_type = &types[0];
    let mut owned = Vec::new();
    let mut buffers = Vec::new();
    let mut values = Vec::new();
    let result = (|| {
        for (index, ty) in types[2..].iter().enumerate() {
            values.push(argument(
                env,
                context,
                args.get(index).copied().unwrap_or(0),
                ty,
                &mut owned,
                &mut buffers,
            )?);
        }
        let result_pointer = if result_type.stret() {
            env.mem.calloc(result_type.size)
        } else {
            MutVoidPtr::null()
        };
        let words =
            usize::from(result_type.stret()) + types[1..].iter().map(Type::words).sum::<usize>();
        let old_sp = extend_stack_for_args(words, env.cpu.regs_mut());
        let mut offset = 0;
        if result_type.stret() {
            write_next_arg(
                &mut offset,
                env.cpu.regs_mut(),
                &mut env.mem,
                result_pointer,
            );
        }
        write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, block);
        for (bytes, ty) in values.iter().zip(&types[2..]) {
            for word in ty.argument_words(bytes) {
                write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, word);
            }
        }
        GuestFunction::from_addr_with_thumb_bit(invoke).call_without_pushing_stack_frame(env);
        let bytes = if result_type.stret() {
            let bytes = env
                .mem
                .bytes_at(result_pointer.cast::<u8>(), result_type.size)
                .to_vec();
            env.mem.free(result_pointer);
            bytes
        } else {
            env.cpu.regs()[..result_type.words()]
                .iter()
                .flat_map(|w| w.to_le_bytes())
                .take(result_type.size as usize)
                .collect()
        };
        env.cpu.regs_mut()[Cpu::SP] = old_sp;
        result_wire(env, context, result_type, &bytes)
            .and_then(|wire| pin_return(env, context, wire))
    })();
    for value in owned {
        release(env, value);
    }
    for pointer in buffers {
        env.mem.free(pointer);
    }
    result
}
pub(super) fn callback(env: &mut Environment, vm: id, event: &Dictionary) -> Result<Wire, String> {
    let context = env
        .framework_state
        .javascript_core
        .contexts
        .get(&(vm, token(event, "context")))
        .copied()
        .ok_or("Callback context has been destroyed")?;
    let target = id::from_bits(token(event, "target") as u32);
    let description = env
        .objc
        .borrow::<Context>(context)
        .exports
        .get(&target)
        .cloned()
        .ok_or("JavaScript callback target was not exported")?;
    let args: Vec<u64> = event
        .get("arguments")
        .and_then(Wire::as_array)
        .into_iter()
        .flatten()
        .map(|v| v.as_unsigned_integer().unwrap_or(0))
        .collect();
    // API currentContext/currentArguments are scoped to this guest thread.
    let array: id = msg_class![env;NSMutableArray new];
    for &handle in &args {
        let argument = wrap(env, context, handle);
        () = msg![env;array addObject:argument];
        release(env, argument);
    }
    let receiver = wrap(env, context, token(event, "this"));
    let callee = wrap(env, context, token(event, "callee"));
    let thread = env.current_thread;
    env.framework_state
        .javascript_core
        .current
        .entry(thread)
        .or_default()
        .push((context, receiver, array, callee));
    env.framework_state
        .javascript_core
        .return_pins
        .entry(thread)
        .or_default()
        .push(Vec::new());
    let result = (|| match text(event, "operation") {
        "block" => {
            let signature = description
                .block
                .as_ref()
                .ok_or("The exported object is not a callable block")?;
            invoke_block(env, context, target, signature, &args)
        }
        "call" => {
            let m = description
                .methods
                .get(text(event, "name"))
                .ok_or("Method is not declared in a JSExport protocol")?;
            invoke(env, context, target, m, &args)
        }
        "get" => {
            let property = description
                .properties
                .get(text(event, "name"))
                .ok_or("Property is not declared in a JSExport protocol")?;
            let m = method(env, target, &property.get)?;
            invoke(env, context, target, &m, &[])
        }
        "set" => {
            let property = description
                .properties
                .get(text(event, "name"))
                .ok_or("Property is not declared in a JSExport protocol")?;
            let setter = property.set.as_ref().ok_or("Property is read-only")?;
            let mut m = method(env, target, setter)?;
            if let Some(typed) = &property.value_type {
                m.types = format!("v@:{}", typed);
            }
            invoke(env, context, target, &m, &args)
        }
        "construct" if description.class => {
            let constructor = description
                .constructors
                .iter()
                .find(|m| {
                    encoding::method_types(&m.types)
                        .is_ok_and(|types| types.len() - 3 == args.len())
                })
                .cloned()
                .unwrap_or(Method {
                    selector: "init".into(),
                    types: "@@:".into(),
                });
            if constructor.selector == "init" && !args.is_empty() {
                return Err("No exported initializer accepts these arguments".into());
            }
            let allocated: id = msg![env;target alloc];
            invoke(env, context, allocated, &constructor, &args)
        }
        _ => Err("Unsupported JSExport operation".into()),
    })();
    env.framework_state
        .javascript_core
        .current
        .get_mut(&thread)
        .unwrap()
        .pop();
    // Keep argument handles alive until the native thread has decoded its
    // reply, including a returned JSValue which aliases one of the arguments.
    let pins = env
        .framework_state
        .javascript_core
        .return_pins
        .get_mut(&thread)
        .unwrap()
        .pop()
        .unwrap();
    env.framework_state
        .javascript_core
        .callback_temporaries
        .entry(thread)
        .or_default()
        .push((array, receiver, callee, pins));
    result
}
pub(super) fn release_callback_temporaries(env: &mut Environment) {
    if let Some((array, receiver, callee, pins)) = env
        .framework_state
        .javascript_core
        .callback_temporaries
        .get_mut(&env.current_thread)
        .and_then(|v| v.pop())
    {
        for (context, handle) in pins {
            command(env, context, "release", dict([("target", integer(handle))]));
        }
        release(env, array);
        release(env, receiver);
        release(env, callee);
    }
}
fn pin_return(env: &mut Environment, context: id, wire: Wire) -> Result<Wire, String> {
    if let Wire::Dictionary(mut map) = wire {
        if text(&map, "kind") == "handle" {
            let result = command(
                env,
                context,
                "clone",
                dict([("target", integer(token(&map, "id")))]),
            );
            let alias = token_value(&result);
            if alias == 0 {
                return Err("Cannot retain exported JavaScript return value".into());
            }
            env.framework_state
                .javascript_core
                .return_pins
                .get_mut(&env.current_thread)
                .unwrap()
                .last_mut()
                .unwrap()
                .push((context, alias));
            map.insert("id".into(), integer(alias));
        } else {
            for value in map.values_mut() {
                let old = std::mem::replace(value, Wire::Boolean(false));
                *value = pin_return(env, context, old)?;
            }
        }
        Ok(Wire::Dictionary(map))
    } else if let Wire::Array(array) = wire {
        Ok(Wire::Array(
            array
                .into_iter()
                .map(|v| pin_return(env, context, v))
                .collect::<Result<_, _>>()?,
        ))
    } else {
        Ok(wire)
    }
}
