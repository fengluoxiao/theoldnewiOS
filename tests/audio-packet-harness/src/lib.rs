//! Compile the production packet reader and guest-memory adapter with a bounded
//! memory fixture. No game runs here; native iOS behavior is a separate check.
#![allow(dead_code, non_snake_case, non_upper_case_globals)]
use std::{
    collections::HashMap,
    hash::{Hash, Hasher},
    marker::PhantomData,
    ops::Add,
};

pub struct Ptr<T>(u32, PhantomData<T>);
impl<T> Copy for Ptr<T> {}
impl<T> Clone for Ptr<T> {
    fn clone(&self) -> Self {
        *self
    }
}
impl<T> PartialEq for Ptr<T> {
    fn eq(&self, other: &Self) -> bool {
        self.0 == other.0
    }
}
impl<T> Eq for Ptr<T> {}
impl<T> Hash for Ptr<T> {
    fn hash<H: Hasher>(&self, state: &mut H) {
        self.0.hash(state);
    }
}
impl<T> Ptr<T> {
    fn new(bits: u32) -> Self {
        Self(bits, PhantomData)
    }
    fn is_null(self) -> bool {
        self.0 == 0
    }
    fn cast<U>(self) -> Ptr<U> {
        Ptr::new(self.0)
    }
}
impl<T> Add<u32> for Ptr<T> {
    type Output = Self;
    fn add(self, n: u32) -> Self {
        Self::new(self.0 + n * std::mem::size_of::<T>() as u32)
    }
}
type MutPtr<T> = Ptr<T>;
type MutVoidPtr = Ptr<()>;
type AudioFileID = Ptr<()>;
type OSStatus = i32;

struct Mem {
    bytes: Vec<u8>,
}
impl Mem {
    fn read<T: Copy>(&self, ptr: Ptr<T>) -> T {
        let bytes = &self.bytes[ptr.0 as usize..ptr.0 as usize + std::mem::size_of::<T>()];
        unsafe { std::ptr::read_unaligned(bytes.as_ptr().cast()) }
    }
    fn write<T: Copy>(&mut self, ptr: Ptr<T>, value: T) {
        let bytes = &mut self.bytes[ptr.0 as usize..ptr.0 as usize + std::mem::size_of::<T>()];
        unsafe { std::ptr::write_unaligned(bytes.as_mut_ptr().cast(), value) }
    }
    fn bytes_at_mut(&mut self, ptr: Ptr<u8>, size: u32) -> &mut [u8] {
        &mut self.bytes[ptr.0 as usize..(ptr.0 + size) as usize]
    }
}

struct Environment {
    mem: Mem,
    framework_state: State,
}
#[derive(Default)]
struct State {
    audio_files: HashMap<AudioFileID, AudioFileHostObject>,
}
impl State {
    fn get(state: &mut Self) -> &mut Self {
        state
    }
}
struct Format {
    bytes_per_packet: u32,
}
enum AudioFileHostObject {
    Real(File),
    Dummy { format: Format, byte_count: u64 },
    Writable { format: Format, data: Vec<u8> },
}
struct File {
    data: Vec<u8>,
    fixed: u32,
    packets: Vec<(u64, u32)>,
    fail: bool,
}
impl File {
    fn packet_size_fixed(&self) -> u32 {
        self.fixed
    }
    fn byte_count(&self) -> u64 {
        self.data.len() as u64
    }
    fn aac_packets(&self) -> Option<&Self> {
        Some(self)
    }
    fn packet_info(&self, index: u64) -> Option<(u64, u32)> {
        self.packets.get(usize::try_from(index).ok()?).copied()
    }
    fn read_bytes(&mut self, offset: u64, out: &mut [u8]) -> Result<usize, ()> {
        if self.fail {
            return Err(());
        }
        let src = self.data.get(offset as usize..).ok_or(())?;
        let n = src.len().min(out.len());
        out[..n].copy_from_slice(&src[..n]);
        Ok(n)
    }
}
#[repr(C, packed)]
#[derive(Clone, Copy)]
struct AudioStreamPacketDescription {
    mStartOffset: i64,
    mVariableFramesInPacket: u32,
    mDataByteSize: u32,
}
const paramErr: i32 = -50;
const kAudioFilePositionError: i32 = -40;
const kAudioFileNotOpenError: i32 = -38;
const eofErr: i32 = -39;
const kAudioFileBadPropertySizeError: i32 = 0x2173697a;
const kAudioFileUnspecifiedError: i32 = 0x7768743f;
const kAudioFileSuccess: i32 = 0;
fn audiofile_soft_eof_enabled() -> bool {
    false
}

#[path = "../../../runtime/src/frameworks/audio_toolbox/audio_file/oldnewios_packets.rs"]
mod oldnewios_packets;

#[cfg(all(test, target_vendor = "apple"))]
mod native_oracle;

#[cfg(test)]
mod tests {
    use super::*;
    const FILE: u32 = 0x80;
    const BYTES: u32 = 0x100;
    const PACKETS: u32 = 0x104;
    const OUTPUT: u32 = 0x1000;
    const DESCS: u32 = 0x3000;
    fn env(source: AudioFileHostObject, requested: u32, capacity: u32) -> Environment {
        let mut env = Environment {
            mem: Mem {
                bytes: vec![0xcc; 65536],
            },
            framework_state: State::default(),
        };
        env.framework_state
            .audio_files
            .insert(Ptr::new(FILE), source);
        env.mem.write(Ptr::new(BYTES), capacity);
        env.mem.write(Ptr::new(PACKETS), requested);
        env
    }
    fn vbr(sizes: &[u32]) -> AudioFileHostObject {
        let mut data = Vec::new();
        let mut packets = Vec::new();
        for (i, &size) in sizes.iter().enumerate() {
            packets.push((data.len() as u64, size));
            data.extend(std::iter::repeat_n((i + 1) as u8, size as usize));
        }
        AudioFileHostObject::Real(File {
            data,
            fixed: 0,
            packets,
            fail: false,
        })
    }
    fn call(env: &mut Environment, start: i64, bounded: bool) -> i32 {
        oldnewios_packets::read(
            env,
            Ptr::new(FILE),
            Ptr::new(BYTES),
            Ptr::new(DESCS),
            start,
            Ptr::new(PACKETS),
            Ptr::new(OUTPUT),
            bounded,
        )
    }
    fn counts(env: &Environment) -> (u32, u32) {
        (
            env.mem.read(Ptr::new(BYTES)),
            env.mem.read(Ptr::new(PACKETS)),
        )
    }
    fn untouched(env: &Environment, start: u32, end: u32) {
        assert!(env.mem.bytes[start as usize..end as usize]
            .iter()
            .all(|&b| b == 0xcc));
    }

    #[test]
    fn variable_packet_read_preserves_adjacent_container_and_description_canaries() {
        let mut env = env(vbr(&[317, 317, 317]), 3, 320);
        // A native heap corruption was traced to AAC bytes overwriting a
        // neighboring container. Keep a distinct object immediately after
        // the declared capacity, with spare guest memory beyond it.
        let guard = [1u32, 0x5000, 0x5010, 0x5020];
        for (i, value) in guard.iter().enumerate() {
            env.mem.write(Ptr::new(OUTPUT + 320 + i as u32 * 4), *value);
        }
        assert_eq!(call(&mut env, 0, true), 0);
        assert_eq!(counts(&env), (317, 1));
        assert_eq!(
            &env.mem.bytes[OUTPUT as usize..(OUTPUT + 317) as usize],
            &[1; 317]
        );
        untouched(&env, OUTPUT + 317, OUTPUT + 320);
        for (i, value) in guard.iter().enumerate() {
            assert_eq!(
                env.mem.read::<u32>(Ptr::new(OUTPUT + 320 + i as u32 * 4)),
                *value
            );
        }
        let desc: AudioStreamPacketDescription = env.mem.read(Ptr::new(DESCS));
        let (offset, size) = (desc.mStartOffset, desc.mDataByteSize);
        assert_eq!((offset, size), (0, 317));
        untouched(&env, DESCS + 16, DESCS + 48);
    }

    #[test]
    fn variable_reads_resume_at_returned_packet_count_and_distinguish_capacity_from_eof() {
        let mut env = env(vbr(&[9, 317, 8]), 10, 320);
        assert_eq!(call(&mut env, 0, true), 0);
        assert_eq!(counts(&env), (9, 1));
        env.mem.write(Ptr::new(BYTES), 320u32);
        env.mem.write(Ptr::new(PACKETS), 10u32);
        assert_eq!(call(&mut env, 1, true), 0);
        assert_eq!(counts(&env), (317, 1));
        assert_eq!(env.mem.bytes[OUTPUT as usize], 2);
        env.mem.write(Ptr::new(BYTES), 320u32);
        env.mem.write(Ptr::new(PACKETS), 10u32);
        assert_eq!(call(&mut env, 2, true), 0);
        assert_eq!(counts(&env), (8, 1));
        assert_eq!(env.mem.bytes[OUTPUT as usize], 3);
        env.mem.write(Ptr::new(BYTES), 320u32);
        env.mem.write(Ptr::new(PACKETS), 10u32);
        assert_eq!(call(&mut env, 3, true), eofErr);
        assert_eq!(counts(&env), (0, 0));
    }

    #[test]
    fn fixed_packets_clip_before_multiplication_and_ignore_descriptions_for_packet_data() {
        let mut env = env(
            AudioFileHostObject::Writable {
                format: Format {
                    bytes_per_packet: 4,
                },
                data: (0..12).collect(),
            },
            u32::MAX,
            7,
        );
        assert_eq!(call(&mut env, 0, true), 0);
        assert_eq!(counts(&env), (4, 1));
        assert_eq!(
            &env.mem.bytes[OUTPUT as usize..OUTPUT as usize + 4],
            &[0, 1, 2, 3]
        );
        untouched(&env, OUTPUT + 4, OUTPUT + 64);
        untouched(&env, DESCS, DESCS + 64);
    }

    #[test]
    fn legacy_read_packets_treats_byte_count_as_output_only() {
        let mut env = env(vbr(&[9, 317, 8]), 2, 0);
        assert_eq!(call(&mut env, 0, false), 0);
        assert_eq!(counts(&env), (326, 2));
        let desc: AudioStreamPacketDescription = env.mem.read(Ptr::new(DESCS + 16));
        let (offset, size) = (desc.mStartOffset, desc.mDataByteSize);
        assert_eq!((offset, size), (9, 317));
    }

    #[test]
    fn too_small_and_zero_capacity_return_zero_without_modifying_output() {
        for capacity in [0, 316] {
            let mut env = env(vbr(&[317]), 1, capacity);
            assert_eq!(call(&mut env, 0, true), 0);
            assert_eq!(counts(&env), (0, 0));
            untouched(&env, OUTPUT, OUTPUT + 400);
            untouched(&env, DESCS, DESCS + 32);
        }
    }

    #[test]
    fn partial_packets_are_never_exposed_and_io_errors_clear_output_counts() {
        let file = File {
            data: vec![7; 7],
            fixed: 0,
            packets: vec![(0, 10)],
            fail: false,
        };
        let mut env = env(AudioFileHostObject::Real(file), 1, 20);
        assert_eq!(call(&mut env, 0, true), eofErr);
        assert_eq!(counts(&env), (0, 0));
        untouched(&env, OUTPUT, OUTPUT + 32);
        if let AudioFileHostObject::Real(file) = env
            .framework_state
            .audio_files
            .get_mut(&Ptr::new(FILE))
            .unwrap()
        {
            file.fail = true;
        }
        env.mem.write(Ptr::new(BYTES), 20u32);
        env.mem.write(Ptr::new(PACKETS), 1u32);
        assert_eq!(call(&mut env, 0, true), kAudioFileUnspecifiedError);
        assert_eq!(counts(&env), (0, 0));
        untouched(&env, OUTPUT, OUTPUT + 32);
    }

    #[test]
    fn fixed_partial_tail_and_dummy_reads_respect_whole_frames() {
        for source in [
            AudioFileHostObject::Writable {
                format: Format {
                    bytes_per_packet: 4,
                },
                data: vec![0; 10],
            },
            AudioFileHostObject::Dummy {
                format: Format {
                    bytes_per_packet: 4,
                },
                byte_count: 10,
            },
        ] {
            let mut env = env(source, 3, 12);
            assert_eq!(call(&mut env, 0, true), 0);
            assert_eq!(counts(&env), (8, 2));
            untouched(&env, OUTPUT + 8, OUTPUT + 32);
            env.mem.write(Ptr::new(BYTES), 12u32);
            env.mem.write(Ptr::new(PACKETS), 1u32);
            assert_eq!(call(&mut env, 2, true), eofErr);
            assert_eq!(counts(&env), (0, 0));
        }
    }

    #[test]
    fn negative_position_and_closed_file_report_errors_without_writing_data() {
        let mut env = env(vbr(&[10]), 1, 20);
        assert_eq!(call(&mut env, -1, true), kAudioFilePositionError);
        assert_eq!(counts(&env), (0, 0));
        env.framework_state.audio_files.clear();
        env.mem.write(Ptr::new(BYTES), 20u32);
        env.mem.write(Ptr::new(PACKETS), 1u32);
        assert_eq!(call(&mut env, 0, true), kAudioFileNotOpenError);
        assert_eq!(counts(&env), (0, 0));
        untouched(&env, OUTPUT, OUTPUT + 32);
    }
}
