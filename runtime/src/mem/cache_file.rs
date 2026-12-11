/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Read-only source files become private guest data mappings, never native
//! executable memory. Guest instructions still run through the interpreter.
use super::Mem;
use std::{fs::File, io};

impl Mem {
    #[cfg(target_os = "ios")]
    pub(crate) fn map_cache_file(&mut self, file: &File, base: u32, size: u32) -> io::Result<()> {
        use std::os::fd::AsRawFd;
        let page = unsafe { libc::sysconf(libc::_SC_PAGESIZE) };
        if page <= 0 || base as u64 % page as u64 != 0 || size == 0 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "unaligned cache mapping",
            ));
        }
        let rounded = (size as u64 + page as u64 - 1) / page as u64 * page as u64;
        let size = u32::try_from(rounded)
            .map_err(|_| io::Error::new(io::ErrorKind::InvalidInput, "cache mapping overflow"))?;
        if base.checked_add(size).is_none() || file.metadata()?.len() < size as u64 {
            return Err(io::Error::new(
                io::ErrorKind::InvalidInput,
                "cache mapping exceeds source or guest space",
            ));
        }
        if !self.reserve_mapping(base, size) {
            return Err(io::Error::new(
                io::ErrorKind::AddrInUse,
                "cache overlaps existing guest allocation",
            ));
        }
        let address = unsafe { self.bytes.cast::<u8>().add(base as usize) };
        let result = unsafe {
            libc::mmap(
                address.cast(),
                size as usize,
                libc::PROT_READ | libc::PROT_WRITE,
                libc::MAP_FIXED | libc::MAP_PRIVATE,
                file.as_raw_fd(),
                0,
            )
        };
        if result == libc::MAP_FAILED {
            let error = io::Error::last_os_error();
            // mmap failure leaves the old anonymous reservation intact.
            self.allocator.free(base);
            return Err(error);
        }
        assert_eq!(result, address.cast());
        Ok(())
    }

    #[cfg(not(target_os = "ios"))]
    pub(crate) fn map_cache_file(
        &mut self,
        _file: &File,
        _base: u32,
        _size: u32,
    ) -> io::Result<()> {
        Err(io::Error::new(
            io::ErrorKind::Unsupported,
            "cached frameworks execute only on the native iOS27 host",
        ))
    }
}
