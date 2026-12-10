//! Real guest UIKit model, struct ABI, touch dispatch and sheet ownership tests.
use crate::{
    frameworks::{
        core_graphics::{CGPoint, CGRect, CGSize},
        foundation::{ns_string, NSUInteger},
    },
    objc::{id, msg, msg_class, nil, objc_classes, release, ClassExports},
    window::{Event, FingerId},
    Environment,
};
use std::{
    collections::HashMap,
    sync::atomic::{AtomicU32, Ordering::SeqCst},
};
static SELECT: AtomicU32 = AtomicU32::new(0);
static CLICK: AtomicU32 = AtomicU32::new(0);
static PRESENT: AtomicU32 = AtomicU32::new(0);
static DISMISS: AtomicU32 = AtomicU32::new(0);
#[repr(C)]
#[derive(Default)]
struct NativeRect {
    x: f64,
    y: f64,
    width: f64,
    height: f64,
}
fn native_zero_picker_height() -> f32 {
    use std::ffi::{c_char, c_void};
    #[link(name = "objc")]
    extern "C" {
        fn objc_getClass(name: *const c_char) -> *mut c_void;
        fn sel_registerName(name: *const c_char) -> *mut c_void;
        fn objc_msgSend();
    }
    unsafe {
        let object: unsafe extern "C" fn(*mut c_void, *mut c_void) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let initialize: unsafe extern "C" fn(*mut c_void, *mut c_void, NativeRect) -> *mut c_void =
            std::mem::transmute(objc_msgSend as *const ());
        let frame: unsafe extern "C" fn(*mut c_void, *mut c_void) -> NativeRect =
            std::mem::transmute(objc_msgSend as *const ());
        let release: unsafe extern "C" fn(*mut c_void, *mut c_void) =
            std::mem::transmute(objc_msgSend as *const ());
        let class = objc_getClass(c"UIPickerView".as_ptr());
        assert!(!class.is_null());
        let picker = object(class, sel_registerName(c"alloc".as_ptr()));
        let picker = initialize(
            picker,
            sel_registerName(c"initWithFrame:".as_ptr()),
            NativeRect::default(),
        );
        let rect = frame(picker, sel_registerName(c"frame".as_ptr()));
        release(picker, sel_registerName(c"release".as_ptr()));
        eprintln!(
            "[CI-PICKER-NATIVE-SIZE] actual iOS27 CGRectZero frame={}x{}",
            rect.width, rect.height
        );
        rect.height as f32
    }
}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewIOSPickerSheetProbe: NSObject
- (NSUInteger)numberOfComponentsInPickerView:(id)_picker {2}
- (NSUInteger)pickerView:(id)_picker numberOfRowsInComponent:(NSUInteger)component {if component==0 {31} else {12}}
- (id)pickerView:(id)_picker titleForRow:(i32)_row forComponent:(NSUInteger)_component {ns_string::get_static_str(env,"row")}
- (f32)pickerView:(id)_picker widthForComponent:(NSUInteger)_component {160.0}
- (f32)pickerView:(id)_picker rowHeightForComponent:(NSUInteger)_component {32.0}
- (())pickerView:(id)_picker didSelectRow:(i32)_row inComponent:(NSUInteger)_component {SELECT.fetch_add(1,SeqCst);}
- (())didPresentActionSheet:(id)_sheet {PRESENT.fetch_add(1,SeqCst);}
- (())actionSheet:(id)_sheet clickedButtonAtIndex:(i32)_index {CLICK.fetch_add(1,SeqCst);}
- (())actionSheet:(id)_sheet didDismissWithButtonIndex:(i32)_index {DISMISS.fetch_add(1,SeqCst);}
@end
};
fn gesture(env: &mut Environment, from: (f32, f32), to: (f32, f32)) {
    let finger = FingerId::Touch(0x7069636b);
    crate::frameworks::uikit::ui_touch::handle_event(
        env,
        Event::TouchesDown(HashMap::from([(finger, from)])),
    );
    crate::frameworks::uikit::ui_touch::handle_event(
        env,
        Event::TouchesUp(HashMap::from([(finger, to)])),
    );
}
pub(crate) fn run(env: &mut Environment) {
    for counter in [&SELECT, &CLICK, &PRESENT, &DISMISS] {
        counter.store(0, SeqCst);
    }
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let rect = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 320.0,
            height: 480.0,
        },
    };
    let window: id = msg_class![env;UIWindow alloc];
    let window: id = msg![env;window initWithFrame:rect];
    () = msg![env;window setHidden:false];
    let delegate: id = msg_class![env;OldNewIOSPickerSheetProbe new];
    let zero: id = msg_class![env;UIPickerView alloc];
    let zero: id = msg![env;zero initWithFrame:(CGRect::default())];
    let default_frame: CGRect = msg![env;zero frame];
    assert_eq!({ default_frame.size.width }, 320.0);
    let native_height = native_zero_picker_height();
    assert_eq!({ default_frame.size.height }, native_height);
    let fitted: CGSize = msg![env;zero sizeThatFits:(CGSize {width:80.0,height:0.0})];
    assert_eq!({ fitted.width }, 80.0);
    assert_eq!({ fitted.height }, native_height);
    let intrinsic: CGSize = msg![env;zero intrinsicContentSize];
    assert_eq!({ intrinsic.height }, native_height);
    release(env, zero);
    let frame = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 320.0,
            height: 216.0,
        },
    };
    let picker: id = msg_class![env;UIPickerView alloc];
    let picker: id = msg![env;picker initWithFrame:frame];
    let actual: CGRect = msg![env;picker frame];
    assert_eq!({ actual.size.width }, 320.0);
    assert_eq!({ actual.size.height }, 216.0);
    () = msg![env;picker setDelegate:delegate];
    () = msg![env;picker setDataSource:delegate];
    let count: u32 = msg![env;picker numberOfComponents];
    assert_eq!(count, 2);
    let rows: u32 = msg![env;picker numberOfRowsInComponent:0u32];
    assert_eq!(rows, 31);
    () = msg![env;picker selectRow:9i32 inComponent:0u32 animated:false];
    let row: i32 = msg![env;picker selectedRowInComponent:0u32];
    assert_eq!(row, 9);
    assert_eq!(SELECT.load(SeqCst), 0);
    let size: CGSize = msg![env;picker rowSizeForComponent:0u32];
    assert_eq!({ size.width }, 160.0);
    assert_eq!({ size.height }, 32.0);
    () = msg![env;window addSubview:picker];
    () = msg![env;picker layoutIfNeeded];
    let label: id = msg![env;picker viewForRow:9i32 forComponent:0u32];
    assert_ne!(label, nil);
    let parent: id = msg![env;label superview];
    assert_eq!(parent, picker);
    let interactive: bool = msg![env;label isUserInteractionEnabled];
    assert!(!interactive);
    gesture(env, (80.0, 108.0), (80.0, 44.0));
    let row: i32 = msg![env;picker selectedRowInComponent:0u32];
    assert_eq!(row, 11);
    assert_eq!(SELECT.load(SeqCst), 1);
    let sheet: id = msg_class![env;UIActionSheet alloc];
    let cancel = ns_string::get_static_str(env, "Cancel");
    let done = ns_string::get_static_str(env, "Done");
    let sheet: id = msg![env;sheet initWithTitle:nil delegate:delegate cancelButtonTitle:cancel destructiveButtonTitle:nil otherButtonTitles:done];
    () = msg![env;sheet addSubview:picker];
    () = msg![env;sheet showInView:window];
    let visible: bool = msg![env;sheet isVisible];
    assert!(visible);
    assert_eq!(CLICK.load(SeqCst), 0);
    assert_eq!(DISMISS.load(SeqCst), 0);
    assert_eq!(PRESENT.load(SeqCst), 1);
    let children: id = msg![env;sheet subviews];
    let count: u32 = msg![env;children count];
    let button: id = msg![env;children objectAtIndex:(count-2)];
    let frame: CGRect = msg![env;button frame];
    let sheet_frame: CGRect = msg![env;sheet frame];
    let point = (
        sheet_frame.origin.x + frame.origin.x + frame.size.width * 0.5,
        sheet_frame.origin.y + frame.origin.y + frame.size.height * 0.5,
    );
    gesture(env, point, point);
    let visible: bool = msg![env;sheet isVisible];
    assert!(!visible);
    assert_eq!(CLICK.load(SeqCst), 1);
    assert_eq!(DISMISS.load(SeqCst), 1);
    () = msg![env;sheet showInView:window];
    () = msg![env;sheet dismissWithClickedButtonIndex:0u32 animated:false];
    assert_eq!(
        CLICK.load(SeqCst),
        1,
        "programmatic dismissal must not synthesize a button click"
    );
    assert_eq!(DISMISS.load(SeqCst), 2);
    () = msg![env;picker reloadComponent:0u32];
    let row: i32 = msg![env;picker selectedRowInComponent:0u32];
    assert_eq!(row, 11);
    () = msg![env;window setHidden:true];
    release(env, sheet);
    release(env, picker);
    release(env, delegate);
    release(env, window);
    release(env, pool);
    eprintln!("[CI-PICKER-SHEET-TEST] native iOS27 CGRect/CGSize ABI, persistent component selections, visible row views, real swipe selection, sheet remains visible until real button touch, single delegate delivery and programmatic dismissal passed");
}
