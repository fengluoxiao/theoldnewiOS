"""Keep GCD's public ObjC objects separate from internal scheduling keys."""
import re
from check_callback_contracts import balanced_end, mask_noncode
from patch_original_runloop import replace_function


def apply(root, replace_once):
    path=root/'src/libc/dispatch.rs';source=path.read_text(encoding='utf-8')
    source=source.replace('    semaphores: HashMap<u32, oldnewios_semaphore::Semaphore>,',
        '    semaphores: HashMap<u32, oldnewios_semaphore::Semaphore>,\n'
        '    objects: oldnewios_objects::Objects,\n    after: oldnewios_after::State,')
    source=source.replace('named_queues: HashMap<String, u32>', 'named_queues: HashMap<u32, String>')
    source=source.replace('st.named_queues.insert(label_str, handle);','st.named_queues.insert(handle, label_str);')
    replacements={
        'dispatch_get_main_queue':'''fn dispatch_get_main_queue(env:&mut Environment)->dispatch_queue_t {
    oldnewios_objects::queue_face(env,MutVoidPtr::from_bits(MAIN_QUEUE_PTR))
}''',
        'dispatch_get_global_queue':'''fn dispatch_get_global_queue(env:&mut Environment,_identifier:i32,_flags:u32)->dispatch_queue_t {
    oldnewios_objects::queue_face(env,MutVoidPtr::from_bits(GLOBAL_QUEUE_PTR))
}''',
        'dispatch_queue_get_label':'''fn dispatch_queue_get_label(env:&mut Environment,queue:dispatch_queue_t)->ConstVoidPtr {
    oldnewios_objects::label(env,queue)
}''',
        'dispatch_queue_attr_make_with_qos_class':'''fn dispatch_queue_attr_make_with_qos_class(env:&mut Environment,
    attr:dispatch_queue_t,qos:u32,_relative_priority:i32)->dispatch_queue_t {
    oldnewios_objects::qos_attribute(env,attr,qos)
}''',
        'dispatch_queue_retain':'''fn dispatch_queue_retain(env:&mut Environment,queue:dispatch_queue_t)->dispatch_queue_t {
    oldnewios_objects::retain_dispatch(env,queue);queue
}''',
        'dispatch_queue_release':'''fn dispatch_queue_release(env:&mut Environment,queue:dispatch_queue_t) {
    oldnewios_objects::release_dispatch(env,queue);
}''',
        'dispatch_retain':'''fn dispatch_retain(env:&mut Environment,object:MutVoidPtr) {
    oldnewios_objects::retain_dispatch(env,object);
}''',
        'dispatch_release':'''fn dispatch_release(env:&mut Environment,object:MutVoidPtr) {
    oldnewios_objects::release_dispatch(env,object);
}''',
        'dispatch_after':'''fn dispatch_after(env:&mut Environment,when:u64,queue:dispatch_queue_t,block:dispatch_block_t) {
    oldnewios_after::block(env,when,queue,block);
}''',
        'dispatch_after_f':'''fn dispatch_after_f(env:&mut Environment,when:u64,queue:dispatch_queue_t,
    context:MutVoidPtr,work:GuestFunction) {
    oldnewios_after::function(env,when,queue,context,work);
}''',
        'dispatch_sync':'''fn dispatch_sync(env:&mut Environment,queue:dispatch_queue_t,block:dispatch_block_t) {
    oldnewios_main::block_on(env,queue,block,true);
}''',
        'dispatch_sync_f':'''fn dispatch_sync_f(env:&mut Environment,queue:dispatch_queue_t,context:MutVoidPtr,work:GuestFunction) {
    oldnewios_main::function_on(env,queue,context,work,true);
}''',
        'dispatch_get_specific':'''fn dispatch_get_specific(env:&mut Environment,key:ConstVoidPtr)->MutVoidPtr {
    let queue=dispatch_get_current_queue(env);
    oldnewios_objects::specific(env,queue,key)
}''',
        'dispatch_set_target_queue':'''fn dispatch_set_target_queue(env:&mut Environment,object:MutVoidPtr,queue:dispatch_queue_t) {
    oldnewios_objects::set_target(env,object,queue);
}''',
        'dispatch_set_context':'''fn dispatch_set_context(env:&mut Environment,object:MutVoidPtr,context:MutVoidPtr) {
    oldnewios_objects::set_context(env,object,context);
}''',
        'dispatch_get_context':'''fn dispatch_get_context(env:&mut Environment,object:MutVoidPtr)->MutVoidPtr {
    oldnewios_objects::context(env,object)
}''',
        'dispatch_set_finalizer_f':'''fn dispatch_set_finalizer_f(env:&mut Environment,object:MutVoidPtr,finalizer:GuestFunction) {
    oldnewios_objects::set_finalizer(env,object,finalizer);
}''',
        'dispatch_queue_set_specific':'''fn dispatch_queue_set_specific(env:&mut Environment,queue:dispatch_queue_t,
    key:ConstVoidPtr,context:MutVoidPtr,destructor:GuestFunction) {
    oldnewios_objects::set_specific(env,queue,key,context,destructor);
}''',
    }
    for name,replacement in replacements.items():source=replace_function(source,name,replacement)
    # Existing private keys remain stable. Public functions materialize a
    # valid ObjC facade exactly once and normalize queue arguments at entry.
    source=source.replace('    if attr != 0 { st.concurrent_queues.insert(handle); }',
        '    if concurrent { st.concurrent_queues.insert(handle); }')
    source=source.replace('    let st = get_state(env);\n    st.next_queue_handle += 2;',
        '    let concurrent=oldnewios_objects::concurrent_attribute(env,attr);\n    let st = get_state(env);\n    st.next_queue_handle += 2;')
    source=source.replace('    MutVoidPtr::from_bits(handle)\n}',
        '    oldnewios_objects::created_queue(env,MutVoidPtr::from_bits(handle))\n}')
    start=source.index('fn dispatch_get_current_queue(');opening=source.index('{',start)
    end=balanced_end(mask_noncode(source),opening)
    part=source[start:end];assert part.count('MutVoidPtr::from_bits(current)')==1
    part=part.replace('MutVoidPtr::from_bits(current)','oldnewios_objects::queue_face(env,MutVoidPtr::from_bits(current))')
    source=source[:start]+part+source[end:]
    starts=list(re.finditer(r'\bfn\s+(dispatch_\w+)\s*\(',source))
    for match in reversed(starts):
        if match[1]in {'dispatch_queue_retain','dispatch_queue_release'}:continue
        opening=source.index('{',match.start());signature=source[match.start():opening]
        names=re.findall(r'\b(\w+)\s*:\s*dispatch_queue_t\b',signature)
        names=[name for name in names if name!='attr']
        if not names:continue
        signature=signature.replace('_env: &mut Environment','env: &mut Environment').replace('_env:&mut Environment','env:&mut Environment')
        prefix=''.join('\n    let '+name+'=oldnewios_objects::queue_key(env,'+name+');'for name in names)
        source=source[:match.start()]+signature+'{'+prefix+source[opening+1:]
    # Resolving these C globals must produce the same object address as the
    # public getter, including binaries using & _dispatch_main_q directly.
    source=source.replace('MutVoidPtr::from_bits(MAIN_QUEUE_PTR).cast_const()',
        'oldnewios_objects::queue_face(env,MutVoidPtr::from_bits(MAIN_QUEUE_PTR)).cast_const()')
    source=source.replace('HostConstant::Custom(|_| -> ConstVoidPtr {','HostConstant::Custom(|env| -> ConstVoidPtr {')
    source=source.replace('HostConstant::Custom(|_env| -> ConstVoidPtr {','HostConstant::Custom(|env| -> ConstVoidPtr {')
    source=source.replace('        p.cast_const()\n    }),',
        '        oldnewios_objects::queue_face(env,p).cast_const()\n    }),')
    source+='\npub(crate) mod oldnewios_objects;\npub(crate) mod oldnewios_after;\n'
    path.write_text(source,encoding='utf-8',newline='\n')
    path=root/'src/libc/dispatch/oldnewios_semaphore.rs'
    replace_once(path,'    sem\n}', '    super::oldnewios_objects::semaphore_face(env,sem)\n}')
    source=path.read_text(encoding='utf-8')
    for name in ['dispatch_semaphore_wait','dispatch_semaphore_signal']:
        start=source.index('fn '+name+'(');opening=source.index('{',start)
        source=source[:opening+1]+'\n    let sem=super::oldnewios_objects::semaphore_key(env,sem);'+source[opening+1:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'src/libc.rs',
        'class_exports: &[blocks::CLASSES, dispatch::oldnewios_main::CLASSES],',
        'class_exports: &[blocks::CLASSES, dispatch::oldnewios_main::CLASSES, dispatch::oldnewios_objects::CLASSES],')
    replace_once(root/'src/libc.rs','        dispatch::CONSTANTS,',
        '        dispatch::CONSTANTS,\n        dispatch::oldnewios_objects::CONSTANTS,')
    replace_once(root/'src/libc.rs','        "/usr/lib/libSystem.dylib",',
        '        "/usr/lib/libSystem.dylib",\n        "/usr/lib/system/libdispatch.dylib",\n        "/usr/lib/libdispatch.dylib",')
    replace_once(root/'src/frameworks.rs','pub(crate) mod graphics_services;',
        'pub(crate) mod graphics_services;\npub(crate) mod front_board_services;')
    replace_once(root/'src/dyld/dylib_list.rs','    &frameworks::graphics_services::BACKBOARD,',
        '    &frameworks::graphics_services::BACKBOARD,\n    &frameworks::front_board_services::DYLIB,')
