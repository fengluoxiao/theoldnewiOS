// Included only in the native CI host. Exercises exported ARM32 trampolines,
// actual iOS27 shaping, mutable run arrays, Get ownership and cache invalidation.
pub(crate) fn ci_private_text(env:&mut Environment){
    use crate::abi::{CallFromHost,GuestFunction};
    use crate::frameworks::foundation::ns_string;
    fn export(env:&mut Environment,name:&str)->GuestFunction{
        env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,name).expect("Private text export absent")
    }
    fn width(env:&mut Environment,line:id)->f64{
        layout::CTLineGetTypographicBounds(env,line,MutPtr::null(),MutPtr::null(),MutPtr::null())
    }
    let font_name=ns_string::get_static_str(env,"Helvetica");
    let font=api::CTFontCreateWithName(env,font_name,16.0,ConstVoidPtr::null());assert_ne!(font,nil);
    let key=ns_string::get_static_str(env,"NSFont");
    let attrs:id=msg_class![env;NSDictionary dictionaryWithObject:font forKey:key];
    let string=ns_string::get_static_str(env,"Hello שלום 😀");
    let attributed:id=msg_class![env;NSAttributedString alloc];
    let attributed:id=msg![env;attributed initWithString:string attributes:attrs];
    let source=layout::CTLineCreateWithAttributedString(env,attributed);assert_ne!(source,nil);
    release(env,attributed);release(env,font);
    let baseline_width=width(env,source);assert!(baseline_width>10.0);
    let source_count=layout::CTLineGetGlyphCount(env,source);assert!(source_count>3);
    let runs=layout::CTLineGetGlyphRuns(env,source);assert_ne!(runs,nil);
    let count:u32=msg![env;runs count];assert!(count>=2,"Expected actual native RTL/font-fallback runs");
    let mutable:id=msg![env;runs mutableCopy];
    let create=export(env,"_CTLineCreateWithRunArray");let rebuilt:id=create.call_from_host(env,(mutable,));assert_ne!(rebuilt,nil);
    assert!((width(env,rebuilt)-baseline_width).abs()<0.01);
    assert_eq!(layout::CTLineGetGlyphCount(env,rebuilt),source_count);
    let run:id=msg![env;runs objectAtIndex:0u32];retain(env,run);
    let range=env.mem.alloc_and_write(CFRange{location:-1,length:-1});
    let get=export(env,"_CTRunGetGlyphStorage");let storage:id=get.call_from_host(env,(run,range));assert_ne!(storage,nil);
    let second:id=get.call_from_host(env,(run,range));assert_eq!(storage,second);
    let range_value=env.mem.read(range);assert!(range_value.location>=0&&range_value.length>0);
    retain(env,storage);env.mem.free(range.cast());
    let initial=export(env,"_CTRunGetInitialAdvance");let advance:CGSize=initial.call_from_host(env,(run,));
    let(w,h)=(advance.width,advance.height);assert!(w.is_finite()&&h.is_finite());
    let sync_run=export(env,"_CTRunSyncWithStorage");let _:()=sync_run.call_from_host(env,(run,));
    for name in ["_CTLineSuggestLineBreakWithOffset","_CTLineSuggestClusterBreakWithOffset"]{
        let f=export(env,name);let n:i32=f.call_from_host(env,(source,0i32,baseline_width*0.75,0.0f64));
        assert!(n>0&&n<=13,"Native line break was {}",n);
    }
    let offset=export(env,"_CTLineCreateFromLineWithOffset");
    let derived:id=offset.call_from_host(env,(source,CFRange::default(),0.0f64));assert_ne!(derived,nil);
    assert_eq!(layout::CTLineGetGlyphCount(env,derived),source_count);
    let justify=export(env,"_CTLineCreateJustifiedLineWithOptions");
    let justified:id=justify.call_from_host(env,(source,1.0f32,baseline_width+50.0,0u32));assert_ne!(justified,nil);
    assert!(width(env,justified).is_finite());release(env,derived);release(env,justified);
    // Original CTLine copies run references at construction. Mutating the
    // input array must not replace its runs when the line is synchronized.
    let cached=layout::CTLineGetGlyphRuns(env,rebuilt);retain(env,cached);
    ()=msg![env;mutable removeLastObject];
    let sync_line=export(env,"_CTLineSyncWithRuns");let _:()=sync_line.call_from_host(env,(rebuilt,));
    assert_eq!(layout::CTLineGetGlyphCount(env,rebuilt),source_count);
    let refreshed=layout::CTLineGetGlyphRuns(env,rebuilt);let remaining:u32=msg![env;refreshed count];assert_eq!(remaining,count);
    release(env,source);release(env,rebuilt);release(env,mutable);release(env,cached);release(env,run);
    // The Get-rule object's explicit retain survives the original line, run
    // array and independently retained run. No native pointer is guest data.
    assert_ne!(transport::native_handle(env,storage),0);release(env,storage);
    eprintln!("[CI-PRIVATE-TEXT-TEST] native shaping, nine ARM32 exports, storage identity, run-array snapshot, sync and retained-child ownership passed");
}
