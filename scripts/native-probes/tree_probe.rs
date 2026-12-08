//! CI-only observation of actual libstdc++ iterator inputs. No code is skipped.
use crate::{mach_o::MachO,mem::{Mem,Ptr}};
use std::{collections::VecDeque,sync::{Mutex,atomic::{AtomicU32,Ordering::Relaxed}}};
const NAMES:[&str;2]=["__ZSt18_Rb_tree_incrementPSt18_Rb_tree_node_base","__ZSt18_Rb_tree_decrementPSt18_Rb_tree_node_base"];
static PCS:[AtomicU32;2]=[AtomicU32::new(0),AtomicU32::new(0)];
static HISTORY:Mutex<VecDeque<(usize,[u32;4],[u32;4])>>=Mutex::new(VecDeque::new());
static REPORTS:AtomicU32=AtomicU32::new(0);
pub fn register(bins:&[MachO]) {
    for (i,name) in NAMES.iter().enumerate() {
        PCS[i].store(bins.iter().find_map(|b|b.exported_symbols.get(*name)).copied().unwrap_or(0)&!1,Relaxed);
    }
    HISTORY.lock().unwrap().clear();REPORTS.store(0,Relaxed);
}
fn words(mem:&Mem,address:u32,count:u32)->Option<Vec<u32>> {
    let bytes=mem.get_bytes_fallible(Ptr::from_bits(address),count*4)?;
    Some(bytes.chunks_exact(4).map(|b|u32::from_le_bytes(b.try_into().unwrap())).collect())
}
pub fn observe(pc:u32,regs:&[u32;16],mem:&Mem) {
    let index=if pc==PCS[0].load(Relaxed) {0} else if pc==PCS[1].load(Relaxed) {1} else {return};
    let Some(header)=words(mem,regs[0],4) else {return};
    let header:[u32;4]=header.try_into().unwrap();
    let args=[regs[0],regs[14],regs[7],regs[13]];
    let mut history=HISTORY.lock().unwrap();
    if history.len()==32 {history.pop_front();}
    history.push_back((index,args,header));
    if (header[0]>1 || header[1]==0 && header[3]==0) && REPORTS.fetch_add(1,Relaxed)<4 {
        eprintln!("[CI-TREE] suspicious iterator input; prior actual calls:");
        for (index,args,header) in history.iter() {
            eprintln!("[CI-TREE] {} node/lr/fp/sp={:08x?} color/parent/left/right={:08x?}",NAMES[*index],args,header);
        }
        let mut frame=regs[7];
        for _ in 0..12 {
            let Some(values)=words(mem,frame,2) else {break};
            eprintln!("[CI-TREE] frame={:08x} saved_fp/lr={:08x?}",frame,values);
            if values[0]<=frame {break} frame=values[0];
        }
        for reg in [4,5,8] {
            if let Some(data)=words(mem,regs[reg],16) {
                eprintln!("[CI-TREE] r{}={:08x} allocation_size={:#x} data={:08x?}",reg,regs[reg],mem.malloc_size(Ptr::from_bits(regs[reg])),data);
            }
        }
    }
}
