"""Keep all admitted touches in event queries and release transient event ownership."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_event.rs'
    replace_once(path, '    release(env, touches);\n}', '    release(env, touches);\n    env.objc.dealloc_object(this, &mut env.mem);\n}')
    replace_once(path, '''            if !msg![env; view isMultipleTouchEnabled] {
                break;
            }
''', '')
    replace_once(path, '    touches_for_view\n}', '    crate::objc::autorelease(env, touches_for_view);\n    touches_for_view\n}')
    replace_once(path, '    result\n}', '    crate::objc::autorelease(env, result);\n    result\n}')
    path = root / 'src/frameworks/uikit/ui_touch.rs'
    replace_once(path, '    pub current_touches: HashMap<FingerId, id>,', '''    pub current_touches: HashMap<FingerId, id>,
    multi_touch_high_water: usize,''')
    replace_once(path, '        let is_multi_touch_enabled: bool = msg![env; view isMultipleTouchEnabled];', '''        let is_multi_touch_enabled: bool = msg![env; view isMultipleTouchEnabled];
        let active = env.framework_state.uikit.ui_touch.current_touches.len();
        if active > 1 && active > env.framework_state.uikit.ui_touch.multi_touch_high_water {
            env.framework_state.uikit.ui_touch.multi_touch_high_water = active;
            log!("[TOUCH-ADMISSION] simultaneous={} view={:?} multipleTouchEnabled={}", active, view, is_multi_touch_enabled);
        }''')
