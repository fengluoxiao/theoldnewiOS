"""Register CameraUI's framework entry using the shared UIKit lifecycle."""


def apply(root, replace_once):
    # Delegate recovery must inspect guest launch implementations. Loading a
    # framework's host-backed delegate must never select it for another app.
    replace_once(root / 'src/objc/classes.rs',
                 '            if class_host_object.is_metaclass || !class_host_object.methods.contains_key(&sel) {',
                 '            if class_host_object.is_metaclass || !matches!(class_host_object.methods.get(&sel), Some(IMP::Guest(_))) {')
    replace_once(root / 'src/frameworks/uikit/ui_application.rs',
                 'pub(super) fn UIApplicationMain(', 'pub(crate) fn UIApplicationMain(')
    replace_once(root / 'src/frameworks/uikit/ui_application.rs',
                 '            () = msg![env; delegate application:ui_application didFinishLaunchingWithOptions:empty_dict];',
                 '            let _: bool = msg![env; delegate application:ui_application didFinishLaunchingWithOptions:empty_dict];')
    replace_once(root / 'src/frameworks.rs', 'pub mod avfoundation;',
                 'pub mod avfoundation;\npub mod camera_ui;')
    replace_once(root / 'src/dyld/dylib_list.rs', '    &frameworks::avfoundation::DYLIB,',
                 '    &frameworks::avfoundation::DYLIB,\n    &frameworks::camera_ui::DYLIB,')
