"""Use public native UIKit geometry for shared guest controls."""


def apply(root, replace_once):
    replace_once(root / 'build.rs',
        'for name in ["motion", "microphone", "audio_route", "audio_system"] {',
        'for name in ["motion", "microphone", "audio_route", "audio_system", "widgets"] {')
    replace_once(root / 'build.rs',
        'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox"] {',
        'for framework in ["Foundation", "CoreMotion", "AVFoundation", "AudioToolbox", "UIKit"] {')
