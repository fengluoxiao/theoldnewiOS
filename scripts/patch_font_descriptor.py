"""Connect immutable UIKit descriptors to the guest font renderer."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/uikit/ui_layout_placeholders.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('@implementation UIFontDescriptor: NSObject')
    end = source.index('@end', start) + len('@end')
    source = source[:start] + source[end:]
    # Remove the superseded storage as well as its class implementation.
    start = source.index('#[derive(Default)]\nstruct UIFontDescriptorHostObject')
    end = source.index('impl HostObject for UIFontDescriptorHostObject {}', start) + len('impl HostObject for UIFontDescriptorHostObject {}')
    path.write_text(source[:start] + source[end:], encoding='utf-8', newline='\n')
    path = destination / 'src/frameworks/uikit/ui_font.rs'
    replace_once(path, 'use super::ui_graphics::UIGraphicsGetCurrentContext;',
                 'pub(super) mod oldnewios_descriptor;\nuse super::ui_graphics::UIGraphicsGetCurrentContext;')
    replace_once(path, 'struct UIFontHostObject {', 'struct UIFontHostObject {\n    descriptor: id,')
    source = path.read_text(encoding='utf-8')
    source = source.replace('let host_object = UIFontHostObject {', 'let host_object = UIFontHostObject { descriptor: nil,')
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '''    let kind = env.objc.borrow::<UIFontHostObject>(this).kind;
    let host_object = UIFontHostObject { descriptor: nil, size, kind };
    let class_ptr = env.objc.get_known_class("UIFont", &mut env.mem);
    let new_font = env.objc.alloc_object(class_ptr, Box::new(host_object), &mut env.mem);
    autorelease(env, new_font)''', '''    let descriptor = oldnewios_descriptor::descriptor(env, this);
    let class = env.objc.get_known_class("UIFont", &mut env.mem);
    oldnewios_descriptor::font(env, class, descriptor, size)''')
    replace_once(path, '- (id)initWithCoder:(id)coder {', '''+ (id)fontWithDescriptor:(id)descriptor size:(CGFloat)size {
    oldnewios_descriptor::font(env, this, descriptor, size)
}

- (id)fontDescriptor { oldnewios_descriptor::descriptor(env, this) }

- (CGFloat)_leading {
    let host = env.objc.borrow::<UIFontHostObject>(this);
    let (kind, size) = (host.kind, host.size);
    env.framework_state.uikit.ui_font.get_font_by_kind(kind).line_gap(size)
}

- (CGFloat)_bodyLeading {
    let height: CGFloat = msg![env;this lineHeight];
    let leading: CGFloat = msg![env;this _leading];
    height + leading
}

- (CGFloat)_scaledValueForValue:(CGFloat)value {
    oldnewios_descriptor::scaled_value(env, this, value)
}

- (())dealloc {
    let descriptor = env.objc.borrow::<UIFontHostObject>(this).descriptor;
    crate::objc::release(env, descriptor);
    env.objc.dealloc_object(this, &mut env.mem);
}

- (id)initWithCoder:(id)coder {''')
    path = destination / 'src/frameworks/uikit.rs'
    replace_once(path, '        ui_font::CLASSES,',
                 '        ui_font::CLASSES,\n        ui_font::oldnewios_descriptor::CLASSES,')
