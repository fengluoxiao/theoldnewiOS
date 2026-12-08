//! Real production ARC API bodies with an ownership/pool model. Not an iOS app test.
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
    }
    impl Default for Mem {
        fn default() -> Self {
            Self {
                bytes: vec![0xcd; 1024 * 1024],
                next: 4096,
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
    pub fn retain(env: &mut crate::Environment, object: id) -> id {
        if !object.is_null() {
            *env.refs.get_mut(&object.to_bits()).unwrap() += 1;
        }
        object
    }
    pub fn autorelease(env: &mut crate::Environment, object: id) -> id {
        if !object.is_null() {
            env.pools
                .get_mut(&env.thread)
                .unwrap()
                .last_mut()
                .unwrap()
                .1
                .push(object.to_bits());
        }
        object
    }
    pub fn release(env: &mut crate::Environment, object: id) {
        if object.is_null() {
            return;
        }
        let token = object.to_bits();
        if let Some(index) = env
            .pools
            .get(&env.thread)
            .and_then(|p| p.iter().position(|p| p.0 == token))
        {
            let pools: Vec<_> = env
                .pools
                .get_mut(&env.thread)
                .unwrap()
                .drain(index..)
                .collect();
            for (_, objects) in pools.into_iter().rev() {
                for object in objects {
                    release(env, id::from_bits(object));
                }
            }
        } else {
            let refs = env.refs.get_mut(&token).unwrap();
            assert!(*refs > 0);
            *refs -= 1;
            if *refs == 0 {
                env.destroyed.push(token);
            }
        }
    }
    macro_rules! model_msg_class {[$env:expr;NSAutoreleasePool new]=>{$env.push_pool()};}
    pub(crate) use model_msg_class as msg_class;
}
#[derive(Default)]
pub struct Environment {
    mem: mem::Mem,
    thread: usize,
    refs: HashMap<u32, u32>,
    pools: HashMap<usize, Vec<(u32, Vec<u32>)>>,
    destroyed: Vec<u32>,
}
impl Environment {
    fn object(&mut self) -> objc::id {
        let p = self.mem.alloc(4);
        self.refs.insert(p.to_bits(), 1);
        p.cast()
    }
    fn push_pool(&mut self) -> objc::id {
        let p = self.mem.alloc(4);
        self.pools
            .entry(self.thread)
            .or_default()
            .push((p.to_bits(), Vec::new()));
        p.cast()
    }
}
#[path = "../../../runtime/src/objc/arc.rs"]
pub mod arc;
#[cfg(test)]
mod tests {
    use super::{arc, mem::MutVoidPtr, objc, Environment};
    #[test]
    fn callee_autorelease_caller_retain_preserves_identity_and_ownership_after_pool_drain() {
        let mut env = Environment::default();
        let token = arc::pool_push(&mut env);
        let object = env.object();
        let returned = arc::autorelease_return(&mut env, object);
        assert_eq!(returned.to_bits(), object.to_bits());
        assert_eq!(
            arc::retain_return(&mut env, returned).to_bits(),
            object.to_bits()
        );
        assert_eq!(env.refs[&object.to_bits()], 2);
        arc::pool_pop(&mut env, token);
        assert_eq!(env.refs[&object.to_bits()], 1);
        assert!(env.destroyed.is_empty());
        objc::release(&mut env, object);
        assert_eq!(env.destroyed, vec![object.to_bits()]);
    }
    #[test]
    fn retain_autorelease_return_balances_its_temporary_ownership_and_accepts_nil() {
        let mut env = Environment::default();
        let token = arc::pool_push(&mut env);
        let object = env.object();
        assert_eq!(
            arc::retain_autorelease_return(&mut env, object).to_bits(),
            object.to_bits()
        );
        assert_eq!(env.refs[&object.to_bits()], 2);
        arc::pool_pop(&mut env, token);
        assert_eq!(env.refs[&object.to_bits()], 1);
        assert!(arc::retain_return(&mut env, objc::id::null()).is_null());
        assert!(arc::autorelease_return(&mut env, objc::id::null()).is_null());
        assert!(arc::retain_autorelease_return(&mut env, objc::id::null()).is_null());
        arc::pool_pop(&mut env, MutVoidPtr::null());
    }
    #[test]
    fn zero_argument_push_and_nested_pool_pop_are_thread_local() {
        let push: fn(&mut Environment) -> MutVoidPtr = arc::pool_push;
        let mut env = Environment::default();
        let outer = push(&mut env);
        let a = env.object();
        arc::autorelease_return(&mut env, a);
        let inner = push(&mut env);
        let b = env.object();
        arc::autorelease_return(&mut env, b);
        env.thread = 1;
        let worker = push(&mut env);
        let c = env.object();
        arc::autorelease_return(&mut env, c);
        env.thread = 0;
        arc::pool_pop(&mut env, inner);
        assert_eq!(env.destroyed, vec![b.to_bits()]);
        arc::pool_pop(&mut env, outer);
        assert_eq!(env.destroyed, vec![b.to_bits(), a.to_bits()]);
        assert_eq!(env.refs[&c.to_bits()], 1);
        env.thread = 1;
        arc::pool_pop(&mut env, worker);
        assert_eq!(env.refs[&c.to_bits()], 0);
    }
}
