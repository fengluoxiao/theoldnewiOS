/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
use super::*;

#[derive(Default)]
pub(super) struct DrawingContext {
    pub minimum: f32,
    pub actual: f32,
    pub bounds: CGRect,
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
pub(super) fn measure(
    env: &mut Environment,
    string: id,
    limit: CGSize,
    options: u32,
    context: id,
) -> Option<CGRect> {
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
        ) -> u8;
    }
    let minimum = env
        .objc
        .get_host_object(context)?
        .as_any()
        .downcast_ref::<DrawingContext>()?
        .minimum;
    let state = env.objc.borrow::<Attributed>(string);
    let (text, runs) = (state.text, state.runs.clone());
    let mut input = Dictionary::new();
    input.insert(
        "text".into(),
        Value::String(ns_string::to_rust_string(env, text).into_owned()),
    );
    let font_key = ns_string::get_static_str(env, "NSFont");
    let paragraph_key = ns_string::get_static_str(env, "NSParagraphStyle");
    let kern_key = ns_string::get_static_str(env, "NSKern");
    let mut spans = Vec::with_capacity(runs.len());
    for run in runs {
        let attrs = run.attributes;
        let mut span = Dictionary::new();
        span.insert("start".into(), Value::Integer(run.start.into()));
        span.insert("end".into(), Value::Integer(run.end.into()));
        let font: id = msg![env;attrs objectForKey:font_key];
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
    let mut out = [0.0f32; 9];
    let ok = unsafe {
        oldnewios_text_bounds(
            bytes.as_ptr(),
            bytes.len(),
            limit.width,
            limit.height,
            options,
            minimum,
            out.as_mut_ptr(),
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
    let state = env.objc.borrow_mut::<DrawingContext>(context);
    state.bounds = rect(4);
    state.actual = out[8];
    Some(rect(0))
}
