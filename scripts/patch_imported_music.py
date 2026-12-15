"""Expose user-selected audio through the common MediaPlayer and filesystem APIs."""


def apply(root, replace_once):
    replace_once(root / 'src/frameworks/uikit.rs', 'ui_view::oldnewios_backdrop::CLASSES,', 'ui_view::oldnewios_backdrop::CLASSES,\n        ui_view::oldnewios_backdrop::settings::CLASSES,')
    replace_once(root / 'src/frameworks/media_player.rs', '        native_media::CLASSES,',
                 '        native_media::CLASSES,\n        native_media::av_controller::CLASSES,\n        native_media::artwork_catalog::CLASSES,\n        native_media::artwork_catalog::requests::CLASSES,\n        native_media::artwork_color::CLASSES,\n        native_media::volume::CLASSES,\n        native_media::playback_time::CLASSES,\n        native_media::queue_feeder::CLASSES,\n        native_media::playback_metadata::CLASSES,')
    replace_once(root/'src/frameworks/avfoundation/av_player.rs', 'struct AVPlayerItemHostObject {','pub(crate) struct AVPlayerItemHostObject {')
    control=root/'src/frameworks/uikit/ui_view/ui_control.rs'
    replace_once(control,'- (bool)tracking {','''- (UIControlEvents)allControlEvents{env.objc.borrow::<UIControlHostObject>(this).action_targets.iter().fold(0,|mask,entry|mask|entry.2)}
- (bool)isTracking{env.objc.borrow::<UIControlHostObject>(this).tracking}
- (bool)isTouchInside{let touch=env.objc.borrow::<UIControlHostObject>(this).tracked_touch;if touch==nil{false}else{let point:CGPoint=msg![env;touch locationInView:this];msg![env;this pointInside:point withEvent:nil]}}
- (bool)tracking {''')
    replace_once(root / 'build.rs', '"media_library", "http_session"',
                 '"media_library", "local_media", "http_session"')
    replace_once(root / 'src/fs.rs', '        log_dbg!("Initial filesystem layout: {:#?}", root);',
                 '''        if let Some(source) = std::env::var_os("OLDNEWIOS_IMPORTED_MUSIC_ROOT") {
            if let Err(error) = resource_pack::mount_imported_music(&mut root, Path::new(&source)) {
                log!("[IMPORTED-MUSIC] read-only mount failed: {}", error);
            }
        }
        log_dbg!("Initial filesystem layout: {:#?}", root);''')
