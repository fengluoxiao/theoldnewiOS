"""Register Foundation cookie objects backed by the native transport jar."""


def apply(root, replace_once):
    path = root/'src/frameworks/foundation.rs'
    replace_once(path, 'pub mod ns_http_cookie_storage;',
                 'pub mod ns_http_cookie_storage;\npub mod ns_http_cookie;')
    replace_once(path, '        ns_http_cookie_storage::CLASSES,',
                 '        ns_http_cookie_storage::CLASSES,\n        ns_http_cookie::CLASSES,')
    replace_once(path, '        ns_url::CONSTANTS,',
                 '        ns_url::CONSTANTS,\n        ns_http_cookie::CONSTANTS,')
