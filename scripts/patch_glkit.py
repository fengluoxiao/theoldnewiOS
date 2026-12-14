"""Implement GLKit drawable ownership and a main-run-loop controller driver."""


def apply(root, replace_once):
    path=root/'src/frameworks/gl_kit.rs'
    replace_once(path,'use crate::Environment;', '''use crate::Environment;
use crate::objc::{Class, msg_class, msg_super};
use crate::frameworks::core_graphics::cg_context::CGContextRef;
mod drawable;
mod controller_loop;
pub use controller_loop::State;
pub(crate) fn pump(env: &mut Environment) -> Option<std::time::Instant> { controller_loop::pump(env) }
''')
    replace_once(path,'struct GLKViewHostObject {','struct GLKViewHostObject {\n    drawable: drawable::Drawable,')
    replace_once(path,'        GLKViewHostObject {','        GLKViewHostObject {\n            drawable: Default::default(),')
    replace_once(path,'struct GLKViewControllerHostObject {','struct GLKViewControllerHostObject {\n    timing: controller_loop::Timing,')
    replace_once(path,'        GLKViewControllerHostObject {','        GLKViewControllerHostObject {\n            timing: Default::default(),')
    replace_once(path,'''- (id)initWithFrame:(CGRect)frame context:(id)context {''', '''+ (Class)layerClass { env.objc.get_known_class("CAEAGLLayer", &mut env.mem) }

- (id)initWithFrame:(CGRect)frame context:(id)context {''')
    replace_once(path,'    let old = env.objc.borrow::<GLKViewHostObject>(this).context;',
                 '    let old = env.objc.borrow::<GLKViewHostObject>(this).context;\n'
                 '    if old != context { drawable::delete(env,this); }')
    source=path.read_text(encoding='utf-8')
    for name,body in [('bindDrawable','    drawable::bind(env,this);'),
                      ('deleteDrawable','    drawable::delete(env,this);'),
                      ('display','    drawable::display(env,this);')]:
        start=source.index(f'- (()){name} {{');end=source.index('\n}',start)+2
        source=source[:start]+f'- (()){name} {{\n{body}\n}}'+source[end:]
    # Width and height expose guest drawable pixels, without the host scale hack.
    for name,field in [('drawableWidth','width'),('drawableHeight','height')]:
        start=source.index(f'- (NSInteger){name} {{');end=source.index('\n}',start)+2
        source=source[:start]+f'''- (NSInteger){name} {{
    drawable::bind(env,this);
    (env.objc.borrow::<GLKViewHostObject>(this).drawable.{field} / env.options.scale_hack.get() as i32) as NSInteger
}}'''+source[end:]
    for name,kind in [('timeSinceLastUpdate',0),('timeSinceLastDraw',1),('timeSinceFirstResume',2),('timeSinceLastResume',3)]:
        start=source.index(f'- (NSTimeInterval){name} {{');end=source.index('\n}',start)+2
        source=source[:start]+f'- (NSTimeInterval){name} {{ controller_loop::time(env,this,{kind}) }}'+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
    replace_once(path,'''- (())dealloc {
    let context = env.objc.borrow::<GLKViewHostObject>(this).context;''', '''- (())drawRect:(CGRect)rect {
    if env.objc.borrow::<GLKViewHostObject>(this).drawable.drawing { drawable::draw_content(env,this,rect); }
    else { drawable::display(env,this); }
}
- (())drawLayer:(id)_layer inContext:(CGContextRef)_context {
    if env.objc.borrow::<GLKViewHostObject>(this).enable_set_needs_display
        && !env.objc.borrow::<GLKViewHostObject>(this).drawable.drawing { drawable::display(env,this); }
}
- (())dealloc {
    drawable::delete(env,this);
    let context = env.objc.borrow::<GLKViewHostObject>(this).context;''')
    replace_once(path,'''    // delegate is unowned: nothing to release.
    env.objc.dealloc_object(this, &mut env.mem);''', '''    // delegate is unowned: nothing to release.
    ()=msg_super![env;this dealloc];''')
    replace_once(path,'''    let host_object = Box::<GLKViewControllerHostObject>::default();
    env.objc.alloc_object(this, host_object, &mut env.mem)''', '''    let host_object = Box::<GLKViewControllerHostObject>::default();
    let controller=env.objc.alloc_object(this, host_object, &mut env.mem);
    env.framework_state.gl_kit.controllers.push(controller);
    controller''')
    replace_once(path,'''        .preferred_frames_per_second = fps;''',
                 '''        .preferred_frames_per_second = fps;
    controller_loop::reset_deadline(env,this);''')
    replace_once(path,'''    if was_paused == paused {
        return;
    }''', '''    if was_paused == paused {
        return;
    }
    controller_loop::reset_deadline(env,this);''')
    # The class-method group must precede every instance method in objc_classes!.
    before='''    env.framework_state.gl_kit.controllers.push(controller);
    controller
}
'''
    replace_once(path,before,before+'''
- (())dealloc {
    env.framework_state.gl_kit.controllers.retain(|&controller|controller!=this);
    msg_super![env;this dealloc]
}
- (())loadView {
    let screen:id=msg_class![env;UIScreen mainScreen];
    let bounds:CGRect=msg![env;screen bounds];
    let view:id=msg_class![env;GLKView alloc];
    let view:id=msg![env;view initWithFrame:bounds];
    ()=msg![env;this setView:view];
    release(env,view);
}
- (())update {}
''')
    replace_once(root/'src/frameworks.rs','    pub game_kit: game_kit::State,',
                 '    gl_kit: gl_kit::State,\n    pub game_kit: game_kit::State,')
    replace_once(root/'src/frameworks/opengles.rs',"fn sync_context<'objc, 'win: 'objc>(",
                 "pub(crate) fn sync_context<'objc, 'win: 'objc>(")
    replace_once(root/'src/frameworks/uikit/ui_view_controller.rs','    view: id,','    pub(crate) view: id,')
    replace_once(root/'src/frameworks/foundation/ns_run_loop.rs','''            let next_due = core_animation::recomposite_if_necessary(env, false);
            limit_sleep_time(&mut sleep_until, next_due);''',
                 '''            // Keep pumping events and timers so a foreground transition is observed.
            #[cfg(target_os = "ios")]
            let background = {
                extern "C" { fn oldnewios_host_backgrounded() -> u8; }
                unsafe { oldnewios_host_backgrounded() != 0 }
            };
            #[cfg(not(target_os = "ios"))]
            let background = false;
            if !background {
                let next_due = crate::frameworks::gl_kit::pump(env);
                limit_sleep_time(&mut sleep_until, next_due);
                let next_due = core_animation::recomposite_if_necessary(env, false);
                limit_sleep_time(&mut sleep_until, next_due);
            } else {
                limit_sleep_time(&mut sleep_until, Some(Instant::now() + std::time::Duration::from_millis(100)));
            }''')
