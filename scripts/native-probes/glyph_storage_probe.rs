// CI-only independent native/guest data and ownership contracts. Not a UI test.
use crate::mem::{SafeWrite,guest_size_of};
use std::sync::atomic::{AtomicU32,Ordering::SeqCst};
static CI_GLYPH_FREES:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_ALLOCS:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_ARMED:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_MAIN_YIELD:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_BG_YIELD:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_MAIN_DONE:AtomicU32=AtomicU32::new(0);
static CI_GLYPH_BG_RESULT:AtomicU32=AtomicU32::new(0);
const CI_LAYOUT:crate::objc::oldnewios_layout::GuestLayout=crate::objc::oldnewios_layout::GuestLayout{size:32,ivars:&[
    crate::objc::oldnewios_layout::GuestIvar{name:"_ciChildren",encoding:"@",offset:28,size:4,alignment:2},
]};
fn ci_children(env:&mut Environment,value:id)->id{
    let slot=(value.cast::<u8>()+28).cast();let current:id=env.mem.read(slot);
    if current!=nil{return current;}
    let children:id=msg_class![env;NSMutableArray new];env.mem.write(slot,children);children
}
fn ci_fields(env:&Environment,value:id)->Fields{env.mem.read((value.cast::<u8>()+4).cast())}
fn ci_array<T:SafeRead+SafeWrite+Copy>(env:&mut Environment,values:&[T])->MutPtr<T>{
    let out=env.mem.alloc((values.len()as u32).checked_mul(guest_size_of::<T>()).unwrap()).cast();
    for(index,&value)in values.iter().enumerate(){env.mem.write(out+index as u32,value);}out
}
fn ci_store(env:&mut Environment,value:id,fields:Fields){env.mem.write((value.cast::<u8>()+4).cast(),fields);}
fn ci_free(env:&mut Environment,fields:Fields){
    for pointer in [fields.glyphs.cast(),fields.advances.cast(),fields.props.cast(),fields.indexes.cast(),fields.absorbed.cast()]{
        if !pointer.is_null(){env.mem.free(pointer);}
    }
}
fn ci_make(env:&mut Environment,source:Option<(id,CFRange)>)->id{
    CI_GLYPH_ALLOCS.fetch_add(1,SeqCst);
    let value:id=msg_class![env;OldNewiOSGlyphTestInterface new];
    let (glyphs,advances,props,indexes,absorbed)=if let Some((source,range))=source {
        let f=ci_fields(env,source);let count=f.count as u32;
        let a=usize::try_from(range.location).unwrap();let b=a+usize::try_from(range.length).unwrap();
        assert!(b<=count as usize);
        (read(env,f.glyphs,count).unwrap()[a..b].to_vec(),read(env,f.advances,count).unwrap()[a..b].to_vec(),
         read(env,f.props,count).unwrap()[a..b].to_vec(),read(env,f.indexes,count).unwrap()[a..b].to_vec(),
         read(env,f.absorbed,count).unwrap()[a..b].to_vec())
    }else{(vec![10,20,30],vec![CGSize{width:1.0,height:0.0};3],vec![0;3],vec![-1,2,70000],vec![0;3])};
    let fields=Fields{count:glyphs.len()as i32,glyphs:ci_array(env,&glyphs),advances:ci_array(env,&advances),
        props:ci_array(env,&props),indexes:ci_array(env,&indexes),absorbed:ci_array(env,&absorbed)};
    ci_store(env,value,fields);value
}
fn ci_insert(env:&mut Environment,value:id,range:CFRange){
    let f=ci_fields(env,value);let count=u32::try_from(f.count).unwrap();
    let index=usize::try_from(range.location).unwrap();let length=usize::try_from(range.length).unwrap();
    assert!(index<=count as usize);
    macro_rules! insert {($field:ident,$default:expr)=>{{
        let mut a=read(env,f.$field,count).unwrap();a.splice(index..index,std::iter::repeat_n($default,length));ci_array(env,&a)
    }}}
    let next=Fields{count:f.count.checked_add(range.length).unwrap(),glyphs:insert!(glyphs,0u16),
        advances:insert!(advances,CGSize::default()),props:insert!(props,0u32),
        indexes:insert!(indexes,-1i32),absorbed:insert!(absorbed,0i32)};
    ci_store(env,value,next);ci_free(env,f);
}
pub(crate) const CI_CLASSES:ClassExports=objc_classes!{
(env,this,_cmd);
@implementation OldNewiOSGlyphTestInterface: CTGlyphStorageInterface
@guest_layout CI_LAYOUT;
- (MutVoidPtr)createCopy:(CFRange)range {
    let child=ci_make(env,Some((this,range)));let children=ci_children(env,this);
    ()=msg![env;children addObject:child];let copy=create(env,child);release(env,child);copy.cast()
}
- (())setGlyphID:(u16)value forIndex:(i32)index {
    if CI_GLYPH_ARMED.load(SeqCst)==1 {
        if env.current_thread==0&&CI_GLYPH_MAIN_YIELD.swap(1,SeqCst)==0 {
            env.sleep(std::time::Duration::from_millis(10));
        }else if env.current_thread!=0&&CI_GLYPH_BG_YIELD.swap(1,SeqCst)==0 {
            // Keep the worker's native callback suspended until the main
            // call finishes. Native callback scopes must survive non-LIFO
            // coroutine completion and select the right guest Environment.
            while CI_GLYPH_MAIN_DONE.load(SeqCst)==0 {env.sleep(std::time::Duration::from_millis(1));}
        }
    }
    let f=ci_fields(env,this);env.mem.write(f.glyphs+index as u32,value);
}
- (())setAdvance:(CGSize)value forIndex:(i32)index {let f=ci_fields(env,this);env.mem.write(f.advances+index as u32,value);}
- (())setProps:(u32)value forIndex:(i32)index {let f=ci_fields(env,this);env.mem.write(f.props+index as u32,value);}
- (())setAbsorbedCount:(i32)value forIndex:(i32)index {let f=ci_fields(env,this);env.mem.write(f.absorbed+index as u32,value);}
- (())setStringIndex:(i32)value forIndex:(i32)index {let f=ci_fields(env,this);env.mem.write(f.indexes+index as u32,value);}
- (())insertGlyphs:(CFRange)range {ci_insert(env,this,range);}
- (())dealloc {
    let children:id=env.mem.read((this.cast::<u8>()+28).cast());release(env,children);
    let f=ci_fields(env,this);ci_free(env,f);CI_GLYPH_FREES.fetch_add(1,SeqCst);env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
extern "C" {fn oldnewios_ci_glyph_storage(handle:u64)->u32;}
fn ci_glyph_case(env:&mut Environment,main:bool)->u32{
    let original=ci_make(env,None);
    let base=env.objc.get_known_class("CTGlyphStorageInterface",&mut env.mem);
    let derived=env.objc.get_known_class("OldNewiOSGlyphTestInterface",&mut env.mem);
    assert_eq!(env.objc.class_instance_size(base),28);
    assert_eq!(env.objc.class_instance_size(derived),32);
    assert_eq!(env.mem.read(env.objc.guest_ivar_offset_cell(derived,"_advances").unwrap()),12);
    let storage=create(env,original);assert_ne!(storage,nil);
    assert_eq!(interface(env,storage),original);
    let handle=env.objc.require_host_object::<Storage>(storage).handle;
    if main {
        let f:crate::dyld::HostFunction=&(ci_glyph_background as fn(&mut Environment,MutVoidPtr)->MutVoidPtr);
        let entry=env.dyld.create_guest_function(&mut env.mem,"CI concurrent glyph callback",f);
        env.new_thread(entry,MutVoidPtr::null(),crate::mem::Mem::SECONDARY_THREAD_DEFAULT_STACK_SIZE);
        CI_GLYPH_ARMED.store(1,SeqCst);
    }
    let(result,copies)=scoped(env,||unsafe{oldnewios_ci_glyph_storage(handle)});
    if main{CI_GLYPH_MAIN_DONE.store(1,SeqCst);CI_GLYPH_ARMED.store(0,SeqCst);}
    add_copies(env,storage,copies);
    assert_eq!(result,0x7f,"Native glyph data/cache/copy flags were {:#x}",result);
    sync(env,storage);
    let f=ci_fields(env,interface(env,storage));assert_eq!(f.count,4);
    assert_eq!(env.mem.read(f.glyphs+1),0xfff0);
    assert_eq!(env.mem.read(f.props+1),0xf1234567);
    assert_eq!(env.mem.read(f.indexes+1),70000);
    assert_eq!(env.mem.read(f.absorbed+1),3);
    let width=env.mem.read(f.advances+1).width;assert_eq!(width,1.25);
    release(env,storage);release(env,original);result
}
fn ci_glyph_background(env:&mut Environment,_context:MutVoidPtr)->MutVoidPtr {
    let result=ci_glyph_case(env,false);CI_GLYPH_BG_RESULT.store(result,SeqCst);MutVoidPtr::null()
}
pub(crate) fn ci_glyph_storage(env:&mut Environment){
    for value in [&CI_GLYPH_FREES,&CI_GLYPH_ALLOCS,&CI_GLYPH_ARMED,&CI_GLYPH_MAIN_YIELD,
        &CI_GLYPH_BG_YIELD,&CI_GLYPH_MAIN_DONE,&CI_GLYPH_BG_RESULT]{value.store(0,SeqCst);}
    ci_glyph_case(env,true);
    let until=std::time::Instant::now()+std::time::Duration::from_secs(5);
    while CI_GLYPH_BG_RESULT.load(SeqCst)==0 {
        assert!(std::time::Instant::now()<until,"Concurrent native glyph fixture timed out");
        env.sleep(std::time::Duration::from_millis(1));
    }
    assert_eq!(CI_GLYPH_BG_RESULT.load(SeqCst),0x7f);
    assert_eq!(CI_GLYPH_MAIN_YIELD.load(SeqCst),1);assert_eq!(CI_GLYPH_BG_YIELD.load(SeqCst),1);
    // The original storage borrows its interface. Keep the storage alive
    // while its interface is released; neither a cycle nor a recycled guest
    // address may turn this into a reference to a different object.
    let original=ci_make(env,None);let storage=create(env,original);assert_ne!(storage,nil);
    let before=CI_GLYPH_FREES.load(SeqCst);release(env,original);
    assert_eq!(CI_GLYPH_FREES.load(SeqCst),before+1);assert_eq!(interface(env,storage),nil);
    let replacement=ci_make(env,None);assert_eq!(interface(env,storage),nil);
    release(env,storage);release(env,replacement);
    assert!(CI_GLYPH_ALLOCS.load(SeqCst)>=4);
    assert_eq!(CI_GLYPH_FREES.load(SeqCst),CI_GLYPH_ALLOCS.load(SeqCst));
    super::super::mutable_layout::ci_mutable_callbacks(env);
    eprintln!("[CI-GLYPH-STORAGE-TEST] native storage, inherited28-byte guest layout, scalar cache identity, structural edits, copy ownership and interleaved native callbacks passed");
}
