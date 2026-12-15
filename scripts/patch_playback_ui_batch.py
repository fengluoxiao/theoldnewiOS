"""Connect presentation lifecycle, content transitions and host layer effects."""
def apply(root,replace_once):
    p=root/'src/frameworks/uikit/ui_view_controller.rs'
    replace_once(p,'pub(crate) struct UIViewControllerHostObject {','pub(crate) struct UIViewControllerHostObject {\n    presentation:oldnewios_presentation::State,')
    replace_once(p,'- (())dealloc {','- (())dealloc {\n    oldnewios_presentation::dispose(env,this);')
    s=p.read_text(encoding='utf-8');a=s.index('- (())dismissModalViewControllerAnimated:');b=s.index('// Presents an MPMoviePlayerViewController',a)
    s=s[:a]+'''- (())dismissModalViewControllerAnimated:(bool)animated{oldnewios_presentation::dismiss(env,this,animated);}
'''+s[b:]
    needle='    () = msg![env; modal_vc beginAppearanceTransition:true animated:animated];'
    assert s.count(needle)==1
    s=s.replace(needle,'''    oldnewios_presentation::begin(env,this,modal_vc,window,animated,false);
    let pc=oldnewios_presentation::presentation(env,modal_vc);
    ()=msg![env;pc containerViewWillLayoutSubviews];
'''+needle)
    s=s.replace('    () = msg![env; modal_vc endAppearanceTransition];','''    ()=msg![env;pc containerViewDidLayoutSubviews];
    oldnewios_presentation::animate(env,modal_vc,false);''',1)
    needle='- (id)presentingViewController {'
    assert s.count(needle)==1
    s=s.replace(needle,'''- (id)presentationController{oldnewios_presentation::presentation(env,this)}
- (id)transitionCoordinator{oldnewios_presentation::coordinator(env,this)}
- (id)transitioningDelegate{let slot=env.objc.borrow::<UIViewControllerHostObject>(this).presentation.delegate;if slot.is_null(){nil}else{let value=crate::objc::weak::objc_loadWeakRetained(env,slot);autorelease(env,value)}}
- (())setTransitioningDelegate:(id)value{let mut slot=env.objc.borrow::<UIViewControllerHostObject>(this).presentation.delegate;if slot.is_null(){slot=env.mem.alloc_and_write(nil);crate::objc::weak::objc_initWeak(env,slot,value);env.objc.borrow_mut::<UIViewControllerHostObject>(this).presentation.delegate=slot;}else{crate::objc::weak::objc_storeWeak(env,slot,value);}}
'''+needle)
    s+='\npub(crate) mod oldnewios_presentation;\n';p.write_text(s,encoding='utf-8',newline='\n')
    # The controller derives Default, so the new state is initialized there.
    p=root/'src/frameworks/uikit/ui_view_controller/oldnewios_modal.rs'
    replace_once(p,'    controllers: Vec<id>,','    controllers: Vec<id>,\n    pub(super) transitions:Vec<id>,')
    replace_once(p,'pub(crate) fn flush(env: &mut Environment) {','pub(crate) fn flush(env: &mut Environment) {\n    super::oldnewios_presentation::flush(env);')
    replace_once(p,'                blocks::invoke(env, block.cast_mut().cast());','                super::oldnewios_presentation::complete_block(env,modal,block);')
    replace_once(p,'    blocks::invoke(env, block.cast_mut().cast());','    super::oldnewios_presentation::complete_block(env,owner,block);')
    replace_once(root/'src/frameworks/uikit.rs','        ui_view_controller::CLASSES,','        ui_view_controller::CLASSES,\n        ui_view_controller::oldnewios_presentation::CLASSES,')
    p=root/'src/frameworks/core_animation/ca_layer.rs'
    replace_once(p,'pub(crate) struct CALayerHostObject {','pub(crate) struct CALayerHostObject {\n    pub(crate) effects:oldnewios_effects::Properties,')
    replace_once(p,'    let host_object = Box::new(CALayerHostObject {','    let host_object = Box::new(CALayerHostObject {\n        effects:Default::default(),')
    replace_once(p,'- (())dealloc {','''- (id)initWithLayer:(id)source{oldnewios_effects::clone_model(env,this,source)}
- (id)compositingFilter{env.objc.borrow::<CALayerHostObject>(this).effects.filter}
- (())setCompositingFilter:(id)value{oldnewios_effects::set_filter(env,this,value);}
- (bool)allowsGroupBlending{env.objc.borrow::<CALayerHostObject>(this).effects.group_blending}
- (())setAllowsGroupBlending:(bool)value{env.objc.borrow_mut::<CALayerHostObject>(this).effects.group_blending=value;}
- (bool)allowsGroupOpacity{env.objc.borrow::<CALayerHostObject>(this).effects.group_opacity}
- (())setAllowsGroupOpacity:(bool)value{env.objc.borrow_mut::<CALayerHostObject>(this).effects.group_opacity=value;}
- (())dealloc {
    let filter=env.objc.borrow::<CALayerHostObject>(this).effects.filter;release(env,filter);''')
    # Removed contents animations must invalidate the final static texture too.
    replace_once(p,'- (())removeAnimationForKey:(id)key {','- (())removeAnimationForKey:(id)key {\n    env.objc.borrow_mut::<CALayerHostObject>(this).gles_texture_is_up_to_date=false;')
    replace_once(p,'- (())removeAllAnimations {','- (())removeAllAnimations {\n    env.objc.borrow_mut::<CALayerHostObject>(this).gles_texture_is_up_to_date=false;')
    replace_once(p,'pub fn remove_anonymous_animation(env: &mut Environment, layer: id, animation: id) {','pub fn remove_anonymous_animation(env: &mut Environment, layer: id, animation: id) {\n    env.objc.borrow_mut::<CALayerHostObject>(layer).gles_texture_is_up_to_date=false;')
    with p.open('a',encoding='utf-8')as f:f.write('\npub(crate) mod oldnewios_effects;\n')
    p=root/'src/frameworks/core_animation/composition.rs'
    replace_once(p,'    masks: oldnewios_masks::State,','    masks: oldnewios_masks::State,\n    effects:oldnewios_effects::State,')
    replace_once(p,'    for root_layer in window_layers {','    oldnewios_effects::begin_frame(env);\n    for root_layer in window_layers {')
    replace_once(p,'    let mask=env.objc.borrow::<CALayerHostObject>(layer).mask;','''    let p=oldnewios_effects::properties(env,layer);
    let h=env.objc.borrow::<CALayerHostObject>(layer);
    let group_alpha=p.group_opacity&&h.opacity<1.0&&!h.sublayers.is_empty();
    if !oldnewios_effects::active(env,layer)&&(!p.mode.is_empty()||p.backdrop.is_some()||group_alpha){oldnewios_effects::composite(env,animation_state,layer,transform,opacity,p);return;}
    let mask=env.objc.borrow::<CALayerHostObject>(layer).mask;''')
    replace_once(p,'''    let window = env.window.as_mut().unwrap();
    let mut gles = window.make_internal_gl_ctx_current();

    let opacity = opacity * host_obj.opacity;''','''    let opacity = opacity * oldnewios_effects::own_opacity(env,layer,host_obj.opacity);
    let window = env.window.as_mut().unwrap();
    let mut gles = window.make_internal_gl_ctx_current();''')
    replace_once(p,'    // Draw background color, if any','    drop(gles);oldnewios_effects::draw_backdrop(env,layer,&host_obj,cumulative_transform);\n    let mut gles=env.window.as_mut().unwrap().make_internal_gl_ctx_current();\n    // Draw background color, if any')
    s=p.read_text(encoding='utf-8');a=s.index('    // Sort sublayers by zPosition');b=s.index('\nconst FLOATS_PER_POINT',a)
    tail=s[a:b];assert tail.endswith('}\n')
    s=s[:a]+'''    if !oldnewios_effects::defer_children(env,layer){composite_sublayers(env,animation_state,layer,&host_obj,cumulative_transform,opacity);}
}
unsafe fn composite_sublayers(env:&mut Environment,animation_state:&mut animation::State,layer:id,host_obj:&CALayerHostObject,cumulative_transform:Matrix<4>,opacity:CGFloat){
'''+tail.replace('let replication = host_obj.replication;','let replication = host_obj.replication.clone();')+s[b:]
    s+='\nmod oldnewios_effects;\n';p.write_text(s,encoding='utf-8',newline='\n')
    p=root/'src/frameworks/core_animation/animation.rs'
    replace_once(p,'                "anchorPoint" => {','''                "contents" => {
                    let a=if from_value==nil{presentation.contents}else{from_value};let b=if to_value==nil{presentation.contents}else{to_value};
                    presentation.contents=super::ca_layer::oldnewios_effects::dissolve(env,a,b,interpolation_amount);
                    presentation.gles_texture_is_up_to_date=false;
                }
                "anchorPoint" => {''')
    p=root/'src/frameworks/uikit/ui_view/ui_image_view.rs'
    replace_once(p,'    image: id,','    image: id,\n    animates_contents:bool,')
    replace_once(p,'            image: nil,','            image: nil,\n            animates_contents:false,')
    replace_once(p,'- (id)image {','''- (())_setAnimatesContents:(bool)value{env.objc.borrow_mut::<UIImageViewHostObject>(this).animates_contents=value;}
- (bool)_animatesContents{env.objc.borrow::<UIImageViewHostObject>(this).animates_contents}
- (id)image {''')
    replace_once(p,'    let host_obj = env.objc.borrow_mut::<UIImageViewHostObject>(this);\n    let old_image =', '''    let h=env.objc.borrow::<UIImageViewHostObject>(this);let(animates,previous)=(h.animates_contents,h.image);
    if animates&&previous!=nil&&new_image!=nil&&previous!=new_image {
        let a:id=msg![env;previous CGImage];let b:id=msg![env;new_image CGImage];
        let key=crate::frameworks::foundation::ns_string::get_static_str(env,"contents");
        let animation:id=crate::objc::msg_class![env;CABasicAnimation animationWithKeyPath:key];
        ()=msg![env;animation setFromValue:a];()=msg![env;animation setToValue:b];
        let duration:f64=crate::objc::msg_class![env;CATransaction animationDuration];()=msg![env;animation setDuration:duration];
        let layer:id=msg![env;this layer];()=msg![env;layer addAnimation:animation forKey:key];
    }
    let host_obj = env.objc.borrow_mut::<UIImageViewHostObject>(this);
    let old_image =''')
    p=root/'src/frameworks/uikit/ui_view.rs'
    replace_once(p,'pub(crate) struct UIViewHostObject {','pub(crate) struct UIViewHostObject {\n    backdrop_overlay:i32,')
    replace_once(p,'        UIViewHostObject {','        UIViewHostObject {\n            backdrop_overlay:0,')
    replace_once(p,'- (id)layer {','''- (bool)_drawsAsBackdropOverlay{env.objc.borrow::<UIViewHostObject>(this).backdrop_overlay!=0}
- (())_setDrawsAsBackdropOverlayWithBlendMode:(i32)mode{
    let name=match mode{0=>"normalBlendMode",1=>"plusD",2=>"plusL",3|101=>"colorDodgeBlendMode",100=>"colorBurnBlendMode",_=>{log!("[LAYER-EFFECT] unsupported backdrop overlay mode {}",mode);return;}};
    env.objc.borrow_mut::<UIViewHostObject>(this).backdrop_overlay=mode;
    let layer:id=msg![env;this layer];let filter=get_static_str(env,name);()=msg![env;layer setCompositingFilter:filter];
    if mode!=0{let parent:id=msg![env;this superview];let parent:id=msg![env;parent layer];()=msg![env;parent setAllowsGroupBlending:false];}
}
- (())_setDrawsAsBackdropOverlay:(bool)value{if value{()=msg![env;this _setDrawsAsBackdropOverlayWithBlendMode:1i32];}else{env.objc.borrow_mut::<UIViewHostObject>(this).backdrop_overlay=0;let layer:id=msg![env;this layer];()=msg![env;layer setCompositingFilter:nil];}}
- (id)layer {''')
