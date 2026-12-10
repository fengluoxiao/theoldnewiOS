/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared native camera UI. Encoded images are copied only after a photograph;
//! live preview and camera controls are rendered by native UIKit/AVFoundation.
use super::*;
use crate::frameworks::{core_graphics::cg_image, foundation::ns_string};
use plist::Value;
use std::collections::HashMap;

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_camera_picker_capability(query: i32, device: i32) -> i32;
    fn oldnewios_camera_picker_open(device: i32, flash: i32, editing: i32, controls: i32) -> u64;
    fn oldnewios_camera_picker_close(token: u64);
    fn oldnewios_camera_picker_command(token: u64, command: i32, value: i32);
    fn oldnewios_camera_picker_poll(token: u64, length: *mut u32) -> *mut std::ffi::c_void;
    fn oldnewios_camera_picker_free(bytes: *mut std::ffi::c_void);
}
#[derive(Default)]
pub(crate) struct State {
    active: HashMap<id, Handle>,
}
struct Handle(u64);
impl Drop for Handle {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        unsafe {
            oldnewios_camera_picker_close(self.0);
        }
    }
}
pub(super) fn capability(query: i32, device: i32) -> bool {
    #[cfg(target_os = "ios")]
    unsafe {
        oldnewios_camera_picker_capability(query, device) != 0
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (query, device);
        false
    }
}
pub(super) fn source_available(source: i32) -> bool {
    source == UIImagePickerControllerSourceTypeCamera && capability(0, 0)
}
pub(super) fn media_types(env: &mut Environment, source: i32) -> id {
    if source_available(source) {
        let image = ns_string::get_static_str(env, "public.image");
        msg_class![env; NSArray arrayWithObject:image]
    } else {
        msg_class![env; NSArray array]
    }
}
pub(super) fn modes(env: &mut Environment, device: i32) -> id {
    if capability(3, device) {
        let photo: id = msg_class![env; NSNumber numberWithInt:0i32];
        msg_class![env; NSArray arrayWithObject:photo]
    } else {
        msg_class![env; NSArray array]
    }
}
pub(super) fn show(env: &mut Environment, picker: id) {
    if env
        .framework_state
        .uikit
        .camera_picker
        .active
        .contains_key(&picker)
    {
        return;
    }
    let host = env.objc.borrow::<UIImagePickerControllerHostObject>(picker);
    if host.source_type != UIImagePickerControllerSourceTypeCamera || host.camera_capture_mode != 0
    {
        log!("Camera picker source/capture mode is not implemented");
        return;
    }
    let supported = if host.media_types == nil {
        true
    } else {
        let media = host.media_types;
        let image = ns_string::get_static_str(env, "public.image");
        msg![env; media containsObject:image]
    };
    if !supported {
        log!("Camera picker has no supported photo media type");
        return;
    }
    let host = env.objc.borrow::<UIImagePickerControllerHostObject>(picker);
    #[cfg(target_os = "ios")]
    let token = unsafe {
        oldnewios_camera_picker_open(
            host.camera_device,
            host.camera_flash_mode,
            host.allows_editing as i32,
            host.shows_camera_controls as i32,
        )
    };
    #[cfg(not(target_os = "ios"))]
    let token = {
        let _ = host;
        0
    };
    if token != 0 {
        env.framework_state
            .uikit
            .camera_picker
            .active
            .insert(picker, Handle(token));
    } else {
        log!("Native camera picker could not be created");
    }
}
pub(super) fn close(env: &mut Environment, picker: id) {
    env.framework_state
        .uikit
        .camera_picker
        .active
        .remove(&picker);
}
pub(super) fn command(env: &mut Environment, picker: id, command: i32, value: i32) {
    let Some(handle) = env.framework_state.uikit.camera_picker.active.get(&picker) else {
        return;
    };
    #[cfg(target_os = "ios")]
    unsafe {
        oldnewios_camera_picker_command(handle.0, command, value);
    }
    #[cfg(not(target_os = "ios"))]
    let _ = (handle, command, value);
}
fn image(env: &mut Environment, value: &Value) -> Option<id> {
    let record = value.as_dictionary()?;
    let png = record.get("png")?.as_data()?;
    let orientation = record.get("orientation")?.as_signed_integer()? as i32;
    if !(0..=7).contains(&orientation) {
        return None;
    }
    let image = crate::image::Image::from_bytes(png).ok()?;
    let cg = cg_image::from_image(env, image);
    let image: id =
        msg_class![env; UIImage imageWithCGImage:cg scale:1.0f32 orientation:orientation];
    cg_image::CGImageRelease(env, cg);
    Some(image)
}
fn insert(env: &mut Environment, info: id, key: &'static str, value: id) {
    let key = ns_string::get_static_str(env, key);
    () = msg![env; info setObject:value forKey:key];
}
fn decode_info(env: &mut Environment, record: &plist::Dictionary) -> Option<(id, id)> {
    let original = image(env, record.get("original")?)?;
    let info: id = msg_class![env; NSMutableDictionary dictionary];
    insert(env, info, "UIImagePickerControllerOriginalImage", original);
    let media = record.get("mediaType")?.as_string()?;
    let media = ns_string::from_rust_string(env, media.to_owned());
    insert(env, info, "UIImagePickerControllerMediaType", media);
    release(env, media);
    if let Some(edited) = record.get("edited").and_then(|v| image(env, v)) {
        insert(env, info, "UIImagePickerControllerEditedImage", edited);
    }
    if let Some(crop) = record.get("crop").and_then(Value::as_array) {
        if crop.len() == 4 {
            let values: Option<Vec<f32>> =
                crop.iter().map(|v| v.as_real().map(|n| n as f32)).collect();
            if let Some(values) = values {
                let rect = crate::frameworks::core_graphics::CGRect {
                    origin: crate::frameworks::core_graphics::CGPoint {
                        x: values[0],
                        y: values[1],
                    },
                    size: crate::frameworks::core_graphics::CGSize {
                        width: values[2],
                        height: values[3],
                    },
                };
                let value: id = msg_class![env; NSValue valueWithCGRect:rect];
                insert(env, info, "UIImagePickerControllerCropRect", value);
            }
        }
    }
    Some((info, original))
}
fn deliver(env: &mut Environment, picker: id, event: Value) {
    let Some(record) = event.as_dictionary() else {
        return;
    };
    if let Some(error) = record.get("error").and_then(Value::as_string) {
        log!("Native camera picker failed: {}", error);
        return;
    }
    let delegate = env
        .objc
        .borrow::<UIImagePickerControllerHostObject>(picker)
        .delegate;
    if delegate == nil {
        return;
    }
    // A delegate can dismiss/release the picker inside its callback. Hold both
    // only for this invocation; UIImagePickerController.delegate stays assign.
    retain(env, picker);
    retain(env, delegate);
    if record.get("cancelled").and_then(Value::as_boolean) == Some(true) {
        let sel = env
            .objc
            .register_host_selector("imagePickerControllerDidCancel:".into(), &mut env.mem);
        let responds: bool = msg![env; delegate respondsToSelector:sel];
        if responds {
            () = msg![env; delegate imagePickerControllerDidCancel:picker];
        }
    } else if let Some((info, original)) = decode_info(env, record) {
        let sel = env.objc.register_host_selector(
            "imagePickerController:didFinishPickingMediaWithInfo:".into(),
            &mut env.mem,
        );
        let responds: bool = msg![env; delegate respondsToSelector:sel];
        if responds {
            () =
                msg![env; delegate imagePickerController:picker didFinishPickingMediaWithInfo:info];
        } else {
            let sel = env.objc.register_host_selector(
                "imagePickerController:didFinishPickingImage:editingInfo:".into(),
                &mut env.mem,
            );
            let responds: bool = msg![env; delegate respondsToSelector:sel];
            if responds {
                () = msg![env; delegate imagePickerController:picker didFinishPickingImage:original editingInfo:info];
            }
        }
    } else {
        log!("Native camera result could not be decoded");
    }
    release(env, delegate);
    release(env, picker);
}
pub(crate) fn pump(env: &mut Environment) {
    if env.current_thread != 0 {
        return;
    }
    let active: Vec<_> = env
        .framework_state
        .uikit
        .camera_picker
        .active
        .iter()
        .map(|(&p, h)| (p, h.0))
        .collect();
    for (picker, token) in active {
        // A previous guest callback may dismiss another picker in the snapshot.
        if !env
            .framework_state
            .uikit
            .camera_picker
            .active
            .contains_key(&picker)
        {
            continue;
        }
        #[cfg(target_os = "ios")]
        let event = unsafe {
            let mut length = 0;
            let bytes = oldnewios_camera_picker_poll(token, &mut length);
            if bytes.is_null() {
                continue;
            }
            let event = Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(
                bytes.cast::<u8>(),
                length as usize,
            )));
            oldnewios_camera_picker_free(bytes);
            event.ok()
        };
        #[cfg(not(target_os = "ios"))]
        let event: Option<Value> = {
            let _ = token;
            None
        };
        if let Some(event) = event {
            deliver(env, picker, event);
        }
    }
}
