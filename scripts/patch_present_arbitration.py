"""Use one layer-tree decision for direct GL and UIKit presentation."""


def apply(root, replace_once):
    path = root / 'src/frameworks/core_animation/ca_eagl_layer.rs'
    replace_once(path, 'pub fn find_fullscreen_eagl_layer(env: &mut Environment) -> id {', '''mod oldnewios_direct;
pub fn find_fullscreen_eagl_layer(env: &mut Environment) -> id {
    let strict = find_strict_fullscreen_eagl_layer(env);
    if strict != nil { return strict; }
    if !cfg!(target_os="ios") || env.options.force_composition
        || !env.options.ios_es2_direct_present { return nil; }
    // Empty transparent sibling views do not obscure GL. Real UIKit content
    // does, and must choose composition in both the producer and consumer.
    oldnewios_direct::find(env)
}

pub(crate) fn find_strict_fullscreen_eagl_layer(env: &mut Environment) -> id {''')
    path = root / 'src/frameworks/opengles/eagl.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    let use_ios_es2_direct_path =')
    end = source.index('        log_dbg!(', start)
    source = source[:start] + '''    // Eligibility is shared with Core Animation. Forcing GL while UIKit
    // selects composition alternates two native surfaces and exposes blank or
    // stale EAGL pixels, especially when menus or Retina views are added.
    if drawable == fullscreen_layer {
''' + source[end:]
    source = source.replace('crate::frameworks::core_animation::ca_eagl_layer::find_fullscreen_eagl_layer(env) == nil',
        'crate::frameworks::core_animation::ca_eagl_layer::find_strict_fullscreen_eagl_layer(env) == nil')
    path.write_text(source, encoding='utf-8', newline='\n')
