//! CI-only, opt-in observations at supplied guest instruction boundaries.
//! Read memory/registers only: never replace, skip or redirect guest execution.
use crate::mem::{Mem, Ptr};
use std::{collections::HashMap, sync::{LazyLock, Mutex}};
static POINTS: LazyLock<Vec<u32>> = LazyLock::new(|| {
    let mut points=std::env::var("OLDNEWIOS_OBSERVE_PCS").unwrap_or_default()
        .split(',').filter_map(|s|u32::from_str_radix(s.trim().trim_start_matches("0x"),16).ok())
        .take(64).collect::<Vec<_>>();
    points.sort_unstable();points.dedup();points
});
static COUNTS: Mutex<Option<HashMap<u32,u32>>> = Mutex::new(None);
fn words(mem:&Mem,address:u32,length:u32)->Option<Vec<u32>> {
    mem.get_bytes_fallible(Ptr::from_bits(address),length*4).map(|bytes|
        bytes.chunks_exact(4).map(|b|u32::from_le_bytes(b.try_into().unwrap())).collect())
}
pub fn observe(pc:u32,registers:&[u32;16],mem:&Mem) {
    if POINTS.is_empty() || POINTS.binary_search(&pc).is_err() { return; }
    let mut guard=COUNTS.lock().unwrap();
    let count=guard.get_or_insert_with(HashMap::new).entry(pc).or_default();
    if *count>=4 {return;} *count+=1;
    eprintln!("[CI-INSTRUCTION-STATE] pc={pc:08x} hit={count} registers={registers:08x?}");
    for reg in [0,1,2,3,4,5,6,7,8,13] {
        let address=registers[reg];
        if address!=0 {
            eprintln!("[CI-INSTRUCTION-MEMORY] pc={pc:08x} r{reg}={address:08x} words={:08x?}",words(mem,address,32));
        }
    }
}
