/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! ARM32 shared-cache metadata for original framework loading. Parsing alone
//! does not make cached frameworks standalone executables or prove UI support.
use std::collections::HashSet;
use std::io::{self, Read, Seek, SeekFrom};

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}
fn u32_at(bytes: &[u8], offset: usize) -> io::Result<u32> {
    Ok(u32::from_le_bytes(
        bytes
            .get(
                offset
                    ..offset
                        .checked_add(4)
                        .ok_or_else(|| invalid("offset overflow"))?,
            )
            .ok_or_else(|| invalid("truncated uint32"))?
            .try_into()
            .unwrap(),
    ))
}
fn u64_at(bytes: &[u8], offset: usize) -> io::Result<u64> {
    Ok(u64::from_le_bytes(
        bytes
            .get(
                offset
                    ..offset
                        .checked_add(8)
                        .ok_or_else(|| invalid("offset overflow"))?,
            )
            .ok_or_else(|| invalid("truncated uint64"))?
            .try_into()
            .unwrap(),
    ))
}
fn range(offset: u64, size: u64, total: u64) -> io::Result<()> {
    if offset
        .checked_add(size)
        .filter(|&end| end <= total)
        .is_none()
    {
        return Err(invalid("cache file range exceeds source"));
    }
    Ok(())
}
fn read_at(
    reader: &mut (impl Read + Seek),
    offset: u64,
    size: u64,
    total: u64,
) -> io::Result<Vec<u8>> {
    range(offset, size, total)?;
    if size > 64 * 1024 * 1024 {
        return Err(invalid("cache metadata block exceeds bound"));
    }
    reader.seek(SeekFrom::Start(offset))?;
    let mut bytes = vec![0; size as usize];
    reader.read_exact(&mut bytes)?;
    Ok(bytes)
}
fn cstring(reader: &mut (impl Read + Seek), offset: u64, total: u64) -> io::Result<String> {
    range(offset, 1, total)?;
    reader.seek(SeekFrom::Start(offset))?;
    let mut bytes = Vec::new();
    for _ in 0..(total - offset).min(4096) {
        let mut byte = [0];
        reader.read_exact(&mut byte)?;
        if byte[0] == 0 {
            return String::from_utf8(bytes).map_err(|_| invalid("cache path is not UTF-8"));
        }
        bytes.push(byte[0]);
    }
    Err(invalid("unterminated cache path"))
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Mapping {
    pub address: u32,
    pub size: u32,
    pub file_offset: u64,
    pub protection: u32,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct Image {
    pub address: u32,
    pub path: String,
}
#[derive(Debug, Clone)]
pub struct Section {
    pub name: String,
    pub segment: String,
    pub address: u32,
    pub size: u32,
    pub flags: u32,
    pub reserved1: u32,
    pub reserved2: u32,
}
#[derive(Debug, Clone)]
pub struct Stub {
    pub address: u32,
    pub size: u32,
    pub symbol: Option<String>,
}
#[derive(Debug, Clone)]
pub enum ExportValue {
    Address {
        value: u32,
        flags: u64,
        resolver: Option<u32>,
    },
    Reexport {
        ordinal: u64,
        name: String,
    },
}
#[derive(Debug)]
pub struct Layout {
    pub image: Image,
    pub dependencies: Vec<String>,
    pub sections: Vec<Section>,
    pub exports: std::collections::HashMap<String, ExportValue>,
    pub stubs: Vec<Stub>,
}
fn fixed_name(bytes: &[u8]) -> io::Result<String> {
    std::str::from_utf8(bytes.split(|&byte| byte == 0).next().unwrap_or(&[]))
        .map(str::to_owned)
        .map_err(|_| invalid("invalid Mach-O name"))
}
fn leb(bytes: &[u8], offset: &mut usize) -> io::Result<u64> {
    let mut value = 0u64;
    for shift in (0..70).step_by(7) {
        let byte = *bytes
            .get(*offset)
            .ok_or_else(|| invalid("truncated export integer"))?;
        *offset += 1;
        if shift == 63 && byte & 0x7f > 1 {
            return Err(invalid("overflowing export integer"));
        }
        value |= ((byte & 0x7f) as u64) << shift;
        if byte & 0x80 == 0 {
            return Ok(value);
        }
    }
    Err(invalid("overflowing export integer"))
}
fn trie_string(bytes: &[u8], offset: &mut usize) -> io::Result<String> {
    let remaining = bytes
        .get(*offset..)
        .ok_or_else(|| invalid("export string outside trie"))?;
    let end = remaining
        .iter()
        .position(|&byte| byte == 0)
        .ok_or_else(|| invalid("unterminated export string"))?;
    if end > 4096 {
        return Err(invalid("export name exceeds bound"));
    }
    let name = std::str::from_utf8(&remaining[..end])
        .map_err(|_| invalid("invalid export name"))?
        .to_owned();
    *offset += end + 1;
    Ok(name)
}
fn exports(bytes: &[u8], base: u32) -> io::Result<std::collections::HashMap<String, ExportValue>> {
    let mut result = std::collections::HashMap::new();
    if bytes.is_empty() {
        return Ok(result);
    }
    let mut pending = vec![(0usize, String::new(), Vec::<usize>::new())];
    let mut visited = 0;
    while let Some((offset, prefix, mut ancestors)) = pending.pop() {
        visited += 1;
        if visited > 1_000_000
            || prefix.len() > 4096
            || ancestors.len() > 512
            || ancestors.contains(&offset)
        {
            return Err(invalid("cyclic or oversized export trie"));
        }
        ancestors.push(offset);
        let mut pos = offset;
        let terminal = usize::try_from(leb(bytes, &mut pos)?)
            .map_err(|_| invalid("export terminal overflow"))?;
        let end = pos
            .checked_add(terminal)
            .filter(|&end| end < bytes.len())
            .ok_or_else(|| invalid("export terminal outside trie"))?;
        if terminal != 0 {
            let terminal_bytes = &bytes[..end];
            let flags = leb(terminal_bytes, &mut pos)?;
            let value = if flags & 8 != 0 {
                let ordinal = leb(terminal_bytes, &mut pos)?;
                let name = trie_string(terminal_bytes, &mut pos)?;
                ExportValue::Reexport { ordinal, name }
            } else {
                let raw = leb(terminal_bytes, &mut pos)?;
                let address = if flags & 3 == 2 {
                    raw
                } else {
                    (base as u64)
                        .checked_add(raw)
                        .ok_or_else(|| invalid("export address overflow"))?
                };
                let value = u32::try_from(address).map_err(|_| invalid("export exceeds ARM32"))?;
                let resolver = if flags & 0x10 != 0 {
                    let raw = leb(terminal_bytes, &mut pos)?;
                    Some(
                        u32::try_from(
                            (base as u64)
                                .checked_add(raw)
                                .ok_or_else(|| invalid("export resolver overflow"))?,
                        )
                        .map_err(|_| invalid("export resolver exceeds ARM32"))?,
                    )
                } else {
                    None
                };
                ExportValue::Address {
                    value,
                    flags,
                    resolver,
                }
            };
            if result.insert(prefix.clone(), value).is_some() {
                return Err(invalid("duplicate exported name"));
            }
        }
        let count = bytes[end] as usize;
        pos = end + 1;
        for _ in 0..count {
            let suffix = trie_string(bytes, &mut pos)?;
            if suffix.is_empty() {
                return Err(invalid("empty export trie edge"));
            }
            let child = usize::try_from(leb(bytes, &mut pos)?)
                .map_err(|_| invalid("export child overflow"))?;
            pending.push((child, format!("{prefix}{suffix}"), ancestors.clone()));
        }
    }
    Ok(result)
}
#[derive(Debug)]
pub struct Index {
    pub mappings: Vec<Mapping>,
    pub images: Vec<Image>,
    pub file_size: u64,
    slide_offset: u64,
    slide_size: u64,
}
impl Index {
    pub fn layout(&self, reader: &mut (impl Read + Seek), path: &str) -> io::Result<Layout> {
        let image = self
            .image(path)
            .ok_or_else(|| invalid("framework is absent from cache"))?
            .clone();
        let header = read_at(
            reader,
            self.file_offset(image.address, 28)?,
            28,
            self.file_size,
        )?;
        if u32_at(&header, 0)? != 0xfeedface || u32_at(&header, 4)? != 12 {
            return Err(invalid("cached image is not ARM32 Mach-O"));
        }
        let count = u32_at(&header, 16)?;
        let size = u32_at(&header, 20)?;
        if count > 65536 || size > 16 * 1024 * 1024 {
            return Err(invalid("Mach-O load commands exceed bound"));
        }
        let start = image
            .address
            .checked_add(28)
            .ok_or_else(|| invalid("Mach-O command address overflow"))?;
        let commands = read_at(
            reader,
            self.file_offset(start, size)?,
            size as u64,
            self.file_size,
        )?;
        let mut sections = Vec::new();
        let mut dependencies = Vec::new();
        let mut export_range = None;
        let mut symbol_table = None;
        let mut indirect_table = None;
        let mut offset = 0usize;
        for _ in 0..count {
            let cmd = u32_at(&commands, offset)?;
            let length = u32_at(&commands, offset + 4)? as usize;
            if length < 8 || length % 4 != 0 {
                return Err(invalid("invalid Mach-O command size"));
            }
            let end = offset
                .checked_add(length)
                .filter(|&end| end <= commands.len())
                .ok_or_else(|| invalid("truncated Mach-O load command"))?;
            let command = &commands[offset..end];
            match cmd {
                1 => {
                    if command.len() < 56 {
                        return Err(invalid("truncated segment command"));
                    }
                    let section_count = u32_at(command, 48)? as usize;
                    if section_count
                        .checked_mul(68)
                        .and_then(|size| size.checked_add(56))
                        .filter(|&end| end <= command.len())
                        .is_none()
                    {
                        return Err(invalid("sections exceed segment command"));
                    }
                    for entry in command[56..56 + section_count * 68].chunks_exact(68) {
                        let address = u32_at(entry, 32)?;
                        let size = u32_at(entry, 36)?;
                        if size != 0 {
                            self.file_offset(address, size)?;
                        }
                        sections.push(Section {
                            name: fixed_name(&entry[..16])?,
                            segment: fixed_name(&entry[16..32])?,
                            address,
                            size,
                            flags: u32_at(entry, 56)?,
                            reserved1: u32_at(entry, 60)?,
                            reserved2: u32_at(entry, 64)?,
                        });
                    }
                }
                12 | 0x80000018 | 0x8000001f | 0x80000023 => {
                    let mut name_offset = u32_at(command, 8)? as usize;
                    if name_offset < 24 {
                        return Err(invalid("invalid dependency path offset"));
                    }
                    dependencies.push(trie_string(command, &mut name_offset)?);
                }
                0x22 | 0x80000022 => {
                    export_range = Some((u32_at(command, 40)? as u64, u32_at(command, 44)? as u64));
                }
                2 => {
                    symbol_table = Some((
                        u32_at(command, 8)?,
                        u32_at(command, 12)?,
                        u32_at(command, 16)?,
                        u32_at(command, 20)?,
                    ));
                }
                11 => {
                    indirect_table = Some((u32_at(command, 56)?, u32_at(command, 60)?));
                }
                _ => {}
            }
            offset = end;
        }
        if offset != commands.len() {
            return Err(invalid("load command count/size mismatch"));
        }
        let exports = match export_range {
            Some((offset, size)) => exports(
                &read_at(reader, offset, size, self.file_size)?,
                image.address,
            )?,
            None => std::collections::HashMap::new(),
        };
        let mut stubs = Vec::new();
        for section in sections.iter().filter(|section| section.flags & 0xff == 8) {
            let stride = section.reserved2;
            if stride == 0 || section.size % stride != 0 {
                return Err(invalid("invalid cached stub entry size"));
            }
            let (symbols, strings, indices) =
                if let (Some((symoff, nsyms, stroff, strsize)), Some((indoff, indcount))) =
                    (symbol_table, indirect_table)
                {
                    let count = section.size / stride;
                    if section
                        .reserved1
                        .checked_add(count)
                        .filter(|&end| end <= indcount)
                        .is_none()
                    {
                        return Err(invalid("stub indirect indices exceed table"));
                    }
                    let indices = read_at(
                        reader,
                        indoff as u64 + section.reserved1 as u64 * 4,
                        count as u64 * 4,
                        self.file_size,
                    )?;
                    (
                        read_at(reader, symoff as u64, nsyms as u64 * 12, self.file_size)?,
                        read_at(reader, stroff as u64, strsize as u64, self.file_size)?,
                        indices,
                    )
                } else {
                    (Vec::new(), Vec::new(), Vec::new())
                };
            for i in 0..section.size / stride {
                let symbol = if !indices.is_empty() {
                    let index = u32_at(&indices, i as usize * 4)?;
                    if index & 0xc0000000 != 0 {
                        None
                    } else {
                        let symbol_offset = (index as usize)
                            .checked_mul(12)
                            .ok_or_else(|| invalid("stub symbol index overflow"))?;
                        // Reading the nlist string index also checks the symbol
                        // table bound. Local/absolute indirect entries have no name.
                        let mut name = u32_at(&symbols, symbol_offset)? as usize;
                        Some(trie_string(&strings, &mut name)?)
                    }
                } else {
                    None
                };
                stubs.push(Stub {
                    address: section.address + i * stride,
                    size: stride,
                    symbol,
                });
            }
        }
        Ok(Layout {
            image,
            dependencies,
            sections,
            exports,
            stubs,
        })
    }
    pub fn read(reader: &mut (impl Read + Seek)) -> io::Result<Self> {
        let file_size = reader.seek(SeekFrom::End(0))?;
        let header = read_at(reader, 0, 104, file_size)?;
        let magic = std::str::from_utf8(&header[..16])
            .map_err(|_| invalid("invalid cache magic"))?
            .trim_end_matches('\0');
        if !magic.starts_with("dyld_v1 ")
            || !["armv5", "armv6", "armv7", "armv7s", "armv7k"].contains(&magic[8..].trim())
        {
            return Err(invalid("only ARM32 dyld v1 caches are supported"));
        }
        let mapping_count = u32_at(&header, 20)? as u64;
        let image_count = u32_at(&header, 28)? as u64;
        if !(1..=32).contains(&mapping_count) || image_count > 65536 {
            return Err(invalid("cache table count exceeds bound"));
        }
        let table = read_at(
            reader,
            u32_at(&header, 16)? as u64,
            mapping_count * 32,
            file_size,
        )?;
        let mut mappings = Vec::new();
        for entry in table.chunks_exact(32) {
            let address = u64_at(entry, 0)?;
            let size = u64_at(entry, 8)?;
            let file_offset = u64_at(entry, 16)?;
            if size == 0
                || address
                    .checked_add(size)
                    .filter(|&end| end <= 1u64 << 32)
                    .is_none()
                || size > u32::MAX as u64
            {
                return Err(invalid("mapping exceeds guest address space"));
            }
            range(file_offset, size, file_size)?;
            mappings.push(Mapping {
                address: address as u32,
                size: size as u32,
                file_offset,
                protection: u32_at(entry, 28)?,
            });
        }
        mappings.sort_by_key(|mapping| mapping.address);
        if mappings
            .windows(2)
            .any(|pair| pair[0].address as u64 + pair[0].size as u64 > pair[1].address as u64)
        {
            return Err(invalid("overlapping cache mappings"));
        }
        let table = read_at(
            reader,
            u32_at(&header, 24)? as u64,
            image_count * 32,
            file_size,
        )?;
        let mut images = Vec::new();
        let mut paths = HashSet::new();
        for entry in table.chunks_exact(32) {
            let address = u64_at(entry, 0)?;
            if address > u32::MAX as u64 {
                return Err(invalid("image address exceeds ARM32"));
            }
            let path = cstring(reader, u32_at(entry, 24)? as u64, file_size)?;
            if !path.starts_with('/')
                || path.contains('\\')
                || path.split('/').any(|part| part == "..")
                || !paths.insert(path.clone())
            {
                return Err(invalid("invalid or duplicate cache image path"));
            }
            if !mappings.iter().any(|m| {
                address >= m.address as u64 && address + 28 <= m.address as u64 + m.size as u64
            }) {
                return Err(invalid("image header is outside cache mappings"));
            }
            images.push(Image {
                address: address as u32,
                path,
            });
        }
        let slide_offset = u64_at(&header, 56)?;
        let slide_size = u64_at(&header, 64)?;
        range(slide_offset, slide_size, file_size)?;
        Ok(Self {
            mappings,
            images,
            file_size,
            slide_offset,
            slide_size,
        })
    }
    pub fn file_offset(&self, address: u32, size: u32) -> io::Result<u64> {
        self.mappings
            .iter()
            .find_map(|mapping| {
                let relative = (address as u64).checked_sub(mapping.address as u64)?;
                (relative.checked_add(size as u64)? <= mapping.size as u64)
                    .then_some(mapping.file_offset + relative)
            })
            .ok_or_else(|| invalid("virtual cache read crosses a mapping boundary"))
    }
    pub fn image(&self, path: &str) -> Option<&Image> {
        self.images.iter().find(|image| image.path == path)
    }
    /// Locations of pointer words, not translated instructions or AOT output.
    /// The caller must still apply relocation and resolve host/guest imports.
    pub fn rebase_locations(&self, reader: &mut (impl Read + Seek)) -> io::Result<Vec<u32>> {
        if self.slide_size == 0 {
            return Ok(Vec::new());
        }
        let slide = read_at(reader, self.slide_offset, self.slide_size, self.file_size)?;
        if u32_at(&slide, 0)? != 1 {
            return Err(invalid("unsupported ARM32 cache slide format"));
        }
        let toc_offset = u32_at(&slide, 4)? as u64;
        let toc_count = u32_at(&slide, 8)? as u64;
        let entries_offset = u32_at(&slide, 12)? as u64;
        let entries_count = u32_at(&slide, 16)? as u64;
        let entry_size = u32_at(&slide, 20)? as u64;
        if entry_size != 128 {
            return Err(invalid("invalid slide bitmap width"));
        }
        range(toc_offset, toc_count * 2, self.slide_size)?;
        range(entries_offset, entries_count * entry_size, self.slide_size)?;
        let writable = self
            .mappings
            .iter()
            .filter(|mapping| mapping.protection & 2 != 0)
            .collect::<Vec<_>>();
        if writable.len() != 1 || toc_count * 4096 != writable[0].size as u64 {
            return Err(invalid("slide page count does not match writable mapping"));
        }
        let data = writable[0];
        let mut locations = Vec::new();
        for page in 0..toc_count {
            let offset = (toc_offset + page * 2) as usize;
            let entry = u16::from_le_bytes(slide[offset..offset + 2].try_into().unwrap()) as u64;
            if entry >= entries_count {
                return Err(invalid("slide table index exceeds bitmap entries"));
            }
            let start = (entries_offset + entry * entry_size) as usize;
            for (byte_index, &bits) in slide[start..start + 128].iter().enumerate() {
                for bit in 0..8 {
                    if bits & (1 << bit) != 0 {
                        let location =
                            data.address as u64 + page * 4096 + (byte_index as u64 * 8 + bit) * 4;
                        locations.push(
                            u32::try_from(location)
                                .map_err(|_| invalid("rebase address overflow"))?,
                        );
                    }
                }
            }
        }
        Ok(locations)
    }
}
