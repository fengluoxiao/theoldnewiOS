"""Shared resource/script execution with real failures, no false loaded UI."""

def apply(root, replace_once):
    replace_once(root/'src/frameworks/private_media.rs', 'mod application_options;',
                 'mod application_options;\nmod application_controller;')
    replace_once(root/'src/frameworks/private_media.rs', '    class_exports: &[],\n    constant_exports: &[FUSE_UI_NOTIFICATIONS, FUSE_UI_VALUES],',
                 '    class_exports: &[application_controller::FUSE_CLASSES],\n    constant_exports: &[FUSE_UI_NOTIFICATIONS, FUSE_UI_VALUES],')
    replace_once(root/'src/frameworks/private_media.rs', '    class_exports: &[application_options::CLASSES],',
                 '    class_exports: &[application_options::CLASSES, application_controller::STORE_CLASSES],')
    replace_once(root/'build.rs', '"widgets", "camera_devices", "camera_picker"] {',
                 '"widgets", "camera_devices", "camera_picker", "script_context"] {')
    replace_once(root/'build.rs', 'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox", "UIKit"] {',
                 'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox", "UIKit", "JavaScriptCore"] {')
