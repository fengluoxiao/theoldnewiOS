"""Use current Apple encoding tables for all legacy clients, without guest pointers."""
def apply(destination, replace_once):
    replace_once(destination / 'src/frameworks/core_foundation.rs',
                 'pub struct State {',
                 'pub struct State {\n    encoding_names: std::collections::HashMap<u32, CFTypeRef>,')
    path = destination / 'src/frameworks/core_foundation/cf_string.rs'
    source = path.read_text(encoding='utf-8')
    source += '\n#[cfg(target_vendor = "apple")]\nmod oldnewios_encoding;\n'
    source += '#[cfg(target_vendor = "apple")]\nuse oldnewios_encoding::*;\n'
    path.write_text(source, encoding='utf-8', newline='\n')
    names = [('CFStringGetMaximumSizeForEncoding', 2),
             ('CFStringConvertEncodingToWindowsCodepage', 1),
             ('CFStringConvertWindowsCodepageToEncoding', 1),
             ('CFStringConvertEncodingToIANACharSetName', 1),
             ('CFStringConvertIANACharSetNameToEncoding', 1)]
    exports = ''.join('    #[cfg(target_vendor = "apple")]\n    export_c_func!('+name+'('+', '.join(['_']*count)+')),\n' for name,count in names)
    replace_once(path, 'pub const FUNCTIONS: FunctionExports = &[',
                 'pub const FUNCTIONS: FunctionExports = &[\n'+exports)
