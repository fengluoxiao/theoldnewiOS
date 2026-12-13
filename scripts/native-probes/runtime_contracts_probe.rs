// CI-only integration of reflection, copied block IMPs and the real ABI bridge.
pub(crate) mod ci_runtime_contracts {
    use super::*;
    use crate::{
        abi::CallFromHost,
        cpu::Cpu,
        dyld::HostFunction,
        frameworks::core_graphics::{CGPoint, CGRect, CGSize},
        objc::{msg_class, objc_classes, release},
    };
    use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
    static RECEIVER: AtomicU32 = AtomicU32::new(0);
    static REMOVE: AtomicU32 = AtomicU32::new(0);
    pub(crate) const CLASSES: super::super::ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation OldNewiOSRuntimeMetadataParent:NSObject
    @end
    @implementation OldNewiOSRuntimeMetadataChild:OldNewiOSRuntimeMetadataParent
    @end
    };
    fn sum(
        env: &mut Environment,
        block: ConstVoidPtr,
        receiver: id,
        a: u32,
        b: u32,
        c: u32,
        d: u32,
        e: u32,
    ) -> u64 {
        assert_eq!(receiver.to_bits(), RECEIVER.load(SeqCst));
        let capture: u32 = env.mem.read(block.cast::<u32>() + 5);
        let remove = REMOVE.swap(0, SeqCst);
        if remove != 0 {
            assert!(imp_removeBlock(env, Ptr::from_bits(remove)));
        }
        0x1234567800000000u64 + u64::from(capture + a + b * 3 + c * 5 + d * 7 + e * 11)
    }
    fn rectangle(
        _env: &mut Environment,
        _block: ConstVoidPtr,
        receiver: id,
        a: u32,
        b: u32,
    ) -> CGRect {
        assert_eq!(receiver.to_bits(), RECEIVER.load(SeqCst));
        CGRect {
            origin: CGPoint {
                x: a as f32,
                y: -(b as f32),
            },
            size: CGSize {
                width: 123.5,
                height: 45.25,
            },
        }
    }
    fn block(
        env: &mut Environment,
        function: HostFunction,
        stret: bool,
    ) -> (MutPtr<u32>, MutVoidPtr) {
        let invoke =
            env.dyld
                .create_guest_function(&mut env.mem, "CI block implementation", function);
        let descriptor: MutPtr<u32> = env.mem.alloc(8).cast();
        env.mem.write(descriptor, 0);
        env.mem.write(descriptor + 1, 24u32);
        let p: MutPtr<u32> = env.mem.alloc(24).cast();
        let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
        for (i, value) in [
            class.to_bits(),
            if stret { 1 << 29 } else { 0 },
            0,
            invoke.addr_with_thumb_bit(),
            descriptor.to_bits(),
            37,
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(p + i as u32, value);
        }
        (p, descriptor.cast())
    }
    fn metadata(
        env: &mut Environment,
        class: Class,
        name: &str,
        types: &str,
        offset: u32,
    ) -> ConstVoidPtr {
        let name = env.mem.alloc_and_write_cstr(name.as_bytes());
        let types = env.mem.alloc_and_write_cstr(types.as_bytes());
        let location = env.mem.alloc_and_write(offset);
        let list: MutPtr<u32> = env.mem.alloc(28).cast();
        for (i, value) in [
            20,
            1,
            location.to_bits(),
            name.to_bits(),
            types.to_bits(),
            2,
            4,
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(list + i as u32, value);
        }
        env.objc
            .borrow_mut::<ClassHostObject>(class)
            .add_ivars_from_bin(list.cast_const().cast(), &env.mem);
        (list + 2).cast_const().cast()
    }
    pub(crate) fn run(env: &mut Environment) {
        extern "C" {
            fn oldnewios_ci_native_runtime_contracts() -> u32;
        }
        assert_eq!(
            unsafe { oldnewios_ci_native_runtime_contracts() },
            0x3f,
            "independent iOS27 libobjc oracle"
        );
        let saved = *env.cpu.regs();
        let cpsr = env.cpu.cpsr();
        let pool: id = msg_class![env;NSAutoreleasePool new];
        let parent = env
            .objc
            .get_known_class("OldNewiOSRuntimeMetadataParent", &mut env.mem);
        let child = env
            .objc
            .get_known_class("OldNewiOSRuntimeMetadataChild", &mut env.mem);
        let first = metadata(env, parent, "_parentValue", "@", 4);
        let second = metadata(env, child, "_childValue", "@\"NSString\"", 8);
        env.objc.borrow_mut::<ClassHostObject>(parent).instance_size = 8;
        env.objc.borrow_mut::<ClassHostObject>(child).instance_size = 12;
        env.objc
            .borrow_mut::<ClassHostObject>(parent)
            .instance_start = 4;
        env.objc.borrow_mut::<ClassHostObject>(child).instance_start = 8;
        let object: id = msg_class![env;OldNewiOSRuntimeMetadataChild new];
        let name = env.mem.alloc_and_write_cstr(b"_parentValue");
        assert_eq!(
            class_getInstanceVariable(env, child, name.cast_const()),
            first
        );
        assert_eq!(ivar_getOffset(env, second), 8);
        let type_pointer = ivar_getTypeEncoding(env, second);
        assert_eq!(env.mem.cstr_at_utf8(type_pointer).unwrap(), "@\"NSString\"");
        let name_pointer = ivar_getName(env, first);
        assert_eq!(env.mem.cstr_at_utf8(name_pointer).unwrap(), "_parentValue");
        let offset: ConstPtr<u32> = env.mem.read(first.cast());
        env.mem.write(offset.cast_mut(), 4u32); // query follows the live offset cell
        let count = env.mem.alloc_and_write(0u32);
        let list = class_copyIvarList(env, child, count);
        assert_eq!(env.mem.read(count), 1);
        assert_eq!(env.mem.read(list), second);
        assert!(env.mem.read(list + 1).is_null());
        env.mem.free(list.cast());
        assert_eq!(
            object_setInstanceVariable(env, object, name.cast_const(), object),
            first
        );
        let out = env.mem.alloc_and_write(nil);
        assert_eq!(
            object_getInstanceVariable(env, object, name.cast_const(), out),
            first
        );
        assert_eq!(env.mem.read(out), object);
        () = super::super::msg![env; object retain];
        object_setInstanceVariable(env, object, name.cast_const(), nil);
        super::super::release(env, object);
        let strong = env.mem.alloc_and_write(1u16);
        let weak = env.mem.alloc_and_write(1u16);
        env.objc
            .borrow_mut::<ClassHostObject>(parent)
            .ivar_ownership
            .0 = strong.cast_const().cast();
        env.objc
            .borrow_mut::<ClassHostObject>(child)
            .ivar_ownership
            .1 = weak.cast_const().cast();
        let value: id = msg_class![env; NSObject new];
        let refs = env.objc.get_refcount(value).get();
        object_setIvar(env, object, first, value);
        assert_eq!(env.objc.get_refcount(value).get(), refs + 1);
        object_setIvar(env, object, second, value);
        assert_eq!(env.objc.get_refcount(value).get(), refs + 1);
        assert_eq!(object_getIvar(env, object, second), value);
        object_setIvar(env, object, first, nil);
        release(env, value);
        // object_getIvar's weak read is autoreleased; drain it before checking zero.
        release(env, pool);
        let pool: id = msg_class![env; NSAutoreleasePool new];
        assert_eq!(object_getIvar(env, object, second), nil);
        assert_eq!(class_getIvarLayout(env, parent), strong.cast_const().cast());
        assert_eq!(
            class_getWeakIvarLayout(env, child),
            weak.cast_const().cast()
        );
        let missing = env.mem.alloc_and_write_cstr(b"_absent");
        assert!(class_getInstanceVariable(env, child, missing.cast_const()).is_null());
        assert!(class_getClassVariable(env, child, missing.cast_const()).is_null());
        assert!(class_copyIvarList(env, nil, count).is_null());
        assert_eq!(env.mem.read(count), 0);

        let host = env
            .objc
            .get_known_class("OldNewiOSHostIMPProbe", &mut env.mem);
        let selector = env
            .objc
            .lookup_selector("rectangleWithMarker:tail:")
            .unwrap();
        let method = super::super::class_getInstanceMethod(env, host, selector);
        assert_eq!(method_getNumberOfArguments(env, method), 4);
        let result = method_copyReturnType(env, method);
        assert_eq!(
            env.mem
                .cstr_at_utf8(result.cast_const())
                .unwrap()
                .chars()
                .next(),
            Some('{')
        );
        env.mem.free(result.cast());
        let result = method_copyArgumentType(env, method, 0);
        assert_eq!(env.mem.cstr_at_utf8(result.cast_const()).unwrap(), "@");
        env.mem.free(result.cast());
        assert!(method_copyArgumentType(env, method, 99).is_null());
        let guard: MutPtr<u8> = env.mem.alloc(8).cast();
        env.mem.bytes_at_mut(guard, 8).fill(0xa5);
        method_getReturnType(env, method, guard + 1, 3);
        assert_eq!(env.mem.read(guard), 0xa5);
        assert_eq!(env.mem.bytes_at(guard + 1, 3), b"{CG");
        assert_eq!(env.mem.read(guard + 4), 0xa5);
        method_getArgumentType(env, method, 1, guard, 8);
        assert_eq!(env.mem.cstr_at_utf8(guard.cast_const()).unwrap(), ":");
        method_getArgumentType(env, method, 99, guard, 8);
        assert_eq!(env.mem.read(guard), 0);
        let property: MutPtr<u32> = env.mem.alloc(8).cast();
        let pn = env.mem.alloc_and_write_cstr(b"value");
        let pa = env.mem.alloc_and_write_cstr(b"T@\"NSString\",C,N,V_value");
        env.mem.write(property, pn.to_bits());
        env.mem.write(property + 1, pa.to_bits());
        let attr_name = env.mem.alloc_and_write_cstr(b"T");
        let value =
            property_copyAttributeValue(env, property.cast_const().cast(), attr_name.cast_const());
        assert_eq!(
            env.mem.cstr_at_utf8(value.cast_const()).unwrap(),
            "@\"NSString\""
        );
        env.mem.free(value.cast());
        let attrs = property_copyAttributeList(env, property.cast_const().cast(), count);
        assert_eq!(env.mem.read(count), 4);
        let attr_value: ConstPtr<u8> = env.mem.read(attrs.cast::<ConstPtr<u8>>() + 1);
        assert_eq!(env.mem.cstr_at_utf8(attr_value).unwrap(), "@\"NSString\"");
        env.mem.free(attrs);

        RECEIVER.store(object.to_bits(), SeqCst);
        let (stack, descriptor) = block(
            env,
            &(sum as fn(&mut Environment, ConstVoidPtr, id, u32, u32, u32, u32, u32) -> u64),
            false,
        );
        let imp = imp_implementationWithBlock(env, stack.cast_const().cast());
        assert_ne!(imp_getBlock(env, imp).to_bits(), stack.to_bits());
        env.mem.write(stack + 5, 999u32);
        env.mem.free(stack.cast());
        let actual: u64 = GuestFunction::from_addr_with_thumb_bit(imp.to_bits())
            .call_from_host(env, (object, selector, 5u32, 7u32, 11u32, 13u32, 17u32));
        assert_eq!(
            actual,
            0x1234567800000000 + 37 + 5 + 7 * 3 + 11 * 5 + 13 * 7 + 17 * 11
        );
        let dynamic = env
            .objc
            .register_host_selector("runtimeMix:b:c:d:e:".into(), &mut env.mem);
        let encoding = env.mem.alloc_and_write_cstr(b"Q28@0:4I8I12I16I20I24");
        assert!(super::super::class_addMethod(
            env,
            child,
            dynamic,
            imp,
            encoding.cast_const()
        ));
        let actual: u64 =
            super::super::msg![env;object runtimeMix:5u32 b:7u32 c:11u32 d:13u32 e:17u32];
        assert_eq!(actual, 0x123456780000018c);
        REMOVE.store(imp.to_bits(), SeqCst);
        let actual: u64 = GuestFunction::from_addr_with_thumb_bit(imp.to_bits())
            .call_from_host(env, (object, selector, 5u32, 7u32, 11u32, 13u32, 17u32));
        assert_eq!(
            actual,
            0x1234567800000000 + 37 + 5 + 7 * 3 + 11 * 5 + 13 * 7 + 17 * 11
        );
        assert!(imp_getBlock(env, imp).is_null());
        assert!(!imp_removeBlock(env, imp));
        env.mem.free(descriptor);
        let (stack, descriptor) = block(
            env,
            &(rectangle as fn(&mut Environment, ConstVoidPtr, id, u32, u32) -> CGRect),
            true,
        );
        let imp = imp_implementationWithBlock(env, stack.cast_const().cast());
        let buffer: MutPtr<u32> = env.mem.alloc(24).cast();
        env.mem.bytes_at_mut(buffer.cast::<u8>(), 24).fill(0xa5);
        let sp = env.cpu.regs()[Cpu::SP];
        let tail = MutPtr::<u32>::from_bits(sp);
        let old = env.mem.read(tail);
        env.mem.write(tail, 29u32);
        env.cpu.regs_mut()[0] = (buffer + 1).to_bits();
        env.cpu.regs_mut()[1] = object.to_bits();
        env.cpu.regs_mut()[2] = selector.to_bits();
        env.cpu.regs_mut()[3] = 17;
        GuestFunction::from_addr_with_thumb_bit(imp.to_bits())
            .call_without_pushing_stack_frame(env);
        let actual: CGRect = env.mem.read((buffer + 1).cast());
        assert_eq!(
            [
                actual.origin.x,
                actual.origin.y,
                actual.size.width,
                actual.size.height
            ],
            [17.0, -29.0, 123.5, 45.25]
        );
        assert_eq!(env.mem.read(buffer), 0xa5a5a5a5);
        assert_eq!(env.mem.read(buffer + 5), 0xa5a5a5a5);
        env.mem.write(tail, old);
        assert!(imp_removeBlock(env, imp));
        env.mem.free(stack.cast());
        env.mem.free(descriptor);
        env.mem.free(buffer.cast());
        assert!(imp_getBlock(env, Ptr::from_bits(123)).is_null());
        for p in [
            name.cast(),
            missing.cast(),
            out.cast(),
            count.cast(),
            guard.cast(),
            property.cast(),
            pn.cast(),
            pa.cast(),
            attr_name.cast(),
        ] {
            env.mem.free(p);
        }
        release(env, object);
        release(env, pool);
        *env.cpu.regs_mut() = saved;
        env.cpu.set_cpsr(cpsr);
        eprintln!("[CI-RUNTIME-CONTRACTS] native iOS27 inherited ivars, declaration lists, live offsets, legacy storage, host method types, bounded buffers, property attributes, copied block IMPs, split stack arguments, u64 return, CGRect guards and removal during invocation passed");
    }
}
