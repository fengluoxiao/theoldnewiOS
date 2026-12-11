//! Native iOS27 test of guest-callable host IMPs and saved snapshots.
use crate::{
    abi::{CallFromHost, GuestFunction},
    frameworks::core_graphics::{CGPoint, CGRect, CGSize},
    objc::{self, id, msg, msg_class, msg_super, objc_classes, release, SEL},
    Environment,
};
use std::sync::atomic::{AtomicU32, AtomicU64, Ordering::SeqCst};
static ROTATION_ORIENTATION: AtomicU32 = AtomicU32::new(0);
static ROTATION_DURATION: AtomicU64 = AtomicU64::new(0);

pub const CLASSES: objc::ClassExports = objc_classes! {
(env, this, _cmd);
@implementation OldNewiOSHostIMPProbe: NSObject
+ (u32)classValue { 0x77 }
+ (u32)otherClassValue { 0x88 }
+ (id)layerClass { crate::objc::nil }
- (u32)first { 0x11 }
- (u32)second { 0x22 }
- (u32)mix:(u32)a b:(u32)b c:(u32)c d:(u32)d e:(u32)e {
    a.wrapping_add(b.wrapping_mul(3)).wrapping_add(c.wrapping_mul(5))
        .wrapping_add(d.wrapping_mul(7)).wrapping_add(e.wrapping_mul(11))
}
- (CGPoint)point { CGPoint{x:17.0,y:-9.0} }
- (CGRect)rectangle { CGRect{origin:CGPoint{x:3.5,y:-2.0},size:CGSize{width:19.0,height:23.0}} }
- (CGRect)rectangleWithMarker:(u32)marker tail:(u32)tail { CGRect{origin:CGPoint{x:marker as f32,y:tail as f32},size:CGSize{width:19.0,height:23.0}} }
@end
@implementation OldNewiOSHostIMPChildProbe: OldNewiOSHostIMPProbe
- (CGPoint)point {msg_super![env;this point]}
- (CGRect)rectangle {msg_super![env;this rectangle]}
@end
@implementation OldNewiOSRotationIMPProbe: UIViewController
- (())replacementRotate:(i32)orientation duration:(f64)duration {
    ROTATION_ORIENTATION.store(orientation as u32,SeqCst);
    ROTATION_DURATION.store(duration.to_bits(),SeqCst);
}
@end
};

fn invoke(
    env: &mut Environment,
    pointer: crate::mem::ConstVoidPtr,
    object: id,
    selector: SEL,
) -> u32 {
    GuestFunction::from_addr_with_thumb_bit(pointer.to_bits())
        .call_from_host(env, (object, selector))
}

pub fn run(env: &mut Environment) {
    let registers = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    verify_rotation_hooks(env);
    verify_super_returns(env);
    let object: id = msg_class![env;OldNewiOSHostIMPProbe new];
    let class = env
        .objc
        .get_known_class("OldNewiOSHostIMPProbe", &mut env.mem);
    let first = env.objc.lookup_selector("first").unwrap();
    let second = env.objc.lookup_selector("second").unwrap();
    let method_a = objc::class_getInstanceMethod(env, class, first);
    let method_b = objc::class_getInstanceMethod(env, class, second);
    let original_a = objc::method_getImplementation(env, method_a);
    let original_b = objc::method_getImplementation(env, method_b);
    assert_ne!(original_a, original_b);
    let via_object: u32 = msg![env;object methodForSelector:first];
    let via_class: u32 = msg![env;class instanceMethodForSelector:first];
    assert_eq!(
        via_object,
        original_a.to_bits(),
        "NSObject instance lookup exposes the actual snapshot"
    );
    assert_eq!(
        via_class,
        original_a.to_bits(),
        "NSObject class lookup exposes instance IMPs"
    );
    let class_value = env.objc.lookup_selector("classValue").unwrap();
    let class_pointer: u32 = msg![env;class methodForSelector:class_value];
    let actual: u32 = GuestFunction::from_addr_with_thumb_bit(class_pointer)
        .call_from_host(env, (class, class_value));
    assert_eq!(actual, 0x77, "class-object convenience lookup");
    let method = objc::class_getClassMethod(env, class, class_value);
    let metaclass = objc::ObjC::read_isa(class, &env.mem);
    assert_eq!(
        method,
        objc::class_getInstanceMethod(env, metaclass, class_value)
    );
    let child = env
        .objc
        .get_known_class("OldNewiOSHostIMPChildProbe", &mut env.mem);
    assert_eq!(
        method,
        objc::class_getClassMethod(env, child, class_value),
        "inherited defining method handle"
    );
    let other = env.objc.lookup_selector("otherClassValue").unwrap();
    let other_method = objc::class_getClassMethod(env, class, other);
    assert_ne!(
        method, other_method,
        "two selectors must have distinct Method handles"
    );
    let saved = objc::method_getImplementation(env, method);
    let alternate = objc::method_getImplementation(env, other_method);
    assert_eq!(
        objc::method_setImplementation(env, method, alternate),
        saved
    );
    let value: u32 = msg![env;class classValue];
    assert_eq!(value, 0x88);
    let value: u32 = msg![env;child classValue];
    assert_eq!(value, 0x88);
    assert_eq!(
        invoke(env, saved, class, class_value),
        0x77,
        "saved class IMP remains callable"
    );
    objc::method_setImplementation(env, method, saved);
    assert!(objc::class_getClassMethod(env, crate::objc::nil, class_value).is_null());
    assert!(objc::class_getClassMethod(env, class, crate::objc::SEL::from_bits(0)).is_null());
    // A normal interpreted guest IMP, as used by runtime-selected layerClass.
    let layer_selector = env.objc.lookup_selector("layerClass").unwrap();
    let layer_method = objc::class_getClassMethod(env, class, layer_selector);
    let old_layer = objc::method_getImplementation(env, layer_method);
    let eagl = env.objc.get_known_class("CAEAGLLayer", &mut env.mem);
    let bits = eagl.to_bits();
    let code = env.mem.alloc(12).cast::<u32>();
    env.mem.write(
        code,
        0xe3000000u32 | ((bits & 0xf000) << 4) | (bits & 0xfff),
    );
    let high = bits >> 16;
    env.mem.write(
        code + 1,
        0xe3400000u32 | ((high & 0xf000) << 4) | (high & 0xfff),
    );
    env.mem.write(code + 2, 0xe12fff1eu32);
    objc::method_setImplementation(env, layer_method, code.cast_const().cast());
    let actual: id = msg![env;class layerClass];
    assert_eq!(actual, eagl);
    objc::method_setImplementation(env, layer_method, old_layer);
    env.mem.free(code.cast());
    eprintln!("[CI-CLASS-METHOD-TEST] native iOS27 stable class Method handles, inherited lookup, live replacement and interpreted guest layerClass IMP passed");

    assert_eq!(
        invoke(env, original_a, object, first),
        0x11,
        "direct host IMP call"
    );
    assert_eq!(invoke(env, original_b, object, second), 0x22);
    assert_eq!(
        objc::method_getImplementation(env, method_a),
        original_a,
        "stable lookup"
    );
    assert_eq!(
        objc::method_setImplementation(env, method_a, original_b),
        original_a
    );
    assert_eq!(
        objc::class_getMethodImplementation(env, class, first),
        original_b
    );
    assert_eq!(
        invoke(env, original_a, object, first),
        0x11,
        "saved old IMP after replacement"
    );
    let updated: u32 = msg![env;object methodForSelector:first];
    assert_eq!(updated, original_b.to_bits());
    assert_eq!(
        invoke(env, crate::mem::Ptr::from_bits(via_object), object, first),
        0x11,
        "saved NSObject IMP remains immutable"
    );

    let value: u32 = msg![env;object first];
    assert_eq!(value, 0x22);
    objc::method_setImplementation(env, method_a, original_a);
    objc::method_exchangeImplementations(env, method_a, method_b);
    let value: u32 = msg![env;object first];
    assert_eq!(value, 0x22);
    let value: u32 = msg![env;object second];
    assert_eq!(value, 0x11);
    assert_eq!(
        objc::method_getImplementation(env, method_b),
        original_a,
        "IMP follows implementation across selectors"
    );
    assert_eq!(
        invoke(env, original_a, object, first),
        0x11,
        "saved IMP after exchange"
    );
    objc::method_exchangeImplementations(env, method_a, method_b);
    let mix = env.objc.lookup_selector("mix:b:c:d:e:").unwrap();
    let pointer = objc::class_getMethodImplementation(env, class, mix);
    let actual: u32 = GuestFunction::from_addr_with_thumb_bit(pointer.to_bits())
        .call_from_host(env, (object, mix, 2u32, 3u32, 5u32, 7u32, 11u32));
    assert_eq!(actual, 206, "IMP register and stack arguments");
    eprintln!("[CI-HOST-IMP-CALLS] native direct calls, immutable snapshots, method exchange and stack arguments passed");
    let point = env.objc.lookup_selector("point").unwrap();
    let pointer: u32 = msg![env;object methodForSelector:point];
    let output = env
        .mem
        .alloc(crate::mem::guest_size_of::<CGPoint>())
        .cast::<CGPoint>();
    let _: () = GuestFunction::from_addr_with_thumb_bit(pointer)
        .call_from_host(env, (output, object, point));
    let actual: CGPoint = env.mem.read(output);
    assert_eq!(
        (actual.x, actual.y),
        (17.0, -9.0),
        "NSObject eight-byte struct IMP uses the caller's hidden destination"
    );
    env.mem.free(output.cast());
    eprintln!("[CI-NSOBJECT-IMP-TEST] native iOS27 class and instance convenience lookups, immutable cached pointers and eight-byte struct return passed");
    let rectangle = env.objc.lookup_selector("rectangle").unwrap();
    let pointer = objc::class_getMethodImplementation_stret(env, class, rectangle);
    // A normal ARM32 caller passes the struct destination in r0 before self
    // and _cmd. Spell that ABI explicitly: the host-to-guest test convenience
    // adapter does not implement large Rust return values and asserts before
    // entering guest code. Keep the actual bridge's struct-return assertion.
    let output = env
        .mem
        .alloc(crate::mem::guest_size_of::<CGRect>())
        .cast::<CGRect>();
    let _: () = GuestFunction::from_addr_with_thumb_bit(pointer.to_bits())
        .call_from_host(env, (output, object, rectangle));
    let actual: CGRect = env.mem.read(output);
    env.mem.free(output.cast());
    assert_eq!(
        (
            actual.origin.x,
            actual.origin.y,
            actual.size.width,
            actual.size.height
        ),
        (3.5, -2.0, 19.0, 23.0),
        "IMP struct return"
    );
    release(env, object);
    env.cpu.regs_mut().copy_from_slice(&registers);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-HOST-IMP-TEST] native iOS27 direct calls, stable saved implementations, replacement, exchange, stack arguments and struct returns passed");
}

fn verify_rotation_hooks(env: &mut Environment) {
    let object: id = msg_class![env;OldNewiOSRotationIMPProbe new];
    let class = env
        .objc
        .get_known_class("OldNewiOSRotationIMPProbe", &mut env.mem);
    let base = env.objc.get_known_class("UIViewController", &mut env.mem);
    for name in [
        "willRotateToInterfaceOrientation:duration:",
        "willAnimateRotationToInterfaceOrientation:duration:",
        "didRotateFromInterfaceOrientation:",
    ] {
        let selector = env.objc.lookup_selector(name).unwrap();
        let inherited = objc::class_getInstanceMethod(env, class, selector);
        assert!(
            !inherited.is_null(),
            "UIKit base rotation callback must be discoverable"
        );
        assert_eq!(
            inherited,
            objc::class_getInstanceMethod(env, base, selector)
        );
        assert!(!objc::method_getImplementation(env, inherited).is_null());
    }
    let selector = env
        .objc
        .lookup_selector("willRotateToInterfaceOrientation:duration:")
        .unwrap();
    let replacement = env
        .objc
        .lookup_selector("replacementRotate:duration:")
        .unwrap();
    let method = objc::class_getInstanceMethod(env, class, selector);
    let alternate = objc::class_getMethodImplementation(env, class, replacement);
    let original = objc::method_setImplementation(env, method, alternate);
    () = msg![env;object willRotateToInterfaceOrientation:3i32 duration:0.375f64];
    assert_eq!(ROTATION_ORIENTATION.load(SeqCst), 3);
    assert_eq!(ROTATION_DURATION.load(SeqCst), 0.375f64.to_bits());
    objc::method_setImplementation(env, method, original);
    () = msg![env;object willAnimateRotationToInterfaceOrientation:3i32 duration:0.375f64];
    () = msg![env;object didRotateFromInterfaceOrientation:4i32];
    release(env, object);
    eprintln!("[CI-ROTATION-IMP-TEST] native iOS27 inherited rotation Method entries, runtime replacement and split ARM32 duration arguments passed");
}

fn verify_super_returns(env: &mut Environment) {
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let object: id = msg_class![env;OldNewiOSHostIMPChildProbe new];
    let point: CGPoint = msg![env;object point];
    assert_eq!((point.x, point.y), (17.0, -9.0));
    let rect: CGRect = msg![env;object rectangle];
    assert_eq!((rect.origin.x, rect.size.width), (3.5, 19.0));
    let base = env
        .objc
        .get_known_class("OldNewiOSHostIMPProbe", &mut env.mem);
    let child = env
        .objc
        .get_known_class("OldNewiOSHostIMPChildProbe", &mut env.mem);
    let selector = env
        .objc
        .lookup_selector("rectangleWithMarker:tail:")
        .unwrap();
    let sup = env.mem.alloc(8).cast::<u32>();
    env.mem.write(sup, object.to_bits());
    let buffer = env.mem.alloc(24).cast::<u32>();
    let out = buffer + 1;
    let method = objc::class_getInstanceMethod(env, base, selector);
    // Interpreted ARM IMP records self/_cmd/r3/stack[0] through the untouched r0.
    let words = [
        0xe5801000u32,
        0xe5802004,
        0xe5803008,
        0xe59dc000,
        0xe580c00c,
        0xe12fff1e,
    ];
    let code = env.mem.alloc(24).cast::<u32>();
    for (i, word) in words.into_iter().enumerate() {
        env.mem.write(code + i as u32, word);
    }
    let original = objc::method_getImplementation(env, method);
    for guest in [false, true] {
        if guest {
            objc::method_setImplementation(env, method, code.cast_const().cast());
        }
        for (name, start) in [
            ("_objc_msgSendSuper_stret", base),
            ("_objc_msgSendSuper2_stret", child),
        ] {
            env.mem.write(sup + 1, start.to_bits());
            env.mem.write(buffer, 0xdec0ad01u32);
            env.mem.write(buffer + 5, 0xdec0ad02u32);
            for i in 0..4 {
                env.mem.write(out + i, 0u32);
            }
            env.cpu.regs_mut()[13] = saved[13] - 8;
            let stack = crate::mem::MutPtr::<u32>::from_bits(saved[13] - 8);
            env.mem.write(stack, 71u32);
            env.cpu.regs_mut()[0] = out.to_bits();
            env.cpu.regs_mut()[1] = sup.to_bits();
            env.cpu.regs_mut()[2] = selector.to_bits();
            env.cpu.regs_mut()[3] = 29;
            let export = crate::dyld::search_host_dylibs(|d| d.function_exports, name)
                .expect("super stret must be exported");
            export.1.call_from_guest(env);
            assert_eq!(env.mem.read(buffer), 0xdec0ad01);
            assert_eq!(env.mem.read(buffer + 5), 0xdec0ad02);
            let values = (
                env.mem.read(out),
                env.mem.read(out + 1),
                env.mem.read(out + 2),
                env.mem.read(out + 3),
            );
            let expected = if guest {
                (object.to_bits(), selector.to_bits(), 29, 71)
            } else {
                (
                    29.0f32.to_bits(),
                    71.0f32.to_bits(),
                    19.0f32.to_bits(),
                    23.0f32.to_bits(),
                )
            };
            assert_eq!(
                values, expected,
                "{name}: hidden destination, super lookup and stack pass-through"
            );
        }
    }
    objc::method_setImplementation(env, method, original);
    for p in [code, sup, buffer] {
        env.mem.free(p.cast());
    }
    release(env, object);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SUPER-STRET] native iOS27 typed CGPoint/CGRect super calls and both exported ARM32 super ABIs preserve destination guards, self/selector, register/stack arguments and interpreted guest IMP returns");
}
