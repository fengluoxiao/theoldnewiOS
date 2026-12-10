#[path = "../../../runtime/src/fs/bundle/oldnewios_shared.rs"]
mod shared;
use std::io::{Cursor, Read, Seek, SeekFrom};
#[test]
fn sharing_retains_the_original_buffer_and_independent_cursor_positions() {
    let bytes: Vec<u8> = (0..1024 * 1024).map(|i| (i % 251) as u8).collect();
    let address = bytes.as_ptr();
    let data = shared::SharedArchiveBytes::from(bytes);
    assert_eq!(data.as_ref().as_ptr(), address);
    let mut first = Cursor::new(data.clone());
    let mut second = Cursor::new(data.clone());
    drop(data);
    let mut actual = [0u8; 31];
    first.read_exact(&mut actual).unwrap();
    assert_eq!(actual, std::array::from_fn(|i| (i % 251) as u8));
    second.seek(SeekFrom::Start(65530)).unwrap();
    second.read_exact(&mut actual).unwrap();
    assert_eq!(actual, std::array::from_fn(|i| ((i + 65530) % 251) as u8));
    assert_eq!(first.position(), 31);
    assert_eq!(first.get_ref().len(), 1024 * 1024);
    assert_eq!(
        first.get_ref().as_ref().as_ptr(),
        second.get_ref().as_ref().as_ptr()
    );
    drop(first);
    second.seek(SeekFrom::End(-1)).unwrap();
    second.read_exact(&mut actual[..1]).unwrap();
    assert_eq!(actual[0], ((1024 * 1024 - 1) % 251) as u8);
}
