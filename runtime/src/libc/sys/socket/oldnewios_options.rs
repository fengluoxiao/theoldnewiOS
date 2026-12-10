/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! ARM32 optlen/pointers stay in guest memory; native socket values stay local.
use super::*;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd};

fn native_integer(socket: &SocketHostObject, option: i32) -> Result<i32, i32> {
    let temporary;
    let descriptor = if let Some(stream) = &socket.tcp_stream {
        stream.as_raw_fd()
    } else if let Some(stream) = &socket.pending_tcp_stream {
        stream.as_raw_fd()
    } else if let Some(listener) = &socket.tcp_listener {
        listener.as_raw_fd()
    } else if let Some(udp) = &socket.udp_socket {
        udp.as_raw_fd()
    } else {
        let fd = unsafe { ::libc::socket(::libc::AF_INET, socket.type_, 0) };
        if fd < 0 {
            return Err(io::Error::last_os_error().raw_os_error().unwrap_or(EIO));
        }
        temporary = unsafe { OwnedFd::from_raw_fd(fd) };
        temporary.as_raw_fd()
    };
    let mut value = 0i32;
    let mut length = std::mem::size_of::<i32>() as ::libc::socklen_t;
    let result = unsafe {
        ::libc::getsockopt(
            descriptor,
            ::libc::SOL_SOCKET,
            option,
            (&mut value as *mut i32).cast(),
            &mut length,
        )
    };
    if result == 0 {
        Ok(value)
    } else {
        Err(io::Error::last_os_error().raw_os_error().unwrap_or(EIO))
    }
}

pub(super) fn get(
    env: &mut Environment,
    descriptor: i32,
    level: i32,
    option: i32,
    output: MutVoidPtr,
    length: MutPtr<socklen_t>,
) -> i32 {
    set_errno(env, 0);
    let Some(socket) = State::get(env).sockets.get(&descriptor) else {
        set_errno(env, EBADF);
        return -1;
    };
    if length.is_null() {
        set_errno(env, crate::libc::errno::EFAULT);
        return -1;
    }
    let capacity = env.mem.read(length);
    if output.is_null() && capacity != 0 {
        set_errno(env, crate::libc::errno::EFAULT);
        return -1;
    }
    let value = if level != SOL_SOCKET {
        Err(crate::libc::errno::ENOPROTOOPT)
    } else {
        match option {
            0x1008 => Ok(socket.type_), // SO_TYPE, not SO_ERROR (0x1007)
            SO_DEBUG | SO_REUSEADDR | SO_BROADCAST | SO_NOSIGPIPE => {
                Ok(i32::from(socket.options.contains(&option)))
            }
            // Query an existing native socket, or its native unbound default.
            SO_ERROR | SO_SNDBUF | SO_RCVBUF | 0x0002 | 0x0008 | 0x0010 | 0x0040 | 0x0100 => {
                native_integer(socket, option)
            }
            _ => Err(crate::libc::errno::ENOPROTOOPT),
        }
    };
    match value {
        Ok(value) => {
            let count = capacity.min(4);
            if count != 0 {
                env.mem
                    .bytes_at_mut(output.cast(), count)
                    .copy_from_slice(&value.to_le_bytes()[..count as usize]);
            }
            env.mem.write(length, count);
            0
        }
        Err(code) => {
            set_errno(env, code);
            -1
        }
    }
}
