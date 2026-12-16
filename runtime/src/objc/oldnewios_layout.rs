/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Declared guest instance storage for lower-framework ABI bridges. Host-side
//! bookkeeping does not replace the memory compiled subclasses access.
use super::{ClassHostObject,ObjC};
use crate::mem::{ConstPtr,GuestUSize,Mem,MutPtr};

pub struct GuestIvar {
    pub name:&'static str,
    pub encoding:&'static str,
    pub offset:u32,
    pub size:u32,
    /// log2(alignment), as in Darwin's ivar_t.
    pub alignment:u32,
}
pub struct GuestLayout {pub size:u32,pub ivars:&'static [GuestIvar]}

pub(super) fn install(class:&mut ClassHostObject,layout:&GuestLayout,mem:&mut Mem) {
    assert!(!class.is_metaclass);
    assert!(layout.size>=class.instance_start,"Declared ABI overlaps superclass storage");
    let mut ranges=Vec::new();
    for ivar in layout.ivars {
        let alignment=1u32.checked_shl(ivar.alignment).expect("Invalid guest ivar alignment");
        let types=super::oldnewios_signature::encoding::method_types(&format!("{}@:",ivar.encoding))
            .expect("Invalid declared guest ivar encoding");
        assert_eq!(types[0].size,ivar.size,"Declared guest ivar width disagrees with its encoding");
        assert_eq!(types[0].align,alignment,"Declared guest ivar alignment disagrees with its encoding");
        let end=ivar.offset.checked_add(ivar.size).expect("Guest ivar size overflow");
        assert!(ivar.size>0&&ivar.offset>=class.instance_start&&end<=layout.size);
        assert_eq!(ivar.offset%alignment,0,"Misaligned guest ivar");
        assert!(ranges.iter().all(|&(start,stop)|end<=start||ivar.offset>=stop),"Overlapping guest ivars");
        assert!(!class.ivars.contains_key(ivar.name),"Duplicate guest ivar name");
        ranges.push((ivar.offset,end));
        let offset=mem.alloc_and_write(ivar.offset).cast_const();
        let name=mem.alloc_and_write_cstr(ivar.name.as_bytes()).cast_const();
        let encoding=mem.alloc_and_write_cstr(ivar.encoding.as_bytes()).cast_const();
        // The same 20-byte ARM32 ivar_t that binary class metadata provides.
        // Runtime introspection and linked _OBJC_IVAR offset cells share it.
        let record:MutPtr<u32>=mem.alloc(20).cast();
        for (index,value)in [offset.to_bits(),name.to_bits(),encoding.to_bits(),ivar.alignment,ivar.size].into_iter().enumerate(){
            mem.write(record+index as u32,value);
        }
        class.ivars.insert(ivar.name.into(),(offset,ivar.alignment));
        class.ivar_metadata.insert(ivar.name.into(),record.cast_const().cast());
    }
    class.instance_size=layout.size;
}

impl ObjC {
    pub(crate) fn guest_ivar_offset_cell(&self,class:super::Class,name:&str)->Option<ConstPtr<GuestUSize>> {
        let mut class=class;
        while class!=super::nil {
            let host=self.get_host_object(class)?.as_any().downcast_ref::<ClassHostObject>()?;
            if let Some(&(offset,_))=host.ivars.get(name){return Some(offset);}
            class=host.superclass;
        }
        None
    }
}
