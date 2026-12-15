"""Preserve slider images and geometry rather than dropping their setters."""


def apply(root, replace_once):
    path=root/'src/frameworks/uikit/ui_view/ui_control/ui_slider.rs'
    replace_once(path,'const TRACK_HEIGHT: f32', 'mod oldnewios_style;\nconst TRACK_HEIGHT: f32')
    replace_once(path,'    track_left: id,','    style: oldnewios_style::State,\n    track_left: id,')
    replace_once(path,'            track_left: nil,','            style: Default::default(),\n            track_left: nil,')
    source=path.read_text(encoding='utf-8')
    for first,last,body in [('fn layout(', 'fn init_common(', 'fn layout(env: &mut Environment, this: id) {oldnewios_style::layout(env,this);}\n\n'),
                            ('fn value_from_touch_x(', '// MARK: - Class', 'fn value_from_touch_x(env: &mut Environment, this: id, x: f32) -> f32 {oldnewios_style::touch_value(env,this,x)}\n\n')]:
        start=source.index(first);end=source.index(last,start);source=source[:start]+body+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    for name in ['track_left','track_right','thumb']:
        replace_once(path,f'let {name}: id = msg_class![env; UIView new];',f'let {name}: id = msg_class![env; UIImageView new];')
    replace_once(path,'    () = msg![env; this setBackgroundColor:clear];','    () = msg![env; this setBackgroundColor:clear];\n    oldnewios_style::init(env,this);')
    replace_once(path,'- (())dealloc {','- (())dealloc {\n    oldnewios_style::dispose(env,this);')
    replace_once(path,'        track_left, track_right, thumb,','        track_left, track_right, thumb, ..')
    source=path.read_text(encoding='utf-8')
    start=source.index('- (())setMinimumValueImage:');end=source.index('\n@end',start)
    methods=''
    for side,name in enumerate(['Minimum','Maximum']):
        methods+=f'- (())set{name}ValueImage:(id)image {{oldnewios_style::set_value_image(env,this,{side},image);}}\n'
        methods+=f'- (id){name.lower()}ValueImage {{oldnewios_style::value_image(env,this,{side})}}\n'
    for kind,name in enumerate(['MinimumTrack','MaximumTrack','Thumb']):
        getter=name[0].lower()+name[1:]
        methods+=f'- (())set{name}Image:(id)image forState:(u32)state {{oldnewios_style::set(env,this,{kind},image,state,false);}}\n'
        for prefix in ['', '_']:
            methods+=f'- (()){prefix}set{name}Image:(id)image forStates:(u32)states {{oldnewios_style::set_states(env,this,{kind},image,states,false);}}\n'
        methods+=f'- (id){getter}ImageForState:(u32)state {{oldnewios_style::image(env,this,{kind},state,false)}}\n'
        methods+=f'- (id)current{name}Image {{oldnewios_style::current(env,this,{kind})}}\n'
        methods+=f'- (())set{name}TintColor:(id)color {{oldnewios_style::set(env,this,{kind},color,0,true);}}\n'
        methods+=f'- (id){getter}TintColor {{oldnewios_style::tint(env,this,{kind})}}\n'
    methods+='''- (())_setThumbTintColor:(id)color forStates:(u32)states {oldnewios_style::set_states(env,this,2,color,states,true);}
- (CGRect)trackRectForBounds:(CGRect)bounds {oldnewios_style::track(env,this,bounds)}
- (CGRect)thumbRectForBounds:(CGRect)_bounds trackRect:(CGRect)track value:(f32)value {oldnewios_style::thumb(env,this,track,value)}
- (CGRect)minimumValueImageRectForBounds:(CGRect)bounds {oldnewios_style::value_rect(env,this,bounds,0)}
- (CGRect)maximumValueImageRectForBounds:(CGRect)bounds {oldnewios_style::value_rect(env,this,bounds,1)}
- (CGSize)sizeThatFits:(CGSize)size {oldnewios_style::fitting(env,this,size)}
- (CGSize)intrinsicContentSize {let mut result=oldnewios_style::fitting(env,this,CGSize::default());result.width=-1.0;result}
'''
    for property in ['Highlighted','Selected','Enabled']:
        methods+=f'- (())set{property}:(bool)value {{()=msg_super![env;this set{property}:value];()=msg![env;this setNeedsLayout];}}\n'
    replace_once(path,source[start:end],methods)
