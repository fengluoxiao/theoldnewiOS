//! Host-callable file preparation. Apple firmware is always supplied at runtime.
use lighttouch_firmware::{create, entry::Entry, oneshot::Helper, progress::Emit};
use serde::Deserialize;
use std::ffi::{CStr, c_char};
use std::path::PathBuf;
use std::sync::Arc;

#[derive(Deserialize)]
struct Request {
    entry: Entry, ipsw: PathBuf, out: PathBuf, guest_tools: PathBuf,
    host_executable: PathBuf, bootrom: Option<PathBuf>, cache: Option<PathBuf>,
    seed: Option<String>, language: Option<String>, keyboards: Option<Vec<String>>,
}
type Callback = unsafe extern "C" fn(*const c_char, usize);

#[unsafe(no_mangle)]
pub unsafe extern "C" fn onfw_prepare(request: *const c_char, callback: Callback) -> i32 {
    let emit: Emit = Arc::new(move |event| {
        let json = event.json();
        unsafe { callback(json.as_ptr().cast(), json.len()); }
    });
    let result = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
        if request.is_null() { return Err(lighttouch_firmware::internal!("missing preparation request")); }
        let r: Request = serde_json::from_slice(unsafe { CStr::from_ptr(request) }.to_bytes())
            .map_err(|e| lighttouch_firmware::internal!("preparation request: {e}"))?;
        // Scope admission is shared by every entry, not a per-build executable patch.
        let major = r.entry.major();
        let valid = match r.entry.board.as_str() {
            "n72ap" => (3..=4).contains(&major),
            "n88ap" => (3..=6).contains(&major),
            "n90ap" => (4..=7).contains(&major),
            _ => false,
        };
        if !valid { return Err(lighttouch_firmware::unsupported!("no admitted phone preparation route for {} iOS {}", r.entry.board, r.entry.version)); }
        if r.entry.recipe.as_ref().is_some_and(|r| r.keybag_ramdisk_from.is_some()) {
            return Err(lighttouch_firmware::unsupported!("this prerelease needs a sibling ramdisk; automatic sibling acquisition is not yet available"));
        }
        create::create(create::Options {
            entry: r.entry, ipsw: r.ipsw, out: r.out, seed: r.seed, helper: Helper::new(None)?,
            helper_path: r.host_executable, guest_tools: r.guest_tools, cache: r.cache,
            sibling: None, stop_after_volumes: false, built_listing: false,
            language: r.language, keyboards: r.keyboards, bootrom: r.bootrom,
            apps: vec![], no_game_center: false, unchecked_ipsw: false,
        }, emit.clone())
    }));
    match result {
        Ok(Ok(())) => 0,
        Ok(Err(e)) => { emit(lighttouch_firmware::progress::Event::error(&e)); 1 },
        Err(_) => {
            emit(lighttouch_firmware::progress::Event::error(&lighttouch_firmware::internal!("preparer panicked; partial files retained"))); 2
        }
    }
}
