/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
#import <UIKit/UIKit.h>
#import <AVFoundation/AVFoundation.h>
#import <ImageIO/ImageIO.h>
#import <objc/message.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

// Native UI and capture stay on the main queue. Only tokens, owned image bytes
// and property-list metadata cross the host/guest boundary. No guest function
// is ever called from a UIKit or AVFoundation callback.
@interface ONCameraPicker : NSObject <UIImagePickerControllerDelegate, UINavigationControllerDelegate>
@property(nonatomic) UIImagePickerController *picker;
@property(nonatomic) NSData *event;
@property(nonatomic) BOOL closed;
@property(nonatomic) int32_t device;
@property(nonatomic) int32_t flash;
@property(nonatomic) BOOL editing;
@property(nonatomic) BOOL controls;
@end

static NSMutableDictionary<NSNumber *, ONCameraPicker *> *cameraPickers(void) {
    static NSMutableDictionary *sessions;
    static dispatch_once_t once;
    dispatch_once(&once, ^{ sessions = [NSMutableDictionary new]; });
    return sessions;
}
static ONCameraPicker *lookupPicker(uint64_t token) {
    NSMutableDictionary *sessions = cameraPickers();
    @synchronized(sessions) { return sessions[@(token)]; }
}
static NSData *encodeEvent(NSDictionary *record) {
    return [NSPropertyListSerialization dataWithPropertyList:record
        format:NSPropertyListBinaryFormat_v1_0 options:0 error:NULL];
}
static void failPicker(ONCameraPicker *session, NSString *reason) {
    session.event = encodeEvent(@{@"error":reason});
}
static UIViewController *cameraPresenter(void) {
    Class host = NSClassFromString(@"TouchHLENativeHost");
    SEL selector = NSSelectorFromString(@"cameraPresentationController");
    if ([host respondsToSelector:selector]) {
        UIViewController *controller = ((UIViewController *(*)(id, SEL))objc_msgSend)(host, selector);
        if (controller.view.window && !controller.view.window.hidden) {
            while (controller.presentedViewController &&
                   !controller.presentedViewController.isBeingDismissed)
                controller = controller.presentedViewController;
            return controller;
        }
    }
    for (UIScene *scene in UIApplication.sharedApplication.connectedScenes) {
        if (![scene isKindOfClass:UIWindowScene.class] ||
            scene.activationState != UISceneActivationStateForegroundActive) continue;
        for (UIWindow *window in ((UIWindowScene *)scene).windows) {
            if (!window.isKeyWindow || window.hidden) continue;
            UIViewController *controller = window.rootViewController;
            while (controller.presentedViewController &&
                   !controller.presentedViewController.isBeingDismissed)
                controller = controller.presentedViewController;
            return controller;
        }
    }
    return nil;
}
static void showPicker(ONCameraPicker *session) {
    @try {
    if (session.closed || session.picker) return;
    if (![UIImagePickerController isSourceTypeAvailable:UIImagePickerControllerSourceTypeCamera] ||
        ![UIImagePickerController isCameraDeviceAvailable:session.device]) {
        failPicker(session, @"The requested native camera is unavailable"); return;
    }
    AVAuthorizationStatus permission = [AVCaptureDevice authorizationStatusForMediaType:AVMediaTypeVideo];
    if (permission == AVAuthorizationStatusNotDetermined) {
        [AVCaptureDevice requestAccessForMediaType:AVMediaTypeVideo completionHandler:^(BOOL granted) {
            dispatch_async(dispatch_get_main_queue(), ^{
                if (!session.closed) {
                    if (granted) showPicker(session);
                    else failPicker(session, @"Camera permission denied");
                }
            });
        }];
        return;
    }
    if (permission != AVAuthorizationStatusAuthorized) {
        failPicker(session, @"Camera permission denied or restricted"); return;
    }
    UIViewController *presenter = cameraPresenter();
    if (!presenter || presenter.isBeingDismissed) {
        failPicker(session, @"No foreground native presenter for camera UI"); return;
    }
    UIImagePickerController *picker = [UIImagePickerController new];
    picker.sourceType = UIImagePickerControllerSourceTypeCamera;
    picker.mediaTypes = @[@"public.image"];
    picker.cameraCaptureMode = UIImagePickerControllerCameraCaptureModePhoto;
    picker.cameraDevice = session.device;
    if ([UIImagePickerController isFlashAvailableForCameraDevice:session.device])
        picker.cameraFlashMode = session.flash;
    picker.allowsEditing = session.editing;
    picker.showsCameraControls = session.controls;
    picker.modalPresentationStyle = UIModalPresentationFullScreen;
    picker.delegate = session;
    session.picker = picker;
    [presenter presentViewController:picker animated:YES completion:nil];
    } @catch (NSException *exception) {
        failPicker(session, [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
    }
}
static void addImage(NSMutableDictionary *record, NSString *key, UIImage *image) {
    if (!image) return;
    // Encode raw CGImage pixels, keeping UIKit orientation separately. Encoding
    // a UIImage directly can normalize rotation and would apply it twice when
    // rebuilding the guest UIImage.
    NSMutableData *bytes = [NSMutableData new];
    CGImageDestinationRef destination = CGImageDestinationCreateWithData((__bridge CFMutableDataRef)bytes,
        CFSTR("public.png"), 1, NULL);
    if (!destination) return;
    CGImageDestinationAddImage(destination, image.CGImage, NULL);
    BOOL encoded = CGImageDestinationFinalize(destination);
    CFRelease(destination);
    if (!encoded) return;
    record[key] = @{@"png":bytes, @"orientation":@(image.imageOrientation)};
}
@implementation ONCameraPicker
- (void)imagePickerControllerDidCancel:(UIImagePickerController *)picker {
    if (!self.closed) self.event = encodeEvent(@{@"cancelled":@YES});
    // UIKit's delegate contract leaves dismissal to the application.
}
- (void)imagePickerController:(UIImagePickerController *)picker
        didFinishPickingMediaWithInfo:(NSDictionary<UIImagePickerControllerInfoKey, id> *)info {
    if (self.closed) return;
    NSMutableDictionary *record = [NSMutableDictionary new];
    record[@"mediaType"] = info[UIImagePickerControllerMediaType] ?: @"public.image";
    addImage(record, @"original", info[UIImagePickerControllerOriginalImage]);
    addImage(record, @"edited", info[UIImagePickerControllerEditedImage]);
    NSValue *crop = info[UIImagePickerControllerCropRect];
    if (crop) {
        CGRect rect = crop.CGRectValue;
        record[@"crop"] = @[@(rect.origin.x), @(rect.origin.y), @(rect.size.width), @(rect.size.height)];
    }
    if (!record[@"original"]) { failPicker(self, @"Native capture returned no image"); return; }
    self.event = encodeEvent(record);
}
@end

// Availability does not request consent. Photo-library/video APIs are not yet
// bridged here, so their availability must not be inferred from UIKit alone.
int32_t oldnewios_camera_picker_capability(int32_t query, int32_t device) {
    __block int32_t result = 0;
    void (^check)(void) = ^{
        @try {
        if (query == 0) result = [UIImagePickerController isSourceTypeAvailable:UIImagePickerControllerSourceTypeCamera];
        else if (device == 0 || device == 1) {
            if (query == 1) result = [UIImagePickerController isCameraDeviceAvailable:device];
            else if (query == 2) result = [UIImagePickerController isFlashAvailableForCameraDevice:device];
            else if (query == 3) result = [[UIImagePickerController availableCaptureModesForCameraDevice:device] containsObject:@0];
        }
        } @catch (NSException *exception) {
            NSLog(@"[CAMERA-CAPABILITY-ERROR] %@: %@", exception.name, exception.reason);
            result = 0;
        }
    };
    if (NSThread.isMainThread) check(); else dispatch_sync(dispatch_get_main_queue(), check);
    return result;
}
uint64_t oldnewios_camera_picker_open(int32_t device, int32_t flash, int32_t editing, int32_t controls) {
    if ((device != 0 && device != 1) || flash < -1 || flash > 1) return 0;
    ONCameraPicker *session = [ONCameraPicker new];
    session.device = device; session.flash = flash; session.editing = editing; session.controls = controls;
    NSMutableDictionary *sessions = cameraPickers();
    static uint64_t nextToken;
    uint64_t token;
    @synchronized(sessions) { token = ++nextToken; sessions[@(token)] = session; }
    dispatch_async(dispatch_get_main_queue(), ^{ showPicker(session); });
    return token;
}
void oldnewios_camera_picker_close(uint64_t token) {
    ONCameraPicker *session;
    NSMutableDictionary *sessions = cameraPickers();
    @synchronized(sessions) { session = sessions[@(token)]; [sessions removeObjectForKey:@(token)]; }
    if (!session) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        session.closed = YES; session.event = nil;
        UIImagePickerController *picker = session.picker;
        picker.delegate = nil;
        if (picker.presentingViewController) [picker dismissViewControllerAnimated:NO completion:nil];
        session.picker = nil;
    });
}
void oldnewios_camera_picker_command(uint64_t token, int32_t command, int32_t value) {
    ONCameraPicker *session = lookupPicker(token);
    if (!session) return;
    dispatch_async(dispatch_get_main_queue(), ^{
        if (session.closed) return;
        @try {
        UIImagePickerController *picker = session.picker;
        if (command == 0 && picker && !picker.isBeingPresented) [picker takePicture];
        else if (command == 1 && (value == 0 || value == 1) &&
                 [UIImagePickerController isCameraDeviceAvailable:value]) {
            session.device = value; if (picker) picker.cameraDevice = value;
        } else if (command == 2 && value >= -1 && value <= 1) {
            session.flash = value;
            if (picker && [UIImagePickerController isFlashAvailableForCameraDevice:session.device]) picker.cameraFlashMode = value;
        } else if (command == 3) { session.editing = value != 0; if (picker) picker.allowsEditing = value != 0; }
        else if (command == 4) { session.controls = value != 0; if (picker) picker.showsCameraControls = value != 0; }
        } @catch (NSException *exception) {
            failPicker(session, [NSString stringWithFormat:@"%@: %@", exception.name, exception.reason]);
        }
    });
}
void *oldnewios_camera_picker_poll(uint64_t token, uint32_t *length) {
    if (!length) return NULL;
    *length = 0;
    // The guest main-thread pump is the sole consumer of native results.
    if (!NSThread.isMainThread) return NULL;
    ONCameraPicker *session = lookupPicker(token);
    NSData *event = session.event;
    if (!event || event.length > UINT32_MAX) return NULL;
    void *bytes = malloc(event.length);
    if (!bytes) return NULL;
    memcpy(bytes, event.bytes, event.length); *length = (uint32_t)event.length;
    session.event = nil;
    return bytes;
}
void oldnewios_camera_picker_free(void *bytes) { free(bytes); }
