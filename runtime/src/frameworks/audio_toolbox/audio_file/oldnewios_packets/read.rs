/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Whole-packet reads with an optional caller-owned byte limit.

pub trait PacketSource {
    fn fixed_packet_size(&self) -> u32;
    fn byte_count(&self) -> u64;
    fn packet_info(&self, index: u64) -> Option<(u64, u32)>;
    fn read_bytes(&mut self, offset: u64, buffer: &mut [u8]) -> Result<usize, ()>;
}

#[derive(Debug, PartialEq)]
pub enum ReadError {
    Size,
    Memory,
    Io,
}

#[derive(Debug, PartialEq)]
pub struct Description {
    pub offset: i64,
    pub size: u32,
}

pub struct PacketRead {
    pub data: Vec<u8>,
    pub packets: u32,
    pub descriptions: Vec<Description>,
    pub eof: bool,
}

pub fn read_packets(
    source: &mut impl PacketSource,
    start: u64,
    requested: u32,
    capacity: Option<u32>,
    want_descriptions: bool,
) -> Result<PacketRead, ReadError> {
    let mut result = PacketRead {
        data: Vec::new(),
        packets: 0,
        descriptions: Vec::new(),
        eof: false,
    };
    let packet_size = source.fixed_packet_size();
    if packet_size != 0 {
        // Limit the packet count BEFORE multiplication; a large requested
        // count is legal when a small output buffer constrains the read.
        let count = requested.min(capacity.map_or(u32::MAX, |n| n / packet_size));
        if count == 0 {
            return Ok(result);
        }
        let offset = start
            .checked_mul(u64::from(packet_size))
            .ok_or(ReadError::Size)?;
        let available = source.byte_count().saturating_sub(offset) / u64::from(packet_size);
        let count_to_read = u64::from(count).min(available) as u32;
        let bytes = count_to_read
            .checked_mul(packet_size)
            .ok_or(ReadError::Size)? as usize;
        result.eof = count_to_read < count;
        if bytes == 0 {
            return Ok(result);
        }
        result
            .data
            .try_reserve_exact(bytes)
            .map_err(|_| ReadError::Memory)?;
        result.data.resize(bytes, 0);
        let read = source
            .read_bytes(offset, &mut result.data)
            .map_err(|_| ReadError::Io)?;
        if read > bytes {
            return Err(ReadError::Io);
        }
        result.packets = read as u32 / packet_size;
        result
            .data
            .truncate(result.packets as usize * packet_size as usize);
        result.eof |= read < bytes;
        if want_descriptions {
            result
                .descriptions
                .try_reserve_exact(result.packets as usize)
                .map_err(|_| ReadError::Memory)?;
            for i in 0..result.packets {
                result.descriptions.push(Description {
                    offset: i64::from(i) * i64::from(packet_size),
                    size: packet_size,
                });
            }
        }
        return Ok(result);
    }

    while result.packets < requested {
        // Filling the buffer is a successful bounded read, not EOF.
        if capacity.is_some_and(|n| result.data.len() as u64 == u64::from(n)) {
            break;
        }
        let index = start
            .checked_add(u64::from(result.packets))
            .ok_or(ReadError::Size)?;
        let Some((offset, size)) = source.packet_info(index) else {
            result.eof = true;
            break;
        };
        let length = result.data.len() as u64 + u64::from(size);
        if length > u64::from(capacity.unwrap_or(u32::MAX)) {
            break;
        }
        let before = result.data.len();
        result
            .data
            .try_reserve_exact(size as usize)
            .map_err(|_| ReadError::Memory)?;
        result.data.resize(length as usize, 0);
        let read = source
            .read_bytes(offset, &mut result.data[before..])
            .map_err(|_| ReadError::Io)?;
        if read > size as usize {
            return Err(ReadError::Io);
        }
        if read != size as usize {
            result.data.truncate(before);
            result.eof = true;
            break;
        }
        if want_descriptions {
            result
                .descriptions
                .try_reserve(1)
                .map_err(|_| ReadError::Memory)?;
            result.descriptions.push(Description {
                offset: before as i64,
                size,
            });
        }
        result.packets += 1;
    }
    Ok(result)
}
