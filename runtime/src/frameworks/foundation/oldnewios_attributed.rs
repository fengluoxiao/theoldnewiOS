/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! UTF-16 attribute runs and paragraph values. Arbitrary attributes are retained;
//! UILabel's current renderer applies the first run's font/color/paragraph style.
use super::{ns_string, NSRange, NSUInteger};
use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstVoidPtr, MutPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, Class, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
#[derive(Clone, Copy)]
struct Run {
    start: u32,
    end: u32,
    attributes: id,
}
#[derive(Default)]
struct Attributed {
    text: id,
    runs: Vec<Run>,
}
impl HostObject for Attributed {}
mod measurement;
use measurement::{DrawingContext, Shadow};
/// NSString's UIKit drawing defaults are independent of UILabel defaults.
pub(crate) fn from_drawing_string(env: &mut Environment, text: id, attrs: id) -> id {
    let attrs: id = if attrs == nil {
        msg_class![env;NSMutableDictionary new]
    } else {
        msg![env;attrs mutableCopy]
    };
    let key = ns_string::get_static_str(env, "NSFont");
    let font: id = msg![env;attrs objectForKey:key];
    if font == nil {
        let font: id = msg_class![env;UIFont systemFontOfSize:12.0f32];
        () = msg![env;attrs setObject:font forKey:key];
    }
    let value: id = msg_class![env;NSAttributedString alloc];
    let value: id = msg![env;value initWithString:text attributes:attrs];
    release(env, attrs);
    value
}
fn clear(env: &mut Environment, this: id) {
    let h = env.objc.borrow_mut::<Attributed>(this);
    let old = std::mem::take(h);
    release(env, old.text);
    for run in old.runs {
        release(env, run.attributes);
    }
}
fn initialize(env: &mut Environment, this: id, text: id, attributes: id) -> id {
    assert_ne!(text, nil, "NSAttributedString requires a string");
    let text: id = msg![env;text copy];
    let length: u32 = msg![env;text length];
    let attributes: id = if attributes == nil {
        msg_class![env;NSDictionary new]
    } else {
        msg![env;attributes copy]
    };
    clear(env, this);
    let h = env.objc.borrow_mut::<Attributed>(this);
    h.text = text;
    if length > 0 {
        h.runs = vec![Run {
            start: 0,
            end: length,
            attributes,
        }];
    } else {
        release(env, attributes);
    }
    this
}
fn copy_from(env: &mut Environment, this: id, other: id) {
    let h = env.objc.borrow::<Attributed>(other);
    let (text, runs) = (h.text, h.runs.clone());
    retain(env, text);
    for run in &runs {
        retain(env, run.attributes);
    }
    clear(env, this);
    *env.objc.borrow_mut::<Attributed>(this) = Attributed { text, runs };
}
fn copy(env: &mut Environment, this: id, mutable: bool) -> id {
    let class = env.objc.get_known_class(
        if mutable {
            "NSMutableAttributedString"
        } else {
            "NSAttributedString"
        },
        &mut env.mem,
    );
    let value = env
        .objc
        .alloc_object(class, Box::<Attributed>::default(), &mut env.mem);
    copy_from(env, value, this);
    value
}
fn checked_range(env: &mut Environment, this: id, r: &NSRange) -> (u32, u32) {
    let text = env.objc.borrow::<Attributed>(this).text;
    let length: u32 = msg![env;text length];
    let end = r
        .location
        .checked_add(r.length)
        .expect("attribute range overflow");
    assert!(end <= length);
    (r.location, end)
}
fn attributes(env: &mut Environment, this: id, index: u32, out: MutPtr<NSRange>) -> id {
    let run = *env
        .objc
        .borrow::<Attributed>(this)
        .runs
        .iter()
        .find(|r| r.start <= index && index < r.end)
        .expect("attribute index out of bounds");
    if !out.is_null() {
        env.mem.write(
            out,
            NSRange {
                location: run.start,
                length: run.end - run.start,
            },
        );
    }
    run.attributes
}
/// Equality is over UTF-16 text and attribute values, not storage/run identity.
/// Use the public primitives so guest subclasses can supply their own storage.
fn equal(env: &mut Environment, this: id, other: id) -> bool {
    if this == other {
        return true;
    }
    if other == nil {
        return false;
    }
    let text: id = msg![env;this string];
    let other_text: id = msg![env;other string];
    if !msg![env;text isEqualToString:other_text] {
        return false;
    }
    let length: NSUInteger = msg![env;text length];
    let ranges: MutPtr<NSRange> = env.mem.alloc(16).cast();
    let mut index = 0;
    let mut same = true;
    while index < length {
        let left: id = msg![env;this attributesAtIndex:index effectiveRange:ranges];
        let right: id = msg![env;other attributesAtIndex:index effectiveRange:(ranges + 1)];
        if left != right && !msg![env;left isEqualToDictionary:right] {
            same = false;
            break;
        }
        let a: NSRange = env.mem.read(ranges);
        let b: NSRange = env.mem.read(ranges + 1);
        let end_a = a
            .location
            .checked_add(a.length)
            .expect("attribute range overflow");
        let end_b = b
            .location
            .checked_add(b.length)
            .expect("attribute range overflow");
        // Adjacent equal runs need not have been coalesced in either object.
        assert!(a.location <= index && index < end_a);
        assert!(b.location <= index && index < end_b);
        index = end_a.min(end_b).min(length);
    }
    env.mem.free(ranges.cast());
    same
}
fn change(env: &mut Environment, this: id, r: NSRange, values: id, key: id, replace: bool) {
    let (a, b) = checked_range(env, this, &r);
    if a == b {
        return;
    }
    let old = env.objc.borrow::<Attributed>(this).runs.clone();
    let mut next = Vec::new();
    for run in old {
        if run.end <= a || run.start >= b {
            retain(env, run.attributes);
            next.push(run);
            continue;
        }
        if run.start < a {
            retain(env, run.attributes);
            next.push(Run {
                start: run.start,
                end: a,
                attributes: run.attributes,
            });
        }
        let attrs: id = if replace {
            if values == nil {
                msg_class![env;NSMutableDictionary new]
            } else {
                msg![env;values mutableCopy]
            }
        } else {
            msg![env;(run.attributes) mutableCopy]
        };
        if !replace && values != nil {
            () = msg![env;attrs addEntriesFromDictionary:values];
        }
        if key != nil {
            () = msg![env;attrs removeObjectForKey:key];
        }
        let immutable: id = msg![env;attrs copy];
        release(env, attrs);
        next.push(Run {
            start: run.start.max(a),
            end: run.end.min(b),
            attributes: immutable,
        });
        if run.end > b {
            retain(env, run.attributes);
            next.push(Run {
                start: b,
                end: run.end,
                attributes: run.attributes,
            });
        }
    }
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Attributed>(this).runs, next);
    for run in old {
        release(env, run.attributes);
    }
}
#[derive(Clone, Copy, PartialEq)]
struct Paragraph {
    alignment: i32,
    line_break: i32,
    direction: i32,
    line_spacing: f32,
    spacing: f32,
    before: f32,
    min_height: f32,
    max_height: f32,
    multiple: f32,
    head: f32,
    first: f32,
    tail: f32,
}
impl Default for Paragraph {
    fn default() -> Self {
        Self {
            alignment: 4,
            line_break: 0,
            direction: -1,
            line_spacing: 0.0,
            spacing: 0.0,
            before: 0.0,
            min_height: 0.0,
            max_height: 0.0,
            multiple: 0.0,
            head: 0.0,
            first: 0.0,
            tail: 0.0,
        }
    }
}
impl HostObject for Paragraph {}
fn paragraph_copy(env: &mut Environment, this: id, mutable: bool) -> id {
    let value = *env.objc.borrow::<Paragraph>(this);
    let class = env.objc.get_known_class(
        if mutable {
            "NSMutableParagraphStyle"
        } else {
            "NSParagraphStyle"
        },
        &mut env.mem,
    );
    env.objc.alloc_object(class, Box::new(value), &mut env.mem)
}
fn drawing(env: &mut Environment, this: id) -> (id, id, id, i32, i32) {
    let h = env.objc.borrow::<Attributed>(this);
    let (text, attrs) = (h.text, h.runs.first().map_or(nil, |r| r.attributes));
    let key = ns_string::get_static_str(env, "NSFont");
    let mut font: id = msg![env;attrs objectForKey:key];
    if font == nil {
        font = msg_class![env;UIFont systemFontOfSize:17.0f32];
    }
    let key = ns_string::get_static_str(env, "NSColor");
    let mut color: id = msg![env;attrs objectForKey:key];
    if color == nil {
        color = msg_class![env;UIColor blackColor];
    }
    let key = ns_string::get_static_str(env, "NSParagraphStyle");
    let paragraph: id = msg![env;attrs objectForKey:key];
    let alignment: i32 = msg![env;paragraph alignment];
    let line_break: i32 = msg![env;paragraph lineBreakMode];
    (text, font, color, alignment, line_break)
}
fn enumerate(
    env: &mut Environment,
    this: id,
    key: Option<id>,
    range: NSRange,
    options: u32,
    block: ConstVoidPtr,
) {
    let (start, end) = checked_range(env, this, &range);
    assert!(
        !block.is_null(),
        "NSAttributedString enumeration requires a block"
    );
    let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
    assert_ne!(invoke, 0);
    let invoke = GuestFunction::from_addr_with_thumb_bit(invoke);
    // Retain each callback value before entering guest code: reentrant edits
    // to a mutable string must not release the runs still being enumerated.
    let runs = env.objc.borrow::<Attributed>(this).runs.clone();
    let mut segments: Vec<(u32, u32, id)> = Vec::new();
    for run in runs {
        let (lo, hi) = (run.start.max(start), run.end.min(end));
        if lo >= hi {
            continue;
        }
        let value = if let Some(key) = key {
            msg![env;(run.attributes) objectForKey:key]
        } else {
            run.attributes
        };
        if options & (1 << 20) == 0 {
            if let Some(&(_, previous_end, previous)) = segments.last() {
                let equal = previous == value
                    || (previous != nil && value != nil && msg![env;previous isEqual:value]);
                if previous_end == lo && equal {
                    segments.last_mut().unwrap().1 = hi;
                    continue;
                }
            }
        }
        retain(env, value);
        segments.push((lo, hi, value));
    }
    if options & 2 != 0 {
        segments.reverse();
    }
    let stop: MutPtr<u8> = env.mem.alloc_and_write(0u8);
    for &(lo, hi, value) in &segments {
        let range = NSRange {
            location: lo,
            length: hi - lo,
        };
        let _: () = invoke.call_from_host(env, (block, value, range, stop));
        if env.mem.read(stop) != 0 {
            break;
        }
    }
    env.mem.free(stop.cast());
    for (_, _, value) in segments {
        release(env, value);
    }
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation NSStringDrawingContext:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {
    let state=DrawingContext{actual:1.0,..Default::default()};
    env.objc.alloc_object(this,Box::new(state),&mut env.mem)
}
- (f32)minimumScaleFactor {env.objc.borrow::<DrawingContext>(this).minimum}
- (())setMinimumScaleFactor:(f32)value {env.objc.borrow_mut::<DrawingContext>(this).minimum=value;}
- (f32)actualScaleFactor {env.objc.borrow::<DrawingContext>(this).actual}
- (CGRect)totalBounds {env.objc.borrow::<DrawingContext>(this).bounds}
- (u32)maximumNumberOfLines {env.objc.borrow::<DrawingContext>(this).lines}
- (())setMaximumNumberOfLines:(u32)value {env.objc.borrow_mut::<DrawingContext>(this).lines=value;}
- (bool)wrapsForTruncationMode {env.objc.borrow::<DrawingContext>(this).wraps}
- (())setWrapsForTruncationMode:(bool)value {env.objc.borrow_mut::<DrawingContext>(this).wraps=value;}
- (bool)wantsBaselineOffset {env.objc.borrow::<DrawingContext>(this).wants_baseline}
- (())setWantsBaselineOffset:(bool)value {env.objc.borrow_mut::<DrawingContext>(this).wants_baseline=value;}
- (f32)baselineOffset {env.objc.borrow::<DrawingContext>(this).baseline}
- (f32)firstBaselineOffset {env.objc.borrow::<DrawingContext>(this).baseline}
- (bool)cachesLayout {env.objc.borrow::<DrawingContext>(this).caches}
- (())setCachesLayout:(bool)value {env.objc.borrow_mut::<DrawingContext>(this).caches=value;}
@end
@implementation NSShadow:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Shadow>::default(),&mut env.mem)}
- (CGSize)shadowOffset {env.objc.borrow::<Shadow>(this).offset}
- (())setShadowOffset:(CGSize)value {env.objc.borrow_mut::<Shadow>(this).offset=value;}
- (f32)shadowBlurRadius {env.objc.borrow::<Shadow>(this).blur}
- (())setShadowBlurRadius:(f32)value {env.objc.borrow_mut::<Shadow>(this).blur=value;}
- (id)shadowColor {env.objc.borrow::<Shadow>(this).color}
- (())setShadowColor:(id)value {
    retain(env,value);
    let old=std::mem::replace(&mut env.objc.borrow_mut::<Shadow>(this).color,value);
    release(env,old);
}
- (id)copyWithZone:(NSZonePtr)_zone {
    let state=*env.objc.borrow::<Shadow>(this);
    retain(env,state.color);
    let class=env.objc.get_known_class("NSShadow",&mut env.mem);
    env.objc.alloc_object(class,Box::new(state),&mut env.mem)
}
- (())dealloc {
    let color=env.objc.borrow::<Shadow>(this).color;
    release(env,color);
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation NSAttributedString:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Attributed>::default(),&mut env.mem)}
- (id)init {
    // Document parsers build the result by appending to an empty string.
    let empty=ns_string::get_static_str(env,"");
    initialize(env,this,empty,nil)
}
- (id)initWithString:(id)text {initialize(env,this,text,nil)}
- (id)initWithString:(id)text attributes:(id)attrs {initialize(env,this,text,attrs)}
- (id)initWithAttributedString:(id)other {copy_from(env,this,other);this}
- (id)string {env.objc.borrow::<Attributed>(this).text}
- (NSUInteger)length {let text=env.objc.borrow::<Attributed>(this).text;msg![env;text length]}
- (NSUInteger)hash {
    // Equal attributed strings must hash equally after copy/mutableCopy.
    // Attributes may collide; isEqual: resolves different attribute values.
    let text: id = msg![env;this string];
    msg![env;text hash]
}
- (bool)isEqual:(id)other {
    let class: Class = msg_class![env;NSAttributedString class];
    if !msg![env;other isKindOfClass:class] {return false;}
    msg![env;this isEqualToAttributedString:other]
}
- (bool)isEqualToAttributedString:(id)other {equal(env,this,other)}
- (CGSize)size {let(text,font,_,_,_)=drawing(env,this);let length:u32=msg![env;text length];if length==0{CGSize::default()}else{msg![env;text sizeWithFont:font]}}
- (CGRect)boundingRectWithSize:(CGSize)limit options:(u32)options context:(id)context {
    #[cfg(target_os = "ios")]
    if let Some(rect)=measurement::layout(env,this,limit,options,context,None){return rect;}
    let(text,font,_,_,mode)=drawing(env,this);let size:CGSize=msg![env;text sizeWithFont:font constrainedToSize:limit lineBreakMode:mode];CGRect{origin:CGPoint::default(),size}
}
- (())drawAtPoint:(CGPoint)point {let(text,font,color,_,_)=drawing(env,this);()=msg![env;color setFill];let _:CGSize=msg![env;text drawAtPoint:point withFont:font];}
- (())drawInRect:(CGRect)rect {let(text,font,color,alignment,mode)=drawing(env,this);()=msg![env;color setFill];let _:CGSize=msg![env;text drawInRect:rect withFont:font lineBreakMode:mode alignment:alignment];}
- (())drawWithRect:(CGRect)rect options:(u32)options context:(id)context {
    if !(rect.size.width>0.0 && rect.size.height>0.0) {return;}
    #[cfg(target_os = "ios")]
    if measurement::layout(env,this,rect.size,options,context,Some(rect.origin)).is_some(){return;}
    ()=msg![env;this drawInRect:rect];
}
- (id)attributesAtIndex:(NSUInteger)index effectiveRange:(MutPtr<NSRange>)out {attributes(env,this,index,out)}
- (id)attribute:(id)key atIndex:(NSUInteger)index effectiveRange:(MutPtr<NSRange>)out {let attrs=attributes(env,this,index,out);msg![env;attrs objectForKey:key]}
- (())enumerateAttribute:(id)key inRange:(NSRange)range options:(NSUInteger)options usingBlock:(ConstVoidPtr)block {enumerate(env,this,Some(key),range,options,block)}
- (())enumerateAttributesInRange:(NSRange)range options:(NSUInteger)options usingBlock:(ConstVoidPtr)block {enumerate(env,this,None,range,options,block)}
- (id)attributedSubstringFromRange:(NSRange)r {
    let(a,b)=checked_range(env,this,&r);let text=env.objc.borrow::<Attributed>(this).text;
    let substring:id=msg![env;text substringWithRange:r];let value:id=msg_class![env;NSMutableAttributedString alloc];
    let value:id=msg![env;value initWithString:substring];
    let runs=env.objc.borrow::<Attributed>(this).runs.clone();
    for run in runs {let lo=run.start.max(a);let hi=run.end.min(b);if lo<hi{let range=NSRange{location:lo-a,length:hi-lo};()=msg![env;value setAttributes:(run.attributes) range:range];}}
    let immutable=copy(env,value,false);release(env,value);autorelease(env,immutable)
}
- (id)copyWithZone:(NSZonePtr)_zone {copy(env,this,false)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone {copy(env,this,true)}
- (())dealloc {clear(env,this);env.objc.dealloc_object(this,&mut env.mem)}
@end
@implementation NSMutableAttributedString:NSAttributedString
- (())setAttributes:(id)attrs range:(NSRange)r {change(env,this,r,attrs,nil,true)}
- (())addAttributes:(id)attrs range:(NSRange)r {change(env,this,r,attrs,nil,false)}
- (())addAttribute:(id)key value:(id)value range:(NSRange)r {let attrs:id=msg_class![env;NSDictionary dictionaryWithObject:value forKey:key];change(env,this,r,attrs,nil,false)}
- (())removeAttribute:(id)key range:(NSRange)r {change(env,this,r,nil,key,false)}
- (())setAttributedString:(id)other {copy_from(env,this,other)}
- (())appendAttributedString:(id)other {
    let text=env.objc.borrow::<Attributed>(this).text;let length:u32=msg![env;text length];
    if length==0 {copy_from(env,this,other);return;}
    let h=env.objc.borrow::<Attributed>(other);let(other_text,runs)=(h.text,h.runs.clone());
    let joined:id=msg![env;text stringByAppendingString:other_text];let joined:id=msg![env;joined copy];
    for run in &runs {retain(env,run.attributes);}
    let h=env.objc.borrow_mut::<Attributed>(this);h.text=joined;h.runs.extend(runs.into_iter().map(|r|Run{start:r.start+length,end:r.end+length,attributes:r.attributes}));release(env,text);
}
@end
@implementation NSParagraphStyle:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Paragraph>::default(),&mut env.mem)}
+ (id)defaultParagraphStyle {let value:id=msg![env;this new];autorelease(env,value)}
- (i32)alignment {env.objc.borrow::<Paragraph>(this).alignment}
- (i32)lineBreakMode {env.objc.borrow::<Paragraph>(this).line_break}
- (i32)baseWritingDirection {env.objc.borrow::<Paragraph>(this).direction}
- (f32)lineSpacing {env.objc.borrow::<Paragraph>(this).line_spacing}
- (f32)paragraphSpacing {env.objc.borrow::<Paragraph>(this).spacing}
- (f32)paragraphSpacingBefore {env.objc.borrow::<Paragraph>(this).before}
- (f32)minimumLineHeight {env.objc.borrow::<Paragraph>(this).min_height}
- (f32)maximumLineHeight {env.objc.borrow::<Paragraph>(this).max_height}
- (f32)lineHeightMultiple {env.objc.borrow::<Paragraph>(this).multiple}
- (f32)headIndent {env.objc.borrow::<Paragraph>(this).head}
- (f32)firstLineHeadIndent {env.objc.borrow::<Paragraph>(this).first}
- (f32)tailIndent {env.objc.borrow::<Paragraph>(this).tail}
- (id)copyWithZone:(NSZonePtr)_zone {paragraph_copy(env,this,false)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone {paragraph_copy(env,this,true)}
@end
@implementation NSMutableParagraphStyle:NSParagraphStyle
- (())setAlignment:(i32)value {env.objc.borrow_mut::<Paragraph>(this).alignment=value}
- (())setLineBreakMode:(i32)value {env.objc.borrow_mut::<Paragraph>(this).line_break=value}
- (())setBaseWritingDirection:(i32)value {env.objc.borrow_mut::<Paragraph>(this).direction=value}
- (())setLineSpacing:(f32)value {env.objc.borrow_mut::<Paragraph>(this).line_spacing=value}
- (())setParagraphSpacing:(f32)value {env.objc.borrow_mut::<Paragraph>(this).spacing=value}
- (())setParagraphSpacingBefore:(f32)value {env.objc.borrow_mut::<Paragraph>(this).before=value}
- (())setMinimumLineHeight:(f32)value {env.objc.borrow_mut::<Paragraph>(this).min_height=value}
- (())setMaximumLineHeight:(f32)value {env.objc.borrow_mut::<Paragraph>(this).max_height=value}
- (())setLineHeightMultiple:(f32)value {env.objc.borrow_mut::<Paragraph>(this).multiple=value}
- (())setHeadIndent:(f32)value {env.objc.borrow_mut::<Paragraph>(this).head=value}
- (())setFirstLineHeadIndent:(f32)value {env.objc.borrow_mut::<Paragraph>(this).first=value}
- (())setTailIndent:(f32)value {env.objc.borrow_mut::<Paragraph>(this).tail=value}
@end
};
