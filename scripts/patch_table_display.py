"""Dispatch table display lifecycle after binding geometry, with reentrant reloads deferred."""

def apply(root,replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_table_view.rs'
    replace_once(path,'fn clear_cells(env: &mut crate::Environment, this: id, remove_subviews: bool) {',
                 'fn clear_cells(env: &mut crate::Environment, this: id, remove_subviews: bool) {\n    oldnewios_reuse::end_display(env,this,remove_subviews);')
    replace_once(path,'''    maybe_auto_reload(env, this);
}
- (id)initWithFrame:''','''    maybe_auto_reload(env, this);
    oldnewios_reuse::layout_display(env,this);
}
- (id)initWithFrame:''')
    source=path.read_text(encoding='utf-8');a=source.index('- (())reloadData {');b=source.index('\n- (',a+1)
    part=source[a:b]
    part=part.replace('- (())reloadData {','- (())reloadData {\n    if !oldnewios_reuse::begin_reload(env,this){return;}')
    needle='''    if data_source == nil {
        return;
    }'''
    assert part.count(needle)==1
    part=part.replace(needle,'''    if data_source == nil {
        oldnewios_reuse::finish_reload(env,this);return;
    }''')
    needle='    () = msg![env; this setContentSize:content_size];'
    assert part.count(needle)==1
    part=part.replace(needle,needle+'\n    oldnewios_reuse::finish_reload(env,this);')
    needle='            new_cells.push(cell);'
    assert part.count(needle)==1
    part=part.replace(needle,'''            let selected:id=msg![env;this indexPathsForSelectedRows];
            let selected:bool=msg![env;selected containsObject:index_path];()=msg![env;cell setSelected:selected];
'''+needle)
    source=source[:a]+part+source[b:];path.write_text(source,encoding='utf-8',newline='\n')
