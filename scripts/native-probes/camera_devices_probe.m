// Independent public native API checks, not captured-camera-frame evidence.
#import <AVFoundation/AVFoundation.h>
uint32_t oldnewios_ci_native_capture_count(void) { return (uint32_t)AVCaptureDevice.devices.count; }
int32_t oldnewios_ci_native_capture_authorization(uint32_t audio) {
    return (int32_t)[AVCaptureDevice authorizationStatusForMediaType:audio ? AVMediaTypeAudio : AVMediaTypeVideo];
}
