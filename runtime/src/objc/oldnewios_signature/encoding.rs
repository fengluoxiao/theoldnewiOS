/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Objective-C type encodings and the legacy Darwin ARM32 data layout.
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum Kind {
    Void,
    Signed,
    Unsigned,
    Float,
    Object,
    Block,
    CString,
    Pointer,
    Aggregate,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Type {
    pub encoding: String,
    pub size: u32,
    pub align: u32,
    pub kind: Kind,
}

impl Type {
    pub fn words(&self) -> usize {
        self.size.div_ceil(4) as usize
    }
    pub fn stret(&self) -> bool {
        self.kind == Kind::Aggregate && self.size > 4
    }
    pub fn argument_words(&self, bytes: &[u8]) -> Vec<u32> {
        assert_eq!(bytes.len(), self.size as usize);
        let mut words = Vec::with_capacity(self.words());
        for chunk in bytes.chunks(4) {
            let fill =
                if self.kind == Kind::Signed && self.size < 4 && chunk.last().unwrap() & 128 != 0 {
                    255
                } else {
                    0
                };
            let mut word = [fill; 4];
            word[..chunk.len()].copy_from_slice(chunk);
            words.push(u32::from_le_bytes(word));
        }
        words
    }
}

fn aligned(value: u32, align: u32) -> Result<u32, String> {
    value
        .checked_add(align - 1)
        .map(|v| v / align * align)
        .ok_or_else(|| "Type layout overflow".into())
}

struct Parser<'a> {
    bytes: &'a [u8],
    pos: usize,
}
impl Parser<'_> {
    fn peek(&self) -> Option<u8> {
        self.bytes.get(self.pos).copied()
    }
    fn quoted(&mut self) -> Result<(), String> {
        assert_eq!(self.peek(), Some(b'"'));
        self.pos += 1;
        while let Some(byte) = self.peek() {
            self.pos += 1;
            if byte == b'"' {
                return Ok(());
            }
            if byte == b'\\' {
                self.pos += 1;
            }
        }
        Err("Unterminated quoted type name".into())
    }
    fn number(&mut self) -> Result<u32, String> {
        let mut value = 0u32;
        while let Some(byte @ b'0'..=b'9') = self.peek() {
            value = value
                .checked_mul(10)
                .and_then(|v| v.checked_add(u32::from(byte - b'0')))
                .ok_or("Type count overflow")?;
            self.pos += 1;
        }
        Ok(value)
    }
    fn parse(&mut self, depth: u32) -> Result<Type, String> {
        if depth > 64 {
            return Err("Type nesting limit exceeded".into());
        }
        let start = self.pos;
        while self.peek().is_some_and(|b| b"rnNoORV".contains(&b)) {
            self.pos += 1;
        }
        let code = self.peek().ok_or("Missing type")?;
        self.pos += 1;
        let (size, align, kind) = match code {
            b'v' => (0, 1, Kind::Void),
            b'c' => (1, 1, Kind::Signed),
            b'C' | b'B' => (1, 1, Kind::Unsigned),
            b's' => (2, 2, Kind::Signed),
            b'S' => (2, 2, Kind::Unsigned),
            b'i' | b'l' => (4, 4, Kind::Signed),
            b'I' | b'L' => (4, 4, Kind::Unsigned),
            // Darwin's 32-bit ARM ABI aligns double/long long to four bytes.
            b'q' => (8, 4, Kind::Signed),
            b'Q' => (8, 4, Kind::Unsigned),
            b'f' => (4, 4, Kind::Float),
            b'd' => (8, 4, Kind::Float),
            b'@' => {
                let kind = if self.peek() == Some(b'?') {
                    self.pos += 1;
                    Kind::Block
                } else {
                    if self.peek() == Some(b'"') {
                        self.quoted()?;
                    }
                    Kind::Object
                };
                (4, 4, kind)
            }
            b'*' => (4, 4, Kind::CString),
            b'#' | b':' | b'?' => (4, 4, Kind::Pointer),
            b'^' => {
                self.parse(depth + 1)?;
                (4, 4, Kind::Pointer)
            }
            b'[' => {
                let count = self.number()?;
                let element = self.parse(depth + 1)?;
                if self.peek() != Some(b']') {
                    return Err("Unclosed array".into());
                }
                self.pos += 1;
                (
                    element
                        .size
                        .checked_mul(count)
                        .ok_or("Array size overflow")?,
                    element.align,
                    Kind::Aggregate,
                )
            }
            b'{' | b'(' => {
                let close = if code == b'{' { b'}' } else { b')' };
                while self.peek().is_some_and(|b| b != b'=' && b != close) {
                    self.pos += 1;
                }
                if self.peek() == Some(close) {
                    self.pos += 1;
                    (0, 1, Kind::Aggregate)
                } else {
                    if self.peek() != Some(b'=') {
                        return Err("Unclosed aggregate name".into());
                    }
                    self.pos += 1;
                    let (mut size, mut align) = (0u32, 1u32);
                    while self.peek() != Some(close) {
                        if self.peek().is_none() {
                            return Err("Unclosed aggregate".into());
                        }
                        if self.peek() == Some(b'"') {
                            self.quoted()?;
                            continue;
                        }
                        let field = self.parse(depth + 1)?;
                        align = align.max(field.align);
                        size = if code == b'(' {
                            size.max(field.size)
                        } else {
                            aligned(size, field.align)?
                                .checked_add(field.size)
                                .ok_or("Aggregate size overflow")?
                        };
                    }
                    self.pos += 1;
                    (aligned(size, align)?, align, Kind::Aggregate)
                }
            }
            _ => {
                return Err(format!(
                    "Unsupported Objective-C type code {:?}",
                    code as char
                ))
            }
        };
        Ok(Type {
            encoding: String::from_utf8(self.bytes[start..self.pos].to_vec())
                .map_err(|e| e.to_string())?,
            size,
            align,
            kind,
        })
    }
}

pub fn method_types(encoding: &str) -> Result<Vec<Type>, String> {
    signature_types(encoding, 3)
}
pub fn block_types(encoding: &str) -> Result<Vec<Type>, String> {
    signature_types(encoding, 2)
}
fn signature_types(encoding: &str, minimum: usize) -> Result<Vec<Type>, String> {
    let mut parser = Parser {
        bytes: encoding.as_bytes(),
        pos: 0,
    };
    let mut types = Vec::new();
    while parser.peek().is_some_and(|b| b != 0) {
        types.push(parser.parse(0)?);
        if matches!(parser.peek(), Some(b'+' | b'-')) {
            parser.pos += 1;
        }
        parser.number()?; // Compiler-supplied frame sizes / argument offsets.
    }
    if types.len() < minimum {
        return Err("Method encoding requires return, self and selector types".into());
    }
    Ok(types)
}

pub fn frame_length(arguments: &[Type]) -> u32 {
    arguments.iter().map(|t| t.size.div_ceil(4) * 4).sum()
}

/// Encode the Rust ABI types actually used by host methods. Unknown by-value
/// aggregates are rejected; opaque pointer pointees remain pointer-sized.
pub fn rust_type(name: &str) -> Option<String> {
    let primitive = match name {
        "()" => "v",
        "bool" => "B",
        "i8" => "c",
        "u8" => "C",
        "i16" => "s",
        "u16" => "S",
        "i32" | "isize" => "i",
        "u32" | "usize" => "I",
        "i64" => "q",
        "u64" => "Q",
        "f32" => "f",
        "f64" => "d",
        _ => "",
    };
    if !primitive.is_empty() {
        return Some(primitive.into());
    }
    if name.ends_with("::SEL") {
        return Some(":".into());
    }
    if name.ends_with("::GuestFunction") {
        return Some("^?".into());
    }
    if let Some(start) = name.find("::mem::Ptr<") {
        let inner = &name[start + "::mem::Ptr<".len()..name.len() - 1];
        let pointee = inner
            .rsplit_once(',')
            .filter(|(_, tail)| matches!(tail.trim(), "true" | "false"))
            .map_or(inner, |(head, _)| head)
            .trim();
        if pointee.ends_with("::objc_object") {
            return Some("@".into());
        }
        return Some(format!(
            "^{}",
            if pointee.ends_with("::c_void") {
                "v".into()
            } else {
                rust_type(pointee).unwrap_or_else(|| "v".into())
            }
        ));
    }
    let shape = match name.rsplit("::").next()? {
        "CGPoint" | "CGSize" | "UIOffset" => "ff",
        "CGRect" => "{CGPoint=ff}{CGSize=ff}",
        "CGAffineTransform" => "ffffff",
        "UIEdgeInsets" => "ffff",
        "NSRange" => "II",
        "CFRange" => "ii",
        "CMTime" => "qiIq",
        "CMTimeRange" => "{CMTime=qiIq}{CMTime=qiIq}",
        _ => return None,
    };
    Some(format!("{{{}={shape}}}", name.rsplit("::").next()?))
}
