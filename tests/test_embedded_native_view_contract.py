"""Source contracts for backend-owned native guest presentation.

These checks guard host wiring and safety invariants. They do not prove that
an iOS backend creates a view, draws a guest desktop, or consumes guest input.
"""

from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
BACKEND_HEADER = (ROOT / "firmware/ios/GuestRuntimeBackend.h").read_text(encoding="utf-8")
HOST = (ROOT / "firmware/ios/main.m").read_text(encoding="utf-8")


def method(source: str, selector: str, next_selector: str) -> str:
    start = source.find(selector)
    if start < 0:
        raise AssertionError(f"Objective-C method not found: {selector}")
    end = source.find(next_selector, start + len(selector))
    if end < 0:
        raise AssertionError(f"following Objective-C method not found: {next_selector}")
    return source[start:end]


class EmbeddedNativeViewContractTests(unittest.TestCase):
    def test_optional_native_surface_is_an_opt_in_backend_contract(self):
        optional = BACKEND_HEADER.split("@optional", 1)[1].split("@end", 1)[0]
        for declaration in (
            "nativeDisplayView",
            "nativeGuestDisplaySize",
            "nativeDisplayViewDidLayout:(UIView *)view",
        ):
            self.assertIn(declaration, optional)
        self.assertIn("stable for the run", optional)
        self.assertIn("A nil", optional)
        self.assertIn("positive bounds", optional)
        self.assertIn("not a frame or a boot milestone", optional)
        self.assertIn("@property(nonatomic, readonly) CGRect guestRect", HOST)

    def test_surface_is_mounted_before_geometry_callback_and_never_intercepts_input(self):
        mount = method(HOST, "- (BOOL)refreshNativeDisplay {", "- (void)didMoveToWindow {")
        layout = method(HOST, "- (void)layoutSubviews {", "- (instancetype)init {")
        attach = method(HOST, "- (void)setGuestBackend:", "- (BOOL)refreshNativeDisplay {")
        self.assertIn("[self addSubview:view]", mount)
        self.assertIn("view.userInteractionEnabled = NO", mount)
        self.assertLess(attach.index("_guestBackend = backend;"),
                        attach.index("(void)[self refreshNativeDisplay];"))
        self.assertIn("view.frame = self.guestRect", layout)
        self.assertIn("[view layoutIfNeeded]", layout)
        self.assertIn("view.window != self.window", layout)
        self.assertIn("CGRectIsEmpty(self.guestRect)", layout)
        self.assertIn("CGRectIsEmpty(bounds)", layout)
        self.assertIn("const CGFloat rawScale = view.contentScaleFactor;", layout)
        self.assertIn("_nativeRawScale = rawScale;", layout)
        self.assertIn("_nativeRawScaleKnown = YES;", layout)
        self.assertIn("CGFloat scale = EffectiveNativeDisplayScale(view);", layout)
        self.assertIn("NormalizeNativeDisplayScale(view, scale);", layout)
        self.assertNotIn("!isfinite(scale)", layout)
        self.assertIn("_nativeLayoutReported = NO", layout)

    def test_start_forces_native_mount_and_layout_before_reporting_runtime_ui(self):
        start = HOST[HOST.index("- (void)start:(NSURL *)folder"):]
        block = start[start.index("dispatch_async(dispatch_get_main_queue(), ^{ [self.view layoutIfNeeded];"):
                      start.index("fprintf(stderr, \"[HOST-RUNTIME-UI] controller=%s screen-in-skin=%d")]
        self.assertLess(block.index("[self.view layoutIfNeeded]"),
                        block.index("[self.guest refreshNativeDisplay]"))
        self.assertLess(block.index("[self.guest refreshNativeDisplay]"),
                        block.index("[self.guest layoutIfNeeded]"))
        self.assertLess(block.index("[self.guest layoutIfNeeded]"),
                        block.index("[self.guest activateNativeDisplay]"))
        activation = method(HOST, "- (BOOL)activateNativeDisplay {", "- (instancetype)init {")
        for token in (
            "[HOST-NATIVE-DISPLAY] activate=",
            "view.superview == self",
            "view.window == self.window",
            "CGRectIsEmpty(self.guestRect)",
            "CGRectIsEmpty(view.bounds)",
            "const CGFloat rawScale = _nativeRawScaleKnown",
            "? _nativeRawScale : view.contentScaleFactor;",
            "const CGFloat scale = EffectiveNativeDisplayScale(view);",
            "NormalizeNativeDisplayScale(view, scale);",
            "raw-scale=%.2f effective-scale=%.2f",
            "[backend nativeDisplayViewDidLayout:view]",
        ):
            self.assertIn(token, activation)
        self.assertNotIn("isfinite(view.contentScaleFactor)", activation)

    def test_invalid_content_scale_falls_back_without_blocking_native_surface(self):
        helper = HOST[HOST.index("static CGFloat EffectiveNativeDisplayScale(UIView *view)"):
                      HOST.index("@implementation GuestView")]
        for token in (
            "CGFloat scale = view.contentScaleFactor;",
            "scale = view.window.screen.scale;",
            "scale = view.layer.contentsScale;",
            "if (isfinite(scale) && scale > 0) return scale;",
            "return 1.0;",
        ):
            self.assertIn(token, helper)
        normalize = HOST[HOST.index("static void NormalizeNativeDisplayScale(UIView *view, CGFloat scale)"):
                         HOST.index("@implementation GuestView")]
        for token in (
            "if (!isfinite(contentScale) || contentScale <= 0) view.contentScaleFactor = scale;",
            "if (!isfinite(layerScale) || layerScale <= 0) view.layer.contentsScale = scale;",
        ):
            self.assertIn(token, normalize)

    def test_geometry_callback_runs_once_until_measured_bounds_or_scale_changes(self):
        layout = method(HOST, "- (void)layoutSubviews {", "- (instancetype)init {")
        same_measurement = (
            "if (_nativeLayoutReported && CGRectEqualToRect(_lastNativeBounds, bounds) "
            "&& _lastNativeScale == scale) return;"
        )
        guard = layout.index(same_measurement)
        update_bounds = layout.index("_lastNativeBounds = bounds;")
        update_scale = layout.index("_lastNativeScale = scale;")
        callback = layout.index("[backend nativeDisplayViewDidLayout:view];")
        self.assertLess(guard, update_bounds)
        self.assertLess(update_bounds, update_scale)
        self.assertLess(update_scale, callback)
        self.assertIn("[backend respondsToSelector:@selector(nativeDisplayViewDidLayout:)]", layout)

    def test_native_path_does_not_advance_guest_or_frame_evidence(self):
        refresh = method(HOST, "- (BOOL)refreshNativeDisplay {", "- (void)didMoveToWindow {")
        self.assertNotIn("PresentedSerial", refresh)
        self.assertNotIn("stateChanged", refresh)
        self.assertNotIn("ONFGuestRuntimeState", refresh)

        frame = method(HOST, "- (void)frame {", "- (void)poweredDown {")
        native_exit = frame.index("if (modern && !self.poweredOff && [self.guest refreshNativeDisplay]) return;")
        guest_ready = frame.index("if (![self guestReady] || self.paused) return;")
        copy = frame.index("copyFrameInto:")
        serial_publish = frame.index("atomic_store_explicit(&PresentedSerial")
        self.assertLess(native_exit, guest_ready)
        self.assertLess(native_exit, copy)
        self.assertLess(native_exit, serial_publish)
        self.assertIn("native backend can need a measured surface before starting", frame)

    def test_frame_copy_fallback_keeps_packed_bgrx_checks_and_presentation(self):
        frame = method(HOST, "- (void)frame {", "- (void)poweredDown {")
        self.assertIn("if (![self.guestBackend displayInfoWidth:", frame)
        self.assertIn("frameStride == frameWidth * 4 && modernStride == frameStride", frame)
        self.assertIn("(size_t)bytes == (size_t)frameStride * (size_t)frameHeight", frame)
        self.assertIn("onios_copy_frame(slot->bytes, slot->capacity, &width, &height, &serial)", frame)
        self.assertIn("kCGBitmapByteOrder32Little | kCGImageAlphaNoneSkipFirst", frame)
        self.assertIn("self.guest.layer.contents = (__bridge id)image", frame)

    def test_touch_slots_keep_host_mapping_and_require_live_native_surface(self):
        delivery = method(HOST, "- (void)deliver:(UITouch *)touch phase:", "- (void)touchesBegan:")
        self.assertIn("self.guestBackend.maximumContacts", delivery)
        for guard in (
            "!_nativeLayoutReported",
            "!self.window",
            "_nativeDisplay.window != self.window",
            "!self.guestBackend.isRunning",
            "UIApplicationStateActive",
            "self.nativeInputAllowed()",
        ):
            self.assertIn(guard, delivery)
        self.assertIn("[self.guestBackend touchSlot:slot.unsignedIntValue action:phase", delivery)
        self.assertIn("normalizedX:x normalizedY:y", delivery)
        self.assertIn("(point.x - self.guestRect.origin.x) / self.guestRect.size.width", delivery)
        self.assertIn("(point.y - self.guestRect.origin.y) / self.guestRect.size.height", delivery)
        self.assertIn("FirmwareLegacyTouchAction(phase)", delivery)
        self.assertIn("qemu_ios_ui_touch2(legacyPhase, x, y)", delivery)

        input_gate = method(HOST, "self.guest.nativeInputAllowed = ^BOOL {", "    };\n    self.skin =")
        for guard in ("controller.started", "!controller.engineEnded", "!controller.poweredOff",
                      "!controller.paused", "!controller.shuttingDown"):
            self.assertIn(guard, input_gate)


if __name__ == "__main__":
    unittest.main()
