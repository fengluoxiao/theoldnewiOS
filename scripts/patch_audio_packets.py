"""Honor AudioFileReadPacketData's input buffer capacity for every format."""

def apply(destination, replace_once):
    path = destination / 'src/frameworks/audio_toolbox/audio_file.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('fn AudioFileReadPacketData(')
    end = source.index('/// Per Apple Audio File Services Reference:\n/// AudioFileWritePackets', start)
    replacement = '''mod oldnewios_packets;

fn AudioFileReadPacketData(
    env: &mut Environment,
    in_audio_file: AudioFileID,
    _in_use_cache: bool,
    io_num_bytes: MutPtr<u32>,
    out_packet_descriptions: MutVoidPtr,
    in_starting_packet: i64,
    io_num_packets: MutPtr<u32>,
    out_buffer: MutVoidPtr,
) -> OSStatus {
    oldnewios_packets::read(env, in_audio_file, io_num_bytes, out_packet_descriptions,
        in_starting_packet, io_num_packets, out_buffer, true)
}

pub fn AudioFileReadPackets(
    env: &mut Environment,
    in_audio_file: AudioFileID,
    _in_use_cache: bool,
    out_num_bytes: MutPtr<u32>,
    out_packet_descriptions: MutVoidPtr,
    in_starting_packet: i64,
    io_num_packets: MutPtr<u32>,
    out_buffer: MutVoidPtr,
) -> OSStatus {
    oldnewios_packets::read(env, in_audio_file, out_num_bytes, out_packet_descriptions,
        in_starting_packet, io_num_packets, out_buffer, false)
}

'''
    path.write_text(source[:start] + replacement + source[end:], encoding='utf-8', newline='\n')
