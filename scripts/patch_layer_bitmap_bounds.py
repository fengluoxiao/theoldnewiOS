"""Validate backing sizes and preserve a valid context on allocation failure."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_animation/ca_layer.rs'
    replace_once(path, 'pub(super) struct CALayerHostObject {',
                 'pub(super) struct CALayerHostObject {\n    raster_rejected: bool,')
    replace_once(path, '    let host_object = Box::new(CALayerHostObject {',
                 '    let host_object = Box::new(CALayerHostObject {\n        raster_rejected: false,')
    source = path.read_text(encoding='utf-8')
    start = source.index('    let int_width = size.width.round() as GuestUSize;')
    end = source.index('    CGContextTranslateCTM(env, cg_context, -origin.x, -origin.y);', start)
    replace_once(path, source[start:end], '''    let dimensions = oldnewios_raster_size::dimensions(
        [origin.x, origin.y], [size.width, size.height]);
    let (int_width, int_height, bytes_per_row) = match dimensions {
        Ok(Some(value)) => {
            env.objc.borrow_mut::<CALayerHostObject>(this).raster_rejected = false;
            value
        }
        Ok(None) => return,
        Err(reason) => {
            let already_reported = std::mem::replace(
                &mut env.objc.borrow_mut::<CALayerHostObject>(this).raster_rejected, true);
            if !already_reported {
                let class = env.objc.try_get_class_name(ObjC::read_isa(delegate, &env.mem)).unwrap_or("?");
                log!("[LAYER-BITMAP-REJECT] layer={:?} delegate={:?} class={} origin={:?} size={:?} reason={}",
                     this, delegate, class, origin, size, reason);
            }
            return;
        }
    };
    let need_new_context = cg_context.is_none_or(|existing|
        CGBitmapContextGetWidth(env, existing) != int_width ||
        CGBitmapContextGetHeight(env, existing) != int_height);
    let cg_context = if need_new_context {
        let color_space = CGColorSpaceCreateDeviceRGB(env);
        let replacement = CGBitmapContextCreate(
            env, Ptr::null(), int_width, int_height, 8, bytes_per_row, color_space,
            kCGImageByteOrder32Big | kCGImageAlphaPremultipliedLast);
        crate::frameworks::core_graphics::cg_color_space::CGColorSpaceRelease(env, color_space);
        if replacement == nil { return; }
        env.objc.borrow_mut::<CALayerHostObject>(this).cg_context = Some(replacement);
        if let Some(old_context) = cg_context { CGContextRelease(env, old_context); }
        replacement
    } else {
        let Some(existing) = cg_context else { return; };
        existing
    };
''')
    with path.open('a', encoding='utf-8') as stream:
        stream.write('\nmod oldnewios_raster_size;\n')
