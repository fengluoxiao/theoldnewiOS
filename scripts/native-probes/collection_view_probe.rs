//! Native iOS27 execution of shared collection registration and viewport reuse.
use crate::{
    frameworks::{
        core_graphics::{CGPoint, CGRect, CGSize},
        foundation::{ns_string, NSInteger, NSUInteger},
    },
    objc::{id, msg, msg_class, msg_super, nil, objc_classes, release, ClassExports},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
static CREATED: AtomicU32 = AtomicU32::new(0);
static REUSED: AtomicU32 = AtomicU32::new(0);
static REQUESTED: AtomicU32 = AtomicU32::new(0);
static SHOWN: AtomicU32 = AtomicU32::new(0);
static ENDED: AtomicU32 = AtomicU32::new(0);
static LAYER_LAYOUTS: AtomicU32 = AtomicU32::new(0);
static SUP_SHOWN: AtomicU32 = AtomicU32::new(0);
static SUP_ENDED: AtomicU32 = AtomicU32::new(0);
static SUP_REUSED: AtomicU32 = AtomicU32::new(0);
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSSupplementaryViewProbe:UICollectionReusableView
- (())prepareForReuse {SUP_REUSED.fetch_add(1,SeqCst);}
@end
@implementation OldNewiOSSupplementaryLayoutProbe:UICollectionViewFlowLayout
- (id)layoutAttributesForElementsInRect:(CGRect)rect {
    let base:id=msg_super![env;this layoutAttributesForElementsInRect:rect];let result:id=msg![env;base mutableCopy];
    let path:id=msg_class![env;NSIndexPath indexPathForItem:0u32 inSection:0u32];
    let kind=ns_string::get_static_str(env,"ci-supplementary-header");
    let attr:id=msg_class![env;UICollectionViewLayoutAttributes layoutAttributesForSupplementaryViewOfKind:kind withIndexPath:path];
    let frame=CGRect{origin:CGPoint::default(),size:CGSize{width:200.0,height:24.0}};
    ()=msg![env;attr setFrame:frame];()=msg![env;attr setZIndex:3i32];()=msg![env;result addObject:attr];
    crate::objc::autorelease(env,result)
}
@end
@implementation OldNewiOSSupplementaryDataProbe:OldNewiOSCollectionDataProbe
- (id)collectionView:(id)view viewForSupplementaryElementOfKind:(id)kind atIndexPath:(id)path {
    let identifier=ns_string::get_static_str(env,"header-reuse");
    let result:id=msg![env;view dequeueReusableSupplementaryViewOfKind:kind withReuseIdentifier:identifier forIndexPath:path];
    assert_ne!(result,nil);let frame:CGRect=msg![env;result frame];assert_eq!((frame.size.width,frame.size.height),(200.0,24.0));result
}
- (())collectionView:(id)_view willDisplaySupplementaryView:(id)_item forElementKind:(id)_kind atIndexPath:(id)_path {SUP_SHOWN.fetch_add(1,SeqCst);}
- (())collectionView:(id)_view didEndDisplayingSupplementaryView:(id)_item forElementOfKind:(id)_kind atIndexPath:(id)_path {SUP_ENDED.fetch_add(1,SeqCst);}
@end
@implementation OldNewiOSReusableCellProbe: UICollectionViewCell
- (id)initWithFrame:(CGRect)frame {CREATED.fetch_add(1,SeqCst);msg_super![env;this initWithFrame:frame]}
- (())prepareForReuse {REUSED.fetch_add(1,SeqCst);()=msg_super![env;this prepareForReuse];}
@end
@implementation OldNewiOSLayerLayoutDelegateProbe: NSObject
- (())layoutSublayersOfLayer:(id)_layer {LAYER_LAYOUTS.fetch_add(1,SeqCst);}
@end
@implementation OldNewiOSCollectionDataProbe: NSObject
- (NSInteger)collectionView:(id)_view numberOfItemsInSection:(NSInteger)_section {100}
- (id)collectionView:(id)view cellForItemAtIndexPath:(id)path {
    REQUESTED.fetch_add(1,SeqCst);
    let identifier=ns_string::get_static_str(env,"shared-reusable");
    let cell:id=msg![env;view dequeueReusableCellWithReuseIdentifier:identifier forIndexPath:path];
    let bounds:CGRect=msg![env;cell bounds];
    assert!(bounds.size.width>0.0 && bounds.size.height>0.0,"the data source must receive the cell's prepared layout size");
    let content:id=msg![env;cell contentView];let content_bounds:CGRect=msg![env;content bounds];
    assert_eq!(content_bounds.size,bounds.size,"contentView must resize before the data source configures a nested page");cell
}
- (CGSize)collectionView:(id)view layout:(id)_layout sizeForItemAtIndexPath:(id)_path {
    let bounds:CGRect=msg![env;view bounds];bounds.size
}
- (())collectionView:(id)_view willDisplayCell:(id)_cell forItemAtIndexPath:(id)_path { SHOWN.fetch_add(1,SeqCst); }
- (())collectionView:(id)_view didEndDisplayingCell:(id)_cell forItemAtIndexPath:(id)_path { ENDED.fetch_add(1,SeqCst); }
@end
@implementation OldNewiOSFlowMetricsDataProbe: NSObject
- (NSInteger)collectionView:(id)_view numberOfItemsInSection:(NSInteger)_section {3}
- (id)collectionView:(id)view cellForItemAtIndexPath:(id)path {
    let identifier=ns_string::get_static_str(env,"shared-reusable");
    msg![env;view dequeueReusableCellWithReuseIdentifier:identifier forIndexPath:path]
}
@end
@implementation OldNewiOSCustomCollectionLayoutProbe: UICollectionViewLayout
- (id)layoutAttributesForElementsInRect:(CGRect)_rect {
    let path:id=msg_class![env;NSIndexPath indexPathForItem:0u32 inSection:0u32];
    let attr:id=msg_class![env;UICollectionViewLayoutAttributes layoutAttributesForCellWithIndexPath:path];
    let frame=CGRect{origin:CGPoint{x:0.0,y:0.0},size:CGSize{width:50.0,height:40.0}};
    ()=msg![env;attr setFrame:frame];msg_class![env;NSArray arrayWithObject:attr]
}
- (CGSize)collectionViewContentSize {CGSize{width:100.0,height:40.0}}
@end
@implementation OldNewiOSCustomFlowLayoutProbe: UICollectionViewFlowLayout
- (id)layoutAttributesForElementsInRect:(CGRect)rect {
    let attrs:id=msg_super![env;this layoutAttributesForElementsInRect:rect];
    let attr:id=msg![env;attrs firstObject];
    let mut frame:CGRect=msg![env;attr frame];frame.size.width=111.0;
    ()=msg![env;attr setFrame:frame];()=msg![env;attr setAlpha:0.4f32];attrs
}
- (CGSize)collectionViewContentSize {
    let mut size:CGSize=msg_super![env;this collectionViewContentSize];size.width+=37.0;size
}
@end
};
pub(crate) fn run(env: &mut Environment) {
    verify_supplementary(env);
    verify_autoresizing(env);
    CREATED.store(0, SeqCst);
    REUSED.store(0, SeqCst);
    REQUESTED.store(0, SeqCst);
    SHOWN.store(0, SeqCst);
    ENDED.store(0, SeqCst);
    let delegate: id = msg_class![env;OldNewiOSCollectionDataProbe new];
    let cell_class = env
        .objc
        .get_known_class("OldNewiOSReusableCellProbe", &mut env.mem);
    let identifier = ns_string::get_static_str(env, "shared-reusable");
    let flow: id = msg_class![env;UICollectionViewFlowLayout new];
    () = msg![env;flow setScrollDirection:1i32];
    () = msg![env;flow setMinimumInteritemSpacing:0.0f32];
    () = msg![env;flow setMinimumLineSpacing:0.0f32];
    let bounds = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 320.0,
            height: 480.0,
        },
    };
    let view: id = msg_class![env;UICollectionView alloc];
    let view: id = msg![env;view initWithFrame:bounds collectionViewLayout:flow];
    let owner: id = msg![env;flow collectionView];
    assert_eq!(owner, view);
    () = msg![env;view registerClass:cell_class forCellWithReuseIdentifier:identifier];
    () = msg![env;view setDataSource:delegate];
    () = msg![env;view setDelegate:delegate];
    () = msg![env;view layoutIfNeeded];
    let visible: id = msg![env;view visibleCells];
    let count: NSUInteger = msg![env;visible count];
    assert_eq!(count, 1);
    let first: id = msg![env;visible firstObject];
    assert_ne!(first, nil);
    let isa: bool = msg![env;first isKindOfClass:cell_class];
    assert!(isa);
    let frame: CGRect = msg![env;first frame];
    assert_eq!(frame, bounds);
    // Geometry-only invalidation must keep the page object and its display
    // lifetime. Reconfiguring it through prepareForReuse loses nested controllers.
    let marker: id = msg_class![env;UIView new];
    let page_content: id = msg![env;first contentView];
    () = msg![env;page_content addSubview:marker];
    () = msg![env;flow invalidateLayout];
    () = msg![env;view layoutIfNeeded];
    let first_path: id = msg_class![env;NSIndexPath indexPathForItem:0u32 inSection:0u32];
    let same: id = msg![env;view cellForItemAtIndexPath:first_path];
    assert_eq!(same, first);
    let parent: id = msg![env;marker superview];
    assert_eq!(parent, page_content);
    assert_eq!(REQUESTED.load(SeqCst), 1);
    assert_eq!(REUSED.load(SeqCst), 0);
    assert_eq!((SHOWN.load(SeqCst), ENDED.load(SeqCst)), (1, 0));
    release(env, marker);
    let content: CGSize = msg![env;view contentSize];
    assert_eq!((content.width, content.height), (32000.0, 480.0));
    assert_eq!(
        CREATED.load(SeqCst),
        1,
        "offscreen pages must not allocate cells"
    );
    let far: id = msg_class![env;NSIndexPath indexPathForItem:50u32 inSection:0u32];
    let attr: id = msg![env;flow layoutAttributesForItemAtIndexPath:far];
    let frame: CGRect = msg![env;attr frame];
    assert_eq!((frame.origin.x, frame.size.width), (16000.0, 320.0));
    let through_view: id = msg![env;view layoutAttributesForItemAtIndexPath:far];
    let through_frame: CGRect = msg![env;through_view frame];
    assert_eq!(through_frame, frame);
    let proposed = CGPoint {
        x: 16000.0,
        y: -25.0,
    };
    let target: CGPoint = msg![env;flow targetContentOffsetForProposedContentOffset:proposed];
    assert_eq!(target, proposed);
    let velocity = CGPoint { x: 3.0, y: 2.0 };
    let target: CGPoint = msg![env;flow targetContentOffsetForProposedContentOffset:proposed withScrollingVelocity:velocity];
    assert_eq!(target, proposed);
    let plain: id = msg_class![env;UIView new];
    () = msg![env;view _applyLayoutAttributes:attr toView:plain];
    let applied: CGRect = msg![env;plain frame];
    assert_eq!(applied, frame);
    release(env, plain);
    () = msg![env;view scrollToItemAtIndexPath:far atScrollPosition:8i32 animated:false];
    let selected: id = msg![env;view cellForItemAtIndexPath:far];
    assert_eq!(selected, first);
    assert_eq!(CREATED.load(SeqCst), 1);
    assert!(REUSED.load(SeqCst) >= 1);
    assert_eq!((SHOWN.load(SeqCst), ENDED.load(SeqCst)), (2, 1));
    let paths: id = msg![env;view indexPathsForVisibleItems];
    let count: NSUInteger = msg![env;paths count];
    assert_eq!(count, 1);
    let path: id = msg![env;paths firstObject];
    let item: NSUInteger = msg![env;path item];
    assert_eq!(item, 50);
    let content_view: id = msg![env;selected contentView];
    () = msg![env;selected layoutIfNeeded];
    let frame: CGRect = msg![env;content_view frame];
    assert_eq!(frame, bounds);
    () = msg![env;view reloadData];
    () = msg![env;view layoutIfNeeded];
    assert_eq!(CREATED.load(SeqCst), 1);
    assert_eq!((SHOWN.load(SeqCst), ENDED.load(SeqCst)), (3, 2));
    release(env, view);
    let owner: id = msg![env;flow collectionView];
    assert_eq!(owner, nil);
    release(env, flow);
    let layout: id = msg_class![env;OldNewiOSCustomCollectionLayoutProbe new];
    let custom: id = msg_class![env;UICollectionView alloc];
    let custom: id = msg![env;custom initWithFrame:bounds collectionViewLayout:layout];
    () = msg![env;custom registerClass:cell_class forCellWithReuseIdentifier:identifier];
    () = msg![env;custom setDataSource:delegate];
    () = msg![env;custom layoutIfNeeded];
    let visible: id = msg![env;custom visibleCells];
    let cell: id = msg![env;visible firstObject];
    assert_ne!(cell, nil);
    let frame: CGRect = msg![env;cell frame];
    assert_eq!((frame.size.width, frame.size.height), (50.0, 40.0));
    let size: CGSize = msg![env;custom contentSize];
    assert_eq!((size.width, size.height), (100.0, 40.0));
    release(env, custom);
    release(env, layout);
    let layout: id = msg_class![env;OldNewiOSCustomFlowLayoutProbe new];
    let custom: id = msg_class![env;UICollectionView alloc];
    let custom: id = msg![env;custom initWithFrame:bounds collectionViewLayout:layout];
    () = msg![env;custom registerClass:cell_class forCellWithReuseIdentifier:identifier];
    () = msg![env;custom setDataSource:delegate];
    () = msg![env;custom setDelegate:delegate];
    () = msg![env;custom layoutIfNeeded];
    let visible: id = msg![env;custom visibleCells];
    let cell: id = msg![env;visible firstObject];
    let frame: CGRect = msg![env;cell frame];
    assert_eq!({ frame.size.width }, 111.0);
    let alpha: f32 = msg![env;cell alpha];
    assert!((alpha - 0.4).abs() < 0.001);
    let size: CGSize = msg![env;custom contentSize];
    assert_eq!({ size.width }, 357.0);
    release(env, custom);
    release(env, layout);
    release(env, delegate);
    // Resolving metrics after the initial layout must update the existing
    // cells without an explicit invalidateLayout or reloadData from the app.
    let data: id = msg_class![env;OldNewiOSFlowMetricsDataProbe new];
    let flow: id = msg_class![env;UICollectionViewFlowLayout new];
    let metrics: id = msg_class![env;UICollectionView alloc];
    let metrics: id = msg![env;metrics initWithFrame:bounds collectionViewLayout:flow];
    () = msg![env;metrics registerClass:cell_class forCellWithReuseIdentifier:identifier];
    () = msg![env;metrics setDataSource:data];
    () = msg![env;metrics layoutIfNeeded];
    let first_path: id = msg_class![env;NSIndexPath indexPathForItem:0u32 inSection:0u32];
    let first: id = msg![env;metrics cellForItemAtIndexPath:first_path];
    let expected = CGSize {
        width: 80.0,
        height: 70.0,
    };
    () = msg![env;flow setItemSize:expected];
    () = msg![env;metrics layoutIfNeeded];
    let same: id = msg![env;metrics cellForItemAtIndexPath:first_path];
    assert_eq!(same, first);
    let frame: CGRect = msg![env;same frame];
    assert_eq!(frame.size, expected);
    let insets = crate::frameworks::uikit::ui_geometry::UIEdgeInsets {
        top: 7.0,
        left: 11.0,
        bottom: 13.0,
        right: 17.0,
    };
    () = msg![env;flow setSectionInset:insets];
    () = msg![env;flow setMinimumInteritemSpacing:20.0f32];
    () = msg![env;metrics layoutIfNeeded];
    let frame: CGRect = msg![env;first frame];
    assert_eq!((frame.origin.x, frame.origin.y), (11.0, 7.0));
    let second_path: id = msg_class![env;NSIndexPath indexPathForItem:1u32 inSection:0u32];
    let attribute: id = msg![env;metrics layoutAttributesForItemAtIndexPath:second_path];
    let frame: CGRect = msg![env;attribute frame];
    assert_eq!({ frame.origin.x }, 111.0);
    () = msg![env;flow setScrollDirection:1i32];
    () = msg![env;metrics layoutIfNeeded];
    let attribute: id = msg![env;metrics layoutAttributesForItemAtIndexPath:second_path];
    let frame: CGRect = msg![env;attribute frame];
    assert_eq!({ frame.origin.y }, 97.0);
    release(env, metrics);
    release(env, flow);
    release(env, data);
    let title = ns_string::get_static_str(env, "Library");
    let tab: id = msg_class![env;UITabBarItem alloc];
    let tab: id = msg![env;tab initWithTitle:title image:nil tag:0i32];
    let actual: id = msg![env;tab _internalTitle];
    assert_eq!(actual, title);
    release(env, tab);
    eprintln!("[CI-COLLECTION-VIEW] native iOS27 registered subclasses, viewport reuse, balanced display callbacks, stable nested page during invalidation, custom FlowLayout frame/alpha/content-size overrides and tab title contracts passed");
}

fn verify_supplementary(env: &mut Environment) {
    SUP_SHOWN.store(0, SeqCst);
    SUP_ENDED.store(0, SeqCst);
    SUP_REUSED.store(0, SeqCst);
    let data: id = msg_class![env;OldNewiOSSupplementaryDataProbe new];
    let layout: id = msg_class![env;OldNewiOSSupplementaryLayoutProbe new];
    let view: id = msg_class![env;UICollectionView alloc];
    let frame = CGRect {
        origin: CGPoint::default(),
        size: CGSize {
            width: 200.0,
            height: 100.0,
        },
    };
    let view: id = msg![env;view initWithFrame:frame collectionViewLayout:layout];
    let kind = ns_string::get_static_str(env, "ci-supplementary-header");
    let reuse = ns_string::get_static_str(env, "header-reuse");
    let class = env
        .objc
        .get_known_class("OldNewiOSSupplementaryViewProbe", &mut env.mem);
    () = msg![env;view registerClass:class forSupplementaryViewOfKind:kind withReuseIdentifier:reuse];
    let cell = env
        .objc
        .get_known_class("OldNewiOSReusableCellProbe", &mut env.mem);
    let cell_reuse = ns_string::get_static_str(env, "shared-reusable");
    () = msg![env;view registerClass:cell forCellWithReuseIdentifier:cell_reuse];
    () = msg![env;view setDelegate:data];
    () = msg![env;view setDataSource:data];
    () = msg![env;view reloadData];
    () = msg![env;view layoutSubviews];
    let path: id = msg_class![env;NSIndexPath indexPathForItem:0u32 inSection:0u32];
    let first: id = msg![env;view supplementaryViewForElementKind:kind atIndexPath:path];
    assert_ne!(first, nil);
    let parent: id = msg![env;first superview];
    assert_eq!(parent, view);
    assert_eq!(SUP_SHOWN.load(SeqCst), 1);
    let paths: id = msg![env;view indexPathsForVisibleSupplementaryElementsOfKind:kind];
    let count: u32 = msg![env;paths count];
    assert_eq!(count, 1);
    () = msg![env;view setContentOffset:(CGPoint{x:0.0,y:300.0})];
    () = msg![env;view layoutSubviews];
    assert_eq!(SUP_ENDED.load(SeqCst), 1);
    () = msg![env;view setContentOffset:(CGPoint::default())];
    () = msg![env;view layoutSubviews];
    let second: id = msg![env;view supplementaryViewForElementKind:kind atIndexPath:path];
    assert_eq!(second, first);
    assert_eq!(SUP_REUSED.load(SeqCst), 1);
    assert_eq!(SUP_SHOWN.load(SeqCst), 2);
    release(env, view);
    release(env, layout);
    let flow: id = msg_class![env;UICollectionViewFlowLayout new];
    () = msg![env;flow setHeaderReferenceSize:(CGSize{width:0.0,height:24.0})];
    let view: id = msg_class![env;UICollectionView alloc];
    let view: id = msg![env;view initWithFrame:frame collectionViewLayout:flow];
    let kind = ns_string::get_static_str(env, "UICollectionElementKindSectionHeader");
    () = msg![env;view registerClass:class forSupplementaryViewOfKind:kind withReuseIdentifier:reuse];
    () = msg![env;view registerClass:cell forCellWithReuseIdentifier:cell_reuse];
    () = msg![env;view setDelegate:data];
    () = msg![env;view setDataSource:data];
    () = msg![env;view reloadData];
    () = msg![env;view layoutSubviews];
    let header: id = msg![env;view supplementaryViewForElementKind:kind atIndexPath:path];
    assert_ne!(header, nil);
    let attr: id = msg![env;flow layoutAttributesForItemAtIndexPath:path];
    let first_frame: CGRect = msg![env;attr frame];
    assert_eq!(
        { first_frame.origin.y },
        24.0,
        "FlowLayout must reserve the header's extent before its first item"
    );
    release(env, view);
    release(env, flow);
    release(env, data);
    eprintln!("[CI-COLLECTION-SUPPLEMENTARY] typed registration, real frames and hierarchy, viewport display/end callbacks, visible paths and reuse passed");
}

fn verify_autoresizing(env: &mut Environment) {
    let zero = CGRect::default();
    let size = CGSize {
        width: 320.0,
        height: 92.0,
    };
    let full = CGRect {
        origin: CGPoint::default(),
        size,
    };
    let parent: id = msg_class![env;UIView alloc];
    let parent: id = msg![env;parent initWithFrame:zero];
    let child: id = msg_class![env;UIView alloc];
    let child: id = msg![env;child initWithFrame:zero];
    () = msg![env;child setAutoresizingMask:18u32];
    () = msg![env;parent addSubview:child];
    () = msg![env;parent setFrame:full];
    let frame: CGRect = msg![env;child frame];
    assert_eq!(
        frame, full,
        "zero-sized flexible child must grow with parent"
    );
    () = msg![env;parent layoutIfNeeded];
    () = msg![env;parent setNeedsLayout];
    () = msg![env;parent layoutIfNeeded];
    let frame: CGRect = msg![env;child frame];
    assert_eq!(
        frame, full,
        "a clean layout must not reapply the size delta"
    );
    let layer: id = msg![env;parent layer];
    () = msg![env;parent setNeedsLayout];
    let dirty: bool = msg![env;layer needsLayout];
    assert!(dirty);
    () = msg![env;layer layoutIfNeeded];
    let dirty: bool = msg![env;layer needsLayout];
    assert!(!dirty, "view and layer layout flags must agree");
    () = msg![env;parent setAutoresizesSubviews:false];
    let larger = CGRect {
        origin: CGPoint::default(),
        size: CGSize {
            width: 400.0,
            height: 200.0,
        },
    };
    () = msg![env;parent setFrame:larger];
    let frame: CGRect = msg![env;child frame];
    assert_eq!(frame, full);
    release(env, child);
    release(env, parent);
    LAYER_LAYOUTS.store(0, SeqCst);
    let delegate: id = msg_class![env;OldNewiOSLayerLayoutDelegateProbe new];
    let layer: id = msg_class![env;CALayer new];
    () = msg![env;layer setDelegate:delegate];
    () = msg![env;layer setNeedsLayout];
    () = msg![env;layer setNeedsLayout];
    let dirty: bool = msg![env;layer needsLayout];
    assert!(dirty);
    () = msg![env;layer layoutIfNeeded];
    () = msg![env;layer layoutIfNeeded];
    assert_eq!(LAYER_LAYOUTS.load(SeqCst), 1);
    release(env, layer);
    release(env, delegate);
    let initial = CGRect {
        origin: CGPoint::default(),
        size: CGSize {
            width: 200.0,
            height: 100.0,
        },
    };
    let parent: id = msg_class![env;UIView alloc];
    let parent: id = msg![env;parent initWithFrame:initial];
    let child: id = msg_class![env;UIView alloc];
    let rect = CGRect {
        origin: CGPoint { x: 20.0, y: 10.0 },
        size: CGSize {
            width: 40.0,
            height: 30.0,
        },
    };
    let child: id = msg![env;child initWithFrame:rect];
    () = msg![env;child setAutoresizingMask:5u32];
    () = msg![env;parent addSubview:child];
    () = msg![env;parent setFrame:larger];
    let resized: CGRect = msg![env;child frame];
    assert_eq!(
        (resized.origin.x, resized.size.width),
        (45.0, 40.0),
        "flexible margins preserve their original proportion"
    );
    let shifted = CGRect {
        origin: CGPoint { x: 10.0, y: 30.0 },
        size: larger.size,
    };
    () = msg![env;parent setBounds:shifted];
    let same: CGRect = msg![env;child frame];
    assert_eq!(
        same, resized,
        "bounds origin changes must not resize children"
    );
    release(env, child);
    release(env, parent);
    eprintln!("[CI-AUTORESIZING] native iOS27 zero-size recovery, width/height springs, proportional margins, disabled resizing, repeated layout and bounds-origin isolation passed");
}
