/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared Celestial compatibility using modern public audio services.
//! No private host API or system-application entitlement is impersonated.
use crate::dyld::{ConstantExports, HostConstant, HostDylib};
use crate::frameworks::foundation::ns_string;
use crate::{
    mem::MutPtr,
    objc::{id, msg, msg_class, nil, objc_classes, ClassExports},
    Environment,
};
use plist::Value;

#[derive(Default)]
pub struct State {
    controller: Option<id>,
}

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_audio_system_copy(length: *mut u32) -> *mut std::ffi::c_void;
    fn oldnewios_audio_system_free(bytes: *mut std::ffi::c_void);
    fn oldnewios_audio_system_events() -> u32;
    fn oldnewios_audio_system_set_volume(value:f32)->i32;
    fn oldnewios_audio_system_prepare_volume();
}
pub(crate) fn prepare_volume(env:&mut Environment) {
    let _:id=msg_class![env;AVSystemController sharedAVSystemController];
    #[cfg(target_os="ios")]
    {
        if env.window.is_some(){env.on_parent_stack_in_coroutine(|_,_|unsafe{oldnewios_audio_system_prepare_volume()});}
        else{unsafe{oldnewios_audio_system_prepare_volume()};}
    }
}
pub(crate) fn set_output_volume(env:&mut Environment,value:f32)->bool {
    if !value.is_finite() || !(0.0..=1.0).contains(&value){return false;}
    #[cfg(target_os="ios")]
    {
        if env.window.is_some(){return env.on_parent_stack_in_coroutine(move|_,_|unsafe{oldnewios_audio_system_set_volume(value)!=0});}
        unsafe{oldnewios_audio_system_set_volume(value)!=0}
    }
    #[cfg(not(target_os="ios"))]
    {let _=env;false}
}
pub(crate) fn snapshot() -> Option<Value> {
    #[cfg(target_os = "ios")]
    unsafe {
        let mut length = 0;
        let bytes = oldnewios_audio_system_copy(&mut length);
        if bytes.is_null() {
            return None;
        }
        let value = Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(
            bytes.cast::<u8>(),
            length as usize,
        )))
        .ok();
        oldnewios_audio_system_free(bytes);
        value
    }
    #[cfg(not(target_os = "ios"))]
    None
}
pub(crate) fn output_volume() -> Option<f32> {
    snapshot()?
        .as_dictionary()?
        .get("volume")?
        .as_real()
        .map(|value| value as f32)
}
fn active_category(native: &str) -> Option<&'static str> {
    match native {
        "AVAudioSessionCategoryPlayback" => Some("Audio/Video"),
        "AVAudioSessionCategoryAmbient" | "AVAudioSessionCategorySoloAmbient" => {
            Some("Audio/Video")
        }
        "AVAudioSessionCategoryRecord" => Some("Record"),
        "AVAudioSessionCategoryPlayAndRecord" => Some("PlayAndRecord"),
        _ => None,
    }
}
fn volume(env: &mut Environment, out: MutPtr<f32>, name: MutPtr<id>) -> bool {
    let Some(value) = snapshot() else {
        return false;
    };
    let Some(dict) = value.as_dictionary() else {
        return false;
    };
    let Some(level) = dict.get("volume").and_then(Value::as_real) else {
        return false;
    };
    let category = dict
        .get("category")
        .and_then(Value::as_string)
        .and_then(active_category);
    if !name.is_null() && category.is_none() {
        return false;
    }
    if !out.is_null() {
        env.mem.write(out, level as f32);
    }
    if !name.is_null() {
        let text = ns_string::get_static_str(env, category.unwrap());
        env.mem.write(name, text);
    }
    true
}
fn unsupported(env: &mut Environment, error: MutPtr<id>) -> bool {
    if !error.is_null() {
        let domain = ns_string::get_static_str(env, "NSOSStatusErrorDomain");
        // kAudio_UnimplementedError; return a real failure rather than a
        // successful privilege claim or a simulated global-volume change.
        let value: id = msg_class![env; NSError errorWithDomain:domain code:(-4i32) userInfo:nil];
        env.mem.write(error, value);
    }
    false
}
pub const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation AVSystemController: NSObject
    + (id)sharedAVSystemController {
        if let Some(controller) = env.framework_state.celestial.controller { return controller; }
        let controller: id = msg![env; this new];
        env.framework_state.celestial.controller = Some(controller);
        // Start observing on demand. Never call guest selectors on a native
        // audio thread; the guest main run loop drains scalar event flags.
        let _ = snapshot();
        controller
    }
    - (bool)getActiveCategoryVolume:(MutPtr<f32>)out andName:(MutPtr<id>)name {
        volume(env, out, name)
    }
    - (bool)getActiveCategoryVolume:(MutPtr<f32>)out andName:(MutPtr<id>)name fallbackCategory:(id)_fallback {
        volume(env, out, name)
    }
    - (bool)getVolume:(MutPtr<f32>)out forCategory:(id)category {
        // Public iOS exposes the active media volume only, not the ringer,
        // alarm or inactive category volumes.
        if category == nil { return false; }
        if ns_string::to_rust_string(env, category) != "Audio/Video" { return false; }
        let Some(value) = snapshot() else { return false; };
        let Some(dict) = value.as_dictionary() else { return false; };
        if dict.get("category").and_then(Value::as_string).and_then(active_category) != Some("Audio/Video") {
            return false;
        }
        volume(env, out, MutPtr::null())
    }
    - (id)volumeCategoryForAudioCategory:(id)category {
        if category == nil { return nil; }
        let name = ns_string::to_rust_string(env, category).into_owned();
        active_category(&name).map(|name| ns_string::get_static_str(env, name)).unwrap_or(nil)
    }
    - (id)attributeForKey:(id)_key {
        // No guessed values for privileged Celestial attributes.
        nil
    }
    - (bool)setAttribute:(id)_value forKey:(id)_key error:(MutPtr<id>)error {
        unsupported(env, error)
    }
    - (bool)setVolumeTo:(f32)_value forCategory:(id)_category { false }
    - (bool)setActiveCategoryVolumeTo:(f32)value { set_output_volume(env,value) }
    - (bool)changeActiveCategoryVolumeBy:(f32)_delta { false }
    - (bool)changeVolumeBy:(f32)_delta forCategory:(id)_category { false }
    - (bool)toggleActiveCategoryMuted { false }
    - (bool)getActiveCategoryMuted:(MutPtr<bool>)_out {
        // outputVolume==0 does not establish mute-switch state.
        false
    }
    @end
};

// Only declarations used here, with the canonical legacy NSString spellings.
// Additional private frameworks get separate providers, not library aliases.
pub const CONSTANTS: ConstantExports = &[
    (
        "_AVController_ServerConnectionDiedNotification",
        HostConstant::NSString("AVController_ServerConnectionDiedNotification"),
    ),
    (
        "_AVSystemController_IAmTheiPodAppAttribute",
        HostConstant::NSString("AVSystemController_IAmTheiPodAppAttribute"),
    ),
    (
        "_AVSystemController_SystemVolumeDidChangeNotification",
        HostConstant::NSString("AVSystemController_SystemVolumeDidChangeNotification"),
    ),
];
pub const DYLIB: HostDylib = HostDylib {
    path: "/System/Library/PrivateFrameworks/Celestial.framework/Celestial",
    aliases: &[],
    class_exports: &[CLASSES],
    constant_exports: &[CONSTANTS],
    function_exports: &[],
};

pub fn pump(env: &mut Environment) {
    // Avoid native queries, observers and allocations for clients that do not
    // use this service, and preserve events until there is a consumer.
    if env.framework_state.celestial.controller.is_none() {
        return;
    }
    #[cfg(target_os = "ios")]
    let events = unsafe { oldnewios_audio_system_events() };
    #[cfg(not(target_os = "ios"))]
    let events = 0u32;
    if events == 0 {
        return;
    }
    if events & 1 != 0 {
        if let Some(value)=output_volume(){super::media_player::native_media::volume::system_changed(env,value);}
    }
    let center: id = msg_class![env; NSNotificationCenter defaultCenter];
    // AVSystemController notifications are process-wide (object:nil).
    for (bit, name) in [
        (1, "AVSystemController_SystemVolumeDidChangeNotification"),
        (4, "AVController_ServerConnectionDiedNotification"),
    ] {
        if events & bit != 0 {
            let name = ns_string::get_static_str(env, name);
            let info = if bit == 1 {
                if let Some(value) = snapshot() {
                    let dict = value.as_dictionary().unwrap();
                    let level = dict["volume"].as_real().unwrap() as f32;
                    let level: id = msg_class![env; NSNumber numberWithFloat:level];
                    let key = ns_string::get_static_str(
                        env,
                        "AVSystemController_AudioVolumeNotificationParameter",
                    );
                    msg_class![env; NSDictionary dictionaryWithObject:level forKey:key]
                } else {
                    nil
                }
            } else {
                nil
            };
            () = msg![env; center postNotificationName:name object:nil userInfo:info];
        }
    }
}
