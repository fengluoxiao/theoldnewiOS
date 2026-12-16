/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! CoreText shapes the original UTF-16 text and attribute runs. UIKit still
//! owns views, layout policy, delegates and appearance. Native CFIndex/CGFloat
//! never share storage with their ARM32 counterparts.
use super::*;
use crate::frameworks::core_foundation::cf_allocator::CFAllocatorRef;

pub(super) const LINE:u32=4;
const RUN:u32=5;
const TYPESETTER:u32=6;
const FRAMESETTER:u32=7;
const FRAME:u32=8;
pub(super) fn class_name(kind:u32)->Option<&'static str> {
    Some(match kind {LINE=>"_OldNewiOSCTLine",RUN=>"_OldNewiOSCTRun",TYPESETTER=>"_OldNewiOSCTTypesetter",
        FRAMESETTER=>"_OldNewiOSCTFramesetter",FRAME=>"_OldNewiOSCTFrame",_=>return None})
}
extern "C" {
    fn oldnewios_ct_layout_create(op:u32,base:u64,secondary:u64,data:*const u8,length:usize,
        location:i32,count:i32,offset:f64,width:f64,flags:u64)->u64;
    fn oldnewios_ct_layout_query(object:u64,kind:u32,op:u32,location:i32,count:i32,
        arg0:f64,arg1:f64,flags:u64,out:*mut f64)->f64;
    fn oldnewios_ct_layout_child(object:u64,kind:u32,index:u32)->u64;
    fn oldnewios_ct_layout_data(object:u64,kind:u32,op:u32,location:i32,count:i32,
        out:*mut f64,capacity:u32)->u32;
    fn oldnewios_ct_layout_attributes(object:u64,length:*mut u32)->*mut std::ffi::c_void;
}

fn create_layout(env:&mut Environment,op:u32,base:u64,secondary:u64,tree:Option<Value>,
    range:CFRange,offset:f64,width:f64,flags:u64,kind:u32)->id {
    if !cfg!(target_os="ios") {return nil;}
    let mut bytes=Vec::new();
    if tree.as_ref().is_some_and(|tree|plist::to_writer_binary(&mut bytes,tree).is_err()){return nil;}
    let sources=private_layout::sources(env,&[base,secondary]);
    let mut owners=Vec::new();
    for &source in &sources{for &owner in native(env,source).callback_owners.borrow().iter(){if !owners.contains(&owner){owners.push(owner);}}}
    let(handle,copies)=glyph_storage::transport::scoped(env,||unsafe{oldnewios_ct_layout_create(op,base,secondary,
        if tree.is_some(){bytes.as_ptr()}else{std::ptr::null()},bytes.len(),
        range.location,range.length,offset,width,flags)});
    private_layout::keep_copies(env,&owners,copies);
    if handle==0{log!("[CORETEXT] native layout creation failed (operation {})",op);}
    let result=wrap(env,handle,kind,false);private_layout::attach(env,result,&owners);
    for source in sources{release(env,source);}result
}
fn query(env:&mut Environment,value:id,kind:u32,op:u32,range:CFRange,a:f64,b:f64,flags:u64)->Option<(f64,[f64;6])> {
    let handle=require(env,value,kind)?;
    if !cfg!(target_os="ios"){return None;}
    let mut out=[0.0;6];
    let result=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_query(handle,kind,op,range.location,range.length,a,b,flags,out.as_mut_ptr())});
    (!result.is_nan()).then_some((result,out))
}
fn number(value:u32)->Value {Value::Integer(value.into())}
fn attributed(env:&mut Environment,value:id)->Option<codec::Encoded> {
    if value==nil{return None;}
    // An immutable copy protects all public primitive calls from mutation and
    // guest subclass reentrancy. No assumptions about NSAttributedString storage.
    let snapshot:id=msg![env;value copy];
    let result=(|| {
        let mut leases=Vec::new();
        let string:id=msg![env;snapshot string];let length:u32=msg![env;string length];
        let bytes=length.checked_mul(2)?;
        let buffer=env.mem.alloc(bytes);let range=NSRange{location:0,length};
        ()=msg![env;string getCharacters:(buffer.cast::<u16>()) range:range];
        let text=env.mem.bytes_at(buffer.cast(),bytes).to_vec();env.mem.free(buffer);
        let out:MutPtr<NSRange>=env.mem.alloc(8).cast();
        let runs=(|| {
            let mut cursor=0;let mut runs=Vec::new();
            while cursor<length {
                env.mem.write(out,NSRange{location:0,length:0});
                let attrs:id=msg![env;snapshot attributesAtIndex:cursor effectiveRange:out];
                let span=env.mem.read(out);let end=span.location.checked_add(span.length)?;
                if span.location>cursor || end<=cursor || end>length{return None;}
                let attrs=if attrs==nil{codec::node("dictionary",Value::Dictionary(plist::Dictionary::new()))}
                    else{match codec::encode_owned(env,attrs){Ok(encoded)=>{leases.extend(encoded.leases);encoded.tree},Err(error)=>{log!("[CORETEXT] unsupported text attribute: {}",error);return None;}}};
                runs.push(Value::Dictionary(plist::Dictionary::from_iter([
                    ("location",number(cursor)),("length",number(end-cursor)),("attributes",attrs)])));
                cursor=end;
            }
            Some(runs)
        })();env.mem.free(out.cast());
        Some(codec::Encoded{tree:Value::Dictionary(plist::Dictionary::from_iter([
            ("utf16",Value::Data(text)),("runs",Value::Array(runs?))])),leases})
    })();release(env,snapshot);result
}
pub(crate) fn CFAttributedStringCreate(env:&mut Environment,_allocator:CFAllocatorRef,string:id,attrs:id)->id {
    if string==nil{return nil;}
    let result:id=msg_class![env;NSAttributedString alloc];msg![env;result initWithString:string attributes:attrs]
}
pub(crate) fn CFAttributedStringCreateCopy(env:&mut Environment,_allocator:CFAllocatorRef,string:id)->id {msg![env;string copy]}
pub(crate) fn CFAttributedStringGetString(env:&mut Environment,string:id)->id {msg![env;string string]}

fn from_string(env:&mut Environment,value:id,op:u32,kind:u32,options:id)->id {
    let Some(codec::Encoded{tree,leases})=attributed(env,value)else{return nil;};
    let tree=if options==nil{tree}else{
        let Some(options)=attributes(env,options)else{return nil;};
        Value::Dictionary(plist::Dictionary::from_iter([("attributed",tree),("options",options)]))
    };
    let result=create_layout(env,op,0,0,Some(tree),CFRange::default(),0.0,0.0,0,kind);
    drop(leases);result
}
pub(crate) fn CTLineCreateWithAttributedString(env:&mut Environment,value:id)->id {from_string(env,value,1,LINE,nil)}
pub(crate) fn CTTypesetterCreateWithAttributedString(env:&mut Environment,value:id)->id {from_string(env,value,2,TYPESETTER,nil)}
fn CTTypesetterCreateWithAttributedStringAndOptions(env:&mut Environment,value:id,options:id)->id {from_string(env,value,2,TYPESETTER,options)}
pub(crate) fn CTFramesetterCreateWithAttributedString(env:&mut Environment,value:id)->id {from_string(env,value,6,FRAMESETTER,nil)}
pub(crate) fn CTTypesetterCreateLine(env:&mut Environment,value:id,range:CFRange)->id {CTTypesetterCreateLineWithOffset(env,value,range,0.0)}
fn CTTypesetterCreateLineWithOffset(env:&mut Environment,value:id,range:CFRange,offset:f64)->id {
    let Some(base)=require(env,value,TYPESETTER)else{return nil;};
    create_layout(env,3,base,0,None,range,offset,0.0,0,LINE)
}
fn CTLineCreateTruncatedLine(env:&mut Environment,value:id,width:f64,kind:u32,token:id)->id {
    let Some(base)=require(env,value,LINE)else{return nil;};
    let secondary=if token==nil{0}else{let Some(handle)=require(env,token,LINE)else{return nil;};handle};
    create_layout(env,4,base,secondary,None,CFRange::default(),0.0,width,kind as u64,LINE)
}
fn CTLineCreateJustifiedLine(env:&mut Environment,value:id,factor:f32,width:f64)->id {
    let Some(base)=require(env,value,LINE)else{return nil;};
    create_layout(env,5,base,0,None,CFRange::default(),factor as f64,width,0,LINE)
}
pub(crate) fn CTLineGetTypographicBounds(env:&mut Environment,value:id,ascent:MutPtr<f32>,descent:MutPtr<f32>,leading:MutPtr<f32>)->f64 {
    let Some((width,out))=query(env,value,LINE,0,CFRange::default(),0.0,0.0,0)else{return 0.0;};
    for (pointer,value)in[(ascent,out[0]),(descent,out[1]),(leading,out[2])] {if !pointer.is_null(){env.mem.write(pointer,value as f32);}}width
}
pub(crate) fn CTLineGetGlyphCount(env:&mut Environment,value:id)->i32 {query(env,value,LINE,1,CFRange::default(),0.0,0.0,0).map_or(0,|v|v.0 as i32)}
fn rect(out:[f64;6])->CGRect {CGRect{origin:CGPoint{x:out[0]as f32,y:out[1]as f32},size:CGSize{width:out[2]as f32,height:out[3]as f32}}}
fn CTLineGetBoundsWithOptions(env:&mut Environment,value:id,options:u32)->CGRect {
    query(env,value,LINE,3,CFRange::default(),0.0,0.0,options as u64).map_or_else(CGRect::default,|v|rect(v.1))
}
fn string_range(env:&mut Environment,value:id,kind:u32,op:u32)->CFRange {
    query(env,value,kind,op,CFRange::default(),0.0,0.0,0).map_or_else(CFRange::default,|(_,v)|CFRange{location:v[0]as i32,length:v[1]as i32})
}
fn CTLineGetStringRange(env:&mut Environment,value:id)->CFRange {string_range(env,value,LINE,2)}
fn CTLineGetTrailingWhitespaceWidth(env:&mut Environment,value:id)->f64 {query(env,value,LINE,4,CFRange::default(),0.0,0.0,0).map_or(0.0,|v|v.0)}
fn CTLineGetPenOffsetForFlush(env:&mut Environment,value:id,flush:f32,width:f64)->f64 {query(env,value,LINE,5,CFRange::default(),flush as f64,width,0).map_or(0.0,|v|v.0)}
fn CTLineGetStringIndexForPosition(env:&mut Environment,value:id,point:CGPoint)->i32 {query(env,value,LINE,6,CFRange::default(),point.x as f64,point.y as f64,0).map_or(-1,|v|v.0 as i32)}
fn CTLineGetOffsetForStringIndex(env:&mut Environment,value:id,index:i32,secondary:MutPtr<f32>)->f32 {
    let Some((offset,out))=query(env,value,LINE,7,CFRange{location:index,length:0},0.0,0.0,0)else{return 0.0;};
    if !secondary.is_null(){env.mem.write(secondary,out[0]as f32);}offset as f32
}
fn children(env:&mut Environment,value:id,kind:u32,child_kind:u32)->id {
    let Some(handle)=require(env,value,kind)else{return nil;};
    if let Some(&array)=native(env,value).children.borrow().get(&0){return array;}
    if !cfg!(target_os="ios"){return nil;}
    let count=query(env,value,kind,8,CFRange::default(),0.0,0.0,0).map_or(0,|v|v.0 as u32);
    let array:id=msg_class![env;NSMutableArray new];
    for index in 0..count {
        let handle=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_child(handle,kind,index)});
        let child=wrap(env,handle,child_kind,false);
        if child==nil{release(env,array);return nil;}
        private_layout::inherit(env,child,value);
        ()=msg![env;array addObject:child];release(env,child);
    }
    let immutable:id=msg![env;array copy];release(env,array);
    native(env,value).children.borrow_mut().insert(0,immutable);immutable
}
pub(crate) fn CTLineGetGlyphRuns(env:&mut Environment,value:id)->id {children(env,value,LINE,RUN)}
pub(crate) fn CTFrameGetLines(env:&mut Environment,value:id)->id {children(env,value,FRAME,LINE)}
fn CTRunGetGlyphCount(env:&mut Environment,value:id)->i32 {query(env,value,RUN,1,CFRange::default(),0.0,0.0,0).map_or(0,|v|v.0 as i32)}
fn CTRunGetStringRange(env:&mut Environment,value:id)->CFRange {string_range(env,value,RUN,2)}
fn CTRunGetStatus(env:&mut Environment,value:id)->u32 {query(env,value,RUN,9,CFRange::default(),0.0,0.0,0).map_or(0,|v|v.0 as u32)}
fn CTRunGetTextMatrix(env:&mut Environment,value:id)->CGAffineTransform {
    let out=query(env,value,RUN,10,CFRange::default(),0.0,0.0,0).map_or([1.0,0.0,0.0,1.0,0.0,0.0],|v|v.1);
    CGAffineTransform{a:out[0]as f32,b:out[1]as f32,c:out[2]as f32,d:out[3]as f32,tx:out[4]as f32,ty:out[5]as f32}
}
fn CTRunGetTypographicBounds(env:&mut Environment,value:id,range:CFRange,ascent:MutPtr<f32>,descent:MutPtr<f32>,leading:MutPtr<f32>)->f64 {
    let Some((width,out))=query(env,value,RUN,0,range,0.0,0.0,0)else{return 0.0;};
    for (pointer,value)in[(ascent,out[0]),(descent,out[1]),(leading,out[2])] {if !pointer.is_null(){env.mem.write(pointer,value as f32);}}width
}
fn CTRunGetAttributes(env:&mut Environment,value:id)->id {
    let Some(handle)=require(env,value,RUN)else{return nil;};
    if let Some(&attrs)=native(env,value).children.borrow().get(&1){return attrs;}
    if !cfg!(target_os="ios"){return nil;}
    let mut length=0;
    let pointer=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_attributes(handle,&mut length)});
    if pointer.is_null(){return nil;}
    let tree=unsafe{Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(pointer.cast::<u8>(),length as usize))).ok()};
    unsafe{ffi::oldnewios_ct_free(pointer);}
    let value_attrs=decode_value(env,tree);
    if value_attrs!=nil{native(env,value).children.borrow_mut().insert(1,value_attrs);}value_attrs
}
fn data(env:&mut Environment,value:id,kind:u32,op:u32,range:CFRange)->Option<Vec<f64>> {
    let handle=require(env,value,kind)?;
    if !cfg!(target_os="ios"){return None;}
    let length=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_data(handle,kind,op,range.location,range.length,std::ptr::null_mut(),0)});
    if length==u32::MAX{return None;}
    let mut out=vec![0.0;length as usize];
    let actual=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_data(handle,kind,op,range.location,range.length,out.as_mut_ptr(),length)});
    (actual==length).then_some(out)
}
macro_rules! run_data {
    ($get:ident,$pointer:ident,$op:expr,$ty:ty,$stride:expr,$convert:expr)=>{
        fn $get(env:&mut Environment,value:id,range:CFRange,out:MutPtr<$ty>) {
            if out.is_null(){return;}
            if let Some(data)=data(env,value,RUN,$op,range){
                for (index,chunk)in data.chunks_exact($stride).enumerate(){env.mem.write(out+index as u32,($convert)(chunk));}
            }
        }
        fn $pointer(env:&mut Environment,value:id)->ConstPtr<$ty> {
            if require(env,value,RUN).is_none(){return ConstPtr::null();}
            if let Some(&buffer)=native(env,value).buffers.borrow().get(&$op){return buffer.cast_const().cast();}
            let Some(data)=data(env,value,RUN,$op,CFRange::default())else{return ConstPtr::null();};
            if data.is_empty(){return ConstPtr::null();}
            let length=data.len()/$stride;
            let Some(bytes)=(length as u32).checked_mul(std::mem::size_of::<$ty>()as u32)else{return ConstPtr::null();};
            let out:MutPtr<$ty>=env.mem.alloc(bytes).cast();
            for (index,chunk)in data.chunks_exact($stride).enumerate(){env.mem.write(out+index as u32,($convert)(chunk));}
            native(env,value).buffers.borrow_mut().insert($op,out.cast());out.cast_const()
        }
    }
}
run_data!(CTRunGetGlyphs,CTRunGetGlyphsPtr,0,u16,1,|v:&[f64]|v[0]as u16);
run_data!(CTRunGetPositions,CTRunGetPositionsPtr,1,CGPoint,2,|v:&[f64]|CGPoint{x:v[0]as f32,y:v[1]as f32});
run_data!(CTRunGetAdvances,CTRunGetAdvancesPtr,2,CGSize,2,|v:&[f64]|CGSize{width:v[0]as f32,height:v[1]as f32});
run_data!(CTRunGetStringIndices,CTRunGetStringIndicesPtr,3,i32,1,|v:&[f64]|v[0]as i32);

fn suggest(env:&mut Environment,value:id,start:i32,width:f64,offset:f64,cluster:bool)->i32 {
    query(env,value,TYPESETTER,if cluster{12}else{11},CFRange{location:start,length:0},width,offset,0).map_or(0,|v|v.0 as i32)
}
fn CTTypesetterSuggestLineBreak(env:&mut Environment,value:id,start:i32,width:f64)->i32 {suggest(env,value,start,width,0.0,false)}
fn CTTypesetterSuggestClusterBreak(env:&mut Environment,value:id,start:i32,width:f64)->i32 {suggest(env,value,start,width,0.0,true)}
fn CTTypesetterSuggestLineBreakWithOffset(env:&mut Environment,value:id,start:i32,width:f64,offset:f64)->i32 {suggest(env,value,start,width,offset,false)}
fn CTTypesetterSuggestClusterBreakWithOffset(env:&mut Environment,value:id,start:i32,width:f64,offset:f64)->i32 {suggest(env,value,start,width,offset,true)}

pub(crate) fn CTFramesetterSuggestFrameSizeWithConstraints(env:&mut Environment,value:id,range:CFRange,attrs:id,constraints:CGSize,fit:MutPtr<CFRange>)->CGSize {
    let Some(base)=require(env,value,FRAMESETTER)else{return CGSize::default();};
    let options=if attrs==nil{None}else{let Some(tree)=attributes(env,attrs)else{return CGSize::default();};Some(tree)};
    let mut bytes=Vec::new();
    if options.as_ref().is_some_and(|tree|plist::to_writer_binary(&mut bytes,tree).is_err())||!cfg!(target_os="ios"){return CGSize::default();}
    extern "C" {fn oldnewios_ct_frame_size(base:u64,location:i32,length:i32,attrs:*const u8,size:usize,width:f32,height:f32,out:*mut f64)->i32;}
    let mut out=[0.0;4];
    let success=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_frame_size(base,range.location,range.length,if options.is_some(){bytes.as_ptr()}else{std::ptr::null()},bytes.len(),constraints.width,constraints.height,out.as_mut_ptr())});
    if success==0{return CGSize::default();}
    if !fit.is_null(){env.mem.write(fit,CFRange{location:out[2]as i32,length:out[3]as i32});}
    CGSize{width:out[0]as f32,height:out[1]as f32}
}
pub(crate) fn CTFramesetterCreateFrame(env:&mut Environment,value:id,range:CFRange,path:id,attrs:id)->id {
    let Some(base)=require(env,value,FRAMESETTER)else{return nil;};
    let Some(path)=crate::frameworks::core_graphics::cg_path::oldnewios_text_path(env,path)else{return nil;};
    let mut tree=plist::Dictionary::from_iter([("path",Value::Array(path.into_iter().map(Value::Real).collect()))]);
    if attrs!=nil{let Some(attrs)=attributes(env,attrs)else{return nil;};tree.insert("attributes".into(),attrs);}
    create_layout(env,7,base,0,Some(Value::Dictionary(tree)),range,0.0,0.0,0,FRAME)
}
pub(crate) fn CTFrameGetLineOrigins(env:&mut Environment,value:id,range:CFRange,out:MutPtr<CGPoint>) {
    if out.is_null(){return;}
    if let Some(values)=data(env,value,FRAME,4,range){for (index,v)in values.chunks_exact(2).enumerate(){env.mem.write(out+index as u32,CGPoint{x:v[0]as f32,y:v[1]as f32});}}
}
pub(crate) fn CTFrameGetStringRange(env:&mut Environment,value:id)->CFRange {string_range(env,value,FRAME,2)}
pub(crate) fn CTFrameGetVisibleStringRange(env:&mut Environment,value:id)->CFRange {string_range(env,value,FRAME,13)}
fn CTFramesetterGetTypesetter(env:&mut Environment,value:id)->id {
    let Some(handle)=require(env,value,FRAMESETTER)else{return nil;};
    if let Some(&value)=native(env,value).children.borrow().get(&2){return value;}
    if !cfg!(target_os="ios"){return nil;}
    let child=private_layout::scoped_object(env,value,||unsafe{oldnewios_ct_layout_child(handle,FRAMESETTER,0)});
    let result=wrap(env,child,TYPESETTER,false);private_layout::inherit(env,result,value);
    if result!=nil{native(env,value).children.borrow_mut().insert(2,result);}result
}
pub(crate) fn CTLineDraw(env:&mut Environment,value:id,context:id) {draw(env,value,context,LINE,4,CFRange::default());}
pub(crate) fn CTFrameDraw(env:&mut Environment,value:id,context:id) {draw(env,value,context,FRAME,7,CFRange::default());}
fn CTRunDraw(env:&mut Environment,value:id,context:id,range:CFRange) {draw(env,value,context,RUN,5,range);}
fn draw(env:&mut Environment,value:id,context:id,kind:u32,op:u32,range:CFRange) {
    let Some(handle)=require(env,value,kind)else{return;};
    if context==nil{return;}
    retain(env,context);
    let result=private_layout::scoped_context(env,value,|env|
        crate::frameworks::core_graphics::cg_bitmap_context::oldnewios_native_drawing::layout(env,context,handle,kind,op,range));
    release(env,context);
    if result.is_none(){
        log!("[CORETEXT] native layout drawing unavailable (operation {})",op);
    }
}
pub(crate) fn CTLineGetImageBounds(env:&mut Environment,value:id,context:id)->CGRect {image_bounds(env,value,context,LINE,CFRange::default())}
fn CTRunGetImageBounds(env:&mut Environment,value:id,context:id,range:CFRange)->CGRect {image_bounds(env,value,context,RUN,range)}
fn image_bounds(env:&mut Environment,value:id,context:id,kind:u32,range:CFRange)->CGRect {
    let Some(handle)=require(env,value,kind)else{return CGRect::default();};
    if context==nil{return query(env,value,kind,14,range,0.0,0.0,0).map_or_else(CGRect::default,|v|rect(v.1));}
    retain(env,context);
    let result=private_layout::scoped_context(env,value,|env|
        crate::frameworks::core_graphics::cg_bitmap_context::oldnewios_native_drawing::layout(env,context,handle,kind,6,range));
    release(env,context);result.unwrap_or_default()
}
macro_rules! type_id_api {($name:ident,$kind:expr)=>{fn $name(env:&mut Environment)->i32 {env.objc.get_known_class(class_name($kind).unwrap(),&mut env.mem).to_bits()as i32}};}
type_id_api!(CTLineGetTypeID,LINE);type_id_api!(CTRunGetTypeID,RUN);type_id_api!(CTTypesetterGetTypeID,TYPESETTER);
type_id_api!(CTFramesetterGetTypeID,FRAMESETTER);type_id_api!(CTFrameGetTypeID,FRAME);
pub(crate) const FUNCTIONS:FunctionExports=&[
    export_c_func!(CTLineCreateTruncatedLine(_,_,_,_)),export_c_func!(CTLineCreateJustifiedLine(_,_,_)),
    export_c_func!(CTLineGetBoundsWithOptions(_,_)),export_c_func!(CTLineGetStringRange(_)),
    export_c_func!(CTLineGetTrailingWhitespaceWidth(_)),export_c_func!(CTLineGetPenOffsetForFlush(_,_,_)),
    export_c_func!(CTLineGetStringIndexForPosition(_,_)),export_c_func!(CTLineGetOffsetForStringIndex(_,_,_)),
    export_c_func!(CTRunGetGlyphCount(_)),export_c_func!(CTRunGetAttributes(_)),export_c_func!(CTRunGetStringRange(_)),
    export_c_func!(CTRunGetStatus(_)),export_c_func!(CTRunGetTextMatrix(_)),export_c_func!(CTRunGetTypographicBounds(_,_,_,_,_)),
    export_c_func!(CTRunGetGlyphs(_,_,_)),export_c_func!(CTRunGetGlyphsPtr(_)),
    export_c_func!(CTRunGetPositions(_,_,_)),export_c_func!(CTRunGetPositionsPtr(_)),
    export_c_func!(CTRunGetAdvances(_,_,_)),export_c_func!(CTRunGetAdvancesPtr(_)),
    export_c_func!(CTRunGetStringIndices(_,_,_)),export_c_func!(CTRunGetStringIndicesPtr(_)),
    export_c_func!(CTRunGetImageBounds(_,_,_)),export_c_func!(CTRunDraw(_,_,_)),
    export_c_func!(CTTypesetterCreateWithAttributedStringAndOptions(_,_)),export_c_func!(CTTypesetterCreateLineWithOffset(_,_,_)),
    export_c_func!(CTTypesetterSuggestLineBreak(_,_,_)),export_c_func!(CTTypesetterSuggestClusterBreak(_,_,_)),
    export_c_func!(CTTypesetterSuggestLineBreakWithOffset(_,_,_,_)),export_c_func!(CTTypesetterSuggestClusterBreakWithOffset(_,_,_,_)),
    export_c_func!(CTFramesetterGetTypesetter(_)),export_c_func!(CTLineGetTypeID()),export_c_func!(CTRunGetTypeID()),
    export_c_func!(CTTypesetterGetTypeID()),export_c_func!(CTFramesetterGetTypeID()),export_c_func!(CTFrameGetTypeID()),
];
pub(crate) const CLASSES:ClassExports=objc_classes! {
    (env,this,_cmd);
    @implementation _OldNewiOSCTLine:NSObject
    - (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSCTRun:NSObject
    - (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSCTTypesetter:NSObject
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSCTFramesetter:NSObject
    - (())dealloc {dealloc(env,this);}
    @end
    @implementation _OldNewiOSCTFrame:NSObject
    - (())dealloc {dealloc(env,this);}
    @end
};
