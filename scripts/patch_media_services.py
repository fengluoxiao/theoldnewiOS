"""Register shared, behavior-backed private media framework providers."""


def apply(root, replace_once):
    replace_once(root / 'build.rs',
                 'for name in ["motion", "microphone", "audio_route"] {',
                 'for name in ["motion", "microphone", "audio_route", "audio_system"] {')
    replace_once(root / 'src/frameworks.rs', 'pub mod avfoundation;',
                 'pub mod avfoundation;\npub mod celestial;')
    replace_once(root / 'src/frameworks.rs', '    avfoundation: avfoundation::State,',
                 '    avfoundation: avfoundation::State,\n    celestial: celestial::State,')
    replace_once(root / 'src/dyld/dylib_list.rs', '    &frameworks::avfoundation::DYLIB,',
                 '    &frameworks::avfoundation::DYLIB,\n    &frameworks::celestial::DYLIB,')
    replace_once(root / 'src/frameworks/media_player.rs',
                 '    movie_player::handle_players(env);',
                 '    movie_player::handle_players(env);\n    super::celestial::pump(env);')
    replace_once(root / 'src/frameworks/avfoundation/av_audio_session.rs',
                 '- (f32)outputVolume {\n    1.0\n}',
                 '- (f32)outputVolume {\n    super::super::celestial::output_volume().unwrap_or(1.0)\n}')
