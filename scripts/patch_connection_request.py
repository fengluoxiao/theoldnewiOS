"""Preserve request snapshots and execute callbacks on their delegate queue."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_url_connection.rs'
    if 'OLDNEWIOS_NATIVE_URL_CONNECTION' in path.read_text(encoding='utf-8'):
        return  # The native overlay owns the complete connection lifecycle.
    replace_once(path, '    delegate: id,', '    delegate: id,\n    original_request: id,\n    delegate_queue: id,')
    replace_once(path, '        delegate: nil,', '        delegate: nil,\n        original_request: nil,\n        delegate_queue: nil,')
    before = '    retain(env, delegate);\n    {'
    after = '''    let original_request: id = msg![env; request copy];
    let old = env.objc.borrow::<NSURLConnectionHostObject>(this);
    let (old_request, old_delegate) = (old.original_request, old.delegate);
    release(env, old_request);
    release(env, old_delegate);
    retain(env, delegate);
    env.objc.borrow_mut::<NSURLConnectionHostObject>(this).original_request = original_request;
    {'''
    replace_once(path, before, after)
    replace_once(path, '// MARK: - Instance methods', '''// MARK: - Instance methods

- (id)originalRequest {
    env.objc.borrow::<NSURLConnectionHostObject>(this).original_request
}

- (id)delegateQueue {
    env.objc.borrow::<NSURLConnectionHostObject>(this).delegate_queue
}

- (())setDelegateQueue:(id)queue {
    retain(env, queue);
    let old = env.objc.borrow::<NSURLConnectionHostObject>(this).delegate_queue;
    env.objc.borrow_mut::<NSURLConnectionHostObject>(this).delegate_queue = queue;
    release(env, old);
}
''')
    replace_once(path, '    release(env, delegate);\n    env.objc.dealloc_object(this, &mut env.mem);',
                 '    release(env, delegate);\n    let host = env.objc.borrow::<NSURLConnectionHostObject>(this);\n    let (request, queue) = (host.original_request, host.delegate_queue);\n    release(env, request);\n    release(env, queue);\n    env.objc.dealloc_object(this, &mut env.mem);')
    source = path.read_text(encoding='utf-8')
    start = source.index('    if handler.is_null() {', source.index('+ (())sendAsynchronousRequest:'))
    end = source.index('\n}\n\n// MARK: - Asynchronous API', start)
    source = source[:start] + '''    if handler.is_null() { return; }
    // Copy before returning: the caller may pass a stack block and hold locks
    // that the completion handler also takes. Never invoke it inline.
    let block = crate::libc::blocks::copy(env, handler.cast_const());
    let target_class = env.objc.get_known_class("_OldNewiOSURLCompletion", &mut env.mem);
    let target = env.objc.alloc_object(target_class,
        Box::new(CompletionHostObject { block }), &mut env.mem);
    let selector = env.objc.register_host_selector("deliver:".into(), &mut env.mem);
    let operation: id = msg_class![env; NSInvocationOperation alloc];
    let operation: id = msg![env; operation initWithTarget:target selector:selector object:nil];
    let destination = if queue != nil { queue } else { msg_class![env; NSOperationQueue new] };
    () = msg![env; destination addOperation:operation];
    if queue == nil { release(env, destination); }
    release(env, operation);
    release(env, target);
    let _ = request;
''' + source[end:]
    source = source.replace('pub const CLASSES: ClassExports = objc_classes! {', '''#[derive(Default)]
struct CompletionHostObject { block: crate::mem::ConstVoidPtr }
impl HostObject for CompletionHostObject {}

pub const CLASSES: ClassExports = objc_classes! {''', 1)
    source = source.replace('@implementation NSURLConnection: NSObject', '''@implementation _OldNewiOSURLCompletion: NSObject
- (())deliver:(id)_argument {
    use crate::abi::CallFromHost;
    let block = env.objc.borrow::<CompletionHostObject>(this).block;
    let address: u32 = env.mem.read(block.cast::<u32>() + 3);
    if address == 0 { return; }
    let function = crate::abi::GuestFunction::from_addr_with_thumb_bit(address);
    let (data, error) = if fake_network_success_enabled() {
        (msg_class![env; NSData data], nil)
    } else { (nil, make_network_error(env)) };
    let _: () = function.call_from_host(env, (block, nil, data, error));
}
- (())dealloc {
    let block = env.objc.borrow::<CompletionHostObject>(this).block;
    crate::libc::blocks::release_block(env, block);
    env.objc.dealloc_object(this, &mut env.mem);
}
@end

@implementation NSURLConnection: NSObject''', 1)
    before = '() = msg![env; this performSelector:sel withObject:nil afterDelay:0.0_f64];'
    if source.count(before) != 4:
        raise RuntimeError('Connection callback scheduling layout changed')
    source = source.replace(before, 'schedule_delivery(env, this, sel);')
    source += '''
fn schedule_delivery(env: &mut crate::Environment, connection: id, selector: crate::objc::SEL) {
    let queue = env.objc.borrow::<NSURLConnectionHostObject>(connection).delegate_queue;
    if queue == nil {
        () = msg![env; connection performSelector:selector withObject:nil afterDelay:0.0_f64];
    } else {
        let operation: id = msg_class![env; NSInvocationOperation alloc];
        let operation: id = msg![env; operation initWithTarget:connection selector:selector object:nil];
        () = msg![env; queue addOperation:operation];
        release(env, operation);
    }
}
'''
    path.write_text(source, encoding='utf-8', newline='\n')
