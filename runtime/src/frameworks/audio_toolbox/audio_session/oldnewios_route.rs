/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use crate::frameworks::foundation::{ns_array, ns_dictionary, ns_string};
use crate::objc::{id, release};
use crate::Environment;
use plist::Value;

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_audio_route_copy(length: *mut u32) -> *mut std::ffi::c_void;
    fn oldnewios_audio_route_free(bytes: *mut std::ffi::c_void);
}

pub(super) fn snapshot() -> Option<Value> {
    #[cfg(target_os = "ios")]
    unsafe {
        let mut length = 0;
        let bytes = oldnewios_audio_route_copy(&mut length);
        if bytes.is_null() { return None; }
        let result = Value::from_reader(std::io::Cursor::new(
            std::slice::from_raw_parts(bytes.cast::<u8>(), length as usize))).ok();
        oldnewios_audio_route_free(bytes);
        result
    }
    #[cfg(not(target_os = "ios"))]
    None
}

// The legacy GetProperty API returns a CF object with caller ownership. Build
// guest objects; never hand the ARM32 application a native ObjC pointer.
fn guest_object(env: &mut Environment, value: &Value) -> id {
    match value {
        Value::String(text) => ns_string::from_rust_string(env, text.clone()),
        Value::Array(values) => {
            let objects = values.iter().map(|v| guest_object(env, v)).collect();
            ns_array::from_vec(env, objects)
        }
        Value::Dictionary(values) => {
            let objects: Vec<_> = values.iter().map(|(key, value)| {
                (ns_string::from_rust_string(env, key.clone()), guest_object(env, value))
            }).collect();
            let object = ns_dictionary::dict_from_keys_and_objects(env, &objects);
            for (key, value) in objects { release(env, key); release(env, value); }
            object
        }
        _ => unreachable!("native route schema contains only strings, arrays and dictionaries"),
    }
}

pub(super) fn copy_route(env: &mut Environment, detailed: bool) -> Option<id> {
    let value = snapshot()?;
    if detailed { return Some(guest_object(env, &value)); }
    let outputs = value.as_dictionary()?.get("RouteDetailedDescription_Outputs")?.as_array()?;
    let types: Vec<_> = outputs.iter().filter_map(|port| port.as_dictionary()?
        .get("RouteDetailedDescription_PortType")?.as_string()).collect();
    // The string property predates multi-route audio. A route with several
    // outputs cannot be represented faithfully by a single legacy port type.
    if types.len() != 1 { return None; }
    Some(ns_string::from_rust_string(env, types[0].to_owned()))
}

pub const CONSTANTS: crate::dyld::ConstantExports = &[
    ("_kAudioSession_AudioRouteKey_Inputs", crate::dyld::HostConstant::NSString("RouteDetailedDescription_Inputs")),
    ("_kAudioSession_AudioRouteKey_Outputs", crate::dyld::HostConstant::NSString("RouteDetailedDescription_Outputs")),
    ("_kAudioSession_AudioRouteKey_Type", crate::dyld::HostConstant::NSString("RouteDetailedDescription_PortType")),
    ("_kAudioSessionOutputRoute_Headphones", crate::dyld::HostConstant::NSString("Headphones")),
];
