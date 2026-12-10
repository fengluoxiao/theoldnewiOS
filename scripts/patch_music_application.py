"""Shared resource/script execution with real failures, no false loaded UI."""

def apply(root, replace_once):
    replace_once(root/'src/frameworks.rs','    avfoundation: avfoundation::State,','    avfoundation: avfoundation::State,\n    private_media: private_media::State,')
    replace_once(root/'src/frameworks/private_media.rs', 'mod application_options;',
                 'mod application_options;\nmod application_controller;\nmod application_context;')
    path=root/'src/frameworks/private_media.rs'
    with path.open('a',encoding='utf-8') as f:f.write('\npub(crate) use application_controller::{State,pump};\n')
    replace_once(root/'src/frameworks/media_player.rs','    movie_player::handle_players(env);','    movie_player::handle_players(env);\n    super::private_media::pump(env);')
    replace_once(root/'src/frameworks/private_media.rs', '    class_exports: &[],\n    constant_exports: &[FUSE_UI_NOTIFICATIONS, FUSE_UI_VALUES],',
                 '    class_exports: &[application_controller::FUSE_CLASSES, application_context::FUSE_CLASSES],\n    constant_exports: &[FUSE_UI_NOTIFICATIONS, FUSE_UI_VALUES],')
    replace_once(root/'src/frameworks/private_media.rs', '    class_exports: &[application_options::CLASSES],',
                 '    class_exports: &[application_options::CLASSES, application_controller::STORE_CLASSES, application_context::STORE_CLASSES],')
    replace_once(root/'build.rs', '"widgets", "camera_devices", "camera_picker"] {',
                 '"widgets", "camera_devices", "camera_picker", "script_context"] {')
    replace_once(root/'build.rs', 'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox", "UIKit"] {',
                 'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox", "UIKit", "JavaScriptCore"] {')
