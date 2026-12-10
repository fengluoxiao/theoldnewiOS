"""Publish once completion only after initialization, and block competing callers."""


def apply(root, replace_once):
    path = root / 'src/libc/pthread.rs'
    replace_once(path, '    pub cond: cond::State,', '    pub cond: cond::State,\n    once: once::State,')
    path = root / 'src/libc/pthread/once.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('fn pthread_once(')
    end = source.index('pub const FUNCTIONS:', start)
    source = source[:start] + '''#[derive(Default)]
pub struct State {
    locks: std::collections::HashMap<u32, crate::MutexId>,
}

/// Both POSIX once and dispatch once serialize through the guest scheduler.
/// Keep the lock while the initializer calls guest code or yields. The
/// guest-visible done bit is written by the caller only after it returns.
pub(crate) fn with_once_lock<R>(env: &mut Environment, key: u32,
                                action: impl FnOnce(&mut Environment) -> R) -> Result<R, i32> {
    let lock = if let Some(&lock) = env.libc_state.pthread.once.locks.get(&key) {
        lock
    } else {
        let lock = env.mutex_state.init_mutex(crate::PTHREAD_MUTEX_DEFAULT);
        env.libc_state.pthread.once.locks.insert(key, lock);
        lock
    };
    env.lock_mutex(lock)?;
    let result = action(env);
    env.unlock_mutex(lock).expect("once initializer lost ownership of its lock");
    Ok(result)
}

fn pthread_once(env: &mut Environment, control: MutPtr<pthread_once_t>, routine: GuestFunction) -> i32 {
    use crate::libc::errno::EINVAL;
    let value = env.mem.read(control);
    if value.magic != MAGIC_ONCE { return EINVAL; }
    if value.init == u32::MAX { return 0; }
    if value.init != 0 { return EINVAL; }
    match with_once_lock(env, control.to_bits(), |env| {
        if env.mem.read(control).init != u32::MAX {
            let _: () = routine.call_from_host(env, ());
            env.mem.write(control, pthread_once_t { magic: MAGIC_ONCE, init: u32::MAX });
        }
    }) {
        Ok(()) => 0,
        Err(error) => error,
    }
}

''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    path = root / 'src/libc/dispatch.rs'
    replace_once(path, '    once_tokens: std::collections::HashSet<u32>,', '')
    source = path.read_text(encoding='utf-8')
    for name, signature, invoke in [
        ('dispatch_once', '''fn dispatch_once(env: &mut Environment, predicate: MutPtr<dispatch_once_t>, block: dispatch_block_t)''',
         'if !block.is_null() { call_void_block(env, block); }'),
        ('dispatch_once_f', '''fn dispatch_once_f(env: &mut Environment, predicate: MutPtr<dispatch_once_t>, context: MutVoidPtr, work: GuestFunction)''',
         'if work.addr_with_thumb_bit() != 0 { let _: () = work.call_from_host(env, (context,)); }'),
    ]:
        start = source.index('fn ' + name + '(')
        end = source.index('\n}', start) + 2
        source = source[:start] + signature + ''' {
    if env.mem.read(predicate) == -1 { return; }
    super::pthread::once::with_once_lock(env, predicate.to_bits(), |env| {
        if env.mem.read(predicate) != -1 {
            ''' + invoke + '''
            env.mem.write(predicate, -1i32);
        }
    }).expect("dispatch_once recursively entered an unfinished initializer");
}''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
