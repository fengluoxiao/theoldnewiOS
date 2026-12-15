/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
use super::*;

#[derive(Default)]
pub(super) struct DrawingContext {
    pub minimum: f32,
    pub actual: f32,
    pub bounds: CGRect,
    pub lines: u32,
    pub wraps: bool,
    pub wants_baseline: bool,
    pub baseline: f32,
    pub caches: bool,
}
impl HostObject for DrawingContext {}

#[derive(Default, Clone, Copy)]
pub(super) struct Shadow {
    pub color: id,
    pub offset: CGSize,
    pub blur: f32,
}
impl HostObject for Shadow {}

#[cfg(target_os = "ios")]
pub(super) fn layout(
    env: &mut Environment,
    string: id,
    limit: CGSize,
    options: u32,
    context: id,
    origin: Option<CGPoint>,
) -> Option<CGRect> {
    use crate::frameworks::{
        core_graphics::{cg_color, cg_context, cg_image},
        uikit::ui_graphics,
    };
    use plist::{Dictionary, Value};
    extern "C" {
        fn oldnewios_text_bounds(
            data: *const u8,
            length: usize,
            width: f32,
            height: f32,
            options: u32,
            minimum: f32,
            result: *mut f32,
            pixels: *mut u8,
            pixel_width: u32,
            pixel_height: u32,
        ) -> u8;
    }
    let defaults = DrawingContext::default();
    let settings = if context == nil {
        &defaults
    } else {
        env.objc
            .get_host_object(context)?
            .as_any()
            .downcast_ref::<DrawingContext>()?
    };
    let minimum = settings.minimum;
    let mut input = Dictionary::new();
    input.insert("lines".into(), Value::Integer(settings.lines.into()));
    input.insert("wraps".into(), Value::Boolean(settings.wraps));
    input.insert("baseline".into(), Value::Boolean(settings.wants_baseline));
    let target = if origin.is_some() {
        let target = ui_graphics::UIGraphicsGetCurrentContext(env);
        if target == nil {
            return Some(CGRect::default());
        }
        target
    } else {
        nil
    };
    let state = env.objc.borrow::<Attributed>(string);
    let (text, runs) = (state.text, state.runs.clone());
    input.insert(
        "text".into(),
        Value::String(ns_string::to_rust_string(env, text).into_owned()),
    );
    let font_key = ns_string::get_static_str(env, "NSFont");
    let paragraph_key = ns_string::get_static_str(env, "NSParagraphStyle");
    let kern_key = ns_string::get_static_str(env, "NSKern");
    let color_key = ns_string::get_static_str(env, "NSColor");
    let mut spans = Vec::with_capacity(runs.len());
    for run in runs {
        let attrs = run.attributes;
        let mut span = Dictionary::new();
        span.insert("start".into(), Value::Integer(run.start.into()));
        span.insert("end".into(), Value::Integer(run.end.into()));
        let font: id = msg![env;attrs objectForKey:font_key];
        if origin.is_some() {
            let color: id = msg![env;attrs objectForKey:color_key];
            let is_color: bool = if color != nil {
                let class = env.objc.get_known_class("UIColor", &mut env.mem);
                msg![env;color isKindOfClass:class]
            } else {
                false
            };
            if is_color {
                // UIColor can be an original framework object. Its CGColor
                // accessor is the API boundary; never reinterpret its ivars
                // as a UIColorHostObject from the superseded provider.
                let cg_color: id = msg![env;color CGColor];
                let (r, g, b, a) = cg_color::to_rgba(&env.objc, cg_color);
                span.insert(
                    "rgba".into(),
                    Value::Array(
                        [r, g, b, a]
                            .into_iter()
                            .map(|v| Value::Real(v as f64))
                            .collect(),
                    ),
                );
            }
        }
        let size: f32 = msg![env;font pointSize];
        span.insert(
            "size".into(),
            Value::Real(if size > 0.0 && size.is_finite() {
                size as f64
            } else {
                17.0
            }),
        );
        let name: id = msg![env;font fontName];
        if name != nil {
            span.insert(
                "font".into(),
                Value::String(ns_string::to_rust_string(env, name).into_owned()),
            );
        }
        let descriptor:id=msg![env;font fontDescriptor];
        let font_attributes:id=msg![env;descriptor fontAttributes];
        for (key,field) in [("NSCTFontTraitsAttribute","fontTraits"),("NSCTFontFeatureSettingsAttribute","fontFeatures")] {
            let key=ns_string::get_static_str(env,key);
            let value:id=msg![env;font_attributes objectForKey:key];
            if value!=nil {
                span.insert(field.into(),crate::frameworks::foundation::ns_property_list_serialization::serialize_plist(env,value));
            }
        }
        let paragraph: id = msg![env;attrs objectForKey:paragraph_key];
        if paragraph != nil {
            let mode: i32 = msg![env;paragraph lineBreakMode];
            let alignment: i32 = msg![env;paragraph alignment];
            span.insert("mode".into(), Value::Integer(mode.into()));
            span.insert("alignment".into(), Value::Integer(alignment.into()));
        }
        let kern: id = msg![env;attrs objectForKey:kern_key];
        if kern != nil {
            let amount: f64 = msg![env;kern doubleValue];
            span.insert("kern".into(), Value::Real(amount));
        }
        spans.push(Value::Dictionary(span));
    }
    input.insert("runs".into(), Value::Array(spans));
    let mut bytes = Vec::new();
    Value::Dictionary(input).to_writer_binary(&mut bytes).ok()?;
    let mut out = [0.0f32; 10];
    // A measurement can have FLT_MAX height. Only allocate for an actual
    // bounded draw, and limit the temporary RGBA surface to 16 MiB.
    let (width, height) = if origin.is_some() {
        let ctm = cg_context::CGContextGetCTM(env, target);
        let scale = ctm.a.hypot(ctm.b).max(ctm.c.hypot(ctm.d)).clamp(1.0, 4.0);
        let w = (limit.width * scale).ceil() as u32;
        let h = (limit.height * scale).ceil() as u32;
        if w == 0 || h == 0 || w.checked_mul(h)? > 4 * 1024 * 1024 {
            return None;
        }
        (w, h)
    } else {
        (0, 0)
    };
    let mut pixels = vec![0u8; (width * height * 4) as usize];
    let ok = unsafe {
        oldnewios_text_bounds(
            bytes.as_ptr(),
            bytes.len(),
            limit.width,
            limit.height,
            options,
            minimum,
            out.as_mut_ptr(),
            if pixels.is_empty() {
                std::ptr::null_mut()
            } else {
                pixels.as_mut_ptr()
            },
            width,
            height,
        )
    };
    if ok == 0 {
        return None;
    }
    let rect = |i: usize| CGRect {
        origin: CGPoint {
            x: out[i],
            y: out[i + 1],
        },
        size: CGSize {
            width: out[i + 2],
            height: out[i + 3],
        },
    };
    if context != nil {
        let state = env.objc.borrow_mut::<DrawingContext>(context);
        state.bounds = rect(4);
        state.actual = out[8];
        state.baseline = out[9];
    }
    if let Some(origin) = origin {
        let image = crate::image::Image::from_pixels(width, height, pixels);
        let image = cg_image::from_image(env, image);
        cg_context::CGContextDrawImage(
            env,
            target,
            CGRect {
                origin,
                size: limit,
            },
            image,
        );
        cg_image::CGImageRelease(env, image);
    }
    Some(rect(0))
}
