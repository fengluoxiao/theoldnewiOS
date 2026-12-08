"""Implement the shared AudioQueue timeline APIs instead of success-only stubs."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/audio_toolbox/audio_queue.rs'
    replace_once(path, 'use std::collections::{HashMap, VecDeque};',
                 'use std::collections::{HashMap, VecDeque};\nmod oldnewios_timeline;\n'
                 'pub(crate) use oldnewios_timeline::{AudioQueueCreateTimeline, AudioQueueGetCurrentTime, AudioQueueDisposeTimeline, AudioQueueTimelineRef};')
    replace_once(path, '    audio_queues: HashMap<AudioQueueRef, AudioQueueHostObject>,',
                 '    audio_queues: HashMap<AudioQueueRef, AudioQueueHostObject>,\n'
                 '    timelines: HashMap<oldnewios_timeline::AudioQueueTimelineRef, oldnewios_timeline::Timeline>,')
    replace_once(path, 'struct AudioQueueHostObject {',
                 'struct AudioQueueHostObject {\n    clock: oldnewios_timeline::QueueClock,')
    source = path.read_text(encoding='utf-8')
    before = '    let host_object = AudioQueueHostObject {\n        format,'
    assert source.count(before) == 2
    source = source.replace(before, '    let host_object = AudioQueueHostObject {\n        clock: Default::default(),\n        format,')
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '''        unsafe { context.SourceQueueBuffers(al_source, 1, &next_al_buffer) };
        assert!(unsafe { context.GetError() } == 0);''',
                 '''        unsafe { context.SourceQueueBuffers(al_source, 1, &next_al_buffer) };
        assert!(unsafe { context.GetError() } == 0);
        host_object.clock.enqueue(oldnewios_timeline::buffer_frames(&context, next_al_buffer));''')
    replace_once(path, '''        if let Some(buffer_ref) = host_object.buffer_queue.pop_front() {
            buffers_to_reuse.push(buffer_ref);''',
                 '''        if let Some(buffer_ref) = host_object.buffer_queue.pop_front() {
            host_object.clock.complete();
            buffers_to_reuse.push(buffer_ref);''')
    replace_once(path, '    host_object.buffer_queue.clear();',
                 '    host_object.buffer_queue.clear();\n    host_object.clock.reset();')
    replace_once(path, '    host_object.input_frames_consumed = 0;',
                 '    host_object.input_frames_consumed = 0;\n    host_object.clock.reset();')
    replace_once(path, '''    _in_immediate: bool,
) -> OSStatus {
    return_if_null!(in_aq);''',
                 '''    _in_immediate: bool,
) -> OSStatus {
    return_if_null!(in_aq);
    oldnewios_timeline::dispose_queue(env, in_aq);''')
    replace_once(path, 'pub const FUNCTIONS: FunctionExports = &[',
                 'pub const FUNCTIONS: FunctionExports = &[\n'
                 '    export_c_func!(AudioQueueCreateTimeline(_, _)),\n'
                 '    export_c_func!(AudioQueueGetCurrentTime(_, _, _, _)),\n'
                 '    export_c_func!(AudioQueueDisposeTimeline(_, _)),')
