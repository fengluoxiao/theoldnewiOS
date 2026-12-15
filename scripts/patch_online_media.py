"""Link the public iOS transport and expose it to shared framework clients."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation.rs'
    replace_once(path, 'pub mod ns_url_connection;', 'pub mod ns_url_connection;\npub(crate) mod native_http;')
    replace_once(path, 'pub struct State {', 'pub struct State {\n    native_http: native_http::State,')
    replace_once(root / 'build.rs', '"script_context", "media_library"] {',
                 '"script_context", "media_library", "http_session"] {')
    path = root / 'src/frameworks/private_media.rs'
    replace_once(path, 'mod store_services;', 'mod store_services;\npub(crate) mod online_media;')
    replace_once(path, 'class_exports: &[itunes_store::CLASSES, url_bag::CLASSES, network::CLASSES],',
                 'class_exports: &[itunes_store::CLASSES, url_bag::CLASSES, network::CLASSES, online_media::BAG_CLASSES],')
    replace_once(path, 'class_exports: &[store_services::CLASSES, play_activity::CLASSES, cookie_storage::CLASSES, updatable_assets::CLASSES],',
                 'class_exports: &[store_services::CLASSES, play_activity::CLASSES, cookie_storage::CLASSES, updatable_assets::CLASSES, online_media::ACCOUNT_CLASSES],')
    path = root / 'src/frameworks/media_player.rs'
    replace_once(path, '        native_media::CLASSES,',
                 '        native_media::CLASSES,\n        super::private_media::online_media::CLOUD_CLASSES,')
    replace_once(path, '    native_media::pump(env);',
                 '    native_media::pump(env);\n    super::private_media::online_media::pump(env);')
    path = root / 'src/frameworks/foundation/ns_url_response.rs'
    with path.open('a', encoding='utf-8') as stream:
        stream.write('''
pub(super) fn native_metadata(env:&mut crate::Environment,response:id,http:bool,mime:id,encoding:id,length:i64) {
    retain(env,mime);retain(env,encoding);
    let (old_mime,old_encoding)=if http {
        let h=env.objc.borrow_mut::<NSHTTPURLResponseHostObject>(response);
        let old=(h.mime_type,h.text_encoding_name);h.mime_type=mime;h.text_encoding_name=encoding;h.expected_content_length=length;old
    } else {
        let h=env.objc.borrow_mut::<NSURLResponseHostObject>(response);
        let old=(h.mime_type,h.text_encoding_name);h.mime_type=mime;h.text_encoding_name=encoding;h.expected_content_length=length;old
    };
    release(env,old_mime);release(env,old_encoding);
}
''')
