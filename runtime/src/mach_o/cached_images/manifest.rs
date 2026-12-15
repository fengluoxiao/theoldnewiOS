/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
use std::{collections::HashSet, io};

fn invalid(message: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, message)
}

pub(super) fn paths(metadata: &plist::Value, key: &str, mandatory: bool) -> io::Result<HashSet<String>> {
    let record = metadata.as_dictionary().ok_or_else(|| invalid("framework manifest is not a dictionary"))?;
    let Some(value) = record.get(key) else {
        return if mandatory { Err(invalid("framework manifest has no Images array")) }
            else { Ok(HashSet::new()) };
    };
    let values = value.as_array().ok_or_else(|| invalid("framework image list is not an array"))?;
    if values.len() > 256 { return Err(invalid("too many original framework images")); }
    values.iter().map(|value| value.as_string().map(str::to_owned)
        .ok_or_else(|| invalid("framework path must be a string"))).collect()
}

pub(super) fn choose<'a>(
    candidates: impl IntoIterator<Item = &'a HashSet<String>>,
    required: &HashSet<String>,
) -> Option<usize> {
    candidates.into_iter().position(|images| required.is_subset(images))
}
