"""Use native UIKit's camera UI with owned ARM32 photo result delivery."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_image_picker_controller.rs'
    navigation = root / 'src/frameworks/uikit/ui_view_controller/ui_navigation_controller.rs'
    replace_once(navigation, 'struct UINavigationControllerHostObject {',
                 'pub(crate) struct UINavigationControllerHostObject {')
    replace_once(navigation, '    env.objc.dealloc_object(this, &mut env.mem)',
                 '    msg_super![env; this dealloc]')
    replace_once(root / 'build.rs', '"widgets", "camera_devices"] {',
                 '"widgets", "camera_devices", "camera_picker"] {')
    replace_once(path, 'use crate::Environment;',
                 'use crate::Environment;\npub(crate) mod native_picker;\nuse crate::objc::{msg_super, impl_HostObject_with_superclass};')
    replace_once(path, 'struct UIImagePickerControllerHostObject {',
                 'struct UIImagePickerControllerHostObject {\n    superclass: super::ui_view_controller::ui_navigation_controller::UINavigationControllerHostObject,')
    replace_once(path, '@implementation UIImagePickerController: UIViewController',
                 '@implementation UIImagePickerController: UINavigationController')
    replace_once(path, 'impl HostObject for UIImagePickerControllerHostObject {}',
                 'impl_HostObject_with_superclass!(UIImagePickerControllerHostObject);')
    replace_once(path, '        delegate: nil,', '        superclass: Default::default(),\n        delegate: nil,')
    replace_once(path, '''+ (bool)isSourceTypeAvailable:(UIImagePickerControllerSourceType)_source_type {
    false
}''', '''+ (bool)isSourceTypeAvailable:(UIImagePickerControllerSourceType)source_type {
    native_picker::source_available(source_type)
}''')
    replace_once(path, '''+ (id)availableMediaTypesForSourceType:(UIImagePickerControllerSourceType)_source_type {
    // Return an empty array — no sources are available.
    msg_class![env; NSArray new]
}''', '''+ (id)availableMediaTypesForSourceType:(UIImagePickerControllerSourceType)source_type {
    native_picker::media_types(env, source_type)
}''')
    for method, query in [('isCameraDeviceAvailable', 1), ('isFlashAvailableForCameraDevice', 2)]:
        replace_once(path, f'''+ (bool){method}:(UIImagePickerControllerCameraDevice)_device {{
    false
}}''', f'''+ (bool){method}:(UIImagePickerControllerCameraDevice)device {{
    native_picker::capability({query}, device)
}}''')
    replace_once(path, '''+ (id)availableCaptureModesForCameraDevice:(UIImagePickerControllerCameraDevice)_device {
    msg_class![env; NSArray new]
}''', '''+ (id)availableCaptureModesForCameraDevice:(UIImagePickerControllerCameraDevice)device {
    native_picker::modes(env, device)
}''')
    replace_once(path, '''- (id)init {
    this
}''', '''- (id)init {
    let this: id = msg_super![env; this init];
    () = msg![env; this setEdgesForExtendedLayout:15u32];
    let media = crate::frameworks::foundation::ns_string::get_static_str(env, "public.image");
    let types: id = msg_class![env; NSArray arrayWithObject:media];
    () = msg![env; this setMediaTypes:types];
    this
}
- (())viewDidAppear:(bool)animated {
    () = msg_super![env; this viewDidAppear:animated];
    native_picker::show(env, this);
}
- (())viewDidDisappear:(bool)animated {
    native_picker::close(env, this);
    () = msg_super![env; this viewDidDisappear:animated];
}''')
    replace_once(path, '- (())dealloc {', '- (())dealloc {\n    native_picker::close(env, this);')
    replace_once(path, '    release(env, delegate);', '    let _ = delegate; // UIKit delegate is assign, not retained.')
    replace_once(path, '    env.objc.dealloc_object(this, &mut env.mem)',
                 '    msg_super![env; this dealloc]')
    replace_once(path, '''    let old = env.objc.borrow::<UIImagePickerControllerHostObject>(this).delegate;
    release(env, old);
    retain(env, delegate);
''', '')
    for field in ['media_types', 'camera_overlay_view']:
        replace_once(path, f'''    release(env, old);
    retain(env, {field if field == 'media_types' else 'view'});''',
                     f'''    retain(env, {field if field == 'media_types' else 'view'});
    release(env, old);''')
    for line, command, value in [
        ('camera_device = device;', 1, 'device'), ('camera_flash_mode = mode;', 2, 'mode'),
        ('allows_editing = allows;', 3, 'allows as i32'), ('shows_camera_controls = shows;', 4, 'shows as i32')]:
        before = '    env.objc.borrow_mut::<UIImagePickerControllerHostObject>(this).' + line
        replace_once(path, before, before + f'\n    native_picker::command(env, this, {command}, {value});')
    replace_once(path, '    log!("UIImagePickerController takePicture: stubbed");',
                 '    native_picker::command(env, this, 0, 0);')
    # Let the UIViewController superclass own presentation/dismissal and view
    # storage. The original picker used an unrelated HostObject and empty modal
    # overrides, which cannot participate in UIViewController's native ABI.
    before = '''- (())presentModalViewController:(id)_vc animated:(bool)_animated {
    log!("UIImagePickerController presentModalViewController: stubbed (picker never shown)");
}

- (())dismissModalViewControllerAnimated:(bool)_animated {
    log!("UIImagePickerController dismissModalViewControllerAnimated: stubbed");
}'''
    replace_once(path, before, '')
    replace_once(path, 'pub const FUNCTIONS: FunctionExports = &[', '''pub const CONSTANTS: crate::dyld::ConstantExports = &[
    ("_UIImagePickerControllerMediaType", crate::dyld::HostConstant::NSString("UIImagePickerControllerMediaType")),
    ("_UIImagePickerControllerOriginalImage", crate::dyld::HostConstant::NSString("UIImagePickerControllerOriginalImage")),
    ("_UIImagePickerControllerEditedImage", crate::dyld::HostConstant::NSString("UIImagePickerControllerEditedImage")),
    ("_UIImagePickerControllerCropRect", crate::dyld::HostConstant::NSString("UIImagePickerControllerCropRect")),
];
pub const FUNCTIONS: FunctionExports = &[''')
    replace_once(root / 'src/frameworks/uikit.rs', '    ui_responder: ui_responder::State,',
                 '    ui_responder: ui_responder::State,\n    camera_picker: ui_image_picker_controller::native_picker::State,')
    replace_once(root / 'src/frameworks/uikit.rs', '    constant_exports: &[',
                 '    constant_exports: &[ui_image_picker_controller::CONSTANTS,')
    replace_once(root / 'src/frameworks/media_player.rs',
                 '    super::avfoundation::av_capture::native_devices::pump(env);',
                 '    super::avfoundation::av_capture::native_devices::pump(env);\n    super::uikit::ui_image_picker_controller::native_picker::pump(env);')
