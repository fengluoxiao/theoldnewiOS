"""Implement actual resizable UIImage drawing and scoped blend/alpha state."""
def apply(root,replace_once):
    replace_once(root/'build.rs','"date_parser", "text_measurement"] {','"date_parser", "text_measurement", "resizable_image"] {')
    p=root/'src/frameworks/uikit/ui_image.rs'
    replace_once(p,'mod oldnewios_images;','mod oldnewios_images;\npub(crate) mod oldnewios_resizable;\npub(crate) mod oldnewios_effects;')
    replace_once(root/'build.rs','"UIKit", "JavaScriptCore"','"UIKit", "CoreImage", "JavaScriptCore"')
    replace_once(p,'    left_cap_width: NSInteger,','    left_cap_width: NSInteger,\n    resizable: oldnewios_resizable::State,')
    replace_once(p,'        left_cap_width: 0,','        left_cap_width: 0,\n        resizable: Default::default(),')
    s=p.read_text(encoding='utf-8')
    a=s.index('- (id)stretchableImageWithLeftCapWidth:');b=s.index('\n- (id)_flatImageWithColor:',a)
    s=s[:a]+'''- (id)stretchableImageWithLeftCapWidth:(NSInteger)left topCapHeight:(NSInteger)top {
    oldnewios_resizable::legacy(env,this,left,top)
}
- (id)resizableImageWithCapInsets:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)caps {oldnewios_resizable::create(env,this,caps,0)}
- (id)resizableImageWithCapInsets:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)caps resizingMode:(i32)mode {oldnewios_resizable::create(env,this,caps,mode)}
- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)capInsets {oldnewios_resizable::caps(env,this)}
- (i32)resizingMode {oldnewios_resizable::mode(env,this)}
- (id)imageFlippedForRightToLeftLayoutDirection {oldnewios_resizable::rtl_image(env,this)}
- (bool)flipsForRightToLeftLayoutDirection {oldnewios_resizable::flips_rtl(env,this)}
- (id)artworkCatalog {oldnewios_resizable::artwork_catalog(env,this)}
- (())setArtworkCatalog:(id)catalog {oldnewios_resizable::set_artwork_catalog(env,this,catalog);}
- (id)_applyBackdropViewSettings:(id)settings {oldnewios_effects::apply(env,this,settings,true,true,true)}
- (id)_applyBackdropViewSettings:(id)settings allowImageResizing:(bool)resize {oldnewios_effects::apply(env,this,settings,true,true,resize)}
- (id)_applyBackdropViewSettings:(id)settings includeTints:(bool)tints includeBlur:(bool)blur {oldnewios_effects::apply(env,this,settings,tints,blur,true)}
- (id)_applyBackdropViewSettings:(id)settings includeTints:(bool)tints includeBlur:(bool)blur allowImageResizing:(bool)resize {oldnewios_effects::apply(env,this,settings,tints,blur,resize)}
''' + s[b:]
    for marker,body in [
        ('- (())drawInRect:(CGRect)rect {','    oldnewios_resizable::draw(env,this,rect,None);'),
        ('- (())drawAtPoint:(CGPoint)point {','    let size:CGSize=msg![env;this size];oldnewios_resizable::draw(env,this,CGRect{origin:point,size},None);'),
        ('- (())drawInRect:(CGRect)rect blendMode:(i32)_blend_mode alpha:(CGFloat)_alpha {','    oldnewios_resizable::draw(env,this,rect,Some((_blend_mode,_alpha)));'),
        ('- (())drawAtPoint:(CGPoint)point blendMode:(i32)_blend_mode alpha:(CGFloat)_alpha {','    let size:CGSize=msg![env;this size];oldnewios_resizable::draw(env,this,CGRect{origin:point,size},Some((_blend_mode,_alpha)));'),
    ]:
        a=s.index(marker);b=s.index('\n}',a)+2;s=s[:a]+marker+'\n'+body+'\n}'+s[b:]
    a=s.index('// `blendMode` and `alpha` arguments are accepted');b=s.index('- (())drawInRect:(CGRect)rect blendMode:',a)
    s=s[:a]+'// Blend and alpha changes are scoped to this draw, including cap patches.\n'+s[b:]
    s=s.replace('- (())dealloc {','- (())dealloc {\n    oldnewios_resizable::dispose(env,this);',1)
    p.write_text(s,encoding='utf-8',newline='\n')
    p=root/'src/frameworks/uikit/ui_image/oldnewios_template.rs'
    replace_once(p,'    output.top_cap_height = top;\n    image','    output.top_cap_height = top;\n    super::oldnewios_resizable::copy_style(env,this,image);\n    image')
    p=root/'src/frameworks/core_graphics/cg_context.rs'
    for name in ['CGContextSetAlpha','CGContextSetBlendMode']:
        replace_once(p,'fn '+name+'(','pub(crate) fn '+name+'(')
    p=root/'src/frameworks/uikit/ui_view/ui_image_view.rs'
    replace_once(p,'    current_frame: Option<NSUInteger>,','    current_frame: Option<NSUInteger>,\n    raster_key: Option<(id,u32,u32,u32)>,')
    replace_once(p,'            current_frame: None,','            current_frame: None,\n            raster_key: None,')
    replace_once(p,'- (CGSize)sizeThatFits:(CGSize)_constraint {','''- (())layoutSubviews {
    ()=msg_super![env;this layoutSubviews];
    let h=env.objc.borrow::<UIImageViewHostObject>(this);
    let(image,images,index)=(h.image,h.animation_images,h.current_frame);
    let image=if let Some(index)=index {
        let count:NSUInteger=msg![env;images count];
        if index<count {msg![env;images objectAtIndex:index]}else{image}
    }else{image};
    set_layer_contents(env,this,image);
}
- (CGSize)sizeThatFits:(CGSize)_constraint {''')
    start='fn set_layer_contents(env: &mut Environment, this: id, image: id) {'
    s=p.read_text(encoding='utf-8');a=s.index(start);b=s.index('\n}\n',a)+2
    s=s[:a]+'''fn set_layer_contents(env: &mut Environment, this: id, image: id) {
    use crate::frameworks::uikit::ui_image::oldnewios_resizable;
    let bounds:CGRect=msg![env;this bounds];
    let factor:f32=msg![env;this contentScaleFactor];
    let scale=if factor.is_finite() && factor>0.0 {factor}else{1.0};
    let key=(image,bounds.size.width.to_bits(),bounds.size.height.to_bits(),scale.to_bits());
    if env.objc.borrow::<UIImageViewHostObject>(this).raster_key==Some(key) {return;}
    let layer:id=msg![env;this layer];
    let cg:CGImageRef=if image==nil {nil}
    else if oldnewios_resizable::needs_raster(env,image) {oldnewios_resizable::raster(env,image,bounds.size,scale)}
    else {msg![env;image CGImage]};
    // CALayer retains the output; a later raster resize cannot invalidate it.
    ()=msg![env;layer setContents:cg];
    env.objc.borrow_mut::<UIImageViewHostObject>(this).raster_key=Some(key);
}'''+s[b:]
    p.write_text(s,encoding='utf-8',newline='\n')
