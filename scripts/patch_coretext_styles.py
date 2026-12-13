"""Export legacy CoreText descriptor usage strings with their original values."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_text.rs'
    # Text style descriptors cross between UIKit and CoreText without a copy.
    replace_once(path, '    env.objc.borrow::<CTFontDescriptorHostObject>(descriptor).attrs',
                 '''    if let Some(h) = env.objc.get_host_object(descriptor)
        .and_then(|obj| obj.as_any().downcast_ref::<CTFontDescriptorHostObject>()) {
        return h.attrs;
    }
    msg![env;descriptor fontAttributes]''')
    replace_once(path, 'fn CTFontDescriptorCreateWithAttributes(',
                 '''fn CTFontDescriptorCreateWithTextStyle(env: &mut Environment, style: id, _category: id, _language: id) -> CTFontDescriptorRef {
    let descriptor: id = msg_class![env;UIFontDescriptor preferredFontDescriptorWithTextStyle:style];
    retain(env, descriptor)
}

fn CTFontDescriptorCreateWithAttributes(''')
    replace_once(path, '    export_c_func!(CTFontDescriptorCreateWithAttributes(_)),',
                 '''    export_c_func!(CTFontDescriptorCreateWithAttributes(_)),
    export_c_func!(CTFontDescriptorCreateWithTextStyle(_, _, _)),''')
    replace_once(root / 'src/frameworks/uikit/ui_application.rs', '- (bool)isNetworkActivityIndicatorVisible {',
                 '''- (id)preferredContentSizeCategory {
    crate::frameworks::foundation::ns_string::get_static_str(env, "UICTContentSizeCategoryL")
}
- (bool)isNetworkActivityIndicatorVisible {''')
    font = root / 'src/frameworks/uikit/ui_font.rs'
    replace_once(font, '    let (size, bold) = match style_name.as_str() {',
                 '''    let emphasized = style_name.starts_with("UICTFontUsageEmphasized");
    let style_name = style_name.replacen("UICTFontUsageEmphasized", "UICTFontTextStyle", 1)
        .replacen("UICTFontUsage", "UICTFontTextStyle", 1);
    let (size, bold) = match style_name.as_str() {
        "UICTFontTextStyleSubheadline" => (15.0, false),
        "UICTFontTextStyleHeadline1" => (17.0, true),''')
    replace_once(font, '    if bold {', '    if bold || emphasized {')
    replace_once(path, '    constant_exports: &[CONSTANTS],',
                 '    constant_exports: &[CONSTANTS, oldnewios_styles::CONSTANTS],')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_styles;\n')
