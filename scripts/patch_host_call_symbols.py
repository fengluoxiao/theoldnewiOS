"""Annotate the existing CPU progress records without logging each invocation."""


def apply(root, replace_once):
    path = root / 'src/dyld.rs'
    source = path.read_text(encoding='utf-8')
    before = '            self.linked_host_functions.push((symbol, f));'
    assert source.count(before) == 1
    source = source.replace(before, before + '''
            if idx < 512 {
                echo!("[HOST-SVC-SYMBOL] svc={} symbol={}", idx + Self::SVC_LINKED_FUNCTIONS_BASE, symbol);
            }''')
    before = '        self.linked_host_functions.push((symbol, f));'
    # Match only the separate create_guest_function block, not the indented
    # lazy-link block already annotated above.
    before = '\n' + before
    assert source.count(before) == 1
    source = source.replace(before, before + '''
        if idx < 512 {
            echo!("[HOST-SVC-SYMBOL] svc={} symbol={}", idx + Self::SVC_LINKED_FUNCTIONS_BASE, symbol);
        }''')
    path.write_text(source, encoding='utf-8', newline='\n')
