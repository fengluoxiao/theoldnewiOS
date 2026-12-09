//! CI-only bounded ancestry at the first real Objective-C recursion overflow.
use crate::{Environment,objc::{id,SEL},cpu::Cpu};
use std::{cell::RefCell,collections::{HashMap,HashSet}};

#[derive(Clone,Copy)]
struct Frame {receiver:id,selector:SEL,sp:u32,lr:u32}
#[derive(Default)]
struct State {
    frames:HashMap<(usize,usize),Vec<Frame>>,
    reported:HashSet<usize>,
}
std::thread_local! {static STATE:RefCell<State>=RefCell::new(State::default());}
pub struct Guard {owner:usize,thread:usize}
impl Drop for Guard {
    fn drop(&mut self) {
        STATE.with(|state| {
            let mut state=state.borrow_mut();
            state.frames.get_mut(&(self.owner,self.thread)).unwrap().pop();
        });
    }
}
pub fn enter(env:&Environment,owner:usize,receiver:id,selector:SEL,depth:usize)->Guard {
    let thread=env.current_thread;
    let frame=Frame{receiver,selector,sp:env.cpu.regs()[Cpu::SP],lr:env.cpu.regs()[Cpu::LR]};
    let snapshot=STATE.with(|state| {
        let mut state=state.borrow_mut();
        // Production stops dispatch at257; this observer never grows beyond
        // that bound and never changes the limit or the returned value.
        state.frames.entry((owner,thread)).or_default().push(frame);
        if depth>256 && state.reported.insert(owner) {
            Some(state.frames[&(owner,thread)].clone())
        } else {None}
    });
    let guard=Guard{owner,thread};
    if let Some(frames)=snapshot {
        eprintln!("[CI-DISPATCH-CHAIN] guest_thread={} depth={} frames={}",thread,depth,frames.len());
        for (index,frame) in frames.into_iter().enumerate() {
            eprintln!("[CI-DISPATCH-CHAIN] level={} receiver={:?} selector={} sp={:#010x} lr={:#010x}",
                index+1,frame.receiver,frame.selector.as_str(&env.mem),frame.sp,frame.lr);
        }
    }
    guard
}
