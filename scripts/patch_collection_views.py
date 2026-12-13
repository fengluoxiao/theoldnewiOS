"""Implement collection data-source, reuse and layout contracts for all guests."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_collection_view.rs'
    replace_once(path,'use crate::frameworks::core_graphics::{CGFloat, CGPoint, CGRect, CGSize};',
                 'pub(crate) mod oldnewios_collection;\nuse crate::frameworks::core_graphics::{CGFloat, CGPoint, CGRect, CGSize};')
    replace_once(path,'struct UICollectionViewHostObject {','struct UICollectionViewHostObject {\n    collection: oldnewios_collection::State,')
    replace_once(path,'        UICollectionViewHostObject {','        UICollectionViewHostObject {\n            collection: Default::default(),')
    replace_once(path,'struct UICollectionViewFlowLayoutHostObject {',
                 'struct UICollectionViewFlowLayoutHostObject {\n    superclass: UICollectionViewLayoutHostObject,')
    replace_once(path,'impl HostObject for UICollectionViewFlowLayoutHostObject {}',
                 'impl_HostObject_with_superclass!(UICollectionViewFlowLayoutHostObject);')
    replace_once(path,'        UICollectionViewFlowLayoutHostObject {',
                 '        UICollectionViewFlowLayoutHostObject {\n            superclass: Default::default(),')
    replace_once(path,'        release(env, cell);\n    }\n}\n\npub const CLASSES:',
                 '        if remove_subviews { oldnewios_collection::recycle(env, this, cell); } else { release(env, cell); }\n    }\n}\n\npub const CLASSES:')
    replace_once(path,'    clear_cells(env, this, false);','    clear_cells(env, this, false);\n    oldnewios_collection::cleanup(env, this);')
    replace_once(path,'    env.objc.borrow_mut::<UICollectionViewHostObject>(this).data_source = ds;',
                 '    env.objc.borrow_mut::<UICollectionViewHostObject>(this).data_source = ds;\n    oldnewios_collection::reload(env, this);')
    replace_once(path,'- (())invalidateLayout {}', '''- (())invalidateLayout {
    let collection = env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    oldnewios_collection::invalidate(env, collection);
}
- (id)layoutAttributesForItemAtIndexPath:(id)path {
    let collection=env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    if collection==nil {return nil;}
    oldnewios_collection::attributes(env,collection,path)
}
- (id)layoutAttributesForElementsInRect:(CGRect)rect {
    let collection=env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    if collection==nil {return nil;}
    oldnewios_collection::attributes_in_rect(env,collection,rect)
}''')
    replace_once(path, '- (())invalidateLayout {', '''- (CGPoint)targetContentOffsetForProposedContentOffset:(CGPoint)offset { offset }
- (CGPoint)targetContentOffsetForProposedContentOffset:(CGPoint)offset withScrollingVelocity:(CGPoint)_velocity { offset }
- (())invalidateLayoutWithContext:(id)_context { ()=msg![env;this invalidateLayout]; }
- (())invalidateLayout {''')
    replace_once(path, '- (id)indexPathsForVisibleItems {', '''- (id)layoutAttributesForItemAtIndexPath:(id)path {
    oldnewios_collection::layout(env,this);
    let layout=env.objc.borrow::<UICollectionViewHostObject>(this).layout;
    if layout==nil { return nil; }
    msg![env;layout layoutAttributesForItemAtIndexPath:path]
}
- (())_applyLayoutAttributes:(id)attributes toView:(id)view {
    if attributes==nil || view==nil { return; }
    let frame:CGRect=msg![env;attributes frame];
    let alpha:CGFloat=msg![env;attributes alpha];
    let hidden:bool=msg![env;attributes isHidden];
    ()=msg![env;view setFrame:frame];
    ()=msg![env;view setAlpha:alpha];
    ()=msg![env;view setHidden:hidden];
}
- (id)indexPathsForVisibleItems {''')
    source=path.read_text(encoding='utf-8')
    assignment='    env.objc.borrow_mut::<UICollectionViewHostObject>(this).layout = layout;'
    assert source.count(assignment)==2
    source=source.replace(assignment,assignment+'\n    oldnewios_collection::attach(env, this, layout);')
    old='''- (())setCollectionViewLayout:(id)layout {
    let old = env.objc.borrow::<UICollectionViewHostObject>(this).layout;
    release(env, old);
    retain(env, layout);
    env.objc.borrow_mut::<UICollectionViewHostObject>(this).layout = layout;
    oldnewios_collection::attach(env, this, layout);
}'''
    assert source.count(old)==1
    source=source.replace(old,'''- (())setCollectionViewLayout:(id)layout {
    oldnewios_collection::set_layout(env,this,layout);
}''')
    start=source.index('- (())registerClass:(id)_class forCellWithReuseIdentifier:')
    stop=source.index('- (())registerClass:(id)_class\n    forSupplementaryViewOfKind:',start)
    source=source[:start]+'''- (())registerClass:(id)class forCellWithReuseIdentifier:(id)identifier {
    oldnewios_collection::register(env,this,identifier,class,false);
}
- (())registerNib:(id)nib forCellWithReuseIdentifier:(id)identifier {
    oldnewios_collection::register(env,this,identifier,nib,true);
}

'''+source[stop:]
    start=source.index('- (id)dequeueReusableCellWithReuseIdentifier:')
    stop=source.index('- (id)dequeueReusableSupplementaryViewOfKind:',start)
    source=source[:start]+'''- (id)dequeueReusableCellWithReuseIdentifier:(id)identifier forIndexPath:(id)path {
    oldnewios_collection::dequeue(env,this,identifier,path)
}

'''+source[stop:]
    start=source.index('- (())reloadData {')
    stop=source.index('- (())reloadSections:',start)
    source=source[:start]+'''- (())reloadData {
    oldnewios_collection::reload(env,this);
}
- (())layoutSubviews {
    ()=msg_super![env;this layoutSubviews];
    oldnewios_collection::layout(env,this);
}

'''+source[stop:]
    start=source.index('- (())scrollToItemAtIndexPath:')
    stop=source.index('// MARK: - Number queries',start)
    source=source[:start]+'''- (())scrollToItemAtIndexPath:(id)path atScrollPosition:(NSInteger)position animated:(bool)animated {
    oldnewios_collection::scroll(env,this,path,position,animated);
}

'''+source[stop:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path,'''- (CGSize)collectionViewContentSize {
    CGSize {
        width: 0.0,
        height: 0.0,
    }
}''','''- (CGSize)collectionViewContentSize {
    let collection=env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    if collection==nil {return CGSize::default();}
    oldnewios_collection::base_content(env,collection)
}''')
    replace_once(path,'- (id)indexPathsForVisibleItems {\n    msg_class![env; NSArray new]\n}',
                 '- (id)indexPathsForVisibleItems { oldnewios_collection::visible_paths(env,this) }')
    replace_once(path,'- (id)cellForItemAtIndexPath:(id)_path {\n    nil\n}',
                 '- (id)cellForItemAtIndexPath:(id)path { oldnewios_collection::cell(env,this,path) }')
    replace_once(path,'- (())prepareForReuse {\n    env.objc', '''- (id)reuseIdentifier { env.objc.borrow::<UICollectionViewCellHostObject>(this).reuse_identifier }
- (())applyLayoutAttributes:(id)attributes {
    let frame:CGRect=msg![env;attributes frame];
    let alpha:CGFloat=msg![env;attributes alpha];
    let hidden:bool=msg![env;attributes isHidden];
    ()=msg![env;this setFrame:frame];
    ()=msg![env;this setAlpha:alpha];
    ()=msg![env;this setHidden:hidden];
}
- (())layoutSubviews {
    ()=msg_super![env;this layoutSubviews];
    let content=env.objc.borrow::<UICollectionViewCellHostObject>(this).content_view;
    let bounds:CGRect=msg![env;this bounds];
    ()=msg![env;content setFrame:bounds];
}
- (())prepareForReuse {
    env.objc''')
    replace_once(path,'    release(env, content_view);', '''    let identifier=env.objc.borrow::<UICollectionViewCellHostObject>(this).reuse_identifier;
    release(env,identifier);
    release(env, content_view);''')
    replace_once(path,'    () = msg![env; this addSubview:content_view];',
                 '    () = msg![env;content_view setAutoresizingMask:18u32];\n    () = msg![env; this addSubview:content_view];')
    replace_once(path, '- (CGRect)sectionInset {', '- (crate::frameworks::uikit::ui_geometry::UIEdgeInsets)sectionInset {')
    replace_once(path, '''    CGRect {
        origin: CGPoint { x: host.section_inset_top, y: host.section_inset_left },
        size: CGSize { width: host.section_inset_bottom, height: host.section_inset_right },
    }''', '''    crate::frameworks::uikit::ui_geometry::UIEdgeInsets {
        top:host.section_inset_top,left:host.section_inset_left,bottom:host.section_inset_bottom,right:host.section_inset_right,
    }''')
    replace_once(path,'- (())setSectionInset:(CGRect)insets {', '- (())setSectionInset:(crate::frameworks::uikit::ui_geometry::UIEdgeInsets)insets {')
    for old,new in [('insets.origin.x','insets.top'),('insets.origin.y','insets.left'),('insets.size.width','insets.bottom'),('insets.size.height','insets.right')]:
        replace_once(path,old,new)
    # UIKit invalidates a flow layout when its metrics change. A controller
    # often resolves them after its first layout; keeping the 50-point default
    # frames until an unrelated reload breaks nested lists and hit testing.
    source = path.read_text(encoding='utf-8')
    for selector, field, argument in [
        ('setScrollDirection', 'scroll_direction', 'dir'),
        ('setMinimumLineSpacing', 'minimum_line_spacing', 'spacing'),
        ('setMinimumInteritemSpacing', 'minimum_interitem_spacing', 'spacing'),
        ('setItemSize', 'item_size', 'size'),
        ('setEstimatedItemSize', 'estimated_item_size', 'size'),
        ('setHeaderReferenceSize', 'header_reference_size', 'size'),
        ('setFooterReferenceSize', 'footer_reference_size', 'size'),
    ]:
        start = source.index('- (())' + selector + ':')
        body = source.index('{', start)
        end = source.index('\n}', body)
        source = source[:body+1] + f'''
    if env.objc.borrow::<UICollectionViewFlowLayoutHostObject>(this).{field} == {argument} {{ return; }}
    env.objc.borrow_mut::<UICollectionViewFlowLayoutHostObject>(this).{field} = {argument};
    () = msg![env;this invalidateLayout];''' + source[end:]
    start = source.index('- (())setSectionInset:')
    body = source.index('{', start)
    end = source.index('\n}', body)
    source = source[:body+1] + '''
    let h = env.objc.borrow_mut::<UICollectionViewFlowLayoutHostObject>(this);
    if (h.section_inset_top,h.section_inset_left,h.section_inset_bottom,h.section_inset_right) ==
       (insets.top,insets.left,insets.bottom,insets.right) { return; }
    h.section_inset_top=insets.top; h.section_inset_left=insets.left;
    h.section_inset_bottom=insets.bottom; h.section_inset_right=insets.right;
    () = msg![env;this invalidateLayout];''' + source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'src/frameworks/uikit.rs','        ui_view::ui_collection_view::CLASSES,',
                 '        ui_view::ui_collection_view::CLASSES,\n        ui_view::ui_collection_view::oldnewios_collection::CLASSES,')
    scroll=root/'src/frameworks/uikit/ui_view/ui_scroll_view.rs'
    replace_once(scroll,'- (())setContentOffset:(CGPoint)offset {', '''- (())setContentOffset:(CGPoint)offset {
    let previous=env.objc.borrow::<UIScrollViewHostObject>(this).content_offset;''')
    replace_once(scroll,'''    () = msg![env; this setBounds:bounds];
    () = msg![env; this setNeedsDisplay];
}''','''    () = msg![env; this setBounds:bounds];
    () = msg![env; this setNeedsDisplay];
    if previous!=offset {
        let delegate:id=msg![env;this delegate];
        if env.objc.object_has_method_named(&env.mem,delegate,"scrollViewDidScroll:") {
            ()=msg![env;delegate scrollViewDidScroll:this];
        }
    }
}''')
