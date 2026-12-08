"""Defer UIWebView completion until after the initiating call returns."""
def apply(destination, replace_once):
    path=destination/'src/frameworks/uikit/ui_view/ui_web_view.rs'
    source=path.read_text(encoding='utf-8')
    source+='\nmod oldnewios_web_load;\n'
    source=source.replace('    loading: bool,','    loading: bool,\n    pending_load_timer: id,\n    pending_load_error: i32,\n    pending_load_start: bool,')
    source=source.replace('        loading: false,','        loading: false,\n        pending_load_timer: nil,\n        pending_load_error: 0,\n        pending_load_start: false,')
    before='    render_url_to_layer(env, this, &url_string, frame);'
    assert source.count(before)==1
    source=source.replace(before,'''    // iOS cannot spawn an external renderer. An unavailable/offline page is
    // a navigation failure, not a synchronous successful bootstrap response.
    let rendered = !cfg!(target_os = "ios") && env.options.network_access
        && render_url_to_layer(env, this, &url_string, frame);
    let error = if url_string.is_empty() { -1000 }
        else if !env.options.network_access { -1009 }
        else if rendered { 0 } else { -1002 };''')
    start=source.index('    // Fire webViewDidStartLoad: delegate callback.')
    end=source.index('\n- (())loadHTMLString:',start)
    source=source[:start]+'    oldnewios_web_load::queue(env, this, error, true);\n}\n'+source[end:]
    # The inherited HTML/data loaders have no document engine. Report that
    # limitation asynchronously rather than fabricating a completed document.
    for method,next_method in [('- (())loadHTMLString:', '- (())loadData:'),
                               ('- (())loadData:', '// MARK: - Subview management')]:
        start=source.index(method)
        end=source.index(next_method,start+len(method))
        body=source[start:end]
        cut=body.index('    env.objc.borrow_mut::<UIWebViewHostObject>(this).loading = false;')
        tail=body[body.rfind('\n}')+2:]
        source=source[:start]+body[:cut]+'    oldnewios_web_load::queue(env, this, -1002, true);\n}'+tail+source[end:]
    start=source.index('- (())stopLoading {')
    end=source.index('\n- (bool)isLoading',start)
    source=source[:start]+'''- (())_oldnewios_deliverWebLoad:(id)timer {
    oldnewios_web_load::deliver(env, this, timer);
}

- (())stopLoading {
    if env.objc.borrow::<UIWebViewHostObject>(this).loading {
        oldnewios_web_load::queue(env, this, -999, false);
    }
}
'''+source[end:]
    start=source.index('fn render_url_to_layer(')
    body=source[start:]
    body=body.replace('frame: CGRect) {','frame: CGRect) -> bool {',1)
    body=body.replace('        return;', '        return false;')
    before='    cg_image::CGImageRelease(env, cg_image);\n}'
    assert body.count(before)==1
    body=body.replace(before,'    cg_image::CGImageRelease(env, cg_image);\n    true\n}')
    source=source[:start]+body
    path.write_text(source,encoding='utf-8',newline='\n')
