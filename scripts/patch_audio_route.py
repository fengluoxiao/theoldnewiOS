"""Translate legacy AudioSession route queries using modern AVAudioSession."""


def apply(root, replace_once):
    replace_once(root / 'build.rs', 'for name in ["motion", "microphone"] {',
                 'for name in ["motion", "microphone", "audio_route"] {')
    path = root / 'src/frameworks/audio_toolbox/audio_session.rs'
    replace_once(path, 'use crate::Environment;', 'use crate::Environment;\npub(crate) mod oldnewios_route;')
    replace_once(path, 'const kAudioSessionProperty_AudioRoute:',
                 'const kAudioSessionProperty_AudioRouteDescription: AudioSessionPropertyID = fourcc(b"crar");\nconst kAudioSessionProperty_AudioRoute:')
    replace_once(path, '        | kAudioSessionProperty_AudioRoute\n',
                 '        | kAudioSessionProperty_AudioRoute\n        | kAudioSessionProperty_AudioRouteDescription\n')
    replace_once(path, '''        kAudioSessionProperty_AudioInputAvailable => {
            env.mem.write(out_data.cast::<u32>(), 1);
        }
        kAudioSessionProperty_AudioRoute => {
            env.mem.write(out_data.cast::<u32>(), 0);
        }''', '''        kAudioSessionProperty_AudioRoute | kAudioSessionProperty_AudioRouteDescription => {
            let Some(route) = oldnewios_route::copy_route(env,
                in_id == kAudioSessionProperty_AudioRouteDescription) else {
                return fourcc(b"!prp") as OSStatus;
            };
            env.mem.write(out_data.cast::<crate::objc::id>(), route);
        }''')
    replace_once(root / 'src/frameworks/audio_toolbox.rs', '    constant_exports: &[],',
                 '    constant_exports: &[audio_session::oldnewios_route::CONSTANTS],')
