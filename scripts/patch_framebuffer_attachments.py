"""Forward attachment changes without adding unrequested depth storage."""


def apply(root, replace_once):
    path = root / 'src/frameworks/opengles/gles_guest.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('fn glFramebufferRenderbufferOES(')
    end = source.index('\nfn glFramebufferTexture2DOES(', start)
    part = source[start:end]
    assert 'Auto-attached depth renderbuffer' in part
    prefix = part[:part.index('    with_ctx_and_mem(env,')]
    source = source[:start] + prefix + '''    // Missing depth storage is legal: depth testing behaves as disabled
    // when no depth buffer is present. Inventing a single-sample depth
    // renderbuffer breaks multisample completeness and later color resizes.
    // Preserve the app's attachment set and the driver's error results.
    with_ctx_and_mem(env, |gles, _mem| unsafe {
        gles.FramebufferRenderbufferOES(target, attachment, renderbuffertarget, renderbuffer)
    })
}
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
