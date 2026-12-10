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

Unfinished: native capture sessions, video/sample buffers, preview presentation,
photo capture and the UIImagePickerController camera interface. The upstream
capture session/preview implementations are still placeholders. Device discovery
and permission support do not establish that an application can display camera
frames or take a photo. Simulator enumeration tests are not physical-camera tests.

Original Camera.app was extracted unchanged from the same verified Apple 13F69
reference as Music and packaged locally for later app regression. Its private
CameraUI framework remains a separate compatibility requirement. Neither the
original app nor Apple framework binaries are included in this repository.
