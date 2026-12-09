"""Use real guest coroutine waits for GCD semaphores, with the ARM32 ABI."""


def apply(root, replace_once):
    path = root / 'src/libc/dispatch.rs'
    replace_once(path, '    semaphores: HashMap<u32, i64>,',
                 '    semaphores: HashMap<u32, oldnewios_semaphore::Semaphore>,')
    source = path.read_text(encoding='utf-8')
    start = source.index('fn dispatch_semaphore_create(')
    end = source.index('// MARK: - dispatch_source', start)
    source = source[:start] + '''mod oldnewios_semaphore;
use oldnewios_semaphore::{dispatch_semaphore_create, dispatch_semaphore_wait, dispatch_semaphore_signal};

''' + source[end:]
    start = source.index('fn dispatch_time(')
    end = source.index('// MARK: - dispatch_group', start)
    source = source[:start] + '''use oldnewios_semaphore::{dispatch_time, dispatch_walltime};

''' + source[end:]
    source = source.replace('''fn dispatch_retain(_env: &mut Environment, _obj: MutVoidPtr) {
    // no-op for all dispatch objects
}''', '''fn dispatch_retain(env: &mut Environment, obj: MutVoidPtr) {
    oldnewios_semaphore::retain(env, obj);
}''')
    source = source.replace('''fn dispatch_release(_env: &mut Environment, _obj: MutVoidPtr) {
    // no-op
}''', '''fn dispatch_release(env: &mut Environment, obj: MutVoidPtr) {
    oldnewios_semaphore::release(env, obj);
}''')
    path.write_text(source, encoding='utf-8', newline='\n')
    # Remove the waiter that actually woke, not the last executing thread.
    replace_once(root / 'src/environment.rs',
                 'host_sem.waiting.remove(&self.current_thread);',
                 'host_sem.waiting.remove(&thread_id);')
