//! Real registered table subclasses, headers, reuse and Foundation range ABI.
use crate::{
    frameworks::{
        core_graphics::{CGPoint, CGRect, CGSize},
        foundation::{ns_string, NSRange},
    },
    objc::{id, msg, msg_class, msg_super, nil, objc_classes, release, retain, ClassExports},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
static CREATED: AtomicU32 = AtomicU32::new(0);
static REUSED: AtomicU32 = AtomicU32::new(0);
static INITIALIZED: AtomicU32 = AtomicU32::new(0);
static DISPLAYED:AtomicU32=AtomicU32::new(0);
static DISPLAY_ENDED:AtomicU32=AtomicU32::new(0);
static RELOAD_ON_DISPLAY:std::sync::atomic::AtomicBool=std::sync::atomic::AtomicBool::new(false);
pub(crate) static LIST_SELECTED:AtomicU32=AtomicU32::new(0);
pub(crate) static LIST_DRAG_STARTED:AtomicU32=AtomicU32::new(0);
pub(crate) static LIST_DRAG_ENDED:AtomicU32=AtomicU32::new(0);
static ENUMERATED: std::sync::Mutex<Vec<(u32, u32, u32)>> = std::sync::Mutex::new(Vec::new());
static MATCH_INDEX: AtomicU32 = AtomicU32::new(1);
static STOP_AFTER: AtomicU32 = AtomicU32::new(u32::MAX);
fn predicate_callback(
    env: &mut Environment,
    _block: crate::mem::ConstVoidPtr,
    object: id,
    index: u32,
    stop: crate::mem::MutPtr<u8>,
) -> bool {
    let mut calls = ENUMERATED.lock().unwrap();
    calls.push((index, 1, object.to_bits()));
    if calls.len() as u32 >= STOP_AFTER.load(SeqCst) {
        env.mem.write(stop, 1u8);
    }
    index == MATCH_INDEX.load(SeqCst)
}
fn attribute_callback(
    env: &mut Environment,
    _block: crate::mem::ConstVoidPtr,
    value: id,
    range: NSRange,
    stop: crate::mem::MutPtr<u8>,
) {
    let mut calls = ENUMERATED.lock().unwrap();
    calls.push((range.location, range.length, value.to_bits()));
    if calls.len() as u32 >= STOP_AFTER.load(SeqCst) {
        env.mem.write(stop, 1u8);
    }
}
fn verify_enumeration(env: &mut Environment) {
    use crate::{
        abi::GuestFunction,
        dyld::HostFunction,
        mem::{ConstVoidPtr, MutPtr},
    };
    let pred: HostFunction =
        &(predicate_callback as fn(&mut Environment, ConstVoidPtr, id, u32, MutPtr<u8>) -> bool);
    let pred: GuestFunction =
        env.dyld
            .create_guest_function(&mut env.mem, "__CI_PredicateEnumeration", pred);
    let attr: HostFunction =
        &(attribute_callback as fn(&mut Environment, ConstVoidPtr, id, NSRange, MutPtr<u8>));
    let attr: GuestFunction =
        env.dyld
            .create_guest_function(&mut env.mem, "__CI_AttributedEnumeration", attr);
    let block = env.mem.alloc(20).cast::<u32>();
    let isa = env.objc.get_known_class("__NSGlobalBlock", &mut env.mem);
    for (i, v) in [isa.to_bits(), 1u32 << 28, 0, pred.addr_with_thumb_bit(), 0]
        .into_iter()
        .enumerate()
    {
        env.mem.write(block + i as u32, v);
    }
    let value = ns_string::get_static_str(env, "value");
    for _ in 0..3 {
        retain(env, value);
    }
    let array = crate::frameworks::foundation::ns_array::from_vec(env, vec![value, value, value]);
    ENUMERATED.lock().unwrap().clear();
    let index: u32 = msg![env;array indexOfObjectPassingTest:(block.cast::<std::ffi::c_void>())];
    assert_eq!(index, 1);
    assert_eq!(
        ENUMERATED
            .lock()
            .unwrap()
            .iter()
            .map(|x| x.0)
            .collect::<Vec<_>>(),
        vec![0, 1]
    );
    ENUMERATED.lock().unwrap().clear();
    let index: u32 = msg![env;array indexOfObjectWithOptions:2u32 passingTest:(block.cast::<std::ffi::c_void>())];
    assert_eq!(index, 1);
    assert_eq!(
        ENUMERATED
            .lock()
            .unwrap()
            .iter()
            .map(|x| x.0)
            .collect::<Vec<_>>(),
        vec![2, 1]
    );
    MATCH_INDEX.store(u32::MAX, SeqCst);
    STOP_AFTER.store(1, SeqCst);
    ENUMERATED.lock().unwrap().clear();
    let index: u32 = msg![env;array indexOfObjectPassingTest:(block.cast::<std::ffi::c_void>())];
    assert_eq!(index, crate::frameworks::foundation::NSNotFound as u32);
    assert_eq!(ENUMERATED.lock().unwrap().len(), 1);
    let empty: id = msg_class![env;NSArray array];
    ENUMERATED.lock().unwrap().clear();
    let index: u32 = msg![env;empty indexOfObjectPassingTest:(block.cast::<std::ffi::c_void>())];
    assert_eq!(index, crate::frameworks::foundation::NSNotFound as u32);
    assert!(ENUMERATED.lock().unwrap().is_empty());
    env.mem.write(block + 3, attr.addr_with_thumb_bit());
    STOP_AFTER.store(u32::MAX, SeqCst);
    let text = ns_string::get_static_str(env, "A🎵BC");
    let attributed: id = msg_class![env;NSMutableAttributedString alloc];
    let attributed: id = msg![env;attributed initWithString:text];
    let key = ns_string::get_static_str(env, "probe-key");
    let other_key = ns_string::get_static_str(env, "other-key");
    let middle = NSRange {
        location: 1,
        length: 3,
    };
    () = msg![env;attributed addAttribute:key value:value range:middle];
    let split = NSRange {
        location: 3,
        length: 1,
    };
    () = msg![env;attributed addAttribute:other_key value:value range:split];
    let full = || NSRange {
        location: 0,
        length: 5,
    };
    let b = block.cast::<std::ffi::c_void>().cast_const();
    ENUMERATED.lock().unwrap().clear();
    () = msg![env;attributed enumerateAttribute:key inRange:(full()) options:0u32 usingBlock:b];
    assert_eq!(
        *ENUMERATED.lock().unwrap(),
        vec![(0, 1, 0), (1, 3, value.to_bits()), (4, 1, 0)]
    );
    let clipped = NSRange {
        location: 1,
        length: 3,
    };
    ENUMERATED.lock().unwrap().clear();
    () = msg![env;attributed enumerateAttribute:key inRange:clipped options:2u32 usingBlock:b];
    assert_eq!(*ENUMERATED.lock().unwrap(), vec![(1, 3, value.to_bits())]);
    ENUMERATED.lock().unwrap().clear();
    () = msg![env;attributed enumerateAttributesInRange:(full()) options:2u32 usingBlock:b];
    assert_eq!(
        ENUMERATED
            .lock()
            .unwrap()
            .iter()
            .map(|x| (x.0, x.1))
            .collect::<Vec<_>>(),
        vec![(4, 1), (3, 1), (1, 2), (0, 1)]
    );
    STOP_AFTER.store(1, SeqCst);
    ENUMERATED.lock().unwrap().clear();
    () = msg![env;attributed enumerateAttribute:key inRange:(full()) options:0u32 usingBlock:b];
    assert_eq!(ENUMERATED.lock().unwrap().len(), 1);
    release(env, attributed);
    release(env, array);
    env.mem.free(block.cast());
    STOP_AFTER.store(u32::MAX, SeqCst);
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSControllerInitializerProbe:UIViewController
- (id)initWithNibName:(id)name bundle:(id)bundle {INITIALIZED.fetch_add(1,SeqCst);msg_super![env;this initWithNibName:name bundle:bundle]}
@end
@implementation OldNewiOSTableCellProbe:UITableViewCell
- (id)initWithStyle:(i32)style reuseIdentifier:(id)identifier {
    CREATED.fetch_add(1,SeqCst);msg_super![env;this initWithStyle:style reuseIdentifier:identifier]
}
- (())prepareForReuse {REUSED.fetch_add(1,SeqCst);()=msg_super![env;this prepareForReuse];}
@end
@implementation OldNewiOSTableSourceProbe:NSObject
- (i32)numberOfSectionsInTableView:(id)_table {2}
- (i32)tableView:(id)_table numberOfRowsInSection:(i32)section {if section==0{2}else{1}}
- (id)tableView:(id)table cellForRowAtIndexPath:(id)path {
    let identifier=ns_string::get_static_str(env,"registered-cell");
    let cell:id=msg![env;table dequeueReusableCellWithIdentifier:identifier forIndexPath:path];
    assert_ne!(cell,nil);let class=env.objc.get_known_class("OldNewiOSTableCellProbe",&mut env.mem);
    let valid:bool=msg![env;cell isKindOfClass:class];assert!(valid);
    cell
}
- (())tableView:(id)table willDisplayCell:(id)cell forRowAtIndexPath:(id)_path {
    DISPLAYED.fetch_add(1,SeqCst);
    let label:id=msg![env;cell textLabel];let text=ns_string::get_static_str(env,"真实列表内容");()=msg![env;label setText:text];
    if RELOAD_ON_DISPLAY.swap(false,SeqCst){()=msg![env;table reloadData];}
}
- (())tableView:(id)_table didEndDisplayingCell:(id)_cell forRowAtIndexPath:(id)_path {DISPLAY_ENDED.fetch_add(1,SeqCst);}
- (id)tableView:(id)table viewForHeaderInSection:(i32)_section {
    let identifier=ns_string::get_static_str(env,"registered-header");
    let header:id=msg![env;table dequeueReusableHeaderFooterViewWithIdentifier:identifier];assert_ne!(header,nil);
    let label:id=msg![env;header textLabel];let title=ns_string::get_static_str(env,"分区标题");()=msg![env;label setText:title];header
}
@end
@implementation OldNewiOSListTouchSource:NSObject
- (i32)tableView:(id)_table numberOfRowsInSection:(i32)_section {6}
- (id)tableView:(id)table cellForRowAtIndexPath:(id)path {
    let name=ns_string::get_static_str(env,"touch-cell");msg![env;table dequeueReusableCellWithIdentifier:name forIndexPath:path]
}
- (())tableView:(id)_table didSelectRowAtIndexPath:(id)_path {LIST_SELECTED.fetch_add(1,SeqCst);}
- (())scrollViewWillBeginDragging:(id)_scroll {LIST_DRAG_STARTED.fetch_add(1,SeqCst);}
- (())scrollViewDidEndDragging:(id)_scroll willDecelerate:(bool)decelerate {assert!(!decelerate);LIST_DRAG_ENDED.fetch_add(1,SeqCst);}
@end
};
pub(crate) fn run(env: &mut Environment) {
    verify_enumeration(env);
    let pool: id = msg_class![env;NSAutoreleasePool new];
    INITIALIZED.store(0, SeqCst);
    let initialized: id = msg_class![env;OldNewiOSControllerInitializerProbe new];
    assert_eq!(
        INITIALIZED.load(SeqCst),
        1,
        "default UIViewController initialization must reach the subclass's designated initializer"
    );
    release(env, initialized);
    let counted: id = msg_class![env;NSCountedSet new];
    let first = ns_string::get_static_str(env, "observer");
    let equal = ns_string::from_rust_string(env, "observer".into());
    () = msg![env;counted addObject:first];
    () = msg![env;counted addObject:equal];
    release(env, equal);
    let distinct: u32 = msg![env;counted count];
    let references: u32 = msg![env;counted countForObject:first];
    assert_eq!((distinct, references), (1, 2));
    let member: id = msg![env;counted member:first];
    assert_eq!(member, first);
    let copy: id = msg![env;counted copy];
    () = msg![env;counted removeObject:first];
    let references: u32 = msg![env;counted countForObject:first];
    let copied: u32 = msg![env;copy countForObject:first];
    assert_eq!((references, copied), (1, 2));
    let values: id = msg![env;copy allObjects];
    let length: u32 = msg![env;values count];
    assert_eq!(length, 1);
    () = msg![env;counted removeObject:first];
    () = msg![env;counted removeObject:first];
    let empty: u32 = msg![env;counted count];
    assert_eq!(empty, 0);
    release(env, copy);
    release(env, counted);
    let counted: id = msg_class![env;NSCountedSet setWithCapacity:2u32];
    let member = ns_string::from_rust_string(env, "owned member".into());
    () = msg![env;counted addObject:member];
    release(env, member);
    let snapshot_pool: id = msg_class![env;NSAutoreleasePool new];
    let snapshot: id = msg![env;counted allObjects];
    retain(env, snapshot);
    release(env, snapshot_pool);
    () = msg![env;counted removeAllObjects];
    let kept: id = msg![env;snapshot objectAtIndex:0u32];
    assert_eq!(ns_string::to_rust_string(env, kept), "owned member");
    release(env, snapshot);
    CREATED.store(0, SeqCst);
    REUSED.store(0, SeqCst);
    DISPLAYED.store(0,SeqCst);DISPLAY_ENDED.store(0,SeqCst);
    let source: id = msg_class![env;OldNewiOSTableSourceProbe new];
    let table: id = msg_class![env;UITableView alloc];
    let frame = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 320.0,
            height: 180.0,
        },
    };
    let table: id = msg![env;table initWithFrame:frame style:0i32];
    let identifier = ns_string::get_static_str(env, "registered-cell");
    let cell_class = env
        .objc
        .get_known_class("OldNewiOSTableCellProbe", &mut env.mem);
    () = msg![env;table registerClass:cell_class forCellReuseIdentifier:identifier];
    let identifier = ns_string::get_static_str(env, "registered-header");
    let header_class = env
        .objc
        .get_known_class("UITableViewHeaderFooterView", &mut env.mem);
    () = msg![env;table registerClass:header_class forHeaderFooterViewReuseIdentifier:identifier];
    () = msg![env;table setRowHeight:(-1.0f32)];
    () = msg![env;table setDataSource:source];
    () = msg![env;table setDelegate:source];
    () = msg![env;table layoutIfNeeded];
    for pass in 0..2 {
        if pass == 1 {
            () = msg![env;table reloadData];
        }
        let visible: id = msg![env;table indexPathsForVisibleRows];
        let count: u32 = msg![env;visible count];
        assert_eq!(count, 3);
        let paths: id = msg![env;table visibleCells];
        let count: u32 = msg![env;paths count];
        assert_eq!(count, 3);
        for i in 0..count {
            let cell: id = msg![env;paths objectAtIndex:i];
            let frame: CGRect = msg![env;cell frame];
            assert_eq!({ frame.size.height }, 44.0);
            let label: id = msg![env;cell textLabel];
            let text: id = msg![env;label text];
            assert_eq!(ns_string::to_rust_string(env, text), "真实列表内容");
            let frame: CGRect = msg![env;label frame];
            assert!(frame.size.width > 0.0 && frame.size.height > 0.0);
        }
        let header: id = msg![env;table headerViewForSection:0i32];
        assert_ne!(header, nil);
        () = msg![env;header layoutIfNeeded];
        let label: id = msg![env;header textLabel];
        let frame: CGRect = msg![env;label frame];
        assert!(frame.size.width > 0.0 && frame.size.height > 0.0);
        let headers: id = msg![env;table _visibleHeaderFooterViews];
        let count: u32 = msg![env;headers count];
        assert_eq!(count, 2);
    }
    assert_eq!(CREATED.load(SeqCst), 3);
    assert!(REUSED.load(SeqCst) >= 3);
    assert_eq!(DISPLAYED.load(SeqCst),6);assert_eq!(DISPLAY_ENDED.load(SeqCst),3);
    let small=CGRect{size:CGSize{width:320.0,height:44.0},..frame};()=msg![env;table setFrame:small];()=msg![env;table layoutIfNeeded];
    assert_eq!(DISPLAY_ENDED.load(SeqCst),5);
    RELOAD_ON_DISPLAY.store(true,SeqCst);
    let offset=CGPoint{x:0.0,y:88.0};()=msg![env;table setContentOffset:offset];()=msg![env;table layoutIfNeeded];()=msg![env;table layoutIfNeeded];
    assert!(!RELOAD_ON_DISPLAY.load(SeqCst));
    let point=CGPoint{x:5.0,y:90.0};let path:id=msg![env;table indexPathForRowAtPoint:point];assert_ne!(path,nil);
    ()=msg![env;table selectRowAtIndexPath:path animated:false scrollPosition:0i32];
    let selected:id=msg![env;table indexPathForSelectedRow];let same:bool=msg![env;selected isEqual:path];assert!(same);
    ()=msg![env;table deselectRowAtIndexPath:path animated:false];let selected:id=msg![env;table indexPathForSelectedRow];assert_eq!(selected,nil);
    ()=msg![env;table setContentOffset:(CGPoint::default())];()=msg![env;table setFrame:frame];()=msg![env;table layoutIfNeeded];
    log!("[CI-TABLE-DISPLAY] rows bind text in will-display, viewport exit, reload/reuse, callback-requested reload and independent programmatic selection passed");
    let index: id = msg_class![env;NSMutableIndexSet alloc];
    let r = NSRange {
        location: 2,
        length: 6,
    };
    let index: id = msg![env;index initWithIndexesInRange:r];
    let r = NSRange {
        location: 4,
        length: 2,
    };
    () = msg![env;index removeIndexesInRange:r];
    let count: u32 = msg![env;index count];
    assert_eq!(count, 4);
    let immutable: id = msg![env;index copy];
    () = msg![env;index addIndex:100u32];
    let original: u32 = msg![env;immutable count];
    assert_eq!(original, 4);
    let buffer = env.mem.alloc(16).cast::<u32>();
    let r = env.mem.alloc_and_write(NSRange {
        location: 0,
        length: 10,
    });
    let count: u32 = msg![env;immutable getIndexes:buffer maxCount:4u32 inIndexRange:r];
    assert_eq!(count, 4);
    assert_eq!(
        (
            env.mem.read(buffer),
            env.mem.read(buffer + 1),
            env.mem.read(buffer + 2),
            env.mem.read(buffer + 3)
        ),
        (2, 3, 6, 7)
    );
    let large = NSRange {
        location: 1,
        length: 1_000_000_000,
    };
    let compact: id = msg_class![env;NSIndexSet indexSetWithIndexesInRange:large];
    let count: u32 = msg![env;compact count];
    assert_eq!(count, 1_000_000_000);
    let cases = [
        ("zh-Hans", "zh_CN.lproj"),
        ("zh-Hant", "zh_TW.lproj"),
        ("zh-Hant-HK", "zh_HK.lproj"),
        ("en-GB", "en_GB.lproj"),
    ];
    for (tag, expected) in cases {
        assert!(
            crate::frameworks::foundation::ns_bundle::oldnewios_localization::projects(tag)
                .iter()
                .any(|p| p == expected)
        );
    }
    let text = ns_string::get_static_str(env, "音乐🎵");
    let attributed: id = msg_class![env;NSMutableAttributedString alloc];
    let attributed: id = msg![env;attributed initWithString:text];
    let length: u32 = msg![env;attributed length];
    assert_eq!(
        length, 4,
        "attribute indices use UTF-16, including surrogate pairs"
    );
    let font: id = msg_class![env;UIFont systemFontOfSize:23.0f32];
    let key = ns_string::get_static_str(env, "NSFont");
    let whole = NSRange {
        location: 0,
        length,
    };
    () = msg![env;attributed addAttribute:key value:font range:whole];
    let builder: id = msg_class![env;NSMutableAttributedString new];
    let empty: id = msg![env;builder string];
    assert_ne!(empty, nil);
    let empty_length: u32 = msg![env;empty length];
    assert_eq!(empty_length, 0);
    () = msg![env;builder appendAttributedString:attributed];
    let saved: id = msg![env;builder copy];
    () = msg![env;builder appendAttributedString:builder];
    let saved_text: id = msg![env;saved string];
    let joined: id = msg![env;builder string];
    let expected: id = msg![env;text stringByAppendingString:text];
    let same: bool = msg![env;saved_text isEqualToString:text];
    let twice: bool = msg![env;joined isEqualToString:expected];
    let no_range = crate::mem::MutPtr::<NSRange>::null();
    let tail: id = msg![env;builder attribute:key atIndex:7u32 effectiveRange:no_range];
    assert!(same && twice && tail == font);
    release(env, saved);
    release(env, builder);
    log!("[CI-DOCUMENT-TEXT] non-nil empty value, append, copy, self-append and UTF-16 attributes passed");
    for (object, selector, positive) in [
        (text, "isNSString__", true),
        (font, "isNSString__", false),
        (attributed, "isNSString__", false),
    ] {
        use crate::abi::{CallFromHost, GuestFunction};
        let sel = env.objc.register_host_selector(selector.into(), &mut env.mem);
        let imp: u32 = msg![env;object methodForSelector:sel];
        assert_ne!(imp, 0);
        let actual: bool = GuestFunction::from_addr_with_thumb_bit(imp).call_from_host(env,(object,sel));
        assert_eq!(actual, positive);
    }
    let paragraph: id = msg_class![env;NSMutableParagraphStyle new];
    let alignment: i32 = msg![env;paragraph alignment];
    assert_eq!(alignment, 4);
    () = msg![env;paragraph setAlignment:1i32];
    let key = ns_string::get_static_str(env, "NSParagraphStyle");
    let whole = NSRange {
        location: 0,
        length,
    };
    () = msg![env;attributed addAttribute:key value:paragraph range:whole];
    let snapshot: id = msg![env;attributed copy];
    let label: id = msg_class![env;UILabel alloc];
    let label: id = msg![env;label initWithFrame:frame];
    () = msg![env;label setAttributedText:snapshot];
    let label_text: id = msg![env;label text];
    assert_eq!(ns_string::to_rust_string(env, label_text), "音乐🎵");
    let actual_font: id = msg![env;label font];
    let font_size: f32 = msg![env;actual_font pointSize];
    assert_eq!(font_size, 23.0);
    let alignment: i32 = msg![env;label textAlignment];
    assert_eq!(alignment, 1);
    let baseline: f32 = msg![env;label _firstBaselineOffsetFromTop];
    assert!(baseline.is_finite() && baseline > 0.0 && baseline < frame.size.height);
    let size: CGSize = msg![env;snapshot size];
    assert!(size.width > 0.0 && size.height > 0.0);
    let font_key = ns_string::get_static_str(env, "NSFont");
    let attrs: id = msg_class![env;NSDictionary dictionaryWithObject:font forKey:font_key];
    let modern: CGSize = msg![env;text sizeWithAttributes:attrs];
    let legacy: CGSize = msg![env;text sizeWithFont:font];
    assert_eq!(
        modern, legacy,
        "NSString attribute sizing must initialize both ARM32 return words"
    );
    let limit = CGSize {
        width: 320.0,
        height: 480.0,
    };
    let rect: CGRect =
        msg![env;text boundingRectWithSize:limit options:1u32 attributes:attrs context:nil];
    assert!(rect.size.width > 0.0 && rect.size.height > 0.0 && rect.size.width <= 320.0);
    let empty = ns_string::get_static_str(env, "");
    let empty_size: CGSize = msg![env;empty sizeWithAttributes:attrs];
    assert_eq!(empty_size, CGSize::default());
    let button: id = msg_class![env;UIButton buttonWithType:0i32];
    let plain = ns_string::get_static_str(env, "plain");
    () = msg![env;button setTitle:plain forState:0u32];
    () = msg![env;button setAttributedTitle:snapshot forState:0u32];
    () = msg![env;button sizeToFit];
    let button_title: id = msg![env;button currentTitle];
    assert_eq!(ns_string::to_rust_string(env, button_title), "音乐🎵");
    let title_label: id = msg![env;button titleLabel];
    let title_font: id = msg![env;title_label font];
    let title_size: f32 = msg![env;title_font pointSize];
    assert_eq!(title_size, 23.0);
    let button_bounds: CGRect = msg![env;button bounds];
    assert!(button_bounds.size.width >= size.width && button_bounds.size.height >= size.height);
    let selected: id = msg![env;button attributedTitleForState:1u32];
    assert_ne!(
        selected, nil,
        "other control states fall back to normal attributed text"
    );
    () = msg![env;button setAttributedTitle:nil forState:0u32];
    let button_title: id = msg![env;button currentTitle];
    assert_eq!(button_title, plain);
    let key = ns_string::get_static_str(env, "NSFont");
    let out = env.mem.alloc_and_write(NSRange {
        location: 0,
        length: 0,
    });
    let first = NSRange {
        location: 0,
        length: 1,
    };
    () = msg![env;attributed removeAttribute:key range:first];
    let original_font: id = msg![env;snapshot attribute:key atIndex:0u32 effectiveRange:out];
    assert_eq!(
        original_font, font,
        "immutable copy keeps its independent attribute runs"
    );
    let changed_font: id = msg![env;attributed attribute:key atIndex:0u32 effectiveRange:out];
    assert_eq!(changed_font, nil);
    let remaining_font: id = msg![env;attributed attribute:key atIndex:1u32 effectiveRange:out];
    assert_eq!(remaining_font, font);
    let substring = NSRange {
        location: 2,
        length: 2,
    };
    let substring: id = msg![env;snapshot attributedSubstringFromRange:substring];
    let substring_text: id = msg![env;substring string];
    assert_eq!(ns_string::to_rust_string(env, substring_text), "🎵");
    () = msg![env;label setText:text];
    let cleared: id = msg![env;label attributedText];
    assert_eq!(cleared, nil);
    env.mem.free(out.cast());
    release(env, label);
    release(env, snapshot);
    release(env, paragraph);
    release(env, attributed);
    env.mem.free(buffer.cast());
    env.mem.free(r.cast());
    release(env, immutable);
    release(env, index);
    release(env, table);
    release(env, source);
    release(env, pool);
    log!("[CI-TABLE-CONTRACTS] native iOS27 registered subclasses, nonempty text/header frames, reuse on reload, automatic height, mutable index ranges/copy, UTF16 attributed runs/copy, label font/alignment/baseline and BCP47 directories passed");
}
