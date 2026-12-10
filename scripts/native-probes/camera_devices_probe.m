// Independent public native API checks, not captured-camera-frame evidence.
#import <AVFoundation/AVFoundation.h>
uint32_t oldnewios_ci_native_capture_count(void) {
    @try { return (uint32_t)AVCaptureDevice.devices.count; }
    @catch (NSException *exception) {
        NSLog(@"[CI-CAMERA-NATIVE-ERROR] %@: %@", exception.name, exception.reason);
        return UINT32_MAX;
    }
}
int32_t oldnewios_ci_native_capture_authorization(uint32_t audio) {
    return (int32_t)[AVCaptureDevice authorizationStatusForMediaType:audio ? AVMediaTypeAudio : AVMediaTypeVideo];
}
