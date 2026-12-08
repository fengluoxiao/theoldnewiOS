/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Adapt the return convention of the pinned Apple libstdc++ constructors.
//! Modern callers chain operations using the constructor's returned `this`.
//! Preserve real construction and ownership; only adapt its return convention.
//! This also applies when a derived exception constructor immediately installs
//! its own vtable after constructing the std::runtime_error base.
#![allow(non_snake_case)]
use crate::abi::{CallFromHost, GuestFunction};
use crate::dyld::{export_c_func, FunctionExports};
use crate::Environment;

fn original(env: &Environment, symbol: &str) -> GuestFunction {
    let address = env
        .bins
        .iter()
        .filter(|bin| bin.name.starts_with("libstdc++."))
        .find_map(|bin| bin.exported_symbols.get(symbol))
        .copied()
        .unwrap_or_else(|| panic!("Missing bundled constructor: {symbol}"));
    GuestFunction::from_addr_with_thumb_bit(address)
}

macro_rules! adapters {
    (@type $arg:ident) => { u32 };
    ($($name:ident($($arg:ident),*);)*) => {
        $(fn $name(env: &mut Environment, this: u32, $($arg: u32),*) -> u32 {
            let function = original(env, concat!("_", stringify!($name)));
            let _: u32 = function.call_from_host(env, (this, $($arg,)*));
            this
        })*
        pub const FUNCTIONS: FunctionExports = &[
            $(export_c_func!($name(u32, $(adapters!(@type $arg)),*)),)*
        ];
    };
}

adapters! {
    _ZNSt13runtime_errorC1ERKSs(message);
    _ZNSt13runtime_errorC2ERKSs(message);
    _ZNSsC1EPKcRKSaIcE(text, allocator);
    _ZNSsC2EPKcRKSaIcE(text, allocator);
    _ZNSsC1EPKcmRKSaIcE(text, length, allocator);
    _ZNSsC2EPKcmRKSaIcE(text, length, allocator);
    _ZNSsC1ERKSaIcE(allocator);
    _ZNSsC2ERKSaIcE(allocator);
    _ZNSsC1ERKSs(source);
    _ZNSsC2ERKSs(source);
    _ZNSsC1ERKSsmm(source, position, length);
    _ZNSsC2ERKSsmm(source, position, length);
    _ZNSsC1ERKSsmmRKSaIcE(source, position, length, allocator);
    _ZNSsC2ERKSsmmRKSaIcE(source, position, length, allocator);
    _ZNSsC1EmcRKSaIcE(count, character, allocator);
    _ZNSsC2EmcRKSaIcE(count, character, allocator);
    _ZNSsC1IN9__gnu_cxx17__normal_iteratorIPcSsEEEET_S4_RKSaIcE(begin, end, allocator);
    _ZNSsC2IN9__gnu_cxx17__normal_iteratorIPcSsEEEET_S4_RKSaIcE(begin, end, allocator);
    _ZNSsC1IPKcEET_S2_RKSaIcE(begin, end, allocator);
    _ZNSsC2IPKcEET_S2_RKSaIcE(begin, end, allocator);
    _ZNSsC1IPcEET_S1_RKSaIcE(begin, end, allocator);
    _ZNSsC2IPcEET_S1_RKSaIcE(begin, end, allocator);
}

pub fn is_adapter(symbol: &str) -> bool {
    (symbol.starts_with("__ZNSsC") || symbol.starts_with("__ZNSt13runtime_errorC"))
        && FUNCTIONS.iter().any(|(name, _)| *name == symbol)
}
