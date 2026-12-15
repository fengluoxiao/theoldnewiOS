"""Preserve guest constraints and bridge fitting sizes to public host UIKit."""
def apply(root,replace_once):
    p=root/'src/frameworks/uikit/ui_application.rs'
    s=p.read_text(encoding='utf-8');a=s.index('- (CGRect)statusBarFrame {');b=s.index('\n}',a)+2
    s=s[:a]+'''- (CGRect)statusBarFrame {
    let screen:id=msg_class![env;UIScreen mainScreen];let bounds:CGRect=msg![env;screen bounds];
    let hidden=env.framework_state.uikit.ui_application.status_bar_hidden;
    CGRect{origin:bounds.origin,size:crate::frameworks::core_graphics::CGSize{width:bounds.size.width,height:if hidden{0.0}else{20.0}}}
}'''+s[b:];p.write_text(s,encoding='utf-8',newline='\n')
    p=root/'src/frameworks/uikit.rs'
    replace_once(p,'pub mod ui_layout_placeholders;','pub(crate) mod ui_layout_placeholders;')
    p=root/'src/frameworks/uikit/ui_view.rs'
    replace_once(p,'pub(crate) struct UIViewHostObject {','pub(crate) struct UIViewHostObject {\n    fitting: oldnewios_fitting::State,\n    semantic_content_attribute:i32,')
    replace_once(p,'        UIViewHostObject {\n','        UIViewHostObject {\n            fitting: Default::default(),\n            semantic_content_attribute:0,')
    # Destruction must release installed constraints before borrowing fields.
    replace_once(p,'- (())dealloc {','- (())dealloc {\n    oldnewios_fitting::dispose(env,this);')
    s=p.read_text(encoding='utf-8');a=s.index('- (())setTranslatesAutoresizingMaskIntoConstraints:');b=s.index('// Broad UIKit/Cocos compatibility.',a)
    s=s[:a]+'''- (())setTranslatesAutoresizingMaskIntoConstraints:(bool)value{env.objc.borrow_mut::<UIViewHostObject>(this).fitting.translates=Some(value);}
- (bool)translatesAutoresizingMaskIntoConstraints{env.objc.borrow::<UIViewHostObject>(this).fitting.translates.unwrap_or(true)}
- (())addConstraint:(id)value{oldnewios_fitting::add(env,this,value);}
- (())removeConstraint:(id)value{oldnewios_fitting::remove(env,this,value);}
- (())addConstraints:(id)values{let count:u32=msg![env;values count];for index in 0..count{let value:id=msg![env;values objectAtIndex:index];oldnewios_fitting::add(env,this,value);}}
- (())removeConstraints:(id)values{let count:u32=msg![env;values count];for index in 0..count{let value:id=msg![env;values objectAtIndex:index];oldnewios_fitting::remove(env,this,value);}}
- (id)constraints{let values=env.objc.borrow::<UIViewHostObject>(this).fitting.constraints.clone();for &value in &values{retain(env,value);}let array=ns_array::from_vec(env,values);autorelease(env,array)}
- (())addLayoutGuide:(id)guide{oldnewios_fitting::add_guide(env,this,guide);}
- (())removeLayoutGuide:(id)guide{oldnewios_fitting::remove_guide(env,this,guide);}
- (id)layoutGuides{let values=env.objc.borrow::<UIViewHostObject>(this).fitting.guides.clone();for &value in &values{retain(env,value);}let array=ns_array::from_vec(env,values);autorelease(env,array)}
- (CGSize)intrinsicContentSize{CGSize{width:-1.0,height:-1.0}}
- (i32)semanticContentAttribute{env.objc.borrow::<UIViewHostObject>(this).semantic_content_attribute}
- (())setSemanticContentAttribute:(i32)value{env.objc.borrow_mut::<UIViewHostObject>(this).semantic_content_attribute=value;()=msg![env;this setNeedsLayout];}
- (i32)effectiveUserInterfaceLayoutDirection{oldnewios_fitting::direction(env,this)}
- (CGSize)systemLayoutSizeFittingSize:(CGSize)size{oldnewios_fitting::fitting(env,this,size,50.0,50.0)}
- (CGSize)systemLayoutSizeFittingSize:(CGSize)size withHorizontalFittingPriority:(f32)horizontal verticalFittingPriority:(f32)vertical{oldnewios_fitting::fitting(env,this,size,horizontal,vertical)}
- (bool)_isInAWindow{let window:id=msg![env;this window];window!=nil}
- (())setNeedsUpdateConstraints{env.objc.borrow_mut::<UIViewHostObject>(this).fitting.needs_update=true;()=msg![env;this setNeedsLayout];}
- (bool)needsUpdateConstraints{env.objc.borrow::<UIViewHostObject>(this).fitting.needs_update}
- (())updateConstraints{env.objc.borrow_mut::<UIViewHostObject>(this).fitting.needs_update=false;}
- (())updateConstraintsIfNeeded{oldnewios_fitting::update(env,this);}
- (())invalidateIntrinsicContentSize{()=msg![env;this setNeedsUpdateConstraints];}
- (f32)contentHuggingPriorityForAxis:(i32)axis{if (0..2).contains(&axis){env.objc.borrow::<UIViewHostObject>(this).fitting.hugging[axis as usize].unwrap_or(250.0)}else{0.0}}
- (())setContentHuggingPriority:(f32)value forAxis:(i32)axis{if (0..2).contains(&axis){env.objc.borrow_mut::<UIViewHostObject>(this).fitting.hugging[axis as usize]=Some(value);()=msg![env;this setNeedsUpdateConstraints];}}
- (f32)contentCompressionResistancePriorityForAxis:(i32)axis{if (0..2).contains(&axis){env.objc.borrow::<UIViewHostObject>(this).fitting.resistance[axis as usize].unwrap_or(750.0)}else{0.0}}
- (())setContentCompressionResistancePriority:(f32)value forAxis:(i32)axis{if (0..2).contains(&axis){env.objc.borrow_mut::<UIViewHostObject>(this).fitting.resistance[axis as usize]=Some(value);()=msg![env;this setNeedsUpdateConstraints];}}

'''+s[b:]
    s+='\npub(crate) mod oldnewios_fitting;\n';p.write_text(s,encoding='utf-8',newline='\n')
    replace_once(root/'src/frameworks/uikit/ui_view/oldnewios_layout.rs',
                 '        () = msg![env; view layoutSubviews];',
                 '        super::oldnewios_fitting::layout(env,view);\n        () = msg![env; view layoutSubviews];')
    p=root/'src/frameworks/uikit/ui_layout_placeholders.rs'
    replace_once(p,'struct NSLayoutConstraintHostObject {','struct NSLayoutConstraintHostObject {\n    weak_items: [crate::mem::MutPtr<id>;2],')
    s=p.read_text(encoding='utf-8')
    for name in ['first_item','second_item']:
        s=s.replace(f'    if {name} != nil {{ retain(env, {name}); }}\n','')
        s=s.replace(f'    if {name} != nil {{ release(env, {name}); }}\n','')
    s=s.replace('        host.active = true;','        host.active = false;')
    s=s.replace('    autorelease(env, constraint)','    oldnewios_constraint_items(env,constraint,first_item,second_item);\n    autorelease(env, constraint)',1)
    s=s.replace('    this\n}\n\n- (id)firstItem', '    oldnewios_constraint_items(env,this,first_item,second_item);\n    this\n}\n\n- (id)firstItem',1)
    for index,name in enumerate(['first_item','second_item']):
        s=s.replace(f'env.objc.borrow::<NSLayoutConstraintHostObject>(this).{name}',f'oldnewios_constraint_item(env,this,{index})')
    s=s.replace('    env.objc.borrow_mut::<NSLayoutConstraintHostObject>(this).active = active;','    super::ui_view::oldnewios_fitting::activate(env,this,active);')
    s=s.replace('    env.objc.dealloc_object(this, &mut env.mem)','    let slots=env.objc.borrow::<NSLayoutConstraintHostObject>(this).weak_items;\n    for slot in slots{if !slot.is_null(){crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}}\n    env.objc.dealloc_object(this, &mut env.mem)',1)
    s+='''
fn oldnewios_constraint_items(env:&mut crate::Environment,this:id,first:id,second:id){
    for(index,value)in [first,second].into_iter().enumerate(){let mut slot=env.objc.borrow::<NSLayoutConstraintHostObject>(this).weak_items[index];
        if slot.is_null(){slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,value);env.objc.borrow_mut::<NSLayoutConstraintHostObject>(this).weak_items[index]=slot;}
        else{crate::objc::weak::objc_storeWeak(env,slot,value);}}
}
fn oldnewios_constraint_item(env:&mut crate::Environment,this:id,index:usize)->id{
    let slot=env.objc.borrow::<NSLayoutConstraintHostObject>(this).weak_items[index];if slot.is_null(){nil}else{let value=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,value)}
}
pub(crate) fn oldnewios_set_active(env:&mut crate::Environment,this:id,active:bool){env.objc.borrow_mut::<NSLayoutConstraintHostObject>(this).active=active;}
pub(crate) fn oldnewios_set_guide_frame(env:&mut crate::Environment,this:id,frame:crate::frameworks::core_graphics::CGRect){let h=env.objc.borrow_mut::<UILayoutGuideHostObject>(this);h.frame_origin_x=frame.origin.x;h.frame_origin_y=frame.origin.y;h.frame_size_w=frame.size.width;h.frame_size_h=frame.size.height;}
'''
    p.write_text(s,encoding='utf-8',newline='\n')
    replace_once(root/'build.rs','"resizable_image"] {','"resizable_image", "layout_fitting"] {')
