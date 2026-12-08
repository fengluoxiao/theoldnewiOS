use super::{blocks::*, mem::*, objc::id, Environment};
fn words(env: &mut Environment, values: &[u32]) -> ConstVoidPtr {
    let ptr = env.mem.alloc(values.len() as u32 * 4);
    for (i, &value) in values.iter().enumerate() {
        env.mem.write(ptr.cast::<u32>() + i as u32, value);
    }
    ptr.cast_const()
}
fn word(env: &Environment, p: ConstVoidPtr, n: u32) -> u32 {
    env.mem.read(p.cast::<u32>() + n)
}
fn stack(env: &mut Environment, capture: u32, flags: u32) -> ConstVoidPtr {
    let desc = words(env, &[0, 24, 0x1001, 0x2001]);
    words(env, &[0xaaaa, flags, 0, 0x3001, desc.to_bits(), capture])
}
fn capture_object(env: &mut Environment, d: MutVoidPtr, s: ConstVoidPtr) {
    let object = ConstVoidPtr::from_bits(word(env, s, 5));
    object_assign(env, (d.cast::<u32>() + 5).cast(), object, 3);
}
fn drop_object(env: &mut Environment, b: ConstVoidPtr) {
    object_dispose(env, ConstVoidPtr::from_bits(word(env, b, 5)), 3);
}
#[test]
fn stack_promotion_copies_capture_and_runs_helpers_exactly_once() {
    let mut env = Environment::default();
    env.objects.insert(0x1234, 1);
    env.copy_helpers.insert(0x1001, capture_object);
    env.dispose_helpers.insert(0x2001, drop_object);
    let original = stack(&mut env, 0x1234, COPY_DISPOSE);
    let heap = copy(&mut env, original);
    assert_ne!(heap.to_bits(), original.to_bits());
    assert_eq!(word(&env, heap, 0), 0xabc0);
    assert_eq!(word(&env, heap, 5), 0x1234);
    assert_eq!(env.copies, 1);
    assert_eq!(env.objects[&0x1234], 2);
    // Caller stack has gone away; the retained heap capture remains valid.
    env.mem
        .bytes_at_mut(original.cast_mut().cast(), 24)
        .fill(0xdd);
    assert_eq!(copy(&mut env, heap).to_bits(), heap.to_bits());
    assert_eq!(env.copies, 1);
    release_block(&mut env, heap);
    assert!(env.mem.freed.is_empty());
    invoke(&mut env, id::from_bits(heap.to_bits()));
    assert_eq!(env.invoked, vec![heap.to_bits()]);
    release_block(&mut env, heap);
    assert_eq!(env.mem.freed, vec![heap.to_bits()]);
    assert_eq!(env.disposes, 1);
    assert_eq!(env.objects[&0x1234], 1);
}
#[test]
fn global_and_null_blocks_are_identity_values_and_saturated_refcounts_latch() {
    let mut env = Environment::default();
    let block = stack(&mut env, 0, GLOBAL);
    assert_eq!(copy(&mut env, block).to_bits(), block.to_bits());
    release_block(&mut env, block);
    assert!(copy(&mut env, ConstVoidPtr::null()).is_null());
    release_block(&mut env, ConstVoidPtr::null());
    let stack = stack(&mut env, 0, 0);
    let heap = copy(&mut env, stack);
    env.mem
        .write(heap.cast_mut().cast::<u32>() + 1, NEEDS_FREE | 0xffff);
    copy(&mut env, heap);
    release_block(&mut env, heap);
    assert_eq!(word(&env, heap, 1), NEEDS_FREE | 0xffff);
    assert!(env.mem.freed.is_empty());
}
#[test]
fn nested_stack_blocks_are_copied_and_disposed_through_block_field_kind() {
    fn keep(env: &mut Environment, d: MutVoidPtr, s: ConstVoidPtr) {
        object_assign(
            env,
            (d.cast::<u32>() + 5).cast(),
            ConstVoidPtr::from_bits(word(env, s, 5)),
            7,
        );
    }
    fn drop(env: &mut Environment, b: ConstVoidPtr) {
        object_dispose(env, ConstVoidPtr::from_bits(word(env, b, 5)), 7);
    }
    let mut env = Environment::default();
    env.copy_helpers.insert(0x1001, keep);
    env.dispose_helpers.insert(0x2001, drop);
    let inner = stack(&mut env, 0xcafe, 0);
    let outer = stack(&mut env, inner.to_bits(), COPY_DISPOSE);
    let heap = copy(&mut env, outer);
    let child = ConstVoidPtr::from_bits(word(&env, heap, 5));
    assert_ne!(child.to_bits(), inner.to_bits());
    assert_eq!(word(&env, child, 5), 0xcafe);
    release_block(&mut env, heap);
    assert_eq!(env.mem.freed, vec![child.to_bits(), heap.to_bits()]);
}
#[test]
fn byref_forwarding_preserves_shared_mutation_and_stack_and_capture_owners() {
    let mut env = Environment::default();
    let original = words(&mut env, &[0, 0, 0, 20, 77]);
    env.mem
        .write(original.cast_mut().cast::<u32>() + 1, original.to_bits());
    let a = env.mem.alloc(4);
    let b = env.mem.alloc(4);
    object_assign(&mut env, a, original, 8);
    let heap = env.mem.read(a.cast::<ConstVoidPtr>());
    assert_eq!(word(&env, original, 1), heap.to_bits());
    assert_eq!(word(&env, heap, 1), heap.to_bits());
    object_assign(&mut env, b, original, 8);
    assert_eq!(
        env.mem.read(b.cast::<ConstVoidPtr>()).to_bits(),
        heap.to_bits()
    );
    assert_eq!(word(&env, heap, 2) & 0xffff, 3);
    env.mem.write(heap.cast_mut().cast::<u32>() + 4, 99);
    assert_eq!(word(&env, heap, 4), 99);
    object_dispose(&mut env, original, 8);
    object_dispose(&mut env, heap, 8);
    assert!(env.mem.freed.is_empty());
    object_dispose(&mut env, heap, 8);
    assert_eq!(env.mem.freed, vec![heap.to_bits()]);
}
#[test]
fn byref_keep_dispose_helpers_and_unretained_byref_caller_policy() {
    fn keep(env: &mut Environment, d: MutVoidPtr, s: ConstVoidPtr) {
        let value = word(env, s, 6);
        env.mem.write(d.cast::<u32>() + 6, value + 1);
    }
    fn drop(env: &mut Environment, b: ConstVoidPtr) {
        assert_eq!(word(env, b, 6), 43);
    }
    let mut env = Environment::default();
    env.copy_helpers.insert(0x4001, keep);
    env.dispose_helpers.insert(0x5001, drop);
    let byref = words(&mut env, &[0, 0, COPY_DISPOSE, 28, 0x4001, 0x5001, 42]);
    env.mem
        .write(byref.cast_mut().cast::<u32>() + 1, byref.to_bits());
    let out = env.mem.alloc(4);
    object_assign(&mut env, out, byref, 8);
    let heap = env.mem.read(out.cast::<ConstVoidPtr>());
    object_dispose(&mut env, byref, 8);
    object_dispose(&mut env, heap, 8);
    assert_eq!((env.copies, env.disposes), (1, 1));
    env.objects.insert(0x1111, 1);
    let object = ConstVoidPtr::from_bits(0x1111);
    object_assign(&mut env, out, object, 128 | 3);
    object_dispose(&mut env, object, 128 | 3);
    object_assign(&mut env, out, object, 16 | 3);
    object_dispose(&mut env, object, 16 | 3);
    assert_eq!(env.objects[&0x1111], 1);
}
