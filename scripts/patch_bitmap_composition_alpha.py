"""Keep CGImage coverage alpha; opaque drawing backings keep their contract."""
def apply(root, replace_once):
    replace_once(root/'src/frameworks/core_animation/composition.rs',
        'if opacity == 1.0 && host_obj.opaque && !have_background {',
        '''// A CGImage's coverage alpha remains meaningful even when its view
        // advertises opaque drawing. Opaque GL and drawRect backings retain
        // their existing behavior, independently checked against UIKit.
        if opacity == 1.0 && host_obj.opaque && !have_background
            && host_obj.contents == nil {''')
