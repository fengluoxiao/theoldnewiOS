/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! A session is bound to SDL's own native window, not an arbitrary key scene.
//! Snapshot data is transport ABI, never an old FBSScene memory record.
use crate::Environment;
use std::rc::Rc;

#[repr(C)]
#[derive(Clone,Copy,Debug,Default)]
pub(crate) struct Snapshot {
    pub revision:u64,
    pub background_remaining:f64,
    pub brightness:f32,
    pub application_state:i32,
    pub activation_state:i32,
    pub interface_orientation:i32,
    pub connected:u32,
    pub x:f32,pub y:f32,pub width:f32,pub height:f32,pub scale:f32,
}
const _:[();56]=[();std::mem::size_of::<Snapshot>()];
const _:[();32]=[();std::mem::offset_of!(Snapshot,connected)];
pub(crate) struct Session { raw:u64 }
#[cfg(target_os="ios")]
extern "C" {
    fn oldnewios_fb_open(window:u64)->u64;
    fn oldnewios_fb_close(session:u64);
    fn oldnewios_fb_snapshot(session:u64,out:*mut Snapshot)->u8;
    fn oldnewios_fb_set_backlight(session:u64,level:f32)->u8;
}
impl Drop for Session {
    fn drop(&mut self){
        #[cfg(target_os="ios")]
        unsafe{oldnewios_fb_close(self.raw);}
    }
}
pub(crate) fn open(env:&mut Environment)->Option<Rc<Session>> {
    #[cfg(target_os="ios")]
    if env.window.is_some(){
        let raw=env.on_parent_stack_in_coroutine(|window,_|unsafe{
            oldnewios_fb_open(window.native_uiwindow())
        });
        return (raw!=0).then(||Rc::new(Session{raw}));
    }
    let _=env;None
}
pub(crate) fn snapshot(env:&mut Environment,session:&Session)->Option<Snapshot> {
    #[cfg(target_os="ios")]
    if env.window.is_some(){
        let raw=session.raw;
        return env.on_parent_stack_in_coroutine(move|_,_|{
            let mut out=Snapshot::default();
            (unsafe{oldnewios_fb_snapshot(raw,&mut out)}!=0).then_some(out)
        });
    }
    let _=(env,session);None
}
pub(crate) fn set_backlight(env:&mut Environment,session:&Session,level:f32)->bool {
    if !level.is_finite()||!(0.0..=1.0).contains(&level){return false;}
    #[cfg(target_os="ios")]
    if env.window.is_some(){
        let raw=session.raw;
        return env.on_parent_stack_in_coroutine(move|_,_|unsafe{oldnewios_fb_set_backlight(raw,level)!=0});
    }
    let _=(env,session);false
}

pub(super) fn occluded(rectangles:&[[f32;4]])->bool{
    #[cfg(target_os="ios")]
    unsafe{
        extern "C" {fn oldnewios_fb_occluded(rectangles:*const f32,count:usize)->u8;}
        return oldnewios_fb_occluded(rectangles.as_ptr().cast(),rectangles.len())!=0;
    }
    #[cfg(not(target_os="ios"))]
    {let _=rectangles;panic!("Scene occlusion requires native iOS27 CoreGraphics");}
}
