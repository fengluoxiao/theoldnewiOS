"""Render supplementary layout categories instead of silently dropping them."""
def apply(root,replace_once):
    p=root/'src/frameworks/uikit/ui_view/ui_collection_view.rs'
    replace_once(p,'mod oldnewios_collection;','mod oldnewios_collection;\nmod oldnewios_supplementary;')
    replace_once(p,'    collection: oldnewios_collection::State,','    collection: oldnewios_collection::State,\n    supplementary: oldnewios_supplementary::State,')
    replace_once(p,'            collection: Default::default(),','            collection: Default::default(),\n            supplementary: Default::default(),')
    replace_once(p,'    oldnewios_collection::cleanup(env, this);','    oldnewios_supplementary::cleanup(env,this);\n    oldnewios_collection::cleanup(env, this);')
    replace_once(p,'''- (())registerClass:(id)_class
    forSupplementaryViewOfKind:(id)_kind
           withReuseIdentifier:(id)_identifier {}''','''- (())registerClass:(id)class forSupplementaryViewOfKind:(id)kind withReuseIdentifier:(id)identifier {oldnewios_supplementary::register(env,this,kind,identifier,class,false);}''')
    replace_once(p,'''- (())registerNib:(id)_nib
    forSupplementaryViewOfKind:(id)_kind
           withReuseIdentifier:(id)_identifier {}''','''- (())registerNib:(id)nib forSupplementaryViewOfKind:(id)kind withReuseIdentifier:(id)identifier {oldnewios_supplementary::register(env,this,kind,identifier,nib,true);}''')
    replace_once(p,'''- (id)dequeueReusableSupplementaryViewOfKind:(id)_kind
                         withReuseIdentifier:(id)_identifier
                                forIndexPath:(id)_index_path {
    nil
}''','''- (id)dequeueReusableSupplementaryViewOfKind:(id)kind withReuseIdentifier:(id)identifier forIndexPath:(id)path {oldnewios_supplementary::dequeue(env,this,kind,identifier,path)}
- (id)supplementaryViewForElementKind:(id)kind atIndexPath:(id)path {oldnewios_supplementary::lookup(env,this,kind,path)}
- (id)visibleSupplementaryViewsOfKind:(id)kind {oldnewios_supplementary::visible(env,this,kind,false)}
- (id)indexPathsForVisibleSupplementaryElementsOfKind:(id)kind {oldnewios_supplementary::visible(env,this,kind,true)}''')
    marker='''    let host_object = Box::<UICollectionReusableViewHostObject>::default();
    env.objc.alloc_object(this, host_object, &mut env.mem)
}'''
    replace_once(p,marker,marker+'''
- (())applyLayoutAttributes:(id)attributes {
    let frame:CGRect=msg![env;attributes frame];let alpha:CGFloat=msg![env;attributes alpha];let hidden:bool=msg![env;attributes isHidden];let z:NSInteger=msg![env;attributes zIndex];
    ()=msg![env;this setFrame:frame];()=msg![env;this setAlpha:alpha];()=msg![env;this setHidden:hidden];
    let layer:id=msg![env;this layer];()=msg![env;layer setZPosition:(z as f32)];
}
- (())dealloc {let identifier=env.objc.get_host_object(this).and_then(|h|h.as_any().downcast_ref::<UICollectionReusableViewHostObject>()).map_or(nil,|h|h.reuse_identifier);release(env,identifier);()=msg_super![env;this dealloc];}
''')
    replace_once(p,'''    let hidden:bool=msg![env;attributes isHidden];
    ()=msg![env;this setFrame:frame];''','''    let hidden:bool=msg![env;attributes isHidden];
    let z:NSInteger=msg![env;attributes zIndex];let layer:id=msg![env;this layer];()=msg![env;layer setZPosition:(z as f32)];
    ()=msg![env;this setFrame:frame];''')
    marker='''    let host_object = Box::new(UICollectionViewLayoutHostObject {
        collection_view: nil,
    });
    env.objc.alloc_object(this, host_object, &mut env.mem)
}'''
    replace_once(p,marker,marker+'''
- (id)layoutAttributesForSupplementaryViewOfKind:(id)kind atIndexPath:(id)path {
    let view=env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    if view==nil{nil}else{oldnewios_supplementary::flow_attribute(env,view,kind,path)}
}
''')
