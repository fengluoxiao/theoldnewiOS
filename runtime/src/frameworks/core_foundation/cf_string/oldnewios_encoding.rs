/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Encoding identifiers are values; guest CF objects never cross the native ABI.
use super::*;
mod native;

pub(super) fn CFStringGetMaximumSizeForEncoding(_env: &mut Environment, length: CFIndex, encoding: CFStringEncoding) -> CFIndex {
    native::maximum_size(length, encoding)
}
pub(super) fn CFStringConvertEncodingToWindowsCodepage(_env: &mut Environment, encoding: CFStringEncoding) -> u32 {
    native::windows_codepage(encoding)
}
pub(super) fn CFStringConvertWindowsCodepageToEncoding(_env: &mut Environment, codepage: u32) -> CFStringEncoding {
    native::from_windows_codepage(codepage)
}
pub(super) fn CFStringConvertEncodingToIANACharSetName(env: &mut Environment, encoding: CFStringEncoding) -> CFStringRef {
    // The public API returns an unowned string. Keep one owning reference per
    // encoding in this Environment, without leaking host strings across runs.
    if let Some(&name) = env.framework_state.core_foundation.encoding_names.get(&encoding) {
        return name;
    }
    let Some(name) = native::iana_name(encoding) else { return nil; };
    let name = ns_string::from_rust_string(env, name);
    env.framework_state.core_foundation.encoding_names.insert(encoding, name);
    name
}
pub(super) fn CFStringConvertIANACharSetNameToEncoding(env: &mut Environment, name: CFStringRef) -> CFStringEncoding {
    if name == nil { return u32::MAX; }
    native::from_iana_name(&ns_string::to_rust_string(env, name))
}
