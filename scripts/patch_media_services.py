"""Register shared, behavior-backed private media framework providers."""


def apply(root, replace_once):
    replace_once(root / 'build.rs',
                 'for name in ["motion", "microphone", "audio_route"] {',
                 'for name in ["motion", "microphone", "audio_route", "audio_system"] {')
    replace_once(root / 'src/frameworks.rs', 'pub mod avfoundation;',
                 'pub mod avfoundation;\npub mod celestial;\npub mod private_media;')
    replace_once(root / 'src/frameworks.rs', '    avfoundation: avfoundation::State,',
                 '    avfoundation: avfoundation::State,\n    celestial: celestial::State,')
    replace_once(root / 'src/dyld/dylib_list.rs', '    &frameworks::avfoundation::DYLIB,',
                 '    &frameworks::avfoundation::DYLIB,\n    &frameworks::celestial::DYLIB,\n'
                 '    &frameworks::private_media::FUSE_UI,\n'
                 '    &frameworks::private_media::STORE_SERVICES,\n'
                 '    &frameworks::private_media::ITUNES_STORE,\n'
                 '    &frameworks::private_media::RADIO_UI,\n'
                 '    &frameworks::private_media::STORE_KIT_UI,')
    replace_once(root / 'src/frameworks/media_player.rs', '    constant_exports: &[',
                 '    constant_exports: &[\n        super::private_media::MEDIA_PLAYER_NOTIFICATIONS,')
    replace_once(root / 'src/frameworks/media_player.rs',
                 '    movie_player::handle_players(env);',
                 '    movie_player::handle_players(env);\n    super::celestial::pump(env);')
    replace_once(root / 'src/frameworks/avfoundation/av_audio_session.rs',
                 '- (f32)outputVolume {\n    1.0\n}',
                 '- (f32)outputVolume {\n    super::super::celestial::output_volume().unwrap_or(1.0)\n}')
