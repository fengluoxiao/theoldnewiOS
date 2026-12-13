/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Immutable UIFontDescriptor dictionaries shared by all guest UIKit clients.
use super::*;
use crate::objc::{release, retain};

// Remaining descriptor/feature keys verified against the original image.
// The existing UIKit provider already supplies the nine float weight axes.
pub(crate) const CONSTANTS: crate::dyld::ConstantExports = &[
    ("_UIFontDescriptorOpticalSizeAttribute",crate::dyld::HostConstant::NSString("NSCTFontOpticalSizeAttribute")),
    ("_UIFontDescriptorPostScriptNameAttribute",crate::dyld::HostConstant::NSString("NSCTFontPostScriptNameAttribute")),
    ("_UIFontDescriptorVariationAttribute",crate::dyld::HostConstant::NSString("NSCTFontVariationAttribute")),
    ("_UIFontFeatureTypeIdentifierKey",crate::dyld::HostConstant::NSString("CTFeatureTypeIdentifier")),
    ("_UIFontFeatureSelectorIdentifierKey",crate::dyld::HostConstant::NSString("CTFeatureSelectorIdentifier")),
];

#[derive(Default)]
struct Descriptor {
    attributes: id,
}
impl HostObject for Descriptor {}

fn get(env: &mut Environment, attributes: id, key: &'static str) -> id {
    let key = get_static_str(env, key);
    msg![env;attributes objectForKey:key]
}
fn set(env: &mut Environment, attributes: id, key: &'static str, value: id) {
    let key = get_static_str(env, key);
    if value != nil {
        () = msg![env;attributes setObject:value forKey:key];
    } else {
        () = msg![env;attributes removeObjectForKey:key];
    }
}
fn new(env: &mut Environment, class: id, attributes: id) -> id {
    let value: id = msg![env;class alloc];
    let value: id = msg![env;value initWithFontAttributes:attributes];
    autorelease(env, value)
}
fn updated(env: &mut Environment, this: id, additions: id) -> id {
    let attributes = env.objc.borrow::<Descriptor>(this).attributes;
    let result: id = msg![env;attributes mutableCopy];
    if additions != nil {
        () = msg![env;result addEntriesFromDictionary:additions];
    }
    let class: id = msg![env;this class];
    let value = new(env, class, result);
    release(env, result);
    value
}
fn with_value(env: &mut Environment, this: id, key: &'static str, value: id) -> id {
    let additions: id = msg_class![env;NSMutableDictionary dictionary];
    set(env, additions, key, value);
    updated(env, this, additions)
}
pub(super) fn weighted(env: &mut Environment, class: id, size: CGFloat, weight: CGFloat, digits: bool) -> id {
    let base: id = msg_class![env;UIFont systemFontOfSize:size];
    let descriptor: id = msg![env;base fontDescriptor];
    let attributes: id = msg![env;descriptor fontAttributes];
    let attributes: id = msg![env;attributes mutableCopy];
    let traits: id = msg_class![env;NSMutableDictionary dictionary];
    let number: id = msg_class![env;NSNumber numberWithFloat:weight];
    set(env,traits,"NSCTFontWeightTrait",number);
    set(env,attributes,"NSCTFontTraitsAttribute",traits);
    if digits {
        let feature: id = msg_class![env;NSMutableDictionary dictionary];
        let kind: id = msg_class![env;NSNumber numberWithInt:6i32];
        let selector: id = msg_class![env;NSNumber numberWithInt:0i32];
        set(env,feature,"CTFeatureTypeIdentifier",kind);set(env,feature,"CTFeatureSelectorIdentifier",selector);
        let features: id = msg_class![env;NSArray arrayWithObject:feature];
        set(env,attributes,"NSCTFontFeatureSettingsAttribute",features);
    }
    let descriptor: id = msg_class![env;UIFontDescriptor fontDescriptorWithFontAttributes:attributes];
    release(env,attributes);
    font(env,class,descriptor,size)
}
pub(super) fn font(env: &mut Environment, class: id, descriptor: id, size: CGFloat) -> id {
    if descriptor == nil {
        return nil;
    }
    let name: id = msg![env;descriptor postscriptName];
    let traits: u32 = msg![env;descriptor symbolicTraits];
    let attributes: id = msg![env;descriptor fontAttributes];
    let style = get(env, attributes, "NSCTFontUIUsageAttribute");
    let base: id = if name != nil {
        msg_class![env;UIFont fontWithName:name size:17.0f32]
    } else if style != nil {
        msg_class![env;UIFont preferredFontForTextStyle:style]
    } else {
        msg_class![env;UIFont systemFontOfSize:17.0f32]
    };
    let base_host = env.objc.borrow::<UIFontHostObject>(base);
    let (mut kind, default_size) = (base_host.kind, base_host.size);
    let point_size: CGFloat = msg![env;descriptor pointSize];
    let size = if size > 0.0 {
        size
    } else if point_size > 0.0 {
        point_size
    } else {
        default_size
    };
    let trait_attributes = get(env, attributes, "NSCTFontTraitsAttribute");
    let weight = get(env, trait_attributes, "NSCTFontWeightTrait");
    let weight: f32 = msg![env;weight floatValue];
    let bold = traits & 2 != 0
        || weight >= 0.3
        || matches!(
            kind,
            FontKind::SansBold
                | FontKind::SansBoldItalic
                | FontKind::SerifBold
                | FontKind::SerifBoldItalic
                | FontKind::MonoBold
                | FontKind::MonoBoldItalic
        );
    let italic = traits & 1 != 0
        || matches!(
            kind,
            FontKind::SansItalic
                | FontKind::SansBoldItalic
                | FontKind::SerifItalic
                | FontKind::SerifBoldItalic
                | FontKind::MonoItalic
                | FontKind::MonoBoldItalic
        );
    let mono = traits & (1 << 10) != 0
        || matches!(
            kind,
            FontKind::MonoRegular
                | FontKind::MonoBold
                | FontKind::MonoItalic
                | FontKind::MonoBoldItalic
        );
    let serif = matches!(
        kind,
        FontKind::SerifRegular
            | FontKind::SerifBold
            | FontKind::SerifItalic
            | FontKind::SerifBoldItalic
    );
    kind = match (mono, serif, bold, italic) {
        (true, _, false, false) => FontKind::MonoRegular,
        (true, _, true, false) => FontKind::MonoBold,
        (true, _, false, true) => FontKind::MonoItalic,
        (true, _, true, true) => FontKind::MonoBoldItalic,
        (_, true, false, false) => FontKind::SerifRegular,
        (_, true, true, false) => FontKind::SerifBold,
        (_, true, false, true) => FontKind::SerifItalic,
        (_, true, true, true) => FontKind::SerifBoldItalic,
        (_, _, false, false) => FontKind::SansRegular,
        (_, _, true, false) => FontKind::SansBold,
        (_, _, false, true) => FontKind::SansItalic,
        (_, _, true, true) => FontKind::SansBoldItalic,
    };
    // Preserve all descriptor attributes (including features) even where the
    // current rasterizer only has family/weight/style fallback glyphs.
    let descriptor: id = msg![env;descriptor fontDescriptorWithSize:size];
    retain(env, descriptor);
    let value = env.objc.alloc_object(
        class,
        Box::new(UIFontHostObject {
            size,
            kind,
            descriptor,
        }),
        &mut env.mem,
    );
    autorelease(env, value)
}
pub(super) fn descriptor(env: &mut Environment, this: id) -> id {
    let host = env.objc.borrow::<UIFontHostObject>(this);
    if host.descriptor != nil {
        return host.descriptor;
    }
    let (kind, size) = (host.kind, host.size);
    let name = get_static_str(env, font_kind_to_name(kind));
    let result: id = msg_class![env;UIFontDescriptor fontDescriptorWithName:name size:size];
    let mut traits = 0u32;
    if matches!(
        kind,
        FontKind::SansBold
            | FontKind::SansBoldItalic
            | FontKind::SerifBold
            | FontKind::SerifBoldItalic
            | FontKind::MonoBold
            | FontKind::MonoBoldItalic
    ) {
        traits |= 2;
    }
    if matches!(
        kind,
        FontKind::SansItalic
            | FontKind::SansBoldItalic
            | FontKind::SerifItalic
            | FontKind::SerifBoldItalic
            | FontKind::MonoItalic
            | FontKind::MonoBoldItalic
    ) {
        traits |= 1;
    }
    if matches!(
        kind,
        FontKind::MonoRegular
            | FontKind::MonoBold
            | FontKind::MonoItalic
            | FontKind::MonoBoldItalic
    ) {
        traits |= 1 << 10;
    }
    let result: id = msg![env;result fontDescriptorWithSymbolicTraits:traits];
    retain(env, result);
    env.objc.borrow_mut::<UIFontHostObject>(this).descriptor = result;
    result
}

// The ARMv7 UIFoundation implementation returns the original value when the
// font has no text style. Styled fonts use the ratio of current/default body
// leading; neither the argument nor a missing descriptor is a zero dimension.
pub(super) fn scaled_value(env: &mut Environment, this: id, value: CGFloat) -> CGFloat {
    let descriptor = descriptor(env, this);
    let attributes: id = msg![env;descriptor fontAttributes];
    let style = get(env, attributes, "NSCTFontUIUsageAttribute");
    if style == nil {
        return value;
    }
    let baseline: id = msg_class![env;UIFontDescriptor defaultFontDescriptorWithTextStyle:style];
    let font: id = msg_class![env;UIFont fontWithDescriptor:baseline size:0.0f32];
    let normal: CGFloat = msg![env;font _bodyLeading];
    let actual: CGFloat = msg![env;this _bodyLeading];
    if normal.is_finite() && normal > 0.0 && actual.is_finite() && actual > 0.0 {
        value * actual / normal
    } else {
        value
    }
}

pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation UIFontDescriptor:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Descriptor>::default(),&mut env.mem)}
    + (id)fontDescriptorWithFontAttributes:(id)attributes{new(env,this,attributes)}
    + (id)fontDescriptorWithName:(id)name size:(CGFloat)size{
        let attrs:id=msg_class![env;NSMutableDictionary dictionary];
        set(env,attrs,"NSFontNameAttribute",name);
        let number:id=msg_class![env;NSNumber numberWithFloat:size];set(env,attrs,"NSFontSizeAttribute",number);
        new(env,this,attrs)
    }
    + (id)preferredFontDescriptorWithTextStyle:(id)style{
        let font:id=msg_class![env;UIFont preferredFontForTextStyle:style];
        let descriptor=descriptor(env,font);
        with_value(env,descriptor,"NSCTFontUIUsageAttribute",style)
    }
    // Legacy default descriptors use the standard content-size category.
    // Guest Dynamic Type scaling is not currently configured, so the default
    // and preferred category both resolve to the renderer's standard metrics.
    + (id)defaultFontDescriptorWithTextStyle:(id)style{msg![env;this preferredFontDescriptorWithTextStyle:style]}
    - (id)init{msg![env;this initWithFontAttributes:nil]}
    - (id)initWithFontAttributes:(id)attributes{
        let attrs:id=if attributes==nil{msg_class![env;NSDictionary new]}else{msg![env;attributes copy]};
        let old=std::mem::replace(&mut env.objc.borrow_mut::<Descriptor>(this).attributes,attrs);release(env,old);this
    }
    - (id)initWithCoder:(id)coder{
        let key=get_static_str(env,"UIFontDescriptorAttributes");let attrs:id=msg![env;coder decodeObjectForKey:key];
        let _:id=msg![env;this initWithFontAttributes:attrs];
        let key=get_static_str(env,"UIFontDescriptorPointSize");let has:bool=msg![env;coder containsValueForKey:key];
        if has{let size:f32=msg![env;coder decodeFloatForKey:key];let updated:id=msg![env;this fontDescriptorWithSize:size];let attrs:id=msg![env;updated fontAttributes];let _:id=msg![env;this initWithFontAttributes:attrs];}
        this
    }
    - (id)fontAttributes{env.objc.borrow::<Descriptor>(this).attributes}
    - (id)objectForKey:(id)key{let attrs=env.objc.borrow::<Descriptor>(this).attributes;msg![env;attrs objectForKey:key]}
    - (CGFloat)pointSize{let attrs=env.objc.borrow::<Descriptor>(this).attributes;let number=get(env,attrs,"NSFontSizeAttribute");msg![env;number floatValue]}
    - (id)postscriptName{let attrs=env.objc.borrow::<Descriptor>(this).attributes;get(env,attrs,"NSFontNameAttribute")}
    - (u32)symbolicTraits{let attrs=env.objc.borrow::<Descriptor>(this).attributes;let traits=get(env,attrs,"NSCTFontTraitsAttribute");let number=get(env,traits,"NSCTFontSymbolicTrait");msg![env;number unsignedIntValue]}
    - (id)fontDescriptorByAddingAttributes:(id)attributes{updated(env,this,attributes)}
    - (id)fontDescriptorWithSize:(CGFloat)size{let number:id=msg_class![env;NSNumber numberWithFloat:size];with_value(env,this,"NSFontSizeAttribute",number)}
    - (id)fontDescriptorWithFamily:(id)family{with_value(env,this,"NSFontFamilyAttribute",family)}
    - (id)fontDescriptorWithFace:(id)face{with_value(env,this,"NSFontFaceAttribute",face)}
    - (id)fontDescriptorWithSymbolicTraits:(u32)traits{
        let attrs=env.objc.borrow::<Descriptor>(this).attributes;let old=get(env,attrs,"NSCTFontTraitsAttribute");
        let values:id=if old==nil{msg_class![env;NSMutableDictionary new]}else{msg![env;old mutableCopy]};
        let number:id=msg_class![env;NSNumber numberWithUnsignedInt:traits];set(env,values,"NSCTFontSymbolicTrait",number);
        let result=with_value(env,this,"NSCTFontTraitsAttribute",values);release(env,values);result
    }
    - (id)copyWithZone:(NSZonePtr)_zone{retain(env,this)}
    - (bool)isEqual:(id)other{
        if this==other{return true;}if other==nil{return false;}
        let class=env.objc.get_known_class("UIFontDescriptor",&mut env.mem);let valid:bool=msg![env;other isKindOfClass:class];if !valid{return false;}
        let left=env.objc.borrow::<Descriptor>(this).attributes;let right:id=msg![env;other fontAttributes];msg![env;left isEqual:right]
    }
    - (u32)hash{let attrs=env.objc.borrow::<Descriptor>(this).attributes;msg![env;attrs hash]}
    - (())dealloc{let attrs=env.objc.borrow::<Descriptor>(this).attributes;release(env,attrs);env.objc.dealloc_object(this,&mut env.mem);}
    @end
};
