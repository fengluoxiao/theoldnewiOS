"""Keep bitmap/image alpha meaningful when a view advertises opaque drawing."""
def apply(root, replace_once):
    replace_once(root/'src/frameworks/core_animation/composition.rs',
        'if opacity == 1.0 && host_obj.opaque && !have_background {',
        '''// Only an opaque GL backing has had its alpha forced to one above.
        // Image and UIView bitmap backings retain meaningful coverage alpha,
        // including default-opaque custom views that draw glyphs or icons.
        if opacity == 1.0 && host_obj.opaque && !have_background
            && host_obj.presented_pixels.is_some() {''')
