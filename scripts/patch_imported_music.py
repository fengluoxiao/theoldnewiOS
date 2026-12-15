"""Expose user-selected audio through the common MediaPlayer and filesystem APIs."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/media_player.rs', '        native_media::CLASSES,',
                 '        native_media::CLASSES,\n        native_media::av_controller::CLASSES,\n        native_media::queue_feeder::CLASSES,\n        native_media::playback_metadata::CLASSES,')
    replace_once(root / 'build.rs', '"media_library", "http_session"',
                 '"media_library", "local_media", "http_session"')
    replace_once(root / 'src/fs.rs', '        log_dbg!("Initial filesystem layout: {:#?}", root);',
                 '''        if let Some(source) = std::env::var_os("OLDNEWIOS_IMPORTED_MUSIC_ROOT") {
            if let Err(error) = resource_pack::mount_imported_music(&mut root, Path::new(&source)) {
                log!("[IMPORTED-MUSIC] read-only mount failed: {}", error);
            }
        }
        log_dbg!("Initial filesystem layout: {:#?}", root);''')
