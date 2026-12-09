"""Read back stored pthread scheduling attributes with the Darwin ARM32 ABI."""


def apply(root, replace_once):
    path = root / 'src/libc/pthread/thread.rs'
    replace_once(path, 'fn pthread_attr_setschedpolicy(', '''fn pthread_attr_getschedpolicy(
    env: &mut Environment,
    attr: ConstPtr<pthread_attr_t>,
    policy: MutPtr<i32>,
) -> i32 {
    if attr.is_null() || policy.is_null() { return EINVAL; }
    check_magic!(env, attr, MAGIC_ATTR);
    let value = env.mem.read(attr).sched_policy;
    env.mem.write(policy, value);
    0
}

fn pthread_attr_getschedparam(
    env: &mut Environment,
    attr: ConstPtr<pthread_attr_t>,
    param: MutPtr<u32>,
) -> i32 {
    if attr.is_null() || param.is_null() { return EINVAL; }
    check_magic!(env, attr, MAGIC_ATTR);
    let priority = env.mem.read(attr).sched_param.sched_priority;
    // Darwin sched_param has an int priority followed by four opaque bytes.
    // The internal opaque pthread_attr_t need only store the defined priority;
    // initialize the entire public output rather than claiming success with an
    // uninitialized caller buffer. iPhoneOS SDK pthread/{sched,pthread_impl}.h.
    env.mem.write(param, priority as u32);
    env.mem.write(param + 1, 0u32);
    0
}

fn pthread_attr_setschedpolicy(''')
    replace_once(path, '    export_c_func!(pthread_attr_setschedpolicy(_, _)),',
        '    export_c_func!(pthread_attr_getschedpolicy(_, _)),\n'
        '    export_c_func!(pthread_attr_getschedparam(_, _)),\n'
        '    export_c_func!(pthread_attr_setschedpolicy(_, _)),')
