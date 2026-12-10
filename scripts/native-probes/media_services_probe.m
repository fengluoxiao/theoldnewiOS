// Independent public AVAudioSession oracle; compiled only into the CI host.
#import <AVFoundation/AVFoundation.h>
float oldnewios_ci_native_output_volume(void) {
    return AVAudioSession.sharedInstance.outputVolume;
}
void oldnewios_ci_native_audio_server_lost(void) {
    [NSNotificationCenter.defaultCenter
        postNotificationName:AVAudioSessionMediaServicesWereLostNotification
        object:AVAudioSession.sharedInstance];
}
const char *oldnewios_ci_native_cocoa_error_domain(void) {
    return NSCocoaErrorDomain.UTF8String;
}
