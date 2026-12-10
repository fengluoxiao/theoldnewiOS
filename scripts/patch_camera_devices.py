"""Bridge capture discovery and permissions to real native AVFoundation."""


def apply(root, replace_once):
    replace_once(root / 'build.rs',
        'for name in ["motion", "microphone", "audio_route", "audio_system", "widgets"] {',
        'for name in ["motion", "microphone", "audio_route", "audio_system", "widgets", "camera_devices"] {')
    path=root/'src/frameworks/avfoundation/av_capture.rs'
    replace_once(path,'use crate::dyld::{ConstantExports, HostConstant};',
        'pub(crate) mod native_devices;\nuse crate::dyld::{ConstantExports, HostConstant};')
    replace_once(path,'    pub running_sessions: Vec<id>,',
        '    native_devices: native_devices::State,\n    pub running_sessions: Vec<id>,')
    replace_once(path,'    position: i32,',
        '    native_media_types: Vec<String>,\n    native_flash: bool,\n    native_torch: bool,\n    position: i32,')
    replace_once(path,'+ (id)defaultDeviceWithMediaType:(id)media_type {',
        '+ (id)defaultDeviceWithMediaType:(id)media_type {\n    if cfg!(target_os="ios") {\n        if media_type==nil {return nil;}\n        return native_devices::devices(env,Some(media_type),true);\n    }')
    replace_once(path,'+ (id)devicesWithMediaType:(id)media_type {',
        '+ (id)devicesWithMediaType:(id)media_type {\n    if cfg!(target_os="ios") {\n        if media_type==nil {return msg_class![env;NSArray array];}\n        return native_devices::devices(env,Some(media_type),false);\n    }')
    replace_once(path,'+ (id)devices {',
        '+ (id)devices {\n    if cfg!(target_os="ios") {return native_devices::devices(env,None,false);}')
    replace_once(path,'- (bool)hasMediaType:(id)mt {',
        '- (bool)hasMediaType:(id)mt {\n    if cfg!(target_os="ios") {return native_devices::has_media_type(env,this,mt);}')
    replace_once(path,'- (bool)hasFlash { false }',
        '- (bool)hasFlash { env.objc.borrow::<AVCaptureDeviceHostObject>(this).native_flash }')
    replace_once(path,'- (bool)hasTorch { false }',
        '- (bool)hasTorch { env.objc.borrow::<AVCaptureDeviceHostObject>(this).native_torch }')
    replace_once(path,'- (id)mediaType {','''+ (i32)authorizationStatusForMediaType:(id)media {
    native_devices::authorization(env,media)
}
+ (())requestAccessForMediaType:(id)media completionHandler:(id)handler {
    native_devices::request(env,media,handler)
}
- (id)mediaType {''')
    replace_once(root/'src/frameworks/avfoundation.rs','    class_exports: &[',
        '    class_exports: &[av_capture::native_devices::CLASSES, ')
    replace_once(root/'src/frameworks/media_player.rs','    super::celestial::pump(env);',
        '    super::celestial::pump(env);\n    super::avfoundation::av_capture::native_devices::pump(env);')
