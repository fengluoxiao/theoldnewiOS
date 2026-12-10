"""Give UIKit image contexts valid owned storage, scale and top-left coordinates."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_graphics.rs'
    replace_once(path, '    pub(super) context_stack: Vec<CGContextRef>,',
                 '    pub(super) context_stack: Vec<CGContextRef>,\n'
                 '    image_scales: std::collections::HashMap<CGContextRef, CGFloat>,')
    replace_once(path, '        CGContextRelease(env, context);', '''        if !env.framework_state.uikit.ui_graphics.context_stack.contains(&context) {
            env.framework_state.uikit.ui_graphics.image_scales.remove(&context);
        }
        CGContextRelease(env, context);''')
    source = path.read_text(encoding='utf-8')
    source = source.replace('(we treat that as 1.0)', '(the guest UIScreen scale)')
    source = source.replace('/// Snapshot the current image context as a UIImage, then pop it.',
                            '/// Snapshot the current image context without removing it from the stack.')
    start = source.index('    let effective_scale =', source.index('fn UIGraphicsBeginImageContextWithOptions('))
    end = source.index('\n}\n\nfn UIGraphicsBeginImageContext(', start)
    source = source[:start] + '''    use crate::frameworks::core_graphics::cg_context::{CGContextScaleCTM, CGContextTranslateCTM};
    use crate::frameworks::core_graphics::cg_image::{
        kCGImageAlphaNoneSkipLast, kCGImageAlphaPremultipliedLast, kCGImageByteOrder32Big,
    };
    let effective_scale: CGFloat = if scale == 0.0 {
        let screen: id = msg_class![env; UIScreen mainScreen];
        crate::objc::msg![env; screen scale]
    } else { scale };
    if !effective_scale.is_finite() || effective_scale <= 0.0
        || !size.width.is_finite() || !size.height.is_finite()
        || size.width <= 0.0 || size.height <= 0.0 {
        log!("UIGraphicsBeginImageContextWithOptions: invalid size/scale");
        return;
    }
    let width = (size.width * effective_scale).ceil() as u32;
    let height = (size.height * effective_scale).ceil() as u32;
    let Some(row) = width.checked_mul(4) else { return; };
    let Some(length) = row.checked_mul(height) else { return; };
    if width == 0 || height == 0 { return; }
    let alpha = if opaque { kCGImageAlphaNoneSkipLast } else { kCGImageAlphaPremultipliedLast };
    // Let the bitmap context own its storage; manual preallocation previously
    // leaked it, and 0x00020008 was not a valid CG bitmap alpha/byte-order flag.
    let context = CGBitmapContextCreate(env, MutVoidPtr::null(), width, height,
        8, row, nil, kCGImageByteOrder32Big | alpha);
    if context.is_null() {
        log!("UIGraphicsBeginImageContextWithOptions: failed to create context");
        return;
    }
    let data = crate::frameworks::core_graphics::cg_bitmap_context::CGBitmapContextGetData(env, context);
    env.mem.bytes_at_mut(data.cast(), length).fill(0);
    CGContextTranslateCTM(env, context, 0.0, height as CGFloat);
    CGContextScaleCTM(env, context, effective_scale, -effective_scale);
    UIGraphicsPushContext(env, context);
    env.framework_state.uikit.ui_graphics.image_scales.insert(context, effective_scale);
    CGContextRelease(env, context);''' + source[end:]
    source = source.replace('    _opaque: bool,', '    opaque: bool,', 1)
    before = '    let ui_image: id = msg_class![env; UIImage imageWithCGImage:cg_image];'
    assert source.count(before) == 1
    source = source.replace(before, '''    let scale = env.framework_state.uikit.ui_graphics.image_scales
        .get(&context).copied().unwrap_or(1.0);
    let ui_image: id = msg_class![env; UIImage imageWithCGImage:cg_image scale:scale orientation:0i32];''')
    path.write_text(source, encoding='utf-8', newline='\n')
