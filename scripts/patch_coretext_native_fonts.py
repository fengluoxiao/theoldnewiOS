"""Separate native CoreText fonts from the original UIFont factories."""
from check_callback_contracts import mask_noncode, balanced_end


def route(path, name, target, condition, skip_env=False):
    source=path.read_text(encoding='utf-8')
    start=source.index('fn '+name+'(')
    opening=source.index('{',start)
    header=mask_noncode(source[start:opening])
    params=header[header.index('(')+1:header.rindex(')')]
    arguments=[part.split(':',1)[0].strip() for part in params.split(',') if part.strip()]
    assert arguments[0]=='env' and all(arg.isidentifier() for arg in arguments),(name,arguments)
    call=target+'('+', '.join(arguments[1:] if skip_env else arguments)+')'
    guard='\n    if '+condition+' { return '+call+'; }\n'
    source=source[:opening+1]+guard+source[opening+1:]
    path.write_text(source,encoding='utf-8',newline='\n')


def apply(root,replace_once):
    path=root/'src/frameworks/core_text.rs'
    replace_once(path,'use crate::Environment;',
                 'use crate::Environment;\npub(crate) mod native_fonts;\npub(crate) use native_fonts::State;')
    replace_once(path,'    class_exports: &[CLASSES],','    class_exports: &[CLASSES,native_fonts::CLASSES],')
    replace_once(path,'    function_exports: &[FUNCTIONS],','    function_exports: &[FUNCTIONS,native_fonts::api::FUNCTIONS],')
    replace_once(root/'src/frameworks.rs','    uikit: uikit::State,',
                 '    core_text: core_text::State,\n    uikit: uikit::State,')
    enabled='crate::frameworks::original_ui::enabled(env)'
    for name in ['CTFontDescriptorCreateWithAttributes','CTFontDescriptorCreateWithTextStyle',
                 'CTFontCreateWithFontDescriptor','CTFontCreateWithGraphicsFont',
                 'CTFontGetSize','CTFontGetAscent','CTFontGetDescent','CTFontGetLeading',
                 'CTFontGetGlyphsForCharacters','CTFontCopyGraphicsFont']:
        route(path,name,'native_fonts::api::'+name,enabled)
    path=root/'src/frameworks/core_graphics/cg_font.rs'
    prefix='crate::frameworks::core_text::native_fonts::api::'
    for name in ['CGFontCreateWithFontName','CGFontCreateWithDataProvider','CGFontCreateCopyWithVariations',
                 'CGFontGetGlyphsForUnichars','CGFontGetGlyphWithGlyphName','CGFontCopyGlyphNameForGlyph',
                 'CGFontCopyPostScriptName','CGFontCopyFullName','CGFontGetNumberOfGlyphs','CGFontGetUnitsPerEm',
                 'CGFontGetAscent','CGFontGetDescent','CGFontGetLeading','CGFontGetCapHeight','CGFontGetXHeight',
                 'CGFontGetItalicAngle','CGFontGetStemV','CGFontGetGlyphAdvances','CGFontGetGlyphBBoxes',
                 'CGFontCopyTableTags','CGFontCopyTableForTag','CGFontGetTypeID']:
        route(path,name,prefix+name,enabled)
    # The actual CGFontGetFontBBox returns CGRect through ARM32's hidden
    # result pointer. Its old (font, explicit_out) declaration was the wrong
    # public ABI. Preserve the legacy body as a private helper only.
    replace_once(path,'fn CGFontGetFontBBox(','''fn CGFontGetFontBBox(env:&mut Environment,font:CGFontRef)->crate::frameworks::core_graphics::CGRect {
    if crate::frameworks::original_ui::enabled(env) {
        return crate::frameworks::core_text::native_fonts::api::CGFontGetFontBBox(env,font);
    }
    let output:crate::mem::MutPtr<crate::frameworks::core_graphics::CGRect>=env.mem.alloc(16).cast();
    oldnewios_legacy_font_bbox(env,font,output.cast());
    let result=env.mem.read(output);env.mem.free(output.cast());result
}
fn oldnewios_legacy_font_bbox(''')
    replace_once(path,'export_c_func!(CGFontGetFontBBox(_, _))','export_c_func!(CGFontGetFontBBox(_))')
    path=root/'src/frameworks/core_graphics/cg_context.rs'
    replace_once(path,'use crate::Environment;','use crate::Environment;\npub(crate) mod native_text;')
    replace_once(path,'    pub(super) font_size: CGFloat,',
                 '    pub(super) font_size: CGFloat,\n    pub(super) character_spacing: CGFloat,\n    pub(super) text_drawing_mode: i32,')
    replace_once(path,'    pub font_size: CGFloat,',
                 '    pub font_size: CGFloat,\n    pub character_spacing: CGFloat,\n    pub text_drawing_mode: i32,')
    replace_once(path,'        font_size: h.font_size,',
                 '        font_size: h.font_size,\n        character_spacing: h.character_spacing,\n        text_drawing_mode: h.text_drawing_mode,')
    replace_once(path,'        host.font_size = state.font_size;',
                 '        host.font_size = state.font_size;\n        host.character_spacing = state.character_spacing;\n        host.text_drawing_mode = state.text_drawing_mode;')
    for name,target in [('CGContextSetFont','set_font'),('CGContextShowGlyphsAtPoint','show_at_point'),
                        ('CGContextShowGlyphsAtPositions','show_at_positions'),('CGContextShowGlyphsWithAdvances','show_with_advances')]:
        source=path.read_text(encoding='utf-8');start=source.index('fn '+name+'(');opening=source.index('{',start)
        header=mask_noncode(source[start:opening]);params=header[header.index('(')+1:header.rindex(')')]
        args=[part.split(':',1)[0].strip()for part in params.split(',')if part.strip()]
        guard='\n    if native_text::'+target+'('+', '.join(args)+') {return;}\n'
        source=source[:opening+1]+guard+source[opening+1:];path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path,'''fn CGContextGetTextPosition(_env: &mut Environment, _context: CGContextRef) -> CGPoint {
    CGPoint { x: 0.0, y: 0.0 }
}''','''fn CGContextGetTextPosition(env: &mut Environment, context: CGContextRef) -> CGPoint {
    if context.is_null(){return CGPoint{x:0.0,y:0.0};}
    let m=env.objc.borrow::<CGContextHostObject>(context).text_transform.unwrap_or(CGAffineTransformIdentity);
    CGPoint{x:m.tx,y:m.ty}
}
fn CGContextGetTextMatrix(env:&mut Environment,context:CGContextRef)->CGAffineTransform {
    if context.is_null(){return CGAffineTransformIdentity;}
    env.objc.borrow::<CGContextHostObject>(context).text_transform.unwrap_or(CGAffineTransformIdentity)
}''')
    replace_once(path,'''fn CGContextSetTextPosition(
    _env: &mut Environment,
    _context: CGContextRef,
    _x: CGFloat,
    _y: CGFloat,
) {
}''','''fn CGContextSetTextPosition(env:&mut Environment,context:CGContextRef,x:CGFloat,y:CGFloat) {
    if context.is_null(){return;}
    let h=env.objc.borrow_mut::<CGContextHostObject>(context);
    let m=h.text_transform.get_or_insert(CGAffineTransformIdentity);m.tx=x;m.ty=y;
}''')
    replace_once(path,'fn CGContextSetTextDrawingMode(_env: &mut Environment, _context: CGContextRef, _mode: i32) {}',
                 '''fn CGContextSetTextDrawingMode(env:&mut Environment,context:CGContextRef,mode:i32) {
    if context.is_null() || !(0..=7).contains(&mode){return;}
    env.objc.borrow_mut::<CGContextHostObject>(context).text_drawing_mode=mode;
}''')
    replace_once(path,'''fn CGContextSetCharacterSpacing(_env: &mut Environment, _context: CGContextRef, _spacing: CGFloat) {
}''','''fn CGContextSetCharacterSpacing(env:&mut Environment,context:CGContextRef,spacing:CGFloat) {
    if context.is_null(){return;}
    env.objc.borrow_mut::<CGContextHostObject>(context).character_spacing=spacing;
}''')
    replace_once(path,'    export_c_func!(CGContextGetTextPosition(_)),',
                 '    export_c_func!(CGContextGetTextPosition(_)),\n    export_c_func!(CGContextGetTextMatrix(_)),')
    # A failed RestoreGState must not release the live font. Release the
    # replaced font only after restoring the saved state, outside its borrow.
    replace_once(path,'''    let current_font = env.objc.borrow::<CGContextHostObject>(context).font;
    CGFontRelease(env, current_font);
    let host = env.objc.borrow_mut::<CGContextHostObject>(context);
    if let Some(state) = host.state_stack.pop() {''','''    let saved=env.objc.borrow_mut::<CGContextHostObject>(context).state_stack.pop();
    if let Some(state)=saved {
        let host=env.objc.borrow_mut::<CGContextHostObject>(context);
        let current_font=host.font;''')
    replace_once(path,'        host.shadow = state.shadow;',
                 '        host.shadow = state.shadow;\n        CGFontRelease(env,current_font);')
    replace_once(path,'    let font = host_obj.font;\n    CGFontRelease(env, font);',
                 '''    let font = host_obj.font;
    let saved_fonts:Vec<_>=host_obj.state_stack.iter().map(|state|state.font).collect();
    CGFontRelease(env, font);
    for font in saved_fonts{CGFontRelease(env,font);}''')
    path=root/'src/frameworks/core_graphics/cg_bitmap_context.rs'
    replace_once(path,'mod oldnewios_native_drawing;','pub(super) mod oldnewios_native_drawing;')
    replace_once(path,'        font_size: 17.0,',
                 '        font_size: 12.0,\n        character_spacing: 0.0,\n        text_drawing_mode: 0,')
    path=root/'src/frameworks/core_foundation/cf_type.rs'
    replace_once(path,'pub fn CFGetTypeID(env: &mut Environment, cf: CFTypeRef) -> CFTypeID {',
                 '''pub fn CFGetTypeID(env: &mut Environment, cf: CFTypeRef) -> CFTypeID {
    if let Some(type_id)=crate::frameworks::core_text::native_fonts::type_id(env,cf){return type_id;}
''')
    source=path.read_text(encoding='utf-8');start=source.index('pub fn CFEqual(')
    opening=source.index('{',start);end=balanced_end(mask_noncode(source),opening)
    source=source[:opening+1]+'''
    if object1==object2 {return true;}
    if object1.is_null() || object2.is_null(){return false;}
    // Toll-free CF values include fonts, descriptors, arrays and dictionaries.
    // Their own equality implementations own the comparison semantics.
    msg![env;object1 isEqual:object2]
'''+source[end-1:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'build.rs','"layout_fitting", "legacy_controls"] {',
                 '"layout_fitting", "legacy_controls", "core_text_fonts"] {')
    replace_once(root/'build.rs','"CoreTelephony"] {','"CoreTelephony", "CoreText"] {')
