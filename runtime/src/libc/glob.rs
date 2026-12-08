/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Darwin ARM32 glob ABI with guest filesystem and guest error callbacks.
mod pattern;
use crate::abi::{CallFromHost, GuestFunction};
use crate::dyld::{export_c_func, FunctionExports};
use crate::fs::{FsNodeType, GuestPath};
use crate::libc::errno::{set_errno, EACCES, EINVAL, ENOENT, ENOSYS, ENOTDIR};
use crate::mem::{guest_size_of, ConstPtr, GuestUSize, MutPtr, Ptr, SafeRead};
use crate::Environment;
use pattern::*;

#[repr(C, packed)]
struct glob_t {
    gl_pathc: GuestUSize,
    gl_matchc: i32,
    gl_offs: GuestUSize,
    gl_flags: i32,
    gl_pathv: MutPtr<MutPtr<u8>>,
    gl_errfunc: GuestFunction,
    gl_closedir: GuestFunction,
    gl_readdir: GuestFunction,
    gl_opendir: GuestFunction,
    gl_lstat: GuestFunction,
    gl_stat: GuestFunction,
}
unsafe impl SafeRead for glob_t {}

struct GuestFilesystem<'a> {
    env: &'a mut Environment,
    error_callback: GuestFunction,
}
impl Filesystem for GuestFilesystem<'_> {
    fn kind(&mut self, path: &str) -> Option<bool> {
        let path = GuestPath::new(path);
        self.env.fs.exists(path).then(|| self.env.fs.is_dir(path))
    }
    fn entries(&mut self, path: &str) -> Result<Vec<(String, bool)>, i32> {
        let path = GuestPath::new(path);
        if !self.env.fs.exists(path) {
            return Err(ENOENT);
        }
        if !self.env.fs.is_dir(path) {
            return Err(ENOTDIR);
        }
        self.env
            .fs
            .enumerate_with_types(path)
            .map(|entries| {
                entries
                    .map(|(name, kind)| (name.to_owned(), matches!(kind, FsNodeType::Directory)))
                    .collect()
            })
            .map_err(|_| EACCES)
    }
    fn error(&mut self, path: &str, errno: i32) -> bool {
        set_errno(self.env, errno);
        if self.error_callback.to_ptr().is_null() {
            return false;
        }
        let path = self.env.mem.alloc_and_write_cstr(path.as_bytes());
        let result: i32 = self
            .error_callback
            .call_from_host(self.env, (path.cast_const(), errno));
        self.env.mem.free(path.cast());
        result != 0
    }
}

fn glob(
    env: &mut Environment,
    pattern: ConstPtr<u8>,
    flags: i32,
    err_func: GuestFunction,
    output: MutPtr<glob_t>,
) -> i32 {
    let Ok(pattern) = env.mem.cstr_at_utf8(pattern).map(str::to_owned) else {
        set_errno(env, EINVAL);
        return ABORTED;
    };
    let mut result = env.mem.read(output);
    let append = flags & APPEND != 0;
    if !append {
        result.gl_pathc = 0;
        result.gl_matchc = 0;
        result.gl_pathv = Ptr::null();
    }
    result.gl_flags = flags;
    result.gl_errfunc = err_func;
    env.mem.write(output, result);
    let matches = match expand(
        &mut GuestFilesystem {
            env: &mut *env,
            error_callback: err_func,
        },
        &pattern,
        flags,
    ) {
        Ok(matches) => matches,
        Err(code) => {
            if code == NOSYS {
                set_errno(env, ENOSYS);
            }
            return code;
        }
    };
    let mut result = env.mem.read(output);
    let offsets = if flags & DOOFFS != 0 {
        result.gl_offs
    } else {
        0
    };
    let previous = if append { result.gl_pathc } else { 0 };
    let Ok(added) = GuestUSize::try_from(matches.paths.len()) else {
        return NOSPACE;
    };
    let Some(total) = previous.checked_add(added) else {
        return NOSPACE;
    };
    let Some(bytes) = total
        .checked_add(offsets)
        .and_then(|n| n.checked_add(1))
        .and_then(|n| n.checked_mul(guest_size_of::<MutPtr<u8>>()))
    else {
        return NOSPACE;
    };
    let list: MutPtr<MutPtr<u8>> = env.mem.calloc(bytes).cast();
    for i in 0..previous {
        let entry: MutPtr<u8> = env.mem.read(result.gl_pathv + offsets + i);
        env.mem.write(list + offsets + i, entry);
    }
    for (i, path) in matches.paths.iter().enumerate() {
        let entry = env.mem.alloc_and_write_cstr(path.as_bytes());
        env.mem
            .write(list + offsets + previous + i as GuestUSize, entry);
    }
    if append && !result.gl_pathv.is_null() {
        env.mem.free(result.gl_pathv.cast());
    }
    result.gl_pathv = list;
    result.gl_pathc = total;
    result.gl_matchc = matches.actual_count.try_into().unwrap_or(i32::MAX);
    result.gl_flags = flags | if matches.magic { MAGCHAR } else { 0 };
    env.mem.write(output, result);
    0
}

fn globfree(env: &mut Environment, output: MutPtr<glob_t>) {
    let mut result = env.mem.read(output);
    if result.gl_pathv.is_null() {
        return;
    }
    let offsets = if result.gl_flags & DOOFFS != 0 {
        result.gl_offs
    } else {
        0
    };
    for i in 0..result.gl_pathc {
        let entry: MutPtr<u8> = env.mem.read(result.gl_pathv + offsets + i);
        env.mem.free(entry.cast());
    }
    env.mem.free(result.gl_pathv.cast());
    result.gl_pathv = Ptr::null();
    result.gl_pathc = 0;
    result.gl_matchc = 0;
    env.mem.write(output, result);
}

pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(glob(_, _, _, _)),
    export_c_func!(globfree(_)),
];
