//! Share an already decoded ZIP entry without copying its payload again.
use std::rc::Rc;

#[derive(Debug, Clone)]
pub(super) struct SharedArchiveBytes(Rc<Vec<u8>>);

impl From<Vec<u8>> for SharedArchiveBytes {
    fn from(bytes: Vec<u8>) -> Self {
        Self(Rc::new(bytes))
    }
}
impl AsRef<[u8]> for SharedArchiveBytes {
    fn as_ref(&self) -> &[u8] {
        self.0.as_slice()
    }
}
impl SharedArchiveBytes {
    pub(super) fn len(&self) -> usize {
        self.0.len()
    }
}
