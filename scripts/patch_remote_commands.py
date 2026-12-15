"""Register the shared guest MediaPlayer command and MediaRemote info providers."""


def apply(root, replace_once):
    path = root / 'src/frameworks/media_player.rs'
    replace_once(path, 'mod media_entity;', 'mod media_entity;\npub(crate) mod remote_commands;')
    replace_once(path, '        native_media::CLASSES,', '        native_media::CLASSES,\n        remote_commands::CLASSES,')
    replace_once(path, '    movie_player: movie_player::State,', '    movie_player: movie_player::State,\n    remote_commands: remote_commands::State,')
    replace_once(path, '    native_media::pump(env);', '    native_media::pump(env);\n    remote_commands::pump(env);')
    replace_once(root / 'src/dyld/dylib_list.rs', '    &frameworks::media_player::DYLIB,',
                 '    &frameworks::media_player::DYLIB,\n    &frameworks::media_player::remote_commands::DYLIB,')
