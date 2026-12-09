"""Keep identity-layer direct rendering consistent across device families."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/eagl.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('    let device_family = env.window.as_mut().unwrap().device_family();',
        source.index('unsafe fn present_renderbuffer(env:'))
    end = source.index('    // When we reach the direct presenter', start)
    source = source[:start] + '''    // The fullscreen fast path admits only identity transforms throughout
    // the layer hierarchy (find_fullscreen_eagl_layer checks each ancestor).
    // There is no UIKit rotation to compensate there, including on iPad.
    // A family-based extra PI rotation reverses the picture while touch input
    // continues to use the correctly selected device orientation.
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path, '''    } else if needs_autorotation_compensation {
        env.window
            .as_mut()
            .unwrap()
            .rotation_matrix()
            .multiply(&crate::matrix::Matrix::z_rotation(std::f32::consts::PI))
    } else {''', '    } else {')
