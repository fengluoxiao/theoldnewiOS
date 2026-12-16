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
    replace_once(path,'    class_exports: &[CLASSES],','    class_exports: &[CLASSES,native_fonts::CLASSES,native_fonts::layout::CLASSES,native_fonts::glyph_storage::CLASSES,native_fonts::mutable_layout::CLASSES],')
    replace_once(path,'    constant_exports: &[','    constant_exports: &[native_fonts::glyph_storage::CONSTANTS,')
    replace_once(path,'    function_exports: &[FUNCTIONS],','    function_exports: &[FUNCTIONS,native_fonts::api::FUNCTIONS,native_fonts::layout::FUNCTIONS,native_fonts::extended::FUNCTIONS,native_fonts::glyph_storage::FUNCTIONS,native_fonts::private_layout::FUNCTIONS,native_fonts::mutable_layout::FUNCTIONS],')
    replace_once(root/'src/frameworks.rs','    uikit: uikit::State,',
                 '    core_text: core_text::State,\n    uikit: uikit::State,')
    enabled='crate::frameworks::original_ui::enabled(env)'
    for name in ['CTFontDescriptorCreateWithAttributes','CTFontDescriptorCreateWithTextStyle',
                 'CTFontCreateWithFontDescriptor','CTFontCreateWithGraphicsFont',
                 'CTFontGetSize','CTFontGetAscent','CTFontGetDescent','CTFontGetLeading',
                 'CTFontGetGlyphsForCharacters','CTFontCopyGraphicsFont']:
        route(path,name,'native_fonts::api::'+name,enabled)
    # The original public declaration returns double even on ARM32. A CGFloat
    # return corrupts the caller's r0/r1 value. The output pointers remain float.
    source=path.read_text(encoding='utf-8')
    start=source.index('fn CTLineGetTypographicBounds(');opening=source.index('{',start)
    end=balanced_end(mask_noncode(source),opening)
    body=source[start:end].replace(') -> CGFloat {',') -> f64 {')
    assert body.endswith('    width\n}')
    body=body[:-len('    width\n}')]+ '    width as f64\n}'
    source=source[:start]+body+source[end:]
    source=source.replace('typesetter: CTTypesetterRef, _range: NSRange)', 'typesetter: CTTypesetterRef, _range: CFRange)')
    path.write_text(source,encoding='utf-8',newline='\n')
    for name in ['CFAttributedStringCreate','CFAttributedStringCreateCopy','CFAttributedStringGetString',
                 'CTLineCreateWithAttributedString','CTTypesetterCreateWithAttributedString','CTTypesetterCreateLine',
                 'CTLineGetTypographicBounds','CTLineGetImageBounds','CTLineDraw','CTLineGetGlyphCount','CTLineGetGlyphRuns',
                 'CTFramesetterCreateWithAttributedString','CTFramesetterSuggestFrameSizeWithConstraints','CTFramesetterCreateFrame',
                 'CTFrameGetLines','CTFrameGetLineOrigins','CTFrameGetStringRange','CTFrameGetVisibleStringRange','CTFrameDraw']:
        route(path,name,'native_fonts::layout::'+name,enabled)
    path=root/'src/frameworks/core_graphics/cg_path.rs'
    with path.open('a',encoding='utf-8',newline='\n')as output:
        output.write('''
/// Preserve path verbs and controls when a lower native text service consumes it.
pub(crate) fn oldnewios_text_path(env:&Environment,path:CGPathRef)->Option<Vec<f64>> {
    let host=env.objc.get_host_object(path)?.as_any().downcast_ref::<CGPathHostObject>()?;
    let mut result=Vec::new();
    for element in &host.elements {
        match element {
            PathElement::MoveTo(p)=>result.extend([0.0,p.x as f64,p.y as f64]),
            PathElement::LineTo(p)=>result.extend([1.0,p.x as f64,p.y as f64]),
            PathElement::QuadCurveTo{control,to}=>result.extend([2.0,control.x as f64,control.y as f64,to.x as f64,to.y as f64]),
            PathElement::CurveTo{c1,c2,to}=>result.extend([3.0,c1.x as f64,c1.y as f64,c2.x as f64,c2.y as f64,to.x as f64,to.y as f64]),
            PathElement::Close=>result.push(4.0),
        }
    }
    Some(result)
}
pub(crate) fn oldnewios_text_path_create(env:&mut Environment,values:&[f64])->CGPathRef {
    let mut cursor=0;let mut elements=Vec::new();
    while cursor<values.len() {
        let opcode=values[cursor];cursor+=1;
        if !opcode.is_finite() || opcode.fract()!=0.0 || !(0.0..=4.0).contains(&opcode){return crate::objc::nil;}
        let count=match opcode as u32{0|1=>1,2=>2,3=>3,_=>0};
        let Some(end)=cursor.checked_add(count*2)else{return crate::objc::nil;};
        if end>values.len(){return crate::objc::nil;}
        let mut points=Vec::new();
        for pair in values[cursor..end].chunks_exact(2) {
            let point=CGPoint{x:pair[0]as f32,y:pair[1]as f32};
            if !point.x.is_finite() || !point.y.is_finite(){return crate::objc::nil;}points.push(point);
        }
        elements.push(match opcode as u32 {
            0=>PathElement::MoveTo(points[0]),1=>PathElement::LineTo(points[0]),
            2=>PathElement::QuadCurveTo{control:points[0],to:points[1]},
            3=>PathElement::CurveTo{c1:points[0],c2:points[1],to:points[2]},_=>PathElement::Close,
        });cursor=end;
    }
    let class=env.objc.get_known_class("_touchHLE_CGPath",&mut env.mem);
    env.objc.alloc_object(class,Box::new(CGPathHostObject{elements,mutable:false}),&mut env.mem)
}
''')
    path=root/'src/frameworks/core_graphics/cg_font.rs'
    replace_once(path, '    bboxes: MutVoidPtr,',
                 '    bboxes: crate::mem::MutPtr<crate::frameworks::core_graphics::CGRect>,')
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
    replace_once(root/'src/frameworks/core_graphics/cg_data_provider.rs',
                 'pub(super) fn borrow_bytes(', 'pub(crate) fn borrow_bytes(')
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
    replace_once(path,'mod oldnewios_native_drawing;','pub(crate) mod oldnewios_native_drawing;')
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
    replace_once(root/'build.rs','        let mut objects = Vec::new();',
                 '        println!("cargo:rerun-if-changed=native/core_text_layout.inc");\n        println!("cargo:rerun-if-changed=native/core_text_extended.inc");\n        println!("cargo:rerun-if-changed=native/core_text_glyph_storage.inc");\n        println!("cargo:rerun-if-changed=native/core_text_private_layout.inc");\n        println!("cargo:rerun-if-changed=native/core_text_mutable_layout.inc");\n        let mut objects = Vec::new();')
    replace_once(root/'build.rs','"CoreTelephony"] {','"CoreTelephony", "CoreText"] {')
