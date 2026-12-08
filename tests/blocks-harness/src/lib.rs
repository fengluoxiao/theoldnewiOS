//! Production ARM32 Blocks ownership APIs. Local ABI evidence, not an app test.
#![allow(dead_code)]
use std::collections::HashMap;
pub mod mem {
    use std::{marker::PhantomData, ops::Add};
    pub struct Ptr<T, const MUT: bool>(u32, PhantomData<T>);
    impl<T, const M: bool> Copy for Ptr<T, M> {}
    impl<T, const M: bool> Clone for Ptr<T, M> {
        fn clone(&self) -> Self {
            *self
        }
    }
    impl<T, const M: bool> Ptr<T, M> {
        pub fn from_bits(value: u32) -> Self {
            Self(value, PhantomData)
        }
        pub fn to_bits(self) -> u32 {
            self.0
        }
        pub fn null() -> Self {
            Self::from_bits(0)
        }
        pub fn is_null(self) -> bool {
            self.0 == 0
        }
        pub fn cast<U>(self) -> Ptr<U, M> {
            Ptr::from_bits(self.0)
        }
        pub fn cast_mut(self) -> Ptr<T, true> {
            Ptr::from_bits(self.0)
        }
        pub fn cast_const(self) -> Ptr<T, false> {
            Ptr::from_bits(self.0)
        }
    }
    impl<T, const M: bool> Add<u32> for Ptr<T, M> {
        type Output = Self;
        fn add(self, n: u32) -> Self {
            Self::from_bits(self.0 + n * 4)
        }
    }
    pub type MutPtr<T> = Ptr<T, true>;
    pub type MutVoidPtr = MutPtr<std::ffi::c_void>;
    pub type ConstVoidPtr = Ptr<std::ffi::c_void, false>;
    pub trait Word: Copy {
        fn bits(self) -> u32;
        fn from_bits(value: u32) -> Self;
    }
    impl Word for u32 {
        fn bits(self) -> u32 {
            self
        }
        fn from_bits(value: u32) -> Self {
            value
        }
    }
    impl<T, const M: bool> Word for Ptr<T, M> {
        fn bits(self) -> u32 {
            self.0
        }
        fn from_bits(value: u32) -> Self {
            Ptr::from_bits(value)
        }
    }
    pub struct Mem {
        pub bytes: Vec<u8>,
        next: u32,
        pub freed: Vec<u32>,
    }
    impl Default for Mem {
        fn default() -> Self {
            Self {
                bytes: vec![0xcd; 1024 * 1024],
                next: 4096,
                freed: Vec::new(),
            }
        }
    }
    impl Mem {
        pub fn alloc(&mut self, n: u32) -> MutVoidPtr {
            let p = self.next;
            self.next += (n + 3) & !3;
            MutVoidPtr::from_bits(p)
        }
        pub fn bytes_at_mut(&mut self, p: MutPtr<u8>, n: u32) -> &mut [u8] {
            &mut self.bytes[p.0 as usize..(p.0 + n) as usize]
        }
        pub fn bytes_at<T, const M: bool>(&self, p: Ptr<T, M>, n: u32) -> &[u8] {
            &self.bytes[p.0 as usize..(p.0 + n) as usize]
        }
        pub fn memmove(&mut self, d: MutVoidPtr, s: ConstVoidPtr, n: u32) {
            self.bytes
                .copy_within(s.0 as usize..(s.0 + n) as usize, d.0 as usize);
        }
        pub fn free(&mut self, p: MutVoidPtr) {
            assert!(!self.freed.contains(&p.0));
            self.freed.push(p.0);
        }
        pub fn read<T: Word, const M: bool>(&self, p: Ptr<T, M>) -> T {
            T::from_bits(u32::from_le_bytes(
                self.bytes[p.0 as usize..p.0 as usize + 4]
                    .try_into()
                    .unwrap(),
            ))
        }
        pub fn write<T: Word>(&mut self, p: MutPtr<T>, v: T) {
            self.bytes[p.0 as usize..p.0 as usize + 4].copy_from_slice(&v.bits().to_le_bytes());
        }
    }
}
pub mod objc {
    pub enum Object {}
    #[allow(non_camel_case_types)]
    pub type id = crate::mem::MutPtr<Object>;
    #[derive(Default)]
    pub struct ObjC;
    impl ObjC {
        pub fn get_known_class(&mut self, _name: &str, _mem: &mut crate::mem::Mem) -> id {
            id::from_bits(0xabc0)
        }
    }
    pub fn retain(env: &mut crate::Environment, object: id) -> id {
        if !object.is_null() {
            *env.objects.entry(object.to_bits()).or_default() += 1;
        }
        object
    }
    pub fn release(env: &mut crate::Environment, object: id) {
        if !object.is_null() {
            let count = env.objects.get_mut(&object.to_bits()).unwrap();
            assert!(*count > 0);
            *count -= 1;
        }
    }
}
pub mod abi {
    use crate::{
        mem::{ConstVoidPtr, MutVoidPtr},
        objc::id,
        Environment,
    };
    pub struct GuestFunction(pub u32);
    impl GuestFunction {
        pub fn from_addr_with_thumb_bit(address: u32) -> Self {
            Self(address)
        }
    }
    pub trait CallFromHost<R, A> {
        fn call_from_host(&self, env: &mut Environment, args: A) -> R;
    }
    impl CallFromHost<(), (MutVoidPtr, ConstVoidPtr)> for GuestFunction {
        fn call_from_host(&self, env: &mut Environment, (d, s): (MutVoidPtr, ConstVoidPtr)) {
            env.copies += 1;
            let f = env.copy_helpers[&self.0];
            f(env, d, s);
        }
    }
    impl CallFromHost<(), (ConstVoidPtr,)> for GuestFunction {
        fn call_from_host(&self, env: &mut Environment, (b,): (ConstVoidPtr,)) {
            env.disposes += 1;
            let f = env.dispose_helpers[&self.0];
            f(env, b);
        }
    }
    impl CallFromHost<(), (id,)> for GuestFunction {
        fn call_from_host(&self, env: &mut Environment, (b,): (id,)) {
            env.invoked.push(b.to_bits());
        }
    }
}
#[derive(Default)]
pub struct Environment {
    pub mem: mem::Mem,
    pub objc: objc::ObjC,
    pub objects: HashMap<u32, u32>,
    pub copy_helpers: HashMap<u32, fn(&mut Environment, mem::MutVoidPtr, mem::ConstVoidPtr)>,
    pub dispose_helpers: HashMap<u32, fn(&mut Environment, mem::ConstVoidPtr)>,
    pub copies: u32,
    pub disposes: u32,
    pub invoked: Vec<u32>,
}
#[path = "../../../runtime/src/libc/blocks/abi.rs"]
pub mod blocks;
#[cfg(test)]
mod tests;
