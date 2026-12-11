"""Register shared, behavior-backed private media framework providers."""


def apply(root, replace_once):
    replace_once(root / 'build.rs',
                 'for name in ["motion", "microphone", "audio_route"] {',
                 'for name in ["motion", "microphone", "audio_route", "audio_system"] {')
    replace_once(root / 'src/frameworks.rs', 'pub mod avfoundation;',
                 'pub mod avfoundation;\npub mod celestial;\npub mod private_media;\npub mod media_services;')
    replace_once(root / 'src/frameworks.rs', '    avfoundation: avfoundation::State,',
                 '    avfoundation: avfoundation::State,\n    celestial: celestial::State,')
    replace_once(root / 'src/dyld/dylib_list.rs', '    &frameworks::avfoundation::DYLIB,',
                 '    &frameworks::avfoundation::DYLIB,\n    &frameworks::celestial::DYLIB,\n'
                 '    &frameworks::private_media::FUSE_UI,\n'
                 '    &frameworks::private_media::STORE_SERVICES,\n'
                 '    &frameworks::private_media::ITUNES_STORE,\n'
                 '    &frameworks::private_media::RADIO_UI,\n'
                 '    &frameworks::private_media::STORE_KIT_UI,\n'
                 '    &frameworks::private_media::MPU_FOUNDATION,\n'
                 '    &frameworks::media_services::DYLIB,')
    replace_once(root / 'src/frameworks/media_player.rs', '    constant_exports: &[',
                 '    constant_exports: &[\n        super::private_media::MEDIA_PLAYER_NOTIFICATIONS,\n'
                 '        super::private_media::MEDIA_PLAYER_VALUES,')
    for framework, values in [('avfoundation', 'AVFOUNDATION_VALUES'),
                              ('core_foundation', 'CORE_FOUNDATION_VALUES'),
                              ('uikit', 'UIKIT_VALUES')]:
        replace_once(root / f'src/frameworks/{framework}.rs', '    constant_exports: &[',
                     f'    constant_exports: &[super::private_media::{values}, ')
    replace_once(root / 'src/frameworks/media_player.rs',
                 '    movie_player::handle_players(env);',
                 '    movie_player::handle_players(env);\n    super::celestial::pump(env);')
    replace_once(root / 'src/frameworks/avfoundation/av_audio_session.rs',
                 '- (f32)outputVolume {\n    1.0\n}',
                 '- (f32)outputVolume {\n    super::super::celestial::output_volume().unwrap_or(1.0)\n}')
