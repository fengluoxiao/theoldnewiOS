/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! NSMethodSignature and NSInvocation with Darwin ARM32 argument/return layout.
use super::{NSInteger, NSUInteger};
use crate::abi::{extend_stack_for_args, write_next_arg};
use crate::cpu::Cpu;
use crate::mem::{ConstPtr, MutPtr, MutVoidPtr};
use crate::objc::oldnewios_signature::{
    self,
    encoding::{self, Kind, Type},
};
use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, objc_msgSend, release, retain,
    ClassExports, HostObject, NSZonePtr, SEL,
};
use crate::Environment;

#[derive(Default)]
struct Signature {
    types: Vec<Type>,
    pointers: Vec<MutPtr<u8>>,
}
impl HostObject for Signature {}

#[derive(Default)]
enum Ownership {
    #[default]
    None,
    Object(id),
    CString(MutPtr<u8>),
}
impl Ownership {
    fn dispose(self, env: &mut Environment) {
        match self {
            Self::None => (),
            Self::Object(object) => release(env, object),
            Self::CString(pointer) => env.mem.free(pointer.cast()),
        }
    }
}

#[derive(Default)]
struct Invocation {
    signature: id,
    types: Vec<Type>,
    target: id,
    selector: SEL,
    arguments: Vec<Vec<u8>>,
    ownership: Vec<Ownership>,
    retained: bool,
    result: Vec<u8>,
}
impl HostObject for Invocation {}

fn invalid(env: &mut Environment, reason: &str) -> ! {
    let name = super::ns_string::get_static_str(env, "NSInvalidArgumentException");
    let reason = super::ns_string::from_rust_string(env, reason.into());
    () = msg_class![env; NSException raise:name format:reason];
    unreachable!("NSException raise returned")
}

fn signature_types(env: &mut Environment, signature: id) -> Vec<Type> {
    if signature == nil {
        invalid(env, "NSInvocation requires a method signature");
    }
    let result: ConstPtr<u8> = msg![env; signature methodReturnType];
    let mut encoding = env.mem.cstr_at_utf8(result).unwrap().to_owned();
    let count: NSUInteger = msg![env; signature numberOfArguments];
    for index in 0..count {
        let pointer: ConstPtr<u8> = msg![env; signature getArgumentTypeAtIndex:index];
        encoding.push_str(env.mem.cstr_at_utf8(pointer).unwrap());
    }
    encoding::method_types(&encoding).unwrap_or_else(|error| invalid(env, &error))
}

fn own_argument(env: &mut Environment, kind: &Kind, mut bytes: Vec<u8>) -> (Vec<u8>, Ownership) {
    let pointer = || u32::from_le_bytes(bytes[..4].try_into().unwrap());
    let ownership = match kind {
        Kind::Object => {
            let object = id::from_bits(pointer());
            retain(env, object);
            Ownership::Object(object)
        }
        Kind::Block => {
            let object = crate::objc::objc_retainBlock(env, id::from_bits(pointer()));
            bytes.copy_from_slice(&object.to_bits().to_le_bytes());
            Ownership::Object(object)
        }
        Kind::CString if pointer() != 0 => {
            let copy = crate::libc::string::strdup(env, ConstPtr::from_bits(pointer()));
            bytes.copy_from_slice(&copy.to_bits().to_le_bytes());
            Ownership::CString(copy)
        }
        _ => Ownership::None,
    };
    (bytes, ownership)
}

fn set_argument(env: &mut Environment, invocation: id, index: usize, bytes: Vec<u8>) {
    let (kind, retained) = {
        let host = env.objc.borrow::<Invocation>(invocation);
        (host.types[index + 1].kind.clone(), host.retained)
    };
    let (bytes, ownership) = if retained {
        own_argument(env, &kind, bytes)
    } else {
        (bytes, Ownership::None)
    };
    let old = {
        let host = env.objc.borrow_mut::<Invocation>(invocation);
        host.arguments[index] = bytes;
        std::mem::replace(&mut host.ownership[index], ownership)
    };
    old.dispose(env);
}

pub const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation NSMethodSignature: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this, Box::<Signature>::default(), &mut env.mem)
    }
    + (id)signatureWithObjCTypes:(MutVoidPtr)pointer {
        if pointer.is_null() { invalid(env, "NULL Objective-C method encoding"); }
        let text = env.mem.cstr_at_utf8(pointer.cast_const().cast()).unwrap().to_owned();
        let types = encoding::method_types(&text).unwrap_or_else(|error| invalid(env, &error));
        let pointers = types.iter().map(|t| env.mem.alloc_and_write_cstr(t.encoding.as_bytes())).collect();
        let signature = env.objc.alloc_object(this, Box::new(Signature { types, pointers }), &mut env.mem);
        autorelease(env, signature)
    }
    - (NSUInteger)numberOfArguments { (env.objc.borrow::<Signature>(this).types.len() - 1) as NSUInteger }
    - (ConstPtr<u8>)methodReturnType { env.objc.borrow::<Signature>(this).pointers[0].cast_const() }
    - (NSUInteger)methodReturnLength { env.objc.borrow::<Signature>(this).types[0].size }
    - (NSUInteger)frameLength { encoding::frame_length(&env.objc.borrow::<Signature>(this).types[1..]) }
    - (bool)isOneway { env.objc.borrow::<Signature>(this).types[0].encoding.starts_with('V') }
    - (ConstPtr<u8>)getArgumentTypeAtIndex:(NSUInteger)index {
        let pointer = env.objc.borrow::<Signature>(this).pointers.get(index as usize + 1).copied();
        pointer.unwrap_or_else(|| invalid(env, "NSMethodSignature argument index out of range")).cast_const()
    }
    - (())dealloc {
        let pointers = std::mem::take(&mut env.objc.borrow_mut::<Signature>(this).pointers);
        for pointer in pointers { env.mem.free(pointer.cast()); }
        env.objc.dealloc_object(this, &mut env.mem)
    }
    @end

    @implementation NSInvocation: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this, Box::<Invocation>::default(), &mut env.mem)
    }
    + (id)invocationWithMethodSignature:(id)signature {
        let types = signature_types(env, signature);
        let arguments: Vec<_> = types[1..].iter().map(|t| vec![0; t.size as usize]).collect();
        let ownership = (0..arguments.len()).map(|_| Ownership::None).collect();
        let result = vec![0; types[0].size as usize];
        retain(env, signature);
        let invocation = env.objc.alloc_object(this, Box::new(Invocation {
            signature, types, arguments, ownership, result, ..Default::default()
        }), &mut env.mem);
        autorelease(env, invocation)
    }
    - (id)methodSignature { env.objc.borrow::<Invocation>(this).signature }
    - (id)target { env.objc.borrow::<Invocation>(this).target }
    - (())setTarget:(id)target {
        let host = env.objc.borrow_mut::<Invocation>(this);
        let old = host.target;
        let retained = host.retained;
        host.target = target;
        if retained { retain(env, target); release(env, old); }
    }
    - (SEL)selector { env.objc.borrow::<Invocation>(this).selector }
    - (())setSelector:(SEL)selector { env.objc.borrow_mut::<Invocation>(this).selector = selector; }
    - (bool)argumentsRetained { env.objc.borrow::<Invocation>(this).retained }
    - (())retainArguments {
        if env.objc.borrow::<Invocation>(this).retained { return; }
        env.objc.borrow_mut::<Invocation>(this).retained = true;
        let target = env.objc.borrow::<Invocation>(this).target;
        retain(env, target);
        let count = env.objc.borrow::<Invocation>(this).arguments.len();
        for index in 2..count {
            let bytes = env.objc.borrow::<Invocation>(this).arguments[index].clone();
            set_argument(env, this, index, bytes);
        }
    }
    - (())setArgument:(MutVoidPtr)pointer atIndex:(NSInteger)index {
        let size = if index < 0 { None } else {
            env.objc.borrow::<Invocation>(this).arguments.get(index as usize).map(Vec::len)
        }.unwrap_or_else(|| invalid(env, "NSInvocation argument index out of range"));
        let bytes = env.mem.bytes_at(pointer.cast::<u8>(), size as u32).to_vec();
        if index == 0 { let target = id::from_bits(u32::from_le_bytes(bytes.try_into().unwrap())); () = msg![env; this setTarget:target]; }
        else if index == 1 { env.objc.borrow_mut::<Invocation>(this).selector = SEL::from_bits(u32::from_le_bytes(bytes.try_into().unwrap())); }
        else { set_argument(env, this, index as usize, bytes); }
    }
    - (())getArgument:(MutVoidPtr)pointer atIndex:(NSInteger)index {
        let bytes = {
            let host = env.objc.borrow::<Invocation>(this);
            if index < 0 || index as usize >= host.arguments.len() { None }
            else if index == 0 { Some(host.target.to_bits().to_le_bytes().to_vec()) }
            else if index == 1 { Some(host.selector.to_bits().to_le_bytes().to_vec()) }
            else { Some(host.arguments[index as usize].clone()) }
        }.unwrap_or_else(|| invalid(env, "NSInvocation argument index out of range"));
        env.mem.bytes_at_mut(pointer.cast(), bytes.len() as u32).copy_from_slice(&bytes);
    }
    - (())setReturnValue:(MutVoidPtr)pointer {
        let size = env.objc.borrow::<Invocation>(this).result.len();
        if size != 0 {
            let bytes = env.mem.bytes_at(pointer.cast::<u8>(), size as u32).to_vec();
            env.objc.borrow_mut::<Invocation>(this).result = bytes;
        }
    }
    - (())getReturnValue:(MutVoidPtr)pointer {
        let bytes = env.objc.borrow::<Invocation>(this).result.clone();
        if !bytes.is_empty() { env.mem.bytes_at_mut(pointer.cast(), bytes.len() as u32).copy_from_slice(&bytes); }
    }
    - (())invokeWithTarget:(id)target { () = msg![env; this setTarget:target]; () = msg![env; this invoke]; }
    - (())invoke {
        let (target, selector, types, arguments) = {
            let host = env.objc.borrow::<Invocation>(this);
            (host.target, host.selector, host.types.clone(), host.arguments.clone())
        };
        if selector.is_null() { invalid(env, "NSInvocation selector is not set"); }
        let result_type = &types[0];
        let buffer: MutVoidPtr = if result_type.stret() { env.mem.calloc(result_type.size) } else { MutVoidPtr::null() };
        let words = usize::from(result_type.stret()) + types[1..].iter().map(Type::words).sum::<usize>();
        let old_sp = extend_stack_for_args(words, env.cpu.regs_mut());
        let mut offset = 0;
        if result_type.stret() { write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, buffer); }
        write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, target);
        write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, selector);
        for (index, bytes) in arguments.iter().enumerate().skip(2) {
            for word in types[index + 1].argument_words(bytes) {
                write_next_arg(&mut offset, env.cpu.regs_mut(), &mut env.mem, word);
            }
        }
        if result_type.stret() { oldnewios_signature::send_stret(env, buffer, target, selector); }
        else { objc_msgSend(env, target, selector); }
        let result = if result_type.stret() {
            let bytes = env.mem.bytes_at(buffer.cast::<u8>(), result_type.size).to_vec();
            env.mem.free(buffer);
            bytes
        } else {
            env.cpu.regs()[..result_type.words()].iter().flat_map(|word| word.to_le_bytes())
                .take(result_type.size as usize).collect()
        };
        env.cpu.regs_mut()[Cpu::SP] = old_sp;
        env.objc.borrow_mut::<Invocation>(this).result = result;
    }
    - (())dealloc {
        let host = env.objc.borrow_mut::<Invocation>(this);
        let (signature, target, retained) = (host.signature, host.target, host.retained);
        let ownership = std::mem::take(&mut host.ownership);
        release(env, signature);
        if retained { release(env, target); }
        for item in ownership { item.dispose(env); }
        env.objc.dealloc_object(this, &mut env.mem)
    }
    @end
};
