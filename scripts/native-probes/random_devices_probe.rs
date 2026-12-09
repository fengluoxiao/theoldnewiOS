/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Real iOS27 entropy descriptors through the guest POSIX ABI.
use crate::{fs::GuestPath, libc::posix_io, Environment};
fn call(env: &mut Environment, name: &str, words: &[u32]) -> u32 {
    let proc = env
        .dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap();
    for (i, &word) in words.iter().enumerate() {
        env.cpu.regs_mut()[i] = word;
    }
    proc.call_without_pushing_stack_frame(env);
    env.cpu.regs()[0]
}
pub(crate) fn run(env: &mut Environment) {
    let regs = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    for name in ["/dev/random", "/dev/urandom"] {
        assert!(env.fs.exists(GuestPath::new(name)));
        assert!(!env
            .fs
            .exists(GuestPath::new("/dev/oldnewios-no-such-device")));
        let path = env.mem.alloc_and_write_cstr(name.as_bytes());
        let fd = posix_io::open_direct(env, path.cast_const(), posix_io::O_RDONLY);
        assert!(fd >= 3, "native entropy device must open on iOS27");
        let bytes = env.mem.alloc(34);
        env.mem.bytes_at_mut(bytes.cast(), 34).fill(0xa5);
        let payload = (bytes.cast::<u8>() + 1).cast();
        assert_eq!(posix_io::read(env, fd, payload, 16), 16);
        assert_eq!(posix_io::read(env, fd, payload, 32), 32);
        let result = env.mem.bytes_at(bytes.cast(), 34);
        assert_eq!(result[0], 0xa5);
        assert_eq!(result[33], 0xa5);
        // ARM32 Darwin stat.st_mode is a 16-bit field at byte offset four.
        let stat = env
            .mem
            .alloc(std::mem::size_of::<posix_io::stat::stat>() as u32);
        assert_eq!(call(env, "_fstat", &[fd as u32, stat.to_bits()]), 0);
        let mode = env.mem.read((stat.cast::<u8>() + 4).cast::<u16>());
        assert_eq!(mode & 0o170000, 0o020000);
        assert_eq!(call(env, "_stat", &[path.to_bits(), stat.to_bits()]), 0);
        let mode = env.mem.read((stat.cast::<u8>() + 4).cast::<u16>());
        assert_eq!(mode & 0o170000, 0o020000);
        let duplicate = call(env, "_fcntl", &[fd as u32, 0, 0]) as i32;
        assert!(duplicate >= 3 && duplicate != fd);
        assert_eq!(posix_io::close(env, fd), 0);
        assert_eq!(posix_io::read(env, duplicate, payload, 16), 16);
        assert_eq!(posix_io::close(env, duplicate), 0);
        assert_eq!(posix_io::read(env, duplicate, payload, 16), -1);
        env.mem.free(bytes.cast());
        env.mem.free(stat);
        env.mem.free(path.cast());
    }
    env.cpu.regs_mut().copy_from_slice(&regs);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-RANDOM-DEVICES-TEST] native iOS27 random/urandom guest open/read, repeated non-EOF reads, memory guards, character-device stat/fstat, duplication, close and invalid-descriptor behavior passed");
}
