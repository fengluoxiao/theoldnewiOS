/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
use super::*;
use std::{ffi::c_void, time::Duration};
extern "C" {
    pub(super) fn oldnewios_jsc_vm_create() -> *mut c_void;
    pub(super) fn oldnewios_jsc_vm_close(handle: *mut c_void);
    fn oldnewios_jsc_start(handle: *mut c_void, bytes: *const u8, length: u32) -> *mut c_void;
    fn oldnewios_jsc_poll(handle: *mut c_void, task: *mut c_void, length: *mut u32) -> *mut c_void;
    fn oldnewios_jsc_reply(handle: *mut c_void, request: u64, bytes: *const u8, length: u32);
    fn oldnewios_jsc_task_release(task: *mut c_void);
    fn oldnewios_jsc_bytes_free(bytes: *mut c_void);
}
pub(super) fn request(
    env: &mut Environment,
    vm: id,
    fields: Dictionary,
) -> Result<Dictionary, String> {
    let handle = env.objc.borrow::<VM>(vm).native as *mut c_void;
    if handle.is_null() {
        return Err("JavaScript VM unavailable".into());
    }
    let mut bytes = Vec::new();
    Wire::Dictionary(fields)
        .to_writer_binary(&mut bytes)
        .map_err(|e| e.to_string())?;
    let length = bytes
        .len()
        .try_into()
        .map_err(|_| "JavaScript request too large")?;
    let task = unsafe { oldnewios_jsc_start(handle, bytes.as_ptr(), length) };
    if task.is_null() {
        return Err("JavaScript task allocation failed".into());
    }
    retain(env, vm);
    let result = loop {
        let mut length = 0;
        let data = unsafe { oldnewios_jsc_poll(handle, task, &mut length) };
        if data.is_null() {
            env.sleep(Duration::from_millis(1));
            continue;
        }
        let event = unsafe {
            Wire::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(
                data.cast::<u8>(),
                length as usize,
            )))
        };
        unsafe {
            oldnewios_jsc_bytes_free(data);
        }
        let event = match event {
            Ok(Wire::Dictionary(event)) => event,
            other => break Err(format!("Invalid JavaScript event: {:?}", other)),
        };
        if text(&event, "kind") == "result" {
            let Some(value) = event.get("value").and_then(Wire::as_dictionary) else {
                break Err("Missing JavaScript result".into());
            };
            break if let Some(error) = value.get("error").and_then(Wire::as_string) {
                Err(error.to_owned())
            } else {
                Ok(value.clone())
            };
        }
        let number = token(&event, "request");
        let response = match super::exports::callback(env, vm, &event) {
            Ok(value) => dict([("value", value)]),
            Err(error) => {
                log!("[JAVASCRIPT-EXPORT] {}", error);
                dict([("error", Wire::String(error))])
            }
        };
        let mut bytes = Vec::new();
        Wire::Dictionary(response)
            .to_writer_binary(&mut bytes)
            .unwrap();
        unsafe {
            oldnewios_jsc_reply(
                handle,
                number,
                bytes.as_ptr(),
                bytes.len().try_into().unwrap(),
            );
        }
        super::exports::release_callback_temporaries(env);
    };
    unsafe {
        oldnewios_jsc_task_release(task);
    }
    release(env, vm);
    result
}
