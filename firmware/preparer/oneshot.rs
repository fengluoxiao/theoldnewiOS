//! Preparation boots use the phone's retained TCI machine. No subprocesses.
use crate::boot::{Board, DeviceInfo};
use crate::error::{Code, Error, Result};
use std::ffi::{CStr, CString};
use std::path::Path;
use std::time::{Duration, Instant};

unsafe extern "C" {
    fn onfw_preparation_hardware() -> *const std::ffi::c_char;
    fn onfw_preparation_start(argc: i32, argv: *const *const std::ffi::c_char) -> i32;
    fn onfw_preparation_start_failure() -> *const std::ffi::c_char;
    // 1 running, 2 confirmed guest halt and flushed, 3 host checkpoint,
    // 4 app suspended/paused; negative is a real engine/storage failure.
    fn onfw_preparation_poll() -> i32;
    fn onfw_preparation_stop() -> i32;
    fn onfw_preparation_powerdown() -> i32;
    fn onfw_preparation_canceled() -> bool;
}
pub fn check_cancel() -> std::io::Result<()> {
    if unsafe { onfw_preparation_canceled() } {
        Err(std::io::Error::other("phone preparation canceled; partial files retained"))
    } else { Ok(()) }
}

#[derive(Debug, Clone)]
pub struct Helper { pub own: bool }
impl Helper {
    pub fn new(_helper: Option<&Path>) -> Result<Self> { Ok(Self { own: true }) }
    pub fn machines(&self) -> Result<Vec<DeviceInfo>> {
        let p = unsafe { onfw_preparation_hardware() };
        if p.is_null() { return Err(crate::internal!("embedded engine hardware query failed")); }
        serde_json::from_slice(unsafe { CStr::from_ptr(p) }.to_bytes())
            .map_err(|e| crate::internal!("embedded engine hardware: {e}"))
    }
    pub fn hardware(&self, board: Board) -> Result<DeviceInfo> {
        self.machines()?.into_iter().find(|m| m.board == board.name())
            .ok_or_else(|| crate::unsupported!("embedded engine has no {}", board.name()))
    }
}

#[derive(Debug, Clone, Copy, PartialEq)]
pub struct OneShot { pub exited: bool, pub exit_code: i32, pub marker: bool, pub seconds: f64 }

fn failed(message: impl Into<String>) -> Error { Error::new(Code::OneshotFailed, message) }
fn read_latin1(path: &Path) -> String {
    std::fs::read(path).map(|b| b.iter().map(|&c| c as char).collect()).unwrap_or_default()
}
fn pattern_matches(text: &str, pattern: &str) -> bool {
    let pieces: Vec<String> = pattern.split(r"\s*")
        .map(|p| p.replace(r"\[", "[").replace(r"\]", "]").replace(r"\.", ".")).collect();
    let mut start = 0;
    while let Some(i) = text[start..].find(&pieces[0]) {
        let mut at = start + i + pieces[0].len();
        let mut ok = true;
        for p in &pieces[1..] {
            while at < text.len() && text.as_bytes()[at].is_ascii_whitespace() { at += 1; }
            if text[at..].starts_with(p) { at += p.len(); } else { ok = false; break; }
        }
        if ok { return true; }
        start += i + 1;
    }
    false
}

#[allow(clippy::too_many_arguments)]
pub fn run(helper: &Helper, argv: &[String], serial: &Path, stop: Option<&str>, pattern: Option<&str>,
           timeout: f64, log: &dyn Fn(&str), during: Option<Box<dyn FnOnce() -> Result<()> + Send>>)
           -> Result<(OneShot, String)> {
    run_wait(helper, argv, serial, stop, pattern, timeout, None, log, during)
}
pub fn run_powerdown(helper: &Helper, argv: &[String], serial: &Path, marker: &str,
                     delay: Duration, timeout: f64, log: &dyn Fn(&str)) -> Result<(OneShot, String)> {
    run_wait(helper, argv, serial, Some(marker), None, timeout, Some(delay), log, None)
}

#[allow(clippy::too_many_arguments)]
fn run_wait(_helper: &Helper, argv: &[String], serial: &Path, stop: Option<&str>, pattern: Option<&str>,
            timeout: f64, powerdown: Option<Duration>, log: &dyn Fn(&str),
            during: Option<Box<dyn FnOnce() -> Result<()> + Send>>) -> Result<(OneShot, String)> {
    // Keep one serial backend open across phases. Mirror only this phase's
    // bytes into the recipe log, so markers cannot leak from an earlier boot.
    let root = serial.parent().and_then(Path::parent).ok_or_else(|| failed("missing device root"))?;
    let stream = root.join(".preparation-serial.log");
    let offset = std::fs::metadata(&stream).map(|m| m.len()).unwrap_or(0);
    let mut args = argv.to_vec();
    if let Some(i) = args.iter().position(|s| s == "-serial") {
        if i + 1 >= args.len() { return Err(failed("preparation recipe has -serial without a value")); }
        args[i+1] = format!("file:{}", stream.display());
    } else { return Err(failed("preparation recipe has no serial backend")); }
    args.retain(|a| a != "-no-reboot" && a != "-no-shutdown");
    args.push("-no-shutdown".into());
    let strings: Vec<CString> = args.iter().map(|s| CString::new(s.as_str()).map_err(|_| failed("NUL in argv"))).collect::<Result<_>>()?;
    let pointers: Vec<_> = strings.iter().map(|s| s.as_ptr()).collect();
    if unsafe { onfw_preparation_start(pointers.len() as i32, pointers.as_ptr()) } != 1 {
        let detail=unsafe { onfw_preparation_start_failure() };
        let detail=if detail.is_null() { "unknown startup failure".into() }
                   else { unsafe { CStr::from_ptr(detail) }.to_string_lossy().into_owned() };
        return Err(failed(format!("embedded machine refused preparation phase: {detail}; device/log retained")));
    }
    let (tx, rx) = std::sync::mpsc::channel();
    let worker = during.map(|f| std::thread::spawn(move || { let _ = tx.send(f()); }));
    let started = Instant::now();
    let mut marker_at = None;
    let mut asked = None;
    let mut stopped_at = None;
    let mut worker_error = None;
    let mut worker_done = worker.is_none();
    let mut canceled = false;
    let mut marker = false;
    let mut active_time = Duration::ZERO;
    let mut tick = Instant::now();
    let status = loop {
        let status = unsafe { onfw_preparation_poll() };
        let now = Instant::now();
        if status != 4 { active_time += now - tick; }
        tick = now;
        if let Ok(result) = rx.try_recv() { worker_done = true; worker_error = result.err(); }
        {
            use std::io::{Read, Seek, SeekFrom};
            if let Ok(mut f) = std::fs::File::open(&stream) {
                f.seek(SeekFrom::Start(offset))?;
                let mut bytes = Vec::new(); f.read_to_end(&mut bytes)?;
                std::fs::write(serial, &bytes)?;
            }
        }
        let text = read_latin1(serial);
        if !marker && (stop.is_some_and(|s| text.contains(s)) || pattern.is_some_and(|p| pattern_matches(&text.replace('\n', ""), p))) {
            marker = true; marker_at = Some(now);
        }
        canceled |= unsafe { onfw_preparation_canceled() };
        if let (Some(delay), Some(at)) = (powerdown, marker_at) {
            if now.duration_since(at) >= delay && asked.is_none_or(|t| now.duration_since(t) >= Duration::from_secs(60)) {
                unsafe { onfw_preparation_powerdown(); }
                asked = Some(now); log("preparation: requested the guest's own shutdown");
            }
        }
        if (canceled || worker_error.is_some() || active_time.as_secs_f64() > timeout || (marker && powerdown.is_none())) && stopped_at.is_none() {
            unsafe { onfw_preparation_stop(); }
            stopped_at = Some(now);
        }
        if status < 0 { return Err(failed(format!("embedded phase failed ({status}); device/log retained"))); }
        if (status == 2 || status == 3) && worker_done { break status; }
        // Never kill the host or claim a clean halt when the guest did not halt.
        if stopped_at.is_some_and(|at| now.duration_since(at) > Duration::from_secs(150)) {
            return Err(failed("preparation checkpoint timed out; reopen host to recover the retained files"));
        }
        std::thread::sleep(Duration::from_millis(250));
    };
    if let Some(w) = worker { let _ = w.join(); }
    if let Some(e) = worker_error { return Err(e); }
    if canceled { return Err(failed("preparation canceled; IPSW and partial device retained")); }
    // The embedded engine uses -no-shutdown and checkpoints the same VM with
    // vm_stop. Status 3 is therefore the clean equivalent of a standalone
    // QEMU exit; accepting only status 2 would reject every keybag/seal phase.
    let result = OneShot { exited: status == 2 || status == 3, exit_code: 0, marker, seconds: started.elapsed().as_secs_f64() };
    log(&format!("preparation: phase ended; guest_halt={} marker={} seconds={:.0}", result.exited, marker, result.seconds));
    Ok((result, read_latin1(serial)))
}
