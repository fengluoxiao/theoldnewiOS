"""Connect ordinary UIKit touches to shared scroll and list selection contracts."""
def apply(root,replace_once):
    scroll=root/'src/frameworks/uikit/ui_view/ui_scroll_view.rs'
    # patch_scroll_containers has already imported the super-message macro.
    assert 'msg_super' in scroll.read_text(encoding='utf-8').split('type UIScrollViewIndicatorStyle',1)[0]
    replace_once(scroll,'pub struct UIScrollViewHostObject {','pub struct UIScrollViewHostObject {\n    pub(crate) interaction: oldnewios_interaction::State,')
    replace_once(scroll,'            scroll_enabled: true,','            interaction: Default::default(),\n            scroll_enabled: true,')
    source=scroll.read_text(encoding='utf-8')
    # Match the complete section name, never the earlier "Touch handling
    # properties" prefix: that would also delete unrelated scrolling APIs.
    a=source.index('// MARK: - Touch handling\n');b=source.index('@end',a)
    source=source[:a]+'''// MARK: - Touch handling
- (())touchesBegan:(id)touches withEvent:(id)_event {oldnewios_interaction::touches(env,this,touches,0);}
- (())touchesMoved:(id)touches withEvent:(id)_event {oldnewios_interaction::touches(env,this,touches,1);}
- (())touchesEnded:(id)touches withEvent:(id)_event {oldnewios_interaction::touches(env,this,touches,2);}
- (())touchesCancelled:(id)touches withEvent:(id)_event {oldnewios_interaction::touches(env,this,touches,3);}
- (())dealloc {oldnewios_interaction::dispose(env,this);()=msg_super![env;this dealloc];}
'''+source[b:]
    source=source.replace('- (bool)isDragging {\n    false\n}','- (bool)isDragging {oldnewios_interaction::dragging(env,this)}')
    source=source.replace('- (bool)isTracking {\n    false\n}','- (bool)isTracking {oldnewios_interaction::tracking(env,this)}')
    source+='\npub(crate) mod oldnewios_interaction;\n';scroll.write_text(source,encoding='utf-8',newline='\n')
    table=root/'src/frameworks/uikit/ui_view/ui_table_view.rs'
    helper='super::ui_scroll_view::oldnewios_interaction'
    for stub in ['- (id)indexPathsForSelectedRows { nil }','- (())setAllowsSelection:(bool)_allows {}','- (bool)allowsSelection { true }','- (())setAllowsMultipleSelection:(bool)_allows {}']:
        replace_once(table,stub,'')
    replace_once(table,'- (id)indexPathForSelectedRow { nil }',f'''- (id)indexPathForSelectedRow {{let paths={helper}::selected(env,this);msg![env;paths firstObject]}}
- (id)indexPathsForSelectedRows {{{helper}::selected(env,this)}}
- (id)indexPathForRowAtPoint:(CGPoint)point {{oldnewios_reuse::path_at(env,this,point)}}
- (bool)allowsSelection {{!env.objc.borrow::<UIScrollViewHostObject>(this).interaction.selection_disabled}}
- (())setAllowsSelection:(bool)value {{env.objc.borrow_mut::<UIScrollViewHostObject>(this).interaction.selection_disabled=!value;}}
- (bool)allowsMultipleSelection {{env.objc.borrow::<UIScrollViewHostObject>(this).interaction.multiple}}
- (())setAllowsMultipleSelection:(bool)value {{env.objc.borrow_mut::<UIScrollViewHostObject>(this).interaction.multiple=value;}}''')
    replace_once(table,'- (())selectRowAtIndexPath:(id)_path animated:(bool)_animated scrollPosition:(i32)_pos {}',f'''- (())selectRowAtIndexPath:(id)path animated:(bool)_animated scrollPosition:(i32)_pos {{
    if path==nil {{{helper}::clear_selection(env,this);}}else{{{helper}::select(env,this,path,true,false);}}
}}''')
    replace_once(table,'- (())deselectRowAtIndexPath:(id)_path animated:(bool)_animated {}',f'- (())deselectRowAtIndexPath:(id)path animated:(bool)_animated {{{helper}::select(env,this,path,false,false);}}')
    collection=root/'src/frameworks/uikit/ui_view/ui_collection_view.rs'
    replace_once(collection,'- (id)indexPathsForSelectedItems {\n    msg_class![env; NSArray new]\n}',f'''- (id)indexPathsForSelectedItems {{{helper}::selected(env,this)}}
- (id)indexPathForItemAtPoint:(CGPoint)point {{oldnewios_collection::path_at(env,this,point)}}
- (())selectItemAtIndexPath:(id)path animated:(bool)_animated scrollPosition:(NSInteger)_position {{
    if path==nil{{{helper}::clear_selection(env,this);}}else{{{helper}::select(env,this,path,true,false);}}
}}
- (())deselectItemAtIndexPath:(id)path animated:(bool)_animated {{{helper}::select(env,this,path,false,false);}}''')
    # Private controls use this inherited hit rectangle to narrow their own
    # hit testing. Returning zero makes an otherwise visible control inert.
    control=root/'src/frameworks/uikit/ui_view/ui_control.rs'
    replace_once(control,'- (bool)isEnabled {','- (crate::frameworks::core_graphics::CGRect)hitRect {msg![env;this bounds]}\n- (bool)isEnabled {')
