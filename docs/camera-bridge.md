# Camera compatibility

Every application uses the same AVFoundation provider. There is no Camera.app,
game or version identifier in discovery or authorization dispatch.

Implemented in this stage: native device enumeration (including actual front,
back and other native positions), default device selection, stable guest device
identity, names/media types/flash/torch, and native video/audio permission queries
and requests. Only owned metadata and scalar permission results cross the ABI.
The system permission completion never executes a guest callback; the guest
operation queue delivers the copied ARM32 Block. Disposing a guest environment
forgets pending native requests and prevents late native callbacks retaining
entries indefinitely. The host declares the camera usage description.

The shared `UIImagePickerController` photo path now presents native UIKit's
camera UI, selects the requested front/back device, forwards device and flash
changes, editing and standard camera controls, and supports `takePicture`.
The native preview stays native: no video frame is copied to the interpreter
merely to display this UI. After capture, raw CGImage pixels encoded by native
ImageIO and explicit UIImage orientation cross the ABI as owned data. The guest
receives ordinary UIImage objects and the media/original/edited/crop dictionary
through either the modern delegate or the original iPhone OS delegate API.
Cancellation also returns to the guest. Callbacks run in the guest main-thread
pump, never from native UIKit's callback. Dismissal/deallocation/environment
teardown close the native UI. Delegate ownership is assign, and the guest picker
embeds both UINavigationController and UIViewController backing state.

CameraUI's `CAMApplicationMain(int, char **)` now enters the shared
UIApplication lifecycle using CAMApplication/CAMApplicationDelegate. The original
ARM32 reference uses these same two arguments and passes the two class names to
UIApplicationMain. The translated delegate installs a real guest window and root
controller, opens the same native UIImagePickerController camera provider, and
receives captured UIImage objects into a guest preview. The native-unavailable
case has a visible message and no synthetic camera frames. The original Camera
app's 5db122d phone log stopped earlier: its missing CAMApplicationMain fallback
returned zero, causing the main function to exit and the runtime to panic. This
entry implementation is pending native/phone verification, not a solved-camera
claim. Photos-library saving, video capture and the historical camera controls
are not implemented by this entry adapter.

Unfinished: direct AVCaptureSession/video/sample-buffer APIs and
AVCaptureVideoPreviewLayer, custom guest camera overlays/transforms, recording
movies, photo-library selection and the rest of original CameraUI's UI/services.
Those direct capture session/preview implementations remain upstream placeholders.
The picker reports only the photo camera source it bridges, not video/library
features simply because native UIKit offers them. Hardware preview, photo capture,
permission prompts and switching require physical iOS27 camera verification.
The native iOS27 probe uses a clearly marked generated native image for data,
orientation, crop, delegate and lifetime checks; it is not a hardware photo.

The user's target is the original iOS9 CameraUI interface. The modern picker
adapter described above does NOT meet that target and must not be reported as
the original Camera application working. It remains reusable for applications
that explicitly request UIImagePickerController. Original CameraUI code,
layouts/assets and its underlying AVCaptureSession/preview APIs need a separate
implementation and original-app validation; a redesigned native camera screen
does not substitute for it.

Original Camera.app was extracted unchanged from the same verified Apple 13F69
reference as Music and packaged locally for later app regression. Its private
CameraUI framework remains a separate compatibility requirement. Neither the
original app nor Apple framework binaries are included in this repository.
