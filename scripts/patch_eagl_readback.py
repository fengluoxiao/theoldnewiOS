"""Honor EAGL's selected renderbuffer and preserve pixel packing state."""


def apply(destination, replace_once):
    path = destination / 'src/frameworks/opengles/eagl.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('unsafe fn read_renderbuffer(')
    end = source.index('\n/// Shader-based variant', start)
    source = source[:start] + '''mod oldnewios_readback;
unsafe fn read_renderbuffer(gles: &mut dyn GLES, pixel_buffer: Vec<u8>) -> Option<(Vec<u8>, u32, u32)> {
    oldnewios_readback::read(gles, pixel_buffer)
}
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
    replace_once(path,
        'Some(mut gles) => Some(unsafe { read_renderbuffer(gles.as_mut(), pixels_vec) }),',
        'Some(mut gles) => unsafe { read_renderbuffer(gles.as_mut(), pixels_vec) },')
