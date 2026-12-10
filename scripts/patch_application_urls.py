"""Opening or rejecting a URL does not terminate the guest application."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_application.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('- (bool)openURL:(id)url {')
    end = source.index('\n}', start) + 2
    source = source[:start] + '''- (bool)openURL:(id)url {
    if url == nil { return false; }
    // Relative URLs and unavailable schemes have no external application.
    // Failure is a normal API result, never an instruction to exit the guest.
    let scheme: id = msg![env; url scheme];
    if scheme == nil { return false; }
    let can_open: bool = msg![env; this canOpenURL:url];
    if !can_open { return false; }
    let text: id = msg![env; url absoluteString];
    let text = ns_string::to_rust_string(env, text);
    match crate::window::open_url(env, &text) {
        Ok(()) => true,
        Err(error) => { log!("openURL {:?} failed: {}", text, error); false }
    }
}''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
