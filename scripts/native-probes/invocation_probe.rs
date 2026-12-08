//! CI-only ABI regression, executed inside the iOS 27 production Environment.
use crate::frameworks::{
    core_graphics::{CGPoint, CGRect, CGSize},
    foundation::NSUInteger,
};
use crate::{
    cpu::Cpu,
    mem::MutPtr,
    objc::{id, msg, msg_class, release},
    Environment,
};

fn selector(env: &mut Environment, name: &str) -> crate::objc::SEL {
    env.objc.register_host_selector(name.into(), &mut env.mem)
}
fn invocation(env: &mut Environment, target: id, name: &str) -> id {
    let sel = selector(env, name);
    let signature: id = msg![env; target methodSignatureForSelector:sel];
    assert!(!signature.is_null(), "Missing signature for {name}");
    let invocation: id = msg_class![env; NSInvocation invocationWithMethodSignature:signature];
    () = msg![env; invocation setTarget:target];
    () = msg![env; invocation setSelector:sel];
    invocation
}

pub fn run(env: &mut Environment) {
    let saved_regs = *env.cpu.regs();
    let saved_cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let view: id = msg_class![env; UIView alloc];
    let rect = CGRect {
        origin: CGPoint { x: 17.25, y: -6.5 },
        size: CGSize {
            width: 231.0,
            height: 137.0,
        },
    };
    let init = invocation(env, view, "initWithFrame:");
    let signature: id = msg![env; init methodSignature];
    let length: NSUInteger = msg![env; signature methodReturnLength];
    assert_eq!(length, 4);
    let pointer = env.mem.alloc_and_write(rect);
    () = msg![env; init setArgument:(pointer.cast::<std::ffi::c_void>()) atIndex:2i32];
    () = msg![env; init invoke];
    let object = env.mem.alloc_and_write(crate::objc::nil);
    () = msg![env; init getReturnValue:(object.cast::<std::ffi::c_void>())];
    assert_eq!(env.mem.read(object), view);
    eprintln!("[CI-INVOCATION-TEST] initWithFrame object return and 16-byte argument passed");

    let get = invocation(env, view, "frame");
    () = msg![env; get invoke];
    let buffer: MutPtr<u8> = env.mem.alloc(20).cast();
    env.mem.bytes_at_mut(buffer, 20).fill(0xa5);
    () = msg![env; get getReturnValue:(buffer.cast::<std::ffi::c_void>())];
    let actual: CGRect = env.mem.read(buffer.cast());
    let actual_values = [
        actual.origin.x,
        actual.origin.y,
        actual.size.width,
        actual.size.height,
    ];
    let expected_values = [
        rect.origin.x,
        rect.origin.y,
        rect.size.width,
        rect.size.height,
    ];
    assert_eq!(actual_values, expected_values);
    assert_eq!(env.mem.bytes_at(buffer + 16u32, 4), &[0xa5; 4]);
    eprintln!("[CI-INVOCATION-TEST] CGRect stret return and exact byte count passed");

    let number: id = msg_class![env; NSNumber numberWithDouble:42.625f64];
    let double = invocation(env, number, "doubleValue");
    () = msg![env; double invoke];
    let wide = env.mem.alloc_and_write(0.0f64);
    () = msg![env; double getReturnValue:(wide.cast::<std::ffi::c_void>())];
    assert_eq!(env.mem.read(wide), 42.625);
    eprintln!("[CI-INVOCATION-TEST] 64-bit floating return passed");

    let string = crate::frameworks::foundation::ns_string::from_rust_string(env, "Apple".into());
    let character = invocation(env, string, "characterAtIndex:");
    let index = env.mem.alloc_and_write(1u32);
    () = msg![env; character setArgument:(index.cast::<std::ffi::c_void>()) atIndex:2i32];
    () = msg![env; character invoke];
    env.mem.bytes_at_mut(buffer, 20).fill(0xa5);
    () = msg![env; character getReturnValue:(buffer.cast::<std::ffi::c_void>())];
    let value: u16 = env.mem.read(buffer.cast());
    assert_eq!(value, b'p' as u16);
    assert_eq!(env.mem.bytes_at(buffer + 2u32, 18), &[0xa5; 18]);
    eprintln!("[CI-INVOCATION-TEST] narrow integer return and exact byte count passed");
    release(env, string);
    release(env, view);
    for ptr in [
        pointer.cast::<std::ffi::c_void>(),
        object.cast(),
        buffer.cast(),
        wide.cast(),
        index.cast(),
    ] {
        env.mem.free(ptr);
    }
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved_regs);
    env.cpu.set_cpsr(saved_cpsr);
    assert_eq!(env.cpu.regs()[Cpu::SP], saved_regs[Cpu::SP]);
    eprintln!("[CI-INVOCATION-TEST] all native iOS27 invocation checks passed");
}
