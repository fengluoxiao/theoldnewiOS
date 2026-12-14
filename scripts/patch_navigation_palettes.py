"""Mount original navigation edge content in real shared UIKit containers."""
def apply(root,replace_once):
    p=root/'src/frameworks/uikit/ui_view_controller/ui_navigation_controller.rs'
    replace_once(p,'    navigation_bar: id,','    navigation_bar: id,\n    palettes: oldnewios_palettes::State,')
    replace_once(p,'mod oldnewios_navigation;','mod oldnewios_navigation;\npub(crate) mod oldnewios_palettes;')
    replace_once(p,'- (id)navigationBarClass {','''- (id)existingPaletteForEdge:(u32)edge {oldnewios_palettes::existing(env,this,edge)}
- (id)paletteForEdge:(u32)edge size:(crate::frameworks::core_graphics::CGSize)size {oldnewios_palettes::get(env,this,edge,size)}
- (id)_topPalette {oldnewios_palettes::existing(env,this,1)}
- (())attachPalette:(id)palette isPinned:(bool)pinned {oldnewios_palettes::attach(env,this,palette,pinned);}
- (())detachPalette:(id)palette {oldnewios_palettes::detach(env,this,palette);}
- (())detachPalette:(id)palette isInPaletteTransition:(bool)_transition {oldnewios_palettes::detach(env,this,palette);}
- (())_detachPalette:(id)palette {oldnewios_palettes::detach(env,this,palette);}
- (id)navigationBarClass {''')
    replace_once(p,'- (())dealloc {','- (())dealloc {\n    oldnewios_palettes::dispose(env,this);')
    p=root/'src/frameworks/uikit/ui_view_controller/ui_navigation_controller/oldnewios_navigation.rs'
    replace_once(p,'    if let Some(&top) = stack.last() {','''    let palette_insets=super::oldnewios_palettes::layout(env,this,bounds,if hidden{0.0}else{height},if toolbar_hidden{0.0}else{44.0});
    if let Some(&top) = stack.last() {''')
    replace_once(p,'                x: bounds.origin.x,\n                y: bounds.origin.y + inset,','                x: bounds.origin.x + palette_insets.left,\n                y: bounds.origin.y + inset + palette_insets.top,')
    replace_once(p,'                width: bounds.size.width,\n                height: (bounds.size.height - inset - bottom).max(0.0),',
        '                width: (bounds.size.width-palette_insets.left-palette_insets.right).max(0.0),\n                height: (bounds.size.height - inset - bottom - palette_insets.top - palette_insets.bottom).max(0.0),')
    s=p.read_text(encoding='utf-8');before='    () = msg![env;view bringSubviewToFront:bar];';assert s.count(before)==1
    s=s.replace(before,before+'\n    super::oldnewios_palettes::raise(env,this);');p.write_text(s,encoding='utf-8',newline='\n')
    p=root/'src/frameworks/uikit.rs'
    replace_once(p,'        ui_navigation_bar::CLASSES,','        ui_navigation_bar::CLASSES,\n        ui_view_controller::ui_navigation_controller::oldnewios_palettes::CLASSES,')
