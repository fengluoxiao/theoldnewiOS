"""Connect the architectural thread pointer to Darwin's guest TSD array."""


def apply(root, replace_once):
    replace_once(root / 'src/libc/errno.rs',
                 'fn __error(env: &mut Environment) -> MutPtr<i32> {',
                 'pub(crate) fn __error(env: &mut Environment) -> MutPtr<i32> {')
    path = root / 'src/libc/pthread/thread.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('pub fn pthread_self(env: &mut Environment) -> pthread_t {')
    end = source.index('\npub fn pthread_exit(', start)
    path.write_text(source[:start] + '''pub fn pthread_self(env: &mut Environment) -> pthread_t {
    let current = env.current_thread;
    if let Some((&ptr, _)) = State::get(env).threads.iter()
        .find(|(_, host)| host.thread_id == current) {
        return ptr;
    }
    // Runtime-created worker threads need the same stable handle as pthread
    // workers; none may inherit the main thread's TSD or opaque pthread_t.
    let opaque = env.mem.alloc_and_write(OpaqueThread { magic: MAGIC_THREAD });
    State::get(env).threads.insert(opaque, ThreadHostObject::new(current, DEFAULT_ATTR));
    opaque
}
''' + source[end:], encoding='utf-8', newline='\n')
    replace_once(root / 'src/environment.rs',
                 '                let state = self\n                    .cpu\n                    .run_or_step(&mut self.mem, self.remaining_ticks.as_mut());',
                 '                let thread_pointer = crate::libc::pthread::key::thread_pointer(self);\n'
                 '                self.cpu.set_thread_pointer(thread_pointer);\n'
                 '                if self.options.zero_stack_after_guest_to_host_call.is_some() {\n'
                 '                    self.cpu.set_fast_tsd_enabled(false);\n'
                 '                }\n'
                 '                self.cpu.sync_fast_tsd_symbols(self.dyld.host_function_symbols(),\n'
                 '                    crate::dyld::Dyld::SVC_LINKED_FUNCTIONS_BASE,\n'
                 '                    crate::dyld::Dyld::SVC_LAZY_LINK_RET_FLAG);\n'
                 '                let state = self\n                    .cpu\n                    .run_or_step(&mut self.mem, self.remaining_ticks.as_mut());')
    replace_once(root / 'src/dyld.rs',
                 '    /// Creates a guest function that will call a host function with the name',
                 '    pub(crate) fn host_function_symbols(&self) -> impl ExactSizeIterator<Item = &\'static str> + \'_ {\n'
                 '        self.linked_host_functions.iter().map(|(symbol, _)| *symbol)\n'
                 '    }\n\n'
                 '    /// Creates a guest function that will call a host function with the name')
