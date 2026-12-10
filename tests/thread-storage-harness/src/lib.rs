//! Production pthread TSD APIs with bounded memory and deterministic thread IDs.
//! This is an API unit check, not iOS application or hardware validation.
#![allow(dead_code)]
pub type ThreadId = usize;
pub mod abi {
    #[derive(Clone, Copy)]
    pub struct GuestFunction(pub u32);
}
pub mod dyld {
    pub type FunctionExports = &'static [()];
    macro_rules! export_c_func { ($($t:tt)*) => { () }; }
    pub(crate) use export_c_func;
}
pub mod mem {
    use std::{marker::PhantomData,ops::Add};
    pub struct Ptr<T, const MUT: bool>(u32,PhantomData<T>);
    impl<T,const M:bool> Copy for Ptr<T,M> {}
    impl<T,const M:bool> Clone for Ptr<T,M> {fn clone(&self)->Self {*self}}
    impl<T,const M:bool> Ptr<T,M> {
        pub fn from_bits(value:u32)->Self {Self(value,PhantomData)}
        pub fn to_bits(self)->u32 {self.0}
        pub fn null()->Self {Self::from_bits(0)}
        pub fn is_null(self)->bool {self.0==0}
        pub fn cast<U>(self)->Ptr<U,M> {Ptr::from_bits(self.0)}
        pub fn cast_mut(self)->Ptr<T,true> {Ptr::from_bits(self.0)}
        pub fn cast_const(self)->Ptr<T,false> {Ptr::from_bits(self.0)}
    }
    impl<T,const M:bool> Add<u32> for Ptr<T,M> {
        type Output=Self;
        fn add(self,n:u32)->Self {Self::from_bits(self.0+n*4)}
    }
    pub type MutPtr<T> = Ptr<T,true>;
    pub type MutVoidPtr = MutPtr<std::ffi::c_void>;
    pub type ConstVoidPtr = Ptr<std::ffi::c_void,false>;
    pub trait Word:Copy {fn bits(self)->u32;fn from_bits(value:u32)->Self;}
    impl Word for u32 {fn bits(self)->u32 {self} fn from_bits(value:u32)->Self {value}}
    impl<T,const M:bool> Word for Ptr<T,M> {fn bits(self)->u32 {self.0} fn from_bits(value:u32)->Self {Ptr::from_bits(value)}}
    pub struct Mem {pub bytes:Vec<u8>,next:u32}
    impl Default for Mem {fn default()->Self {Self{bytes:vec![0xcd;1024*1024],next:4096}}}
    impl Mem {
        pub fn alloc(&mut self,n:u32)->MutVoidPtr {let p=self.next;self.next+=(n+3)&!3;MutVoidPtr::from_bits(p)}
        pub fn bytes_at_mut(&mut self,p:MutPtr<u8>,n:u32)->&mut[u8] {&mut self.bytes[p.0 as usize..(p.0+n) as usize]}
        pub fn read<T:Word,const M:bool>(&self,p:Ptr<T,M>)->T {
            T::from_bits(u32::from_le_bytes(self.bytes[p.0 as usize..p.0 as usize+4].try_into().unwrap()))
        }
        pub fn write<T:Word>(&mut self,p:MutPtr<T>,v:T) {self.bytes[p.0 as usize..p.0 as usize+4].copy_from_slice(&v.bits().to_le_bytes());}
    }
}
#[path="../../../runtime/src/libc/pthread/key.rs"]
pub mod key;
pub mod thread {
    pub fn pthread_self(env:&mut crate::Environment)->crate::mem::MutVoidPtr {
        crate::mem::MutVoidPtr::from_bits(0x80000000+env.current_thread as u32*16)
    }
}
pub mod libc {
    #[derive(Default)]
    pub struct Pthread {pub key:crate::key::State}
    #[derive(Default)]
    pub struct State {pub pthread:Pthread}
    pub mod errno {
        pub fn __error(env:&mut crate::Environment)->crate::mem::MutPtr<i32> {
            crate::mem::MutPtr::from_bits(0x90000000+env.current_thread as u32*4)
        }
    }
}
#[derive(Default)]
pub struct Environment {pub mem:mem::Mem,pub current_thread:ThreadId,pub libc_state:libc::State,pub cpu:Cpu}
#[derive(Default)]
pub struct Cpu;
impl Cpu {pub fn set_tsd_key_valid(&mut self,_key:u32,_valid:bool) {}}
#[cfg(test)]
mod tests {
    use super::{abi::GuestFunction,key::*,mem::*,Environment};
    fn new_key(env:&mut Environment)->u32 {
        let out=env.mem.alloc(4).cast();
        assert_eq!(pthread_key_create(env,out,GuestFunction(0)),0);
        env.mem.read(out)
    }
    #[test]
    fn inline_memory_and_api_values_are_shared_but_threads_are_isolated() {
        let mut env=Environment::default();let key=new_key(&mut env);
        assert_eq!(key,256);
        let main=thread_pointer(&mut env);let slot=MutPtr::<MutVoidPtr>::from_bits(main)+key;
        assert_eq!(env.mem.read(slot).to_bits(),0);
        assert_eq!(pthread_setspecific(&mut env,key,ConstVoidPtr::from_bits(0x1234)),0);
        assert_eq!(env.mem.read(slot).to_bits(),0x1234);
        env.current_thread=1;
        let worker=thread_pointer(&mut env);assert_ne!(worker,main);
        assert_eq!(pthread_getspecific(&mut env,key).to_bits(),0);
        env.mem.write(MutPtr::<MutVoidPtr>::from_bits(worker)+key,MutVoidPtr::from_bits(0x5678));
        assert_eq!(pthread_getspecific(&mut env,key).to_bits(),0x5678);
        env.current_thread=0;
        assert_eq!(pthread_getspecific(&mut env,key).to_bits(),0x1234);
        assert_eq!(env.mem.read(MutPtr::<MutVoidPtr>::from_bits(main)).to_bits(),0x80000000);
        assert_eq!(env.mem.read(MutPtr::<MutVoidPtr>::from_bits(main)+1).to_bits(),0x90000000);
        assert_eq!(env.mem.read(MutPtr::<MutVoidPtr>::from_bits(worker)+3).to_bits(),2);
    }
    #[test]
    fn deletion_clears_all_thread_tables_before_reusing_a_key() {
        let mut env=Environment::default();let key=new_key(&mut env);let mut slots=Vec::new();
        for thread in 0..4 {
            env.current_thread=thread;
            let p=MutPtr::<MutVoidPtr>::from_bits(thread_pointer(&mut env))+key;
            env.mem.write(p,MutVoidPtr::from_bits(1+thread as u32));slots.push(p);
        }
        assert_eq!(pthread_key_delete(&mut env,key),0);
        for p in slots {assert_eq!(env.mem.read(p).to_bits(),0);}
        assert_eq!(pthread_setspecific(&mut env,key,ConstVoidPtr::null()),22);
        assert_eq!(pthread_key_delete(&mut env,key),22);
        assert_eq!(new_key(&mut env),key);
        for thread in 0..4 {env.current_thread=thread;assert_eq!(pthread_getspecific(&mut env,key).to_bits(),0);}
    }
    #[test]
    fn exhaustion_and_invalid_keys_return_errors_without_overwriting_outputs() {
        let mut env=Environment::default();
        for expected in 256..768 {assert_eq!(new_key(&mut env),expected);}
        let out=env.mem.alloc(4).cast();env.mem.write(out,0xa5a5a5a5u32);
        assert_eq!(pthread_key_create(&mut env,out,GuestFunction(0)),35);
        assert_eq!(env.mem.read(out),0xa5a5a5a5u32);
        for key in [768,u32::MAX] {
            assert_eq!(pthread_setspecific(&mut env,key,ConstVoidPtr::null()),22);
            assert_eq!(pthread_getspecific(&mut env,key).to_bits(),0);
        }
    }
}
