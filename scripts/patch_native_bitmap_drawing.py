"""Bridge supported bitmap fills/images to the iOS27 Quartz implementation."""
def apply(root,replace_once):
    p=root/'src/frameworks/core_graphics/cg_bitmap_context.rs'
    replace_once(p,'mod oldnewios_pixels;','mod oldnewios_pixels;\nmod oldnewios_native_drawing;')
    replace_once(p,'    layout: oldnewios_pixels::Layout,','    layout: oldnewios_pixels::Layout,\n    bitmap_info: u32,')
    replace_once(p,'            layout,','            layout,\n            bitmap_info,')
    replace_once(p,'pub(super) fn fill_rect(env: &mut Environment, context: CGContextRef, rect: CGRect, clear: bool) {','''pub(super) fn fill_rect(env: &mut Environment, context: CGContextRef, rect: CGRect, clear: bool) {
    if oldnewios_native_drawing::draw(env,context,rect,None,clear){return;}''')
    before='''    let image = cg_image::borrow_image(&env.objc, image);
    let mut drawer = CGBitmapContextDrawer::new(&env.objc, &mut env.mem, context);'''
    replace_once(p,before,'''    if oldnewios_native_drawing::draw(env,context,rect,Some(image),false){return;}
'''+before)
