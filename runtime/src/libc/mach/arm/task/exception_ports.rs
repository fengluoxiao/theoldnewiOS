/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Per-task registration state. This does not implement guest Mach fault delivery.
//! Grouping/capacity semantics follow XNU osfmk/kern/ipc_tt.c.
pub const VALID_MASK: u32 = 0x3ffe; // EXC_BAD_ACCESS through EXC_CORPSE_NOTIFY
#[derive(Clone, Copy, Default, Debug, PartialEq, Eq)]
pub struct Action { pub port: u32, pub behavior: i32, pub flavor: i32 }
#[derive(Clone, Default)]
pub struct Table { actions: [Action; 14] }
pub fn valid(mask: u32, action: Option<Action>) -> bool {
    if mask & !VALID_MASK != 0 {return false;}
    action.is_none_or(|a| a.port==0 || (a.port!=u32::MAX &&
        matches!((a.behavior as u32)&0x7fff_ffff,1..=3) && (0..=17).contains(&a.flavor)))
}
impl Table {
    pub fn set(&mut self, mask: u32, action: Action) {
        for index in 1..14 {if mask & (1<<index)!=0 {self.actions[index]=action;}}
    }
    pub fn get(&self, mask: u32, capacity: usize) -> Vec<(u32,Action)> {
        let mut rows:Vec<(u32,Action)>=Vec::new();
        for index in 1..14 {
            if mask & (1<<index)==0 {continue;}
            let action=self.actions[index];
            if let Some(row)=rows.iter_mut().find(|(_,a)|*a==action) {row.0|=1<<index;}
            else if rows.len()<capacity {rows.push((1<<index,action));}
        }
        rows
    }
    pub fn swap(&mut self, mask:u32, capacity:usize, action:Action)->Vec<(u32,Action)> {
        let mut rows:Vec<(u32,Action)>=Vec::new();
        for index in 1..14 {
            if rows.len()>=capacity {break;}
            if mask & (1<<index)==0 {continue;}
            let old=self.actions[index];
            if let Some(row)=rows.iter_mut().find(|(_,a)|*a==old) {row.0|=1<<index;}
            else {rows.push((1<<index,old));}
            self.actions[index]=action;
        }
        rows
    }
}
