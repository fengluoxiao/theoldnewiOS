//! Compare count/capacity/EOF behavior with the system AudioToolbox reader.
//! The fixture is generated PCM, with no third-party app or media assets.
use super::*;
use std::ffi::c_void;

type ReadProc = unsafe extern "C" fn(*mut c_void, i64, u32, *mut c_void, *mut u32) -> i32;
type GetSizeProc = unsafe extern "C" fn(*mut c_void) -> i64;
#[link(name = "AudioToolbox", kind = "framework")]
extern "C" {
    fn AudioFileOpenWithCallbacks(
        client: *mut c_void,
        read: ReadProc,
        write: *const c_void,
        size: GetSizeProc,
        set_size: *const c_void,
        hint: u32,
        file: *mut *mut c_void,
    ) -> i32;
    fn AudioFileReadPacketData(
        file: *mut c_void,
        cache: u8,
        bytes: *mut u32,
        descriptions: *mut c_void,
        start: i64,
        packets: *mut u32,
        data: *mut c_void,
    ) -> i32;
    fn AudioFileClose(file: *mut c_void) -> i32;
}
unsafe extern "C" fn read(
    client: *mut c_void,
    position: i64,
    requested: u32,
    out: *mut c_void,
    actual: *mut u32,
) -> i32 {
    *actual = 0;
    if position < 0 {
        return -50;
    }
    let data = &*(client as *const Vec<u8>);
    let Some(data) = data.get(position as usize..) else {
        return 0;
    };
    let count = data.len().min(requested as usize);
    std::ptr::copy_nonoverlapping(data.as_ptr(), out.cast(), count);
    *actual = count as u32;
    0
}
unsafe extern "C" fn size(client: *mut c_void) -> i64 {
    (&*(client as *const Vec<u8>)).len() as i64
}

#[test]
fn system_packet_reader_matches_guest_capacity_and_eof_contract() {
    let pcm: Vec<u8> = (0..12).collect();
    let mut wav = b"RIFF".to_vec();
    wav.extend_from_slice(&(36u32 + pcm.len() as u32).to_le_bytes());
    wav.extend_from_slice(b"WAVEfmt ");
    wav.extend_from_slice(&16u32.to_le_bytes());
    for value in [1u16, 1] {
        wav.extend_from_slice(&value.to_le_bytes());
    }
    for value in [22050u32, 44100] {
        wav.extend_from_slice(&value.to_le_bytes());
    }
    for value in [2u16, 16] {
        wav.extend_from_slice(&value.to_le_bytes());
    }
    wav.extend_from_slice(b"data");
    wav.extend_from_slice(&(pcm.len() as u32).to_le_bytes());
    wav.extend_from_slice(&pcm);
    let mut native_file = std::ptr::null_mut();
    assert_eq!(
        unsafe {
            AudioFileOpenWithCallbacks(
                (&mut wav as *mut Vec<u8>).cast(),
                read,
                std::ptr::null(),
                size,
                std::ptr::null(),
                u32::from_be_bytes(*b"WAVE"),
                &mut native_file,
            )
        },
        0
    );
    struct Close(*mut c_void);
    impl Drop for Close {
        fn drop(&mut self) {
            unsafe {
                AudioFileClose(self.0);
            }
        }
    }
    let file = Close(native_file);
    for (requested, capacity) in [(32, 7u32), (3, 20), (10, 20), (1, 3)] {
        let mut native = [0xccu8; 64];
        let mut descriptions = [0xccccccccccccccccu64; 4];
        let (mut native_bytes, mut native_packets) = (capacity, requested);
        let status = unsafe {
            AudioFileReadPacketData(
                file.0,
                0,
                &mut native_bytes,
                descriptions.as_mut_ptr().cast(),
                0,
                &mut native_packets,
                native.as_mut_ptr().cast(),
            )
        };
        let mut env = Environment {
            mem: Mem {
                bytes: vec![0xcc; 65536],
            },
            framework_state: State::default(),
        };
        env.framework_state.audio_files.insert(
            Ptr::new(0x80),
            AudioFileHostObject::Writable {
                format: Format {
                    bytes_per_packet: 2,
                },
                data: pcm.clone(),
            },
        );
        env.mem.write(Ptr::new(0x100), capacity);
        env.mem.write(Ptr::new(0x104), requested);
        let guest_status = oldnewios_packets::read(
            &mut env,
            Ptr::new(0x80),
            Ptr::new(0x100),
            Ptr::new(0x3000),
            0,
            Ptr::new(0x104),
            Ptr::new(0x1000),
            true,
        );
        assert_eq!(
            guest_status, status,
            "requested={requested}, capacity={capacity}"
        );
        assert_eq!(env.mem.read::<u32>(Ptr::new(0x100)), native_bytes);
        assert_eq!(env.mem.read::<u32>(Ptr::new(0x104)), native_packets);
        assert_eq!(&env.mem.bytes[0x1000..0x1040], &native);
        assert_eq!(descriptions, [0xcccccccccccccccc; 4]);
    }
}
