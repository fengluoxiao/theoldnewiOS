/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Original glyph-interface memory ABI. Original subclasses own the arrays
//! and override the mutators; the abstract base does not invent glyph data.
use super::*;
use crate::{dyld::{ConstantExports,HostConstant},objc::oldnewios_layout::{GuestLayout,GuestIvar}};
pub(crate) mod transport;
pub(crate) use transport::thread_switched;

pub(crate) const LAYOUT:GuestLayout=GuestLayout{size:28,ivars:&[
    GuestIvar{name:"_glyphCount",encoding:"l",offset:4,size:4,alignment:2},
    GuestIvar{name:"_glyphs",encoding:"^S",offset:8,size:4,alignment:2},
    GuestIvar{name:"_advances",encoding:"^{CGSize=ff}",offset:12,size:4,alignment:2},
    GuestIvar{name:"_props",encoding:"^I",offset:16,size:4,alignment:2},
    GuestIvar{name:"_stringIndexes",encoding:"^i",offset:20,size:4,alignment:2},
    GuestIvar{name:"_absorbedCounts",encoding:"^i",offset:24,size:4,alignment:2},
]};

fn offset(env:&mut Environment,name:&str)->ConstVoidPtr {
    let class=env.objc.get_known_class("CTGlyphStorageInterface",&mut env.mem);
    env.objc.guest_ivar_offset_cell(class,name).expect("Missing glyph interface ivar").cast()
}
pub(crate) const CONSTANTS:ConstantExports=&[
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._glyphCount",HostConstant::Custom(|env|offset(env,"_glyphCount"))),
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._glyphs",HostConstant::Custom(|env|offset(env,"_glyphs"))),
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._advances",HostConstant::Custom(|env|offset(env,"_advances"))),
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._props",HostConstant::Custom(|env|offset(env,"_props"))),
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._stringIndexes",HostConstant::Custom(|env|offset(env,"_stringIndexes"))),
    ("_OBJC_IVAR_$_CTGlyphStorageInterface._absorbedCounts",HostConstant::Custom(|env|offset(env,"_absorbedCounts"))),
];
pub(crate) const CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation CTGlyphStorageInterface: NSObject
@guest_layout LAYOUT;
// Verified abstract base behavior in the original image: createCopy returns
// NULL; the other thirteen methods return without touching any storage.
// Dispatch must still call actual subclass overrides, never these directly.
- (MutVoidPtr)createCopy:(CFRange)_range {MutVoidPtr::null()}
- (())getCustomAdvance:(MutPtr<CGSize>)_out forIndex:(i32)_index {}
- (())setGlyphID:(u16)_glyph forIndex:(i32)_index {}
- (())setAdvance:(CGSize)_advance forIndex:(i32)_index {}
- (())setProps:(u32)_props forIndex:(i32)_index {}
- (())setAbsorbedCount:(i32)_count forIndex:(i32)_index {}
- (())setStringIndex:(i32)_string_index forIndex:(i32)_index {}
- (())swapGlyph:(i32)_index withIndex:(i32)_other {}
- (())moveGlyphsTo:(i32)_index from:(CFRange)_range {}
- (())insertGlyphs:(CFRange)_range {}
- (())initGlyphStack:(i32)_capacity {}
- (())pushGlyph:(i32)_index {}
- (())popGlyph:(i32)_index {}
- (())disposeGlyphStack {}
@end
@implementation _OldNewiOSCTGlyphStorage: NSObject
- (())dealloc {transport::dealloc(env,this);}
@end
};
fn CTGlyphStorageCreateMutableWithInterface(env:&mut Environment,
    _allocator:crate::frameworks::core_foundation::cf_allocator::CFAllocatorRef,interface:id)->id {
    transport::create(env,interface)
}
fn CTGlyphStorageGetInterface(env:&mut Environment,value:id)->MutVoidPtr {
    if value==nil{MutVoidPtr::null()}else{transport::interface(env,value).cast()}
}
fn CTGlyphStorageGetRefCon(env:&mut Environment,value:id)->MutVoidPtr {CTGlyphStorageGetInterface(env,value)}
fn CTGlyphStorageSyncWithInterface(env:&mut Environment,value:id){if value!=nil{transport::sync(env,value);}}
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTGlyphStorageCreateMutableWithInterface(_,_)),
    export_c_func!(CTGlyphStorageGetInterface(_)),export_c_func!(CTGlyphStorageGetRefCon(_)),
    export_c_func!(CTGlyphStorageSyncWithInterface(_)),
];
