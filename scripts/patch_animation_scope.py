"""Preserve UIKit's synchronous nonanimated block execution and BOOL ABI."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view.rs'
    replace_once(path, '    pub(super) animation_block: AnimationBlockState,',
                 '    pub(super) animation_block: AnimationBlockState,\n'
                 '    animations_disabled: std::rc::Rc<std::cell::Cell<bool>>,')
    replace_once(path, '+ (())setAnimationsEnabled:(f32)_enabled { }', '''+ (())setAnimationsEnabled:(bool)enabled {
    env.framework_state.uikit.ui_view.animations_disabled.set(!enabled);
}
+ (())performWithoutAnimation:(MutPtr<()>)actions {
    struct Restore(std::rc::Rc<std::cell::Cell<bool>>, bool);
    impl Drop for Restore {
        fn drop(&mut self) { self.0.set(self.1); }
    }
    let disabled = env.framework_state.uikit.ui_view.animations_disabled.clone();
    let previous = disabled.replace(true);
    let _restore = Restore(disabled, previous);
    if !actions.is_null() { invoke_void_block(env, actions); }
}''')
    replace_once(path, '+ (bool)areAnimationsEnabled { true }', '''+ (bool)areAnimationsEnabled {
    !env.framework_state.uikit.ui_view.animations_disabled.get()
}''')
