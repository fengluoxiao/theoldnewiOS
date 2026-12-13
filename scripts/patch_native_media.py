"""Replace empty media library/player providers with native public contracts."""

def apply(root, replace_once):
    path=root/'src/frameworks/media_player.rs'
    replace_once(path,'mod media_entity;', 'mod media_entity;\npub(crate) mod native_media;\nmod media_properties;')
    replace_once(path,'    constant_exports: &[','    constant_exports: &[\n        media_properties::CONSTANTS,')
    replace_once(path,'    function_exports: &[','    function_exports: &[\n        native_media::FUNCTIONS,')
    # Replace the partial/guessed property tables, preserving their unrelated
    # notifications. Static imports and dlsym must share the same verified keys.
    import re
    verified = set(re.findall(r'"(_MPMedia(?:Item|Entity|Playlist)Property[^\"]+)"',
                             (root/'src/frameworks/media_player/media_properties.rs').read_text(encoding='utf-8')))
    for name in ['music_player', 'media_playlist']:
        constants = root/f'src/frameworks/media_player/{name}.rs'
        source = constants.read_text(encoding='utf-8')
        source, count = re.subn(r'\s*\(\s*"(_MPMedia(?:Item|Playlist)Property[^\"]+)",\s*HostConstant::NSString\([^)]+\),\s*\),',
                               lambda match: '' if match[1] in verified else match[0], source)
        assert count > 0, name
        constants.write_text(source, encoding='utf-8', newline='\n')
    for name in ['music_player','media_entity','media_item_collection','media_library','media_playlist','media_query']:
        replace_once(path,f'        {name}::CLASSES,', '' if name!='music_player' else '        native_media::CLASSES,')
    replace_once(path,'    movie_player: movie_player::State,','    movie_player: movie_player::State,\n    native_media: native_media::State,')
    replace_once(path,'    movie_player::handle_players(env);','    movie_player::handle_players(env);\n    native_media::pump(env);')
    path=root/'src/frameworks/foundation/ns_property_list_serialization.rs'
    replace_once(path,'fn deserialize_plist(', 'pub(crate) fn deserialize_plist(')
    replace_once(path,'fn serialize_plist(', 'pub(crate) fn serialize_plist(')
    before='+ (id)dataFromPropertyList:(id)plist'
    replace_once(path,before,''' + (id)dataWithPropertyList:(id)plist
                            format:(NSPropertyListFormat)format
                           options:(NSUInteger)_options
                             error:(MutPtr<id>)out_error {
    writer::write(env,plist,format,out_error)
}
+ (bool)propertyList:(id)plist isValidForFormat:(NSPropertyListFormat)format {
    writer::encode(env,plist,format).is_some()
}
''' + before)
    with path.open('a',encoding='utf-8') as stream:
        stream.write('\nmod writer;\n')
    replace_once(path,'            let time_interval = time.duration_since(apple_epoch()).unwrap().as_secs_f64();',
                 '''            let time_interval = match time.duration_since(apple_epoch()) {
                Ok(duration) => duration.as_secs_f64(),
                Err(before) => -before.duration().as_secs_f64(),
            };''')
    replace_once(path,'''        let time = apple_epoch().add(
            crate::frameworks::foundation::ns_time_interval_to_duration_or_zero(date.time_interval),
        );''', '''        let duration = crate::frameworks::foundation::ns_time_interval_to_duration_or_zero(date.time_interval.abs());
        let time = if date.time_interval < 0.0 { apple_epoch() - duration } else { apple_epoch() + duration };''')
    path=root/'src/frameworks/foundation/ns_date.rs'
    text=path.read_text(encoding='utf-8')
    start=text.index('- (NSTimeInterval)timeIntervalSince1970 {')
    end=text.index('\n}',start)+2
    replace_once(path,text[start:end],'''- (NSTimeInterval)timeIntervalSince1970 {
    // Epoch translation is signed floating-point arithmetic, including dates
    // before 1970 and Foundation's non-finite interval values. SystemTime's
    // unsigned duration_since cannot represent that contract.
    env.objc.borrow::<NSDateHostObject>(this).time_interval
        + SECS_FROM_UNIX_TO_APPLE_EPOCHS as f64
}''')
    replace_once(root/'build.rs','"camera_picker", "script_context"] {','"camera_picker", "script_context", "media_library"] {')
    replace_once(root/'build.rs','"UIKit", "JavaScriptCore"] {','"UIKit", "JavaScriptCore", "MediaPlayer", "StoreKit", "SystemConfiguration", "CoreTelephony"] {')
