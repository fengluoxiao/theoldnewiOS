"""Use real host controls; do not synthesize default control skins."""
def apply(root,replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_slider.rs'
    source=path.read_text(encoding='utf-8');a=source.index('fn init_common(');b=source.index('fn value_from_touch_x(',a)
    source=source[:a]+'''fn init_common(env:&mut Environment,this:id)->id{
    let mut views=Vec::new();for _ in 0..3{let view:id=msg_class![env;UIImageView new];()=msg![env;this addSubview:view];views.push(view);}
    let h=env.objc.borrow_mut::<UISliderHostObject>(this);h.track_left=views[0];h.track_right=views[1];h.thumb=views[2];
    oldnewios_style::init(env,this);layout(env,this);this
}

'''+source[b:]
    source=source.replace('oldnewios_style::thumb(env,this,track,value)','oldnewios_style::thumb(env,this,bounds,track,value)').replace('thumbRectForBounds:(CGRect)_bounds','thumbRectForBounds:(CGRect)bounds')
    for line in ['const TRACK_HEIGHT: f32 = 7.0;','const THUMB_SIZE: f32 = 23.0;','const THUMB_RADIUS: f32 = THUMB_SIZE / 2.0;']:
        assert source.count(line)==1;source=source.replace(line,'')
    a=source.index('fn normalized(');b=source.index('fn layout(',a);source=source[:a]+source[b:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(root/'build.rs','"layout_fitting"] {','"layout_fitting", "legacy_controls"] {')
    replace_once(root/'src/frameworks/uikit/ui_view.rs','- (())layoutIfNeeded {','- (())layoutBelowIfNeeded{oldnewios_layout::layout_subtree(env,this);}\n- (())layoutIfNeeded {')
