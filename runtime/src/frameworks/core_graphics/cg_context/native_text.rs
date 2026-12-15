/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Native font handles stay independent of UIFontHostObject and rusttype's
//! glyph numbering. Preserve the actual Quartz text state and owned references.
use super::*;
use crate::frameworks::core_graphics::CGSize;
use crate::frameworks::core_text::native_fonts::{self, FONT, GRAPHICS};
use crate::mem::ConstVoidPtr;
use crate::objc::nil;

pub(crate) fn set_font(env:&mut Environment,context:CGContextRef,font:CGFontRef)->bool {
    if context==nil{return true;}
    let Some((_,kind))=native_fonts::object(env,font)else{return false;};
    let owned=match kind {
        GRAPHICS=>CGFontRetain(env,font),
        FONT=>native_fonts::copy_graphics(env,font),
        _=>return false,
    };
    if owned==nil{return true;}
    let old=std::mem::replace(&mut env.objc.borrow_mut::<CGContextHostObject>(context).font,owned);
    CGFontRelease(env,old);true
}
pub(crate) fn show_at_point(env:&mut Environment,context:CGContextRef,x:f32,y:f32,glyphs:ConstPtr<u16>,count:u32)->bool {
    if context==nil{return true;}
    let font=env.objc.borrow::<CGContextHostObject>(context).font;
    draw(env,context,font,0,glyphs,ConstVoidPtr::null(),count,Some([x,y]))
}
pub(crate) fn show_at_positions(env:&mut Environment,context:CGContextRef,glyphs:ConstPtr<u16>,positions:ConstPtr<CGPoint>,count:u32)->bool {
    if context==nil{return true;}
    let font=env.objc.borrow::<CGContextHostObject>(context).font;
    draw(env,context,font,1,glyphs,positions.cast(),count,None)
}
pub(crate) fn show_with_advances(env:&mut Environment,context:CGContextRef,glyphs:ConstPtr<u16>,advances:ConstPtr<CGSize>,count:u32)->bool {
    if context==nil{return true;}
    let font=env.objc.borrow::<CGContextHostObject>(context).font;
    draw(env,context,font,2,glyphs,advances.cast(),count,None)
}
pub(crate) fn ct_draw(env:&mut Environment,font:crate::objc::id,glyphs:ConstPtr<u16>,positions:ConstPtr<CGPoint>,count:u32,context:CGContextRef) {
    if !draw(env,context,font,3,glyphs,positions.cast(),count,None) {
        log!("[CORETEXT] native CTFontDrawGlyphs unavailable for the given font/context");
    }
}
fn draw(env:&mut Environment,context:CGContextRef,font:CGFontRef,operation:u32,glyphs:ConstPtr<u16>,locations:ConstVoidPtr,count:u32,point:Option<[f32;2]>)->bool {
    if context==nil{return true;}
    let Some((handle,kind))=native_fonts::object(env,font)else{return false;};
    if !matches!(kind,FONT|GRAPHICS){return false;}
    let Some(glyph_bytes)=count.checked_mul(2)else{return true;};
    if count>0 && env.mem.get_bytes_fallible(glyphs.cast(),glyph_bytes).is_none(){return true;}
    let glyphs:Vec<u16>=(0..count).map(|i|env.mem.read(glyphs+i)).collect();
    let points=if let Some(point)=point{point.to_vec()}else{
        let Some(bytes)=count.checked_mul(8)else{return true;};
        if count>0 && env.mem.get_bytes_fallible(locations.cast(),bytes).is_none(){return true;}
        (0..count*2).map(|i|env.mem.read(locations.cast::<f32>()+i)).collect()
    };
    if native_fonts::is_zero(env,font){
        if let Some([x,y])=point {
            let h=env.objc.borrow_mut::<CGContextHostObject>(context);
            let matrix=h.text_transform.get_or_insert(CGAffineTransformIdentity);matrix.tx=x;matrix.ty=y;
        }
        return true;
    }
    if !super::super::cg_bitmap_context::oldnewios_native_drawing::text(env,context,
        handle,kind,operation,&glyphs,&points) {
        log!("[CORETEXT] native Quartz glyph drawing failed for operation {}",operation);
    }
    true
}
