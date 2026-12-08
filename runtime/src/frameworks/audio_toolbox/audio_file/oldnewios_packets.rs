/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! AudioFileReadPacketData has an input byte capacity; ReadPackets does not.
//! Apple AudioFile.h explicitly states these APIs are not drop-in replacements.
use super::*;
#[path = "oldnewios_packets/read.rs"]
mod read;
use read::{read_packets, PacketSource, ReadError};

impl PacketSource for AudioFileHostObject {
    fn fixed_packet_size(&self) -> u32 {
        match self {
            Self::Real(file) => file.packet_size_fixed(),
            Self::Dummy { format, .. } | Self::Writable { format, .. } => format.bytes_per_packet,
        }
    }
    fn byte_count(&self) -> u64 {
        match self {
            Self::Real(file) => file.byte_count(),
            Self::Dummy { byte_count, .. } => *byte_count,
            Self::Writable { data, .. } => data.len() as u64,
        }
    }
    fn packet_info(&self, index: u64) -> Option<(u64, u32)> {
        match self {
            Self::Real(file) => file.aac_packets()?.packet_info(index),
            _ => None,
        }
    }
    fn read_bytes(&mut self, offset: u64, buffer: &mut [u8]) -> Result<usize, ()> {
        match self {
            Self::Real(file) => file.read_bytes(offset, buffer),
            Self::Dummy { byte_count, .. } => {
                let count = u64::try_from(buffer.len())
                    .unwrap()
                    .min(byte_count.saturating_sub(offset)) as usize;
                buffer[..count].fill(0);
                Ok(count)
            }
            Self::Writable { data, .. } => {
                let start = usize::try_from(offset).map_err(|_| ())?;
                let Some(data) = data.get(start..) else {
                    return Ok(0);
                };
                let count = data.len().min(buffer.len());
                buffer[..count].copy_from_slice(&data[..count]);
                Ok(count)
            }
        }
    }
}

pub(super) fn read(
    env: &mut Environment,
    file: AudioFileID,
    num_bytes: MutPtr<u32>,
    descriptions: MutVoidPtr,
    start: i64,
    num_packets: MutPtr<u32>,
    buffer: MutVoidPtr,
    bounded: bool,
) -> OSStatus {
    if num_packets.is_null() || bounded && num_bytes.is_null() {
        return paramErr;
    }
    let requested = env.mem.read(num_packets);
    // Capture both inputs before replacing them with output counts.
    let capacity = bounded.then(|| env.mem.read(num_bytes));
    env.mem.write(num_packets, 0);
    if !num_bytes.is_null() {
        env.mem.write(num_bytes, 0);
    }
    if file.is_null() {
        return paramErr;
    }
    if start < 0 {
        return kAudioFilePositionError;
    }
    if buffer.is_null() && requested != 0 && capacity != Some(0) {
        return paramErr;
    }

    let Some(source) = State::get(&mut env.framework_state)
        .audio_files
        .get_mut(&file)
    else {
        return kAudioFileNotOpenError;
    };
    // AudioFileReadPacketData ignores descriptions for constant-size packets.
    let want_descriptions =
        !descriptions.is_null() && (!bounded || source.fixed_packet_size() == 0);
    let result = read_packets(source, start as u64, requested, capacity, want_descriptions);
    let result = match result {
        Ok(result) => result,
        Err(ReadError::Size) => return kAudioFileBadPropertySizeError,
        Err(ReadError::Memory) => return -108, // memFullErr
        Err(ReadError::Io) => return kAudioFileUnspecifiedError,
    };
    if !result.data.is_empty() {
        env.mem
            .bytes_at_mut(buffer.cast(), result.data.len() as u32)
            .copy_from_slice(&result.data);
    }
    if want_descriptions {
        let output: MutPtr<AudioStreamPacketDescription> = descriptions.cast();
        for (i, description) in result.descriptions.iter().enumerate() {
            env.mem.write(
                output + i as u32,
                AudioStreamPacketDescription {
                    mStartOffset: description.offset,
                    mVariableFramesInPacket: 0,
                    mDataByteSize: description.size,
                },
            );
        }
    }
    env.mem.write(num_packets, result.packets);
    if !num_bytes.is_null() {
        env.mem.write(num_bytes, result.data.len() as u32);
    }
    // iOS 27 AudioToolbox returns success when the final read still delivers
    // complete packets. Signal EOF only after no whole packet can be read.
    if result.eof && result.packets == 0 && (bounded || !audiofile_soft_eof_enabled()) {
        eofErr
    } else {
        kAudioFileSuccess
    }
}
