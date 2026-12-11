"""Send the complete optional UIKit application launch lifecycle."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_application.rs'
    replace_once(path, 'use crate::Environment;',
                 'use crate::Environment;\npub(crate) mod oldnewios_launch;')
    replace_once(path, '\n        "applicationDidFinishLaunching:",',
                 '\n        "applicationDidFinishLaunching:",\n        "application:willFinishLaunchingWithOptions:",')
    replace_once(path, '''        if env.objc.object_has_method_named(
            &env.mem,
            delegate,
            "application:didFinishLaunchingWithOptions:",
        ) {
            let empty_dict: id = msg_class![env; NSDictionary dictionary];
            let _: bool = msg![env; delegate application:ui_application didFinishLaunchingWithOptions:empty_dict];
        } else if env.objc.object_has_method_named(
            &env.mem,
            delegate,
            "applicationDidFinishLaunching:",
        ) {
            () = msg![env; delegate applicationDidFinishLaunching:ui_application];
        }''', '''        let _launch_items_accepted = oldnewios_launch::notify(env, ui_application, delegate);''')
    path = root / 'src/frameworks/uikit/ui_view/ui_window.rs'
    replace_once(path, '@implementation UIWindow: UIView', '''@implementation UIWindow: UIView

+ (id)keyWindow {
    env.framework_state.uikit.ui_view.ui_window.key_window.unwrap_or(nil)
}''')
