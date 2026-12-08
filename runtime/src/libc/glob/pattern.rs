/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Expand shell patterns through the guest filesystem, never the host root.
use glob::{MatchOptions, Pattern};

pub const APPEND: i32 = 0x1;
pub const DOOFFS: i32 = 0x2;
pub const ERR: i32 = 0x4;
pub const MARK: i32 = 0x8;
pub const NOCHECK: i32 = 0x10;
pub const NOSORT: i32 = 0x20;
pub const MAGCHAR: i32 = 0x100;
pub const NOESCAPE: i32 = 0x2000;
pub const SUPPORTED: i32 = APPEND | DOOFFS | ERR | MARK | NOCHECK | NOSORT | NOESCAPE;
pub const NOSPACE: i32 = -1;
pub const ABORTED: i32 = -2;
pub const NOMATCH: i32 = -3;
pub const NOSYS: i32 = -4;

pub trait Filesystem {
    /// A successful lookup returns whether the entry is a directory.
    fn kind(&mut self, path: &str) -> Option<bool>;
    fn entries(&mut self, path: &str) -> Result<Vec<(String, bool)>, i32>;
    /// Return true if the caller's error callback requested an abort.
    fn error(&mut self, path: &str, errno: i32) -> bool;
}

pub struct Matches {
    pub paths: Vec<String>,
    pub actual_count: usize,
    pub magic: bool,
}

fn component_pattern(component: &str, noescape: bool) -> (String, String, bool) {
    let mut compiled = String::new();
    let mut literal = String::new();
    let mut chars = component.chars();
    let mut magic = false;
    while let Some(c) = chars.next() {
        if c == '\\' && !noescape {
            let c = chars.next().unwrap_or('\\');
            literal.push(c);
            compiled.push_str(&Pattern::escape(&c.to_string()));
        } else {
            literal.push(c);
            compiled.push(c);
            magic |= matches!(c, '*' | '?' | '[');
        }
    }
    (compiled, literal, magic)
}

fn join(base: &str, component: &str) -> String {
    if base.is_empty() {
        component.to_owned()
    } else if base.ends_with('/') {
        format!("{base}{component}")
    } else {
        format!("{base}/{component}")
    }
}

pub fn expand(fs: &mut impl Filesystem, pattern: &str, flags: i32) -> Result<Matches, i32> {
    if flags & !SUPPORTED != 0 {
        return Err(NOSYS);
    }
    let mut candidates = vec![(
        if pattern.starts_with('/') { "/" } else { "" }.to_owned(),
        true,
    )];
    let components: Vec<_> = pattern.split('/').filter(|c| !c.is_empty()).collect();
    let mut magic = false;
    let mut unquoted = if pattern.starts_with('/') {
        "/".to_owned()
    } else {
        String::new()
    };
    let options = MatchOptions {
        case_sensitive: true,
        require_literal_separator: true,
        require_literal_leading_dot: true,
    };
    for (index, component) in components.iter().enumerate() {
        let (compiled, literal, has_magic) = component_pattern(component, flags & NOESCAPE != 0);
        unquoted = join(&unquoted, &literal);
        magic |= has_magic;
        let matcher = if has_magic {
            Pattern::new(&compiled).ok()
        } else {
            None
        };
        let mut next = Vec::new();
        for (base, directory) in candidates {
            if !directory {
                continue;
            }
            if let Some(ref matcher) = matcher {
                let directory = if base.is_empty() { "." } else { &base };
                match fs.entries(directory) {
                    Ok(entries) => {
                        for (name, is_dir) in entries {
                            if matcher.matches_with(&name, options) {
                                next.push((join(&base, &name), is_dir));
                            }
                        }
                    }
                    Err(errno) => {
                        let abort = fs.error(directory, errno);
                        if abort || flags & ERR != 0 {
                            return Err(ABORTED);
                        }
                    }
                }
            } else {
                let path = join(&base, &literal);
                if let Some(is_dir) = fs.kind(&path) {
                    next.push((path, is_dir));
                }
            }
        }
        if index + 1 < components.len() {
            next.retain(|(_, is_dir)| *is_dir);
        }
        candidates = next;
    }
    if pattern.is_empty() {
        candidates.clear();
    }
    let mut paths = Vec::new();
    for (mut path, directory) in candidates {
        if pattern.ends_with('/') && !directory {
            continue;
        }
        if directory && (flags & MARK != 0 || pattern.ends_with('/')) && !path.ends_with('/') {
            path.push('/');
        }
        paths.push(path);
    }
    let actual_count = paths.len();
    if paths.is_empty() {
        if flags & NOCHECK == 0 {
            return Err(NOMATCH);
        }
        paths.push(unquoted);
    }
    if flags & NOSORT == 0 {
        paths.sort();
    }
    Ok(Matches {
        paths,
        actual_count,
        magic,
    })
}
