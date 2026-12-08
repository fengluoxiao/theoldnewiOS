"""Feed live iOS microphone buffers into guest AudioQueue input callbacks."""


def apply(root, replace_once):
    build=root/'build.rs'
    replace_once(build,'for name in ["motion"] {','for name in ["motion", "microphone"] {')
    replace_once(build,'for framework in ["Foundation", "CoreMotion"] {',
                 'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox"] {')
    path=root/'src/frameworks/audio_toolbox/audio_queue.rs'
    replace_once(path,'use crate::Environment;', 'use crate::Environment;\nmod native_input;')
    replace_once(path,'    capture_device: Option<sdl2_sys::SDL_AudioDeviceID>,',
                 '    capture_device: Option<sdl2_sys::SDL_AudioDeviceID>,\n    native_capture: Option<native_input::Capture>,')
    source=path.read_text(encoding='utf-8')
    before='        capture_device: None,';assert source.count(before)==2
    source=source.replace(before,before+'\n        native_capture: None,')
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path,'    let mut available_frames: u64 = match capture_device {', '''    if let Some(capture) = &host_object.native_capture {
        let error=capture.error();
        if error != 0 {
            log!("Native microphone input failed: {}",error);
            host_object.is_running=AudioQueueIsRunning::Stopped;
            notify_aq_is_running(env,in_aq);
            return;
        }
    }
    let mut available_frames: u64 = if cfg!(target_os="ios") {
        host_object.native_capture.as_ref().map_or(0,|capture|u64::from(capture.available()/bytes_per_frame))
    } else { match capture_device {''')
    replace_once(path,'''            total.saturating_sub(consumed)
        }
    };''', '''            total.saturating_sub(consumed)
        }
    }};''')
    replace_once(path,'''        if let Some(device) = capture_device {
            let mut samples = vec![0u8; byte_size as usize];''', '''        if let Some(capture) = &host_object.native_capture {
            let bytes=env.mem.bytes_at_mut(buffer.audio_data.cast(),byte_size);
            let got=capture.read(bytes);
            if got<byte_size as usize { break; }
        } else if let Some(device) = capture_device {
            let mut samples = vec![0u8; byte_size as usize];''')
    replace_once(path,'    if host_object.capture_device.is_none() && input_format_is_supported(&host_object.format) {', '''    if cfg!(target_os="ios") {
        if host_object.native_capture.is_none() {
            match native_input::Capture::new(&host_object.format) {
                Ok(capture)=>host_object.native_capture=Some(capture),
                Err(error)=>return error,
            }
        }
        let status=host_object.native_capture.as_ref().unwrap().start();
        if status!=0 {return status;}
        host_object.is_running=AudioQueueIsRunning::Running;
        host_object.input_start_time=Some(std::time::Instant::now());
        host_object.input_frames_consumed=0;
        notify_aq_is_running(env,in_aq);
        return 0;
    }
    if host_object.capture_device.is_none() && input_format_is_supported(&host_object.format) {''')
    replace_once(path,'''    host_object.is_running = AudioQueueIsRunning::Stopped;

    if let Some(device) = host_object.capture_device {''', '''    host_object.is_running = AudioQueueIsRunning::Stopped;
    if let Some(capture)=&host_object.native_capture {capture.pause();}

    if let Some(device) = host_object.capture_device {''')
    replace_once(path,'''        if host_object.is_input {
            if let Some(device) = host_object.capture_device {''', '''        if host_object.is_input {
            if let Some(capture)=&host_object.native_capture {capture.pause();}
            if let Some(device) = host_object.capture_device {''')
    # Dispose now, before clearing guest buffers. The native callback never
    # references guest memory; AudioQueueDispose waits for it to finish.
    replace_once(path,'    if let Some(device) = host_object.capture_device.take() {',
                 '    drop(host_object.native_capture.take());\n    if let Some(device) = host_object.capture_device.take() {')
    replace_once(path,'    format.format_id == kAudioFormatLinearPCM\n', '''    if cfg!(target_os="ios") {
        let rate=format.sample_rate;
        let channels=format.channels_per_frame;
        let frame_bytes=format.bytes_per_frame;
        return format.format_id==kAudioFormatLinearPCM && format.frames_per_packet==1
            && rate.is_finite() && (1000.0..=192000.0).contains(&rate)
            && (1..=2).contains(&channels) && (1..=32).contains(&frame_bytes);
    }
    format.format_id == kAudioFormatLinearPCM
''')
