"""Restore UIImage lookup, point/pixel scale and nullable load contracts."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_image.rs'
    replace_once(path, 'const CACHE_SIZE: usize = 10;',
                 'mod oldnewios_images;\nconst CACHE_SIZE: usize = 10;')
    replace_once(path, '    cached_images: HashMap<String, id>,',
                 '    cached_images: HashMap<String, id>,\n    failed_load_reports: u32,')
    replace_once(path, '    orientation: NSInteger, // UIImageOrientation',
                 '    scale: CGFloat,\n    orientation: NSInteger, // UIImageOrientation')
    replace_once(path, '        cg_image: nil,\n        orientation: 0,',
                 '        cg_image: nil,\n        scale: 1.0,\n        orientation: 0,')
    source = path.read_text(encoding='utf-8')
    start = source.index('fn get_dummy_cg_image(')
    end = source.index('pub const CLASSES:', start)
    source = source[:start] + source[end:]
    start = source.index('+ (id)imageNamed:')
    end = source.index('+ (id)imageWithContentsOfFile:', start)
    source = source[:start] + '''+ (id)imageNamed:(id)name {
    oldnewios_images::named(env, this, name)
}
+ (id)imageNamed:(id)name inBundle:(id)bundle compatibleWithTraitCollection:(id)traits {
    oldnewios_images::named_in_bundle(env, this, name, bundle, traits)
}
+ (id)imageNamed:(id)name inBundle:(id)bundle {
    oldnewios_images::named_in_bundle(env,this,name,bundle,nil)
}

''' + source[end:]
    start = source.index('+ (id)imageWithCGImage:(CGImageRef)cg_image scale:')
    end = source.index('// iOS 4.0+', start + 1)
    source = source[:start] + '''+ (id)imageWithCGImage:(CGImageRef)cg_image scale:(CGFloat)scale orientation:(NSInteger)orientation {
    let image: id = msg![env; this alloc];
    let image: id = msg![env; image initWithCGImage:cg_image scale:scale orientation:orientation];
    autorelease(env, image)
}

''' + source[end:]
    start = source.index('- (id)initWithCGImage:')
    end = source.index('// MARK: - Properties', start)
    source = source[:start] + '''- (id)initWithCGImage:(CGImageRef)image {
    msg![env; this initWithCGImage:image scale:(1.0f32) orientation:(0i32)]
}
- (id)initWithCGImage:(CGImageRef)image scale:(CGFloat)scale orientation:(NSInteger)orientation {
    if image == nil || !scale.is_finite() || scale <= 0.0 {
        release(env, this);
        return nil;
    }
    CGImageRetain(env, image);
    let host = env.objc.borrow_mut::<UIImageHostObject>(this);
    host.cg_image = image;
    host.scale = scale;
    host.orientation = orientation;
    this
}
- (id)initWithContentsOfFile:(id)path {
    oldnewios_images::file(env, this, path)
}
- (id)initWithData:(id)data {
    oldnewios_images::data(env, this, data, 1.0)
}
- (id)initWithData:(id)data scale:(CGFloat)scale {
    oldnewios_images::data(env, this, data, scale)
}

''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '''    let (width, height) = cg_image::borrow_image(&env.objc, image).dimensions();
    CGSize {
        width: width as _,
        height: height as _,
    }''', '''    if image == nil { return CGSize { width: 0.0, height: 0.0 }; }
    let host = env.objc.borrow::<UIImageHostObject>(this);
    let scale = host.scale;
    let orientation = host.orientation;
    let (mut width, mut height) = cg_image::borrow_image(&env.objc, image).dimensions();
    if matches!(orientation, 2 | 3 | 6 | 7) { std::mem::swap(&mut width, &mut height); }
    CGSize { width: width as CGFloat / scale, height: height as CGFloat / scale }''')
    replace_once(path, '- (CGImageRef)CGImage {',
                 '- (CGFloat)scale { env.objc.borrow::<UIImageHostObject>(this).scale }\n\n- (CGImageRef)CGImage {')
    replace_once(path, '    host.left_cap_width = leftCapWidth;',
                 '    host.scale = image_scale;\n    host.left_cap_width = leftCapWidth;')
    replace_once(path, '    let host = env.objc.borrow_mut::<UIImageHostObject>(new_img);',
                 '    let image_scale = env.objc.borrow::<UIImageHostObject>(this).scale;\n    let host = env.objc.borrow_mut::<UIImageHostObject>(new_img);')
    replace_once(path, '+ (id)imageWithData:(id)data { // NSData*', '''+ (id)imageWithData:(id)data scale:(CGFloat)scale {
    let image: id = msg![env; this alloc];
    let image: id = msg![env; image initWithData:data scale:scale];
    autorelease(env, image)
}

+ (id)imageWithData:(id)data { // NSData*''')
    # Natural-size drawing uses points; CGImage dimensions remain pixels.
    source = path.read_text(encoding='utf-8')
    source = source.replace('''size: CGSize {
            width: CGImageGetWidth(env, image) as CGFloat,
            height: CGImageGetHeight(env, image) as CGFloat,
        }''', 'size: msg![env; this size]')
    source = source.replace('''    let tile_w = CGImageGetWidth(env, image) as CGFloat;
    let tile_h = CGImageGetHeight(env, image) as CGFloat;''', '''    let size: CGSize = msg![env; this size];
    let (tile_w, tile_h) = (size.width, size.height);''')
    path.write_text(source, encoding='utf-8', newline='\n')
