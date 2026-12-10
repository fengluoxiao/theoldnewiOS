/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared capture-device discovery and native permission lifecycle.
//! Session video, preview and photo transfer are separate, unfinished paths.
use super::*;
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::ConstVoidPtr,
    Environment,
};
use plist::Value;
use std::collections::HashMap;

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_camera_devices_copy(length: *mut u32) -> *mut std::ffi::c_void;
    fn oldnewios_camera_devices_free(bytes: *mut std::ffi::c_void);
    fn oldnewios_camera_authorization(kind: u32) -> i32;
    fn oldnewios_camera_request_authorization(kind: u32) -> u64;
    fn oldnewios_camera_poll_authorization(token: u64) -> i32;
    fn oldnewios_camera_forget_authorization(token: u64);
}
#[derive(Default)]
pub(super) struct State {
    devices: HashMap<String, id>,
    pending: Vec<Permission>,
}
struct Permission {
    token: u64,
    block: ConstVoidPtr,
}
impl Drop for Permission {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        if self.token != 0 {
            unsafe {
                oldnewios_camera_forget_authorization(self.token);
            }
        }
    }
}
pub(crate) fn snapshot() -> Option<Value> {
    #[cfg(target_os = "ios")]
    unsafe {
        let mut length = 0;
        let bytes = oldnewios_camera_devices_copy(&mut length);
        if bytes.is_null() {
            return None;
        }
        let result = Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(
            bytes.cast::<u8>(),
            length as usize,
        )))
        .ok();
        oldnewios_camera_devices_free(bytes);
        result
    }
    #[cfg(not(target_os = "ios"))]
    None
}
fn media_name(env: &mut Environment, media: id) -> Option<String> {
    (media != nil).then(|| ns_string::to_rust_string(env, media).into_owned())
}
fn object(env: &mut Environment, record: &plist::Dictionary) -> id {
    let identifier = record["identity"].as_string().unwrap().to_owned();
    if let Some(&device) = env
        .framework_state
        .avfoundation
        .av_capture
        .native_devices
        .devices
        .get(&identifier)
    {
        return device;
    }
    let cls = env.objc.get_known_class("AVCaptureDevice", &mut env.mem);
    let device: id = msg![env;cls new];
    let types: Vec<String> = record["types"]
        .as_array()
        .unwrap()
        .iter()
        .map(|v| v.as_string().unwrap().to_owned())
        .collect();
    let media = types
        .first()
        .map(|v| ns_string::from_rust_string(env, v.clone()))
        .unwrap_or(nil);
    let name = record
        .get("name")
        .and_then(Value::as_string)
        .map(|value| ns_string::from_rust_string(env, value.to_owned()))
        .unwrap_or(nil);
    let unique = record
        .get("id")
        .and_then(Value::as_string)
        .map(|value| ns_string::from_rust_string(env, value.to_owned()))
        .unwrap_or(nil);
    let host = env.objc.borrow_mut::<AVCaptureDeviceHostObject>(device);
    host.media_type = media;
    host.localized_name = name;
    host.unique_id = unique;
    host.position = record["position"].as_signed_integer().unwrap() as i32;
    host.native_media_types = types;
    host.native_flash = record["flash"].as_boolean().unwrap();
    host.native_torch = record["torch"].as_boolean().unwrap();
    env.framework_state
        .avfoundation
        .av_capture
        .native_devices
        .devices
        .insert(identifier, device);
    device
}
pub(super) fn devices(env: &mut Environment, media: Option<id>, default: bool) -> id {
    let filter = media.and_then(|media| media_name(env, media));
    let mut result = Vec::new();
    if let Some(value) = snapshot() {
        for record in value.as_array().unwrap() {
            let record = record.as_dictionary().unwrap();
            let key = if default { "defaults" } else { "types" };
            if let Some(filter) = &filter {
                if !record[key]
                    .as_array()
                    .unwrap()
                    .iter()
                    .any(|v| v.as_string() == Some(filter))
                {
                    continue;
                }
            }
            let device = object(env, record);
            if default {
                return device;
            }
            retain(env, device);
            result.push(device);
        }
    }
    if default {
        nil
    } else {
        let array = ns_array::from_vec(env, result);
        autorelease(env, array)
    }
}
pub(super) fn has_media_type(env: &mut Environment, device: id, media: id) -> bool {
    let Some(media) = media_name(env, media) else {
        return false;
    };
    env.objc
        .borrow::<AVCaptureDeviceHostObject>(device)
        .native_media_types
        .contains(&media)
}
fn kind(env: &mut Environment, media: id) -> Option<u32> {
    match media_name(env, media)?.as_str() {
        "vide" => Some(0),
        "soun" => Some(1),
        _ => None,
    }
}
pub(super) fn authorization(env: &mut Environment, media: id) -> i32 {
    let Some(kind) = kind(env, media) else {
        return -1;
    };
    #[cfg(target_os = "ios")]
    unsafe {
        return oldnewios_camera_authorization(kind);
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = kind;
        0
    }
}
pub(super) fn request(env: &mut Environment, media: id, handler: id) {
    if handler == nil {
        return;
    }
    let Some(kind) = kind(env, media) else {
        return;
    };
    #[cfg(target_os = "ios")]
    let token = unsafe { oldnewios_camera_request_authorization(kind) };
    #[cfg(not(target_os = "ios"))]
    let token = {
        let _ = kind;
        0
    };
    let block = crate::libc::blocks::copy(env, handler.cast_const().cast());
    env.framework_state
        .avfoundation
        .av_capture
        .native_devices
        .pending
        .push(Permission { token, block });
}
#[derive(Default)]
struct PermissionJob {
    block: ConstVoidPtr,
    granted: bool,
}
impl HostObject for PermissionJob {}
pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation _OldNewiOSCameraPermissionJob: NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<PermissionJob>::default(),&mut env.mem)}
    - (())execute:(id)_argument {
        let host=env.objc.borrow_mut::<PermissionJob>(this);
        let block=std::mem::take(&mut host.block);let granted=host.granted;
        if block.is_null(){return;}
        let invoke:u32=env.mem.read(block.cast::<u32>()+3);
        if invoke!=0 {
            let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,granted));
        }
        crate::libc::blocks::release_block(env,block);
    }
    - (())dealloc {
        let block=env.objc.borrow::<PermissionJob>(this).block;
        if !block.is_null(){crate::libc::blocks::release_block(env,block);}
        env.objc.dealloc_object(this,&mut env.mem);
    }
    @end
};
pub(crate) fn pump(env: &mut Environment) {
    let pending = std::mem::take(
        &mut env
            .framework_state
            .avfoundation
            .av_capture
            .native_devices
            .pending,
    );
    for mut request in pending {
        #[cfg(target_os = "ios")]
        let status = if request.token == 0 {
            0
        } else {
            unsafe { oldnewios_camera_poll_authorization(request.token) }
        };
        #[cfg(not(target_os = "ios"))]
        let status = 0;
        if status == -1 {
            env.framework_state
                .avfoundation
                .av_capture
                .native_devices
                .pending
                .push(request);
            continue;
        }
        let job: id = msg_class![env;_OldNewiOSCameraPermissionJob new];
        let host = env.objc.borrow_mut::<PermissionJob>(job);
        host.block = std::mem::take(&mut request.block);
        host.granted = status == 1;
        let selector = env
            .objc
            .register_host_selector("execute:".into(), &mut env.mem);
        let operation: id = msg_class![env;NSInvocationOperation alloc];
        let operation: id = msg![env;operation initWithTarget:job selector:selector object:nil];
        let queue: id = msg_class![env;NSOperationQueue new];
        () = msg![env;queue addOperation:operation];
        release(env, queue);
        release(env, operation);
        release(env, job);
    }
}
