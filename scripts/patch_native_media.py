"""Replace empty media library/player providers with native public contracts."""

def apply(root, replace_once):
    path=root/'src/frameworks/media_player.rs'
    replace_once(path,'mod media_entity;', 'mod media_entity;\npub(crate) mod native_media;')
    for name in ['music_player','media_entity','media_item_collection','media_library','media_playlist','media_query']:
        replace_once(path,f'        {name}::CLASSES,', '' if name!='music_player' else '        native_media::CLASSES,')
    replace_once(path,'    movie_player: movie_player::State,','    movie_player: movie_player::State,\n    native_media: native_media::State,')
    replace_once(path,'    movie_player::handle_players(env);','    movie_player::handle_players(env);\n    native_media::pump(env);')
    path=root/'src/frameworks/foundation/ns_property_list_serialization.rs'
    replace_once(path,'fn deserialize_plist(', 'pub(crate) fn deserialize_plist(')
    replace_once(path,'fn serialize_plist(', 'pub(crate) fn serialize_plist(')
    replace_once(path,'            let time_interval = time.duration_since(apple_epoch()).unwrap().as_secs_f64();',
                 '''            let time_interval = match time.duration_since(apple_epoch()) {
                Ok(duration) => duration.as_secs_f64(),
                Err(before) => -before.duration().as_secs_f64(),
            };''')
    replace_once(path,'''        let time = apple_epoch().add(
            crate::frameworks::foundation::ns_time_interval_to_duration_or_zero(date.time_interval),
        );''', '''        let duration = crate::frameworks::foundation::ns_time_interval_to_duration_or_zero(date.time_interval.abs());
        let time = if date.time_interval < 0.0 { apple_epoch() - duration } else { apple_epoch() + duration };''')
    replace_once(root/'build.rs','"camera_picker", "script_context"] {','"camera_picker", "script_context", "media_library"] {')
    replace_once(root/'build.rs','"UIKit", "JavaScriptCore"] {','"UIKit", "JavaScriptCore", "MediaPlayer", "StoreKit", "SystemConfiguration"] {')
