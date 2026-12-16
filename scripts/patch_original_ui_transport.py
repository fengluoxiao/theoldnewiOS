"""Connect original UIKit objects to host input and the display backend."""
import shutil
from check_callback_contracts import mask_noncode, balanced_end


def window_snapshot_scope(path, function, needle):
    source = path.read_text(encoding='utf-8')
    start = source.index('fn ' + function + '(')
    opening = source.index('{', start)
    end = balanced_end(mask_noncode(source), opening)
    body = source[opening + 1:end - 1]
    assert body.count(needle) == 1, (path, function)
    before, after = body.split(needle)
    body = before + 'return crate::frameworks::original_ui::with_windows(env, |env, windows| {' + after + '\n    });\n'
    source = source[:opening + 1] + body + source[end - 1:]
    path.write_text(source, encoding='utf-8', newline='\n')


def apply(root, replace_once):
    replace_once(root/'src/frameworks.rs', 'pub mod uikit;',
                 'pub mod uikit;\npub(crate) mod original_ui;\npub(crate) mod graphics_services;')
    replace_once(root/'src/frameworks.rs', '    uikit: uikit::State,',
                 '    uikit: uikit::State,\n    original_ui: original_ui::State,\n    graphics_services: graphics_services::State,')
    replace_once(root/'src/dyld/dylib_list.rs', '&frameworks::uikit::DYLIB,',
                 '&frameworks::uikit::DYLIB,\n    &frameworks::graphics_services::DYLIB,\n    &frameworks::graphics_services::BACKBOARD,')
    replace_once(root/'src/environment.rs', '                    echo!("CPU emulation begins now.");',
                 '                    crate::frameworks::original_ui::initialize(env);\n                    echo!("CPU emulation begins now.");')
    replace_once(root/'src/environment.rs',
                 '        if !self.objc.is_null() { crate::frameworks::core_motion::native::reset(); }',
                 '''        if !self.objc.is_null() {
            crate::frameworks::core_motion::native::reset();
            if self.window.is_some() { crate::window::native_touch::enable(false); }
        }''')
    replace_once(root/'src/frameworks/uikit/ui_touch.rs',
                 'pub fn handle_event(env: &mut Environment, event: Event) {', '''pub fn handle_event(env: &mut Environment, event: Event) {
    if crate::frameworks::original_ui::enabled(env) {
        crate::frameworks::original_ui::touch(env,event); return;
    }''')
    replace_once(root/'src/frameworks/uikit/ui_text_input.rs',
                 'pub(crate) fn dispatch(env: &mut Environment, event: TextInputEvent) {', '''pub(crate) fn dispatch(env: &mut Environment, event: TextInputEvent) {
    if crate::frameworks::original_ui::enabled(env) {
        crate::frameworks::original_ui::text(env,event); return;
    }''')
    path = root/'src/frameworks/uikit/ui_graphics.rs'
    replace_once(path, 'use crate::Environment;',
                 'use crate::Environment;\nuse crate::abi::CallFromHost;')
    replace_once(path, 'pub fn UIGraphicsPushContext(env: &mut Environment, context: CGContextRef) {',
                 '''pub fn UIGraphicsPushContext(env: &mut Environment, context: CGContextRef) {
    if crate::frameworks::original_ui::enabled(env) {
        let function = crate::frameworks::original_ui::function(env, "_UIGraphicsPushContext");
        let _: () = function.call_from_host(env, (context,)); return;
    }''')
    replace_once(path, 'pub fn UIGraphicsPopContext(env: &mut Environment) {',
                 '''pub fn UIGraphicsPopContext(env: &mut Environment) {
    if crate::frameworks::original_ui::enabled(env) {
        let function = crate::frameworks::original_ui::function(env, "_UIGraphicsPopContext");
        let _: () = function.call_from_host(env, ()); return;
    }''')
    replace_once(path, 'pub fn UIGraphicsGetCurrentContext(env: &mut Environment) -> CGContextRef {',
                 '''pub fn UIGraphicsGetCurrentContext(env: &mut Environment) -> CGContextRef {
    if crate::frameworks::original_ui::enabled(env) {
        let function = crate::frameworks::original_ui::function(env, "_UIGraphicsGetCurrentContext");
        return function.call_from_host(env, ());
    }''')
    path = root/'src/frameworks/uikit/ui_application.rs'
    replace_once(path, 'use crate::Environment;',
                 'use crate::Environment;\nuse crate::abi::CallFromHost;')
    header = '''pub(crate) fn UIApplicationMain(
    env: &mut Environment,
    _argc: i32,
    _argv: MutPtr<MutPtr<u8>>,
    principal_class_name: id, // NSString*
    delegate_class_name: id,  // NSString*
) {'''
    replace_once(path, header, header + '''
    if crate::frameworks::original_ui::enabled(env) {
        let function = crate::frameworks::original_ui::function(env, "_UIApplicationMain");
        let _: i32 = function.call_from_host(env,
            (_argc, _argv, principal_class_name, delegate_class_name)); return;
    }''')
    replace_once(root/'src/frameworks/foundation/ns_run_loop.rs',
                 '            let next_due = uikit::handle_events(env);',
                 '            crate::frameworks::original_ui::pump_keyboard(env);\n            let next_due = uikit::handle_events(env);')
    replace_once(root/'src/frameworks/uikit/ui_view/oldnewios_layout.rs',
                 'pub(crate) fn flush(env: &mut Environment) {', '''pub(crate) fn flush(env: &mut Environment) {
    if crate::frameworks::original_ui::enabled(env) { return; }''')
    for relative, function in [('src/frameworks/core_animation/composition.rs', 'recomposite_if_necessary'),
                               ('src/frameworks/core_animation/ca_eagl_layer.rs', 'find_strict_fullscreen_eagl_layer'),
                               ('src/frameworks/core_animation/ca_eagl_layer/oldnewios_direct.rs', 'find')]:
        window_snapshot_scope(root/relative, function,
                              'let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();')
    path=root/'src/frameworks/core_animation/composition.rs'
    replace_once(path,'    crate::frameworks::uikit::ui_view::ui_image_view::update_animations(env);',
                 '    if !crate::frameworks::original_ui::enabled(env) { crate::frameworks::uikit::ui_view::ui_image_view::update_animations(env); }')
    replace_once(path,'    crate::frameworks::uikit::ui_view::oldnewios_trace::after_display(env);',
                 '    if !crate::frameworks::original_ui::enabled(env) { crate::frameworks::uikit::ui_view::oldnewios_trace::after_display(env); }')

    # Keep each native sample beside the event that contains its transformed
    # coordinates, including when a guest callback runs a nested run loop.
    path=root/'src/window.rs'
    replace_once(path,'#[derive(Debug)]\npub enum Event {',
                 'pub(crate) mod native_touch;\n\n#[derive(Debug)]\npub enum Event {')
    replace_once(path,'    event_queue: VecDeque<Event>,',
                 '    event_queue: VecDeque<native_touch::Queued>,\n    current_native_samples: native_touch::Samples,')
    replace_once(path,'            event_queue: VecDeque::new(),',
                 '            event_queue: VecDeque::new(),\n            current_native_samples: Default::default(),')
    replace_once(path,'            self.event_queue.push_back(match event {',
                 '            let mut original_samples = native_touch::Samples::new();\n            self.event_queue.push_back((match event {')
    replace_once(path,'''                _ => continue,
            })
        }

        if controller_updated''', '''                _ => continue,
            }, original_samples))
        }

        if controller_updated''')
    replace_once(path,'                .push_back(match (pressed, pressed_changed, moved) {',
                 '                .push_back((match (pressed, pressed_changed, moved) {')
    replace_once(path,'''                    _ => return,
                });''','''                    _ => return,
                }, Default::default()));''')
    replace_once(path,'''                E::User { code: 0x4f4e5443, data1, .. } => {
                    Event::TouchCancelled''','''                E::User { code: 0x4f4e5443, data1, .. } => {
                    native_touch::take(&mut original_samples, data1 as isize as i64, 4,
                        f32::NAN, f32::NAN, self.native_touch_radius_scale());
                    Event::TouchCancelled''')
    replace_once(path,'                    let curr_timestamp = timestamp;', '''                    let curr_timestamp = timestamp;
                    let original_phase = match event { E::FingerDown{..} => 0, E::FingerMotion{..} => 1, _ => 3 };
                    native_touch::take(&mut original_samples,finger_id,original_phase,x,y,self.native_touch_radius_scale());''')
    replace_once(path,'                                map.insert(FingerId::Touch(finger_id), coords);',
                 '                                native_touch::take(&mut original_samples,finger_id,original_phase,x,y,self.native_touch_radius_scale());\n                                map.insert(FingerId::Touch(finger_id), coords);')
    replace_once(path,'''    pub fn pop_event(&mut self) -> Option<Event> {
        self.high_priority_event
            .take()
            .or_else(|| self.event_queue.pop_front())
    }''','''    pub fn pop_event(&mut self) -> Option<Event> {
        if let Some(event) = self.high_priority_event.take() {
            self.current_native_samples.clear(); return Some(event);
        }
        let (event,samples) = self.event_queue.pop_front()?;
        self.current_native_samples=samples; Some(event)
    }
    pub(crate) fn native_touch_samples(&self) -> native_touch::Samples {
        self.current_native_samples.clone()
    }
    fn native_touch_radius_scale(&self) -> f32 {
        let (width,height)=size_for_orientation_from_size(self.screen_size(),
            self.device_orientation,NonZeroU32::new(1).unwrap());
        let (_,_,vw,vh)=self.viewport();
        (width as f32/vw.max(1) as f32).max(height as f32/vh.max(1) as f32)
    }''')

    native=root/'vendor/rust-sdl2/sdl2-sys/SDL/src/video/uikit/SDL_uikitview.m'
    shutil.copyfile(root/'native/legacy_touch_capture.inc',native.parent/'oldnewios_legacy_touch.inc')
    replace_once(native,'@implementation SDL_uikitview {',
                 '#include "oldnewios_legacy_touch.inc"\n\n@implementation SDL_uikitview {')
    replace_once(native,'''            SDL_SendTouch(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                          SDL_TRUE, locationInView.x, locationInView.y, pressure);''',
                 '''            if (SDL_SendTouch(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                          SDL_TRUE, locationInView.x, locationInView.y, pressure) > 0)
                ONCaptureLegacyTouch(touch,self,0,locationInView);''')
    replace_once(native,'''            SDL_SendTouch(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                          SDL_FALSE, locationInView.x, locationInView.y, pressure);''',
                 '''            if (SDL_SendTouch(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                          SDL_FALSE, locationInView.x, locationInView.y, pressure) > 0)
                ONCaptureLegacyTouch(touch,self,3,locationInView);''')
    replace_once(native,'''            SDL_SendTouchMotion(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                                locationInView.x, locationInView.y, pressure);''',
                 '''            if (SDL_SendTouchMotion(touchId, (SDL_FingerID)((size_t)touch), sdlwindow,
                                locationInView.x, locationInView.y, pressure) > 0)
                ONCaptureLegacyTouch(touch,self,1,locationInView);''')
    replace_once(native,'        SDL_PushEvent(&cancelled);',
                 '        if (SDL_PushEvent(&cancelled) > 0)\n            ONCaptureLegacyTouch(touch,self,4,[self touchLocation:touch shouldNormalize:YES]);')

    # Borrow only for the synchronous main-stack call which creates a weak
    # scene session. No native address is stored in guest ARM32 memory.
    native=root/'vendor/rust-sdl2/sdl2-sys/SDL/src/video/uikit/SDL_uikitwindow.m'
    replace_once(native,'#endif /* SDL_VIDEO_DRIVER_UIKIT */','''
__attribute__((visibility("default")))
Uint64 SDL_iOSLegacyNativeWindow(SDL_Window *window) {
    if(![NSThread isMainThread]||!window||!window->driverdata)return 0;
    SDL_WindowData *data=(__bridge SDL_WindowData *)window->driverdata;
    return (Uint64)(uintptr_t)(__bridge void *)data.uiwindow;
}
#endif /* SDL_VIDEO_DRIVER_UIKIT */
''')
    replace_once(root/'src/window.rs','    pub(crate) fn native_touch_samples(&self) -> native_touch::Samples {',
                 '''    #[cfg(target_os="ios")]
    pub(crate) fn native_uiwindow(&self)->u64 {
        extern "C" {fn SDL_iOSLegacyNativeWindow(window:*mut sdl2::sys::SDL_Window)->u64;}
        unsafe{SDL_iOSLegacyNativeWindow(self.window.raw())}
    }
    pub(crate) fn native_touch_samples(&self) -> native_touch::Samples {''')
