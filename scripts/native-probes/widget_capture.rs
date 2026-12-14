// CI-only raw drawing bitmaps separate rasterization from final composition.
fn ci_capture_widget(env: &mut Environment, view: id, context: CGContextRef) {
    use std::collections::HashSet;
    use std::sync::{Mutex, OnceLock};
    static SEEN: OnceLock<Mutex<HashSet<(u32, String, u32, u32, u64)>>> = OnceLock::new();
    let Some(directory) = std::env::var_os("OLDNEWIOS_WIDGET_CAPTURE_DIR") else {
        return;
    };
    let class = ObjC::read_isa(view, &env.mem);
    let label = env.objc.class_has_method_named(class, "text")
        && env.objc.class_has_method_named(class, "font");
    let (text, font_size) = if label {
        let text: id = msg![env; view text];
        let text = if text == nil {
            String::new()
        } else {
            crate::frameworks::foundation::ns_string::to_rust_string(env, text).into_owned()
        };
        let font: id = msg![env; view font];
        let size: f32 = msg![env; font pointSize];
        (text, size)
    } else {
        (format!("<drawing {}>", env.objc.get_class_name(class)), 0.0)
    };
    if text.is_empty() {
        return;
    }
    let bounds: CGRect = msg![env; view bounds];
    let (width, height, ptr) =
        crate::frameworks::core_graphics::cg_bitmap_context::get_data(&env.objc, context);
    if width > 512 || height > 128 {
        return;
    }
    let pixels = env.mem.bytes_at(ptr.cast(), width * height * 4).to_vec();
    let hash = pixels.iter().fold(0xcbf29ce484222325u64, |h, b| {
        (h ^ u64::from(*b)).wrapping_mul(0x100000001b3)
    });
    let mut seen = SEEN.get_or_init(Default::default).lock().unwrap();
    if seen.len() >= 256 || !seen.insert((view.to_bits(), text.clone(), width, height, hash)) {
        return;
    }
    let index = seen.len();
    drop(seen);
    let description = format!("view={view:?} text={text:?} font_size={font_size} bounds={bounds:?} bitmap={width}x{height}");
    eprintln!("[CI-WIDGET-BITMAP] index={index} {description}");
    let image = crate::image::Image::from_pixel_vec(pixels.clone(), (width, height));
    let mut encoded: Vec<u8> = Vec::new();
    let ok = image.write_png_image(
        (&mut encoded as *mut Vec<u8>).cast(),
        width as i32,
        height as i32,
        &pixels,
        width as i32 * 4,
    );
    let folder = std::path::PathBuf::from(directory);
    if std::fs::create_dir_all(&folder).is_ok() && ok != 0 {
        let _ = std::fs::write(folder.join(format!("widget-{index:03}.png")), encoded);
        let _ = std::fs::write(folder.join(format!("widget-{index:03}.txt")), description);
    }
}
