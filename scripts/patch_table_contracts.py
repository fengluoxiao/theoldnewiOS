"""Complete modern reusable-table contracts and locale directory resolution."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view/ui_table_view.rs'
    replace_once(path, 'pub struct UITableViewHostObject {',
                 'pub struct UITableViewHostObject {\n    reuse: oldnewios_reuse::State,')
    replace_once(path, '            table_delegate: nil,',
                 '            reuse: Default::default(),\n            table_delegate: nil,')
    replace_once(path, 'pub struct UITableViewCellHostObject {',
                 'pub struct UITableViewCellHostObject {\n    reuse_identifier: id,\n    cell_style: i32,\n    selected: bool,\n    highlighted: bool,\n    selection_style: i32,\n    cell_separator: crate::frameworks::uikit::ui_geometry::UIEdgeInsets,')
    replace_once(path, '            image_view: nil,',
                 '            image_view: nil,\n            reuse_identifier: crate::objc::nil,\n            cell_style: 0,\n            selected: false,\n            highlighted: false,\n            selection_style: 1,\n            cell_separator: Default::default(),')
    for getter,field,kind,default in [('isSelected','selected','bool','false'),('isHighlighted','highlighted','bool','false'),('selectionStyle','selection_style','i32','0')]:
        replace_once(path,f'- ({kind}){getter} {{ {default} }}',f'- ({kind}){getter} {{env.objc.borrow::<UITableViewCellHostObject>(this).{field}}}')
    for setter,field,kind,arg in [('Selected','selected','bool','selected'),('Highlighted','highlighted','bool','highlighted'),('SelectionStyle','selection_style','i32','style')]:
        replace_once(path,f'- (())set{setter}:({kind})_{arg} {{}}',f'- (())set{setter}:({kind})value {{env.objc.borrow_mut::<UITableViewCellHostObject>(this).{field}=value;()=msg![env;this setNeedsDisplay];}}')
        if kind=='bool':
            replace_once(path,f'- (())set{setter}:({kind})_{arg} animated:(bool)_animated {{}}',f'- (())set{setter}:({kind})value animated:(bool)_animated {{()=msg![env;this set{setter}:value];}}')
    replace_once(path,'- (id)accessoryView { nil }','''- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)separatorInset {env.objc.borrow::<UITableViewCellHostObject>(this).cell_separator}
- (())setSeparatorInset:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)value {env.objc.borrow_mut::<UITableViewCellHostObject>(this).cell_separator=value;}
- (id)accessoryView { nil }''')
    replace_once(path, '- (id)reuseIdentifier { nil }', '''- (id)reuseIdentifier {env.objc.borrow::<UITableViewCellHostObject>(this).reuse_identifier}
- (i32)style {env.objc.borrow::<UITableViewCellHostObject>(this).cell_style}''')
    replace_once(path, '''- (id)initWithStyle:(i32)_style reuseIdentifier:(id)_identifier {
    let frame = <CGRect as Default>::default();
    msg![env; this initWithFrame:frame]
}''', '''- (id)initWithStyle:(i32)style reuseIdentifier:(id)identifier {
    let frame=CGRect::default();let this:id=msg![env;this initWithFrame:frame];
    oldnewios_reuse::identifier(env,this,identifier);
    env.objc.borrow_mut::<UITableViewCellHostObject>(this).cell_style=style;this
}''')
    replace_once(path, '''- (id)initWithFrame:(CGRect)frame reuseIdentifier:(id)_identifier {
    msg![env; this initWithFrame:frame]
}''', '''- (id)initWithFrame:(CGRect)frame reuseIdentifier:(id)identifier {
    let this:id=msg![env;this initWithFrame:frame];oldnewios_reuse::identifier(env,this,identifier);this
}''')
    replace_once(path, '    if image_view != nil { release(env, image_view); }', '''    if image_view != nil { release(env, image_view); }
    let identifier=env.objc.borrow::<UITableViewCellHostObject>(this).reuse_identifier;
    release(env,identifier);''')
    replace_once(path, '    retain(env, view);\n    if content_view != nil {', '    if content_view != nil {')
    replace_once(path, '            let _: () = msg![env; cell removeFromSuperview];',
                 '            oldnewios_reuse::recycle(env,this,cell);\n            let _: () = msg![env; cell removeFromSuperview];')
    replace_once(path, '    clear_cells(env, this, false);',
                 '    clear_cells(env, this, false);\n    oldnewios_reuse::cleanup(env,this);')
    replace_once(path, '    // Drop existing cells before recreating them.',
                 '    oldnewios_reuse::clear_sections(env,this);\n    // Drop existing cells before recreating them.')
    replace_once(path, '    for section in 0..num_sections {', '''    for section in 0..num_sections {
        y+=oldnewios_reuse::section(env,this,section,true,width,y);''')
    replace_once(path, '            retain(env, cell);\n\n            let frame', '''            retain(env, cell);
            oldnewios_reuse::remove_from_pool(env,this,cell);
            let delegate=env.objc.borrow::<UITableViewHostObject>(this).table_delegate;
            let requested:f32=if delegate!=nil && env.objc.object_has_method_named(&env.mem,delegate,"tableView:heightForRowAtIndexPath:") {
                msg![env;delegate tableView:this heightForRowAtIndexPath:index_path]
            }else{row_height};
            let row_height=if requested.is_finite() && requested>0.0 {requested}else{44.0};
            let frame''')
    replace_once(path, '            new_paths.push(index_path);\n        }\n    }',
                 '            new_paths.push(index_path);\n        }\n        y+=oldnewios_reuse::section(env,this,section,false,width,y);\n    }')
    replace_once(path, '''- (id)dequeueReusableCellWithIdentifier:(id)_identifier {
    // We don't keep a reuse pool; returning nil forces the data source to
    // create a fresh cell, which is always valid per Apple's API.
    nil
}''', '''- (id)dequeueReusableCellWithIdentifier:(id)identifier {oldnewios_reuse::dequeue(env,this,identifier,false,false)}
- (id)dequeueReusableCellWithIdentifier:(id)identifier forIndexPath:(id)_path {oldnewios_reuse::dequeue(env,this,identifier,true,false)}
- (id)dequeueReusableHeaderFooterViewWithIdentifier:(id)identifier {oldnewios_reuse::dequeue(env,this,identifier,false,true)}
- (id)indexPathsForVisibleRows {oldnewios_reuse::visible(env,this,true)}
- (id)_visibleHeaderFooterViews {oldnewios_reuse::visible(env,this,false)}
- (id)headerViewForSection:(i32)section {env.objc.borrow::<UITableViewHostObject>(this).reuse.section_views.get(&(section,true)).copied().unwrap_or(nil)}
- (id)footerViewForSection:(i32)section {env.objc.borrow::<UITableViewHostObject>(this).reuse.section_views.get(&(section,false)).copied().unwrap_or(nil)}
- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)separatorInset {env.objc.borrow::<UITableViewHostObject>(this).reuse.separator}
- (())setSeparatorInset:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)value {env.objc.borrow_mut::<UITableViewHostObject>(this).reuse.separator=value;()=msg![env;this setNeedsLayout];}''')
    replace_once(path, '''- (())registerClass:(id)_class forCellReuseIdentifier:(id)_identifier {}
- (())registerNib:(id)_nib forCellReuseIdentifier:(id)_identifier {}''', '''- (())registerClass:(id)class forCellReuseIdentifier:(id)identifier {oldnewios_reuse::register(env,this,identifier,class,false,false)}
- (())registerNib:(id)nib forCellReuseIdentifier:(id)identifier {oldnewios_reuse::register(env,this,identifier,nib,true,false)}
- (())registerClass:(id)class forHeaderFooterViewReuseIdentifier:(id)identifier {oldnewios_reuse::register(env,this,identifier,class,false,true)}
- (())registerNib:(id)nib forHeaderFooterViewReuseIdentifier:(id)identifier {oldnewios_reuse::register(env,this,identifier,nib,true,true)}''')
    with path.open('a', encoding='utf-8') as stream:
        stream.write('\npub(crate) mod oldnewios_reuse;\n')
    replace_once(root/'src/frameworks/uikit.rs','        ui_view::ui_table_view::CLASSES,',
                 '        ui_view::ui_table_view::CLASSES,\n        ui_view::ui_table_view::oldnewios_reuse::CLASSES,')
    path = root / 'src/frameworks/foundation/ns_bundle.rs'
    source = path.read_text(encoding='utf-8')
    start = '    let mut unknown_codes = HashSet::new();'
    end = '    // Fallback to English.'
    assert source.count(start)==2
    after='''    for i in 0..lang_count {
        let lang_code:id=msg![env;langs objectAtIndex:i];
        let tag=ns_string::to_rust_string(env,lang_code).into_owned();
        for project in oldnewios_localization::projects(&tag) {
            let project=ns_string::from_rust_string(env,project);
            let path=path_for_resource_helper(env,this,name,project,directory,extension);
            release(env,project);
            if path!=nil {return path;}
        }
    }
'''
    for _ in range(2):
        first=source.index(start);last=source.index(end,first)
        source=source[:first]+after+source[last:]
    source+='\npub(crate) mod oldnewios_localization;\n'
    path.write_text(source,encoding='utf-8',newline='\n')
    path=root/'src/frameworks/uikit/ui_view.rs'
    replace_once(path,'    tint_color: id,','''    tint_color: id,
    layout_margins: super::ui_geometry::UIEdgeInsets,
    preserves_superview_layout_margins: bool,
    layout_margins_follow_readable_width: bool,''')
    replace_once(path,'            tint_color: nil,','''            tint_color: nil,
            layout_margins: super::ui_geometry::UIEdgeInsets{top:8.0,left:8.0,bottom:8.0,right:8.0},
            preserves_superview_layout_margins:false,
            layout_margins_follow_readable_width:false,''')
    replace_once(path,'- (id)superview {','''- (super::ui_geometry::UIEdgeInsets)layoutMargins {env.objc.borrow::<UIViewHostObject>(this).layout_margins}
- (())setLayoutMargins:(super::ui_geometry::UIEdgeInsets)value {env.objc.borrow_mut::<UIViewHostObject>(this).layout_margins=value;()=msg![env;this setNeedsLayout];}
- (bool)preservesSuperviewLayoutMargins {env.objc.borrow::<UIViewHostObject>(this).preserves_superview_layout_margins}
- (())setPreservesSuperviewLayoutMargins:(bool)value {env.objc.borrow_mut::<UIViewHostObject>(this).preserves_superview_layout_margins=value;()=msg![env;this setNeedsLayout];}
- (bool)layoutMarginsFollowReadableWidth {env.objc.borrow::<UIViewHostObject>(this).layout_margins_follow_readable_width}
- (())setLayoutMarginsFollowReadableWidth:(bool)value {env.objc.borrow_mut::<UIViewHostObject>(this).layout_margins_follow_readable_width=value;()=msg![env;this setNeedsLayout];}
- (id)superview {''')
    path=root/'src/frameworks/uikit/ui_color.rs'
    replace_once(path,'- (CGColorRef)CGColor {','''- (CGFloat)alphaComponent {
    let color:CGColorRef=msg![env;this CGColor];
    crate::frameworks::core_graphics::cg_color::to_rgba(&env.objc,color).3
}
- (CGColorRef)CGColor {''')
    path=root/'src/frameworks/foundation.rs'
    replace_once(path,'pub mod ns_index_set;','pub mod ns_index_set;\npub(crate) mod oldnewios_attributed;')
    replace_once(path,'        ns_index_set::CLASSES,','        ns_index_set::CLASSES,\n        oldnewios_attributed::CLASSES,')
    path=root/'src/frameworks/uikit/ui_view/ui_label.rs'
    replace_once(path,'pub struct UILabelHostObject {','pub struct UILabelHostObject {\n    attributed_text: id,')
    replace_once(path,'            text: nil,','            text: nil,\n            attributed_text: nil,')
    replace_once(path,'- (id)initWithCoder:(id)coder {','''+ (id)_defaultAttributes {
    let font:id=msg_class![env;UIFont systemFontOfSize:17.0f32];
    let color:id=msg_class![env;UIColor blackColor];
    let paragraph:id=msg_class![env;NSParagraphStyle defaultParagraphStyle];
    let attrs:id=msg_class![env;NSMutableDictionary dictionary];
    for(key,value)in [("NSFont",font),("NSColor",color),("NSParagraphStyle",paragraph)] {
        let key=crate::frameworks::foundation::ns_string::get_static_str(env,key);
        ()=msg![env;attrs setObject:value forKey:key];
    }
    attrs
}
- (id)initWithCoder:(id)coder {''')
    replace_once(path,'- (())setText:(id)new_text {','''- (id)attributedText {env.objc.borrow::<UILabelHostObject>(this).attributed_text}
- (())setAttributedText:(id)value {
    let value:id=msg![env;value copy];
    let text:id=msg![env;value string];()=msg![env;this setText:text];
    env.objc.borrow_mut::<UILabelHostObject>(this).attributed_text=value;
    let length:u32=msg![env;value length];
    if length>0 {
        let out=crate::mem::MutPtr::<crate::frameworks::foundation::NSRange>::null();
        let attrs:id=msg![env;value attributesAtIndex:0u32 effectiveRange:out];
        for(key,kind)in [("NSFont",0),("NSColor",1),("NSParagraphStyle",2)] {
            let key=crate::frameworks::foundation::ns_string::get_static_str(env,key);
            let object:id=msg![env;attrs objectForKey:key];
            if object!=nil {
                if kind==0 {()=msg![env;this setFont:object];}
                else if kind==1 {()=msg![env;this setTextColor:object];}
                else {let alignment:i32=msg![env;object alignment];let mode:i32=msg![env;object lineBreakMode];()=msg![env;this setTextAlignment:alignment];()=msg![env;this setLineBreakMode:mode];}
            }
        }
    }
    ()=msg![env;this setNeedsDisplay];
}
- (CGFloat)_firstBaselineOffsetFromTop {
    let font=env.objc.borrow::<UILabelHostObject>(this).font;
    let bounds:CGRect=msg![env;this bounds];let height:CGFloat=msg![env;font lineHeight];let ascender:CGFloat=msg![env;font ascender];
    (bounds.size.height-height).max(0.0)/2.0+ascender
}
- (())setText:(id)new_text {
    let old=std::mem::replace(&mut env.objc.borrow_mut::<UILabelHostObject>(this).attributed_text,nil);release(env,old);''')
    replace_once(path,'- (())dealloc {','''- (())dealloc {
    let attributed=env.objc.borrow::<UILabelHostObject>(this).attributed_text;release(env,attributed);''')
