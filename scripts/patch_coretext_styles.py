"""Export legacy CoreText descriptor usage strings with their original values."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_text.rs'
    replace_once(path, '    constant_exports: &[CONSTANTS],',
                 '    constant_exports: &[CONSTANTS, oldnewios_styles::CONSTANTS],')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\nmod oldnewios_styles;\n')
