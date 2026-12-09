"""Match UIKit's noninteractive UIImageView and UILabel defaults."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view/ui_image_view.rs'
    replace_once(path, '#[derive(Default)]\nstruct UIImageViewHostObject {',
                 'struct UIImageViewHostObject {')
    replace_once(path, 'impl_HostObject_with_superclass!(UIImageViewHostObject);', '''impl_HostObject_with_superclass!(UIImageViewHostObject);
impl Default for UIImageViewHostObject {
    fn default() -> Self {
        Self {
            superclass: super::UIViewHostObject {
                user_interaction_enabled: false,
                ..Default::default()
            },
            image: nil,
            animation_images: nil,
            animation_duration: 0.0,
            animation_repeat_count: 0,
            animation_start: None,
            current_frame: None,
        }
    }
}''')
    path = root / 'src/frameworks/uikit/ui_view/ui_label.rs'
    replace_once(path, '            superclass: Default::default(),',
                 '''            superclass: super::UIViewHostObject {
                user_interaction_enabled: false,
                ..Default::default()
            },''')
