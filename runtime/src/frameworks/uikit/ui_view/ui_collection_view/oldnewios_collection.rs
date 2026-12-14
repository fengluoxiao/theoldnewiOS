/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Collection registration, reusable cells and viewport-driven layout.
use super::*;
use crate::{
    frameworks::foundation::ns_string,
    objc::{autorelease, ObjC},
    Environment,
};
use std::collections::{BTreeMap, HashMap};
type Key = (NSInteger, NSInteger);
enum Registration {
    Class(id),
    Nib(id),
}
pub(super) struct State {
    registered: HashMap<String, Registration>,
    pool: HashMap<String, Vec<id>>,
    frames: BTreeMap<Key, CGRect>,
    base_frames: BTreeMap<Key, CGRect>,
    base_content: CGSize,
    size_adjustment: CGSize,
    paths: HashMap<id, Key>,
    dirty: bool,
    reload: bool,
    busy: bool,
    bounds: CGRect,
}
impl Default for State {
    fn default() -> Self {
        Self {
            registered: Default::default(),
            pool: Default::default(),
            frames: Default::default(),
            base_frames: Default::default(),
            base_content: Default::default(),
            size_adjustment: Default::default(),
            paths: Default::default(),
            dirty: true,
            reload: true,
            busy: false,
            bounds: CGRect::default(),
        }
    }
}
fn supports(env: &Environment, object: id, name: &str) -> bool {
    object != nil && env.objc.object_has_method_named(&env.mem, object, name)
}
pub(super) fn invalidate(env: &mut Environment, view: id) {
    if view == nil {
        return;
    }
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .dirty = true;
    () = msg![env;view setNeedsLayout];
}
pub(super) fn reload(env: &mut Environment, view: id) {
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .reload = true;
    invalidate(env, view);
}
pub(super) fn adjust_size(env: &mut Environment, view: id, delta: CGSize) {
    let value = &mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).collection.size_adjustment;
    value.width += delta.width;
    value.height += delta.height;
}
pub(super) fn base_content(env: &Environment, view: id) -> CGSize {
    env.objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .base_content
}
pub(super) fn attach(env: &mut Environment, view: id, layout: id) {
    if layout != nil {
        env.objc
            .borrow_mut::<UICollectionViewLayoutHostObject>(layout)
            .collection_view = view;
    }
    () = msg![env;view setClipsToBounds:true];
    invalidate(env, view);
}
pub(super) fn set_layout(env: &mut Environment, view: id, layout: id) {
    let old = env.objc.borrow::<UICollectionViewHostObject>(view).layout;
    if old == layout {
        return;
    }
    retain(env, layout);
    if old != nil
        && env
            .objc
            .borrow::<UICollectionViewLayoutHostObject>(old)
            .collection_view
            == view
    {
        env.objc
            .borrow_mut::<UICollectionViewLayoutHostObject>(old)
            .collection_view = nil;
    }
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .layout = layout;
    release(env, old);
    attach(env, view, layout);
}
pub(super) fn register(env: &mut Environment, view: id, identifier: id, value: id, nib: bool) {
    let key = ns_string::to_rust_string(env, identifier).into_owned();
    let next = if value == nil {
        None
    } else if nib {
        Some(Registration::Nib(retain(env, value)))
    } else {
        Some(Registration::Class(value))
    };
    let old = env
        .objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .registered
        .remove(&key);
    if let Some(Registration::Nib(old)) = old {
        release(env, old);
    }
    if let Some(next) = next {
        env.objc
            .borrow_mut::<UICollectionViewHostObject>(view)
            .collection
            .registered
            .insert(key, next);
    }
}
fn prepare_frame(env: &mut Environment, view: id, cell: id, index_path: id) {
    let k = key(env, index_path);
    let frame = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .frames
        .get(&k)
        .copied();
    if let Some(frame) = frame {
        () = msg![env;cell setFrame:frame];
    }
}
pub(super) fn dequeue(env: &mut Environment, view: id, identifier: id, index_path: id) -> id {
    let key = ns_string::to_rust_string(env, identifier).into_owned();
    if let Some(cell) = env
        .objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .pool
        .get_mut(&key)
        .and_then(Vec::pop)
    {
        () = msg![env;cell prepareForReuse];
        prepare_frame(env, view, cell, index_path);
        return autorelease(env, cell);
    }
    let registration = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .registered
        .get(&key)
        .map(|r| match r {
            Registration::Class(c) => (*c, false),
            Registration::Nib(n) => (*n, true),
        });
    let Some((provider, nib)) = registration else {
        return nil;
    };
    let cell: id = if nib {
        let objects: id = msg![env;provider instantiateWithOwner:nil options:nil];
        let cell: id = msg![env;objects firstObject];
        retain(env, cell)
    } else {
        let cell: id = msg![env;provider alloc];
        msg![env;cell initWithFrame:(CGRect::default())]
    };
    if cell == nil {
        return nil;
    }
    let class = env
        .objc
        .get_known_class("UICollectionViewCell", &mut env.mem);
    let valid: bool = msg![env;cell isKindOfClass:class];
    assert!(
        valid,
        "registered collection cell must inherit UICollectionViewCell"
    );
    let copy: id = msg![env;identifier copy];
    let old = std::mem::replace(
        &mut env
            .objc
            .borrow_mut::<UICollectionViewCellHostObject>(cell)
            .reuse_identifier,
        copy,
    );
    release(env, old);
    prepare_frame(env, view, cell, index_path);
    autorelease(env, cell)
}
pub(super) fn recycle(env: &mut Environment, view: id, cell: id) {
    let identifier = env
        .objc
        .borrow::<UICollectionViewCellHostObject>(cell)
        .reuse_identifier;
    let pool_count: usize = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .pool
        .values()
        .map(Vec::len)
        .sum();
    if identifier != nil && pool_count < 128 {
        let key = ns_string::to_rust_string(env, identifier).into_owned();
        env.objc
            .borrow_mut::<UICollectionViewHostObject>(view)
            .collection
            .pool
            .entry(key)
            .or_default()
            .push(cell);
    } else {
        release(env, cell);
    }
}
pub(super) fn cleanup(env: &mut Environment, view: id) {
    super::oldnewios_updates::cancel(env, view);
    let state = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UICollectionViewHostObject>(view)
            .collection,
    );
    for registration in state.registered.into_values() {
        if let Registration::Nib(n) = registration {
            release(env, n);
        }
    }
    for cell in state.pool.into_values().flatten() {
        release(env, cell);
    }
    let layout = env.objc.borrow::<UICollectionViewHostObject>(view).layout;
    if layout != nil
        && env
            .objc
            .borrow::<UICollectionViewLayoutHostObject>(layout)
            .collection_view
            == view
    {
        env.objc
            .borrow_mut::<UICollectionViewLayoutHostObject>(layout)
            .collection_view = nil;
    }
}
fn key(env: &mut Environment, path: id) -> Key {
    let section: NSUInteger = msg![env;path section];
    let item: NSUInteger = msg![env;path item];
    (section as NSInteger, item as NSInteger)
}
fn path(env: &mut Environment, (section, item): Key) -> id {
    msg_class![env;NSIndexPath indexPathForItem:(item as NSUInteger) inSection:(section as NSUInteger)]
}
fn intersects(a: CGRect, b: CGRect) -> bool {
    a.size.width > 0.0
        && a.size.height > 0.0
        && a.origin.x < b.origin.x + b.size.width
        && a.origin.y < b.origin.y + b.size.height
        && a.origin.x + a.size.width > b.origin.x
        && a.origin.y + a.size.height > b.origin.y
}
pub(super) fn cell(env: &mut Environment, view: id, index_path: id) -> id {
    let wanted = key(env, index_path);
    env.objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .paths
        .iter()
        .find_map(|(&cell, &k)| if k == wanted { Some(cell) } else { None })
        .unwrap_or(nil)
}
pub(super) fn visible_paths(env: &mut Environment, view: id) -> id {
    let keys: Vec<_> = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .paths
        .values()
        .copied()
        .collect();
    let array: id = msg_class![env;NSMutableArray array];
    for k in keys {
        let p = path(env, k);
        () = msg![env;array addObject:p];
    }
    array
}
pub(super) fn attributes(env: &mut Environment, view: id, index_path: id) -> id {
    let k = key(env, index_path);
    let frame = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .base_frames
        .get(&k)
        .copied();
    let Some(frame) = frame else {
        return nil;
    };
    let result: id = msg_class![env;UICollectionViewLayoutAttributes layoutAttributesForCellWithIndexPath:index_path];
    () = msg![env;result setFrame:frame];
    result
}
pub(super) fn attributes_in_rect(env: &mut Environment, view: id, rect: CGRect) -> id {
    let keys: Vec<_> = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .base_frames
        .iter()
        .filter_map(|(&k, &frame)| {
            if intersects(frame, rect) {
                Some(k)
            } else {
                None
            }
        })
        .collect();
    let array: id = msg_class![env;NSMutableArray array];
    for k in keys {
        let p = path(env, k);
        let value = attributes(env, view, p);
        () = msg![env;array addObject:value];
    }
    super::oldnewios_supplementary::append_flow_attributes(env,view,rect,array);
    array
}
fn flow_frames(
    env: &mut Environment,
    view: id,
    layout: id,
    bounds: CGRect,
    delegate: id,
) -> (BTreeMap<Key, CGRect>, CGSize) {
    let horizontal = if layout != nil {
        let direction: NSInteger = msg![env;layout scrollDirection];
        direction == 1
    } else {
        false
    };
    let item_size: CGSize = if layout != nil {
        msg![env;layout itemSize]
    } else {
        CGSize {
            width: 50.0,
            height: 50.0,
        }
    };
    let spacing: CGFloat = if layout != nil {
        msg![env;layout minimumInteritemSpacing]
    } else {
        10.0
    };
    let line_spacing: CGFloat = if layout != nil {
        msg![env;layout minimumLineSpacing]
    } else {
        10.0
    };
    let sections: NSInteger = msg![env;view numberOfSections];
    let mut frames = BTreeMap::new();
    let mut major = 0.0f32;
    let mut max_cross = 0.0f32;
    for section in 0..sections {
        major+=super::oldnewios_supplementary::flow_element(env,view,layout,delegate,section,true,horizontal,major,bounds);
        let insets: crate::frameworks::uikit::ui_geometry::UIEdgeInsets = if layout != nil {
            msg![env;layout sectionInset]
        } else {
            Default::default()
        };
        let (leading, trailing, cross_start, cross_end) = if horizontal {
            (insets.left, insets.right, insets.top, insets.bottom)
        } else {
            (insets.top, insets.bottom, insets.left, insets.right)
        };
        major += leading;
        let mut cross = cross_start;
        let mut line_extent = 0.0f32;
        let cross_limit = if horizontal {
            bounds.size.height
        } else {
            bounds.size.width
        };
        let count: NSInteger = msg![env;view numberOfItemsInSection:section];
        for item in 0..count {
            let index_path = path(env, (section, item));
            let size: CGSize = if supports(
                env,
                delegate,
                "collectionView:layout:sizeForItemAtIndexPath:",
            ) {
                msg![env;delegate collectionView:view layout:layout sizeForItemAtIndexPath:index_path]
            } else {
                item_size
            };
            assert!(
                size.width.is_finite()
                    && size.height.is_finite()
                    && size.width >= 0.0
                    && size.height >= 0.0,
                "invalid collection item size"
            );
            let (cross_size, major_size) = if horizontal {
                (size.height, size.width)
            } else {
                (size.width, size.height)
            };
            if cross > cross_start && cross + cross_size > cross_limit - cross_end {
                major += line_extent + line_spacing;
                cross = cross_start;
                line_extent = 0.0;
            }
            let origin = if horizontal {
                CGPoint { x: major, y: cross }
            } else {
                CGPoint { x: cross, y: major }
            };
            frames.insert((section, item), CGRect { origin, size });
            cross += cross_size + spacing;
            line_extent = line_extent.max(major_size);
            max_cross = max_cross.max(cross - spacing + cross_end);
        }
        major += line_extent + trailing;
        major+=super::oldnewios_supplementary::flow_element(env,view,layout,delegate,section,false,horizontal,major,bounds);
    }
    let content = if horizontal {
        CGSize {
            width: major,
            height: bounds.size.height.max(max_cross),
        }
    } else {
        CGSize {
            width: bounds.size.width.max(max_cross),
            height: major,
        }
    };
    (frames, content)
}
pub(super) fn layout(env: &mut Environment, view: id) {
    if super::oldnewios_updates::active(env, view) {
        return;
    }
    let bounds: CGRect = msg![env;view bounds];
    let (dirty, busy, previous, source, delegate, layout) = {
        let h = env.objc.borrow::<UICollectionViewHostObject>(view);
        (
            h.collection.dirty,
            h.collection.busy,
            h.collection.bounds,
            h.data_source,
            h.collection_delegate,
            h.layout,
        )
    };
    if busy {
        return;
    }
    if !dirty && previous == bounds {
        super::oldnewios_updates::complete_if_ready(env, view);
        return;
    }
    let reload = {
        let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
        h.collection.busy = true;
        h.collection.dirty = false;
        std::mem::take(&mut h.collection.reload)
    };
    // Application callbacks may change the data source or layout. Keep this
    // transaction's snapshot alive; reentrant invalidations run on the next pass.
    for object in [source, delegate, layout] {
        retain(env, object);
    }
    let flow_class = env
        .objc
        .get_known_class("UICollectionViewFlowLayout", &mut env.mem);
    let flow = layout == nil || {
        let isa = ObjC::read_isa(layout, &env.mem);
        env.objc.class_is_subclass_of(isa, flow_class)
    };
    super::oldnewios_supplementary::clear_flow(env,view);
    let (base_frames, base_content) = if source == nil || !flow {
        (BTreeMap::new(), CGSize::default())
    } else {
        flow_frames(env, view, layout, bounds, delegate)
    };
    {
        let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
        h.collection.base_frames = base_frames;
        h.collection.base_content = base_content;
    }
    if layout != nil {
        () = msg![env;layout prepareLayout];
    }
    // Query the actual layout, including subclasses of FlowLayout. Their
    // overrides may move/resize/hide attributes returned by super.
    let attrs: id = if source == nil {
        nil
    } else if layout == nil {
        attributes_in_rect(env, view, bounds)
    } else {
        msg![env;layout layoutAttributesForElementsInRect:bounds]
    };
    let count: NSUInteger = msg![env;attrs count];
    let mut visible = BTreeMap::new();
    let mut frames = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .base_frames
        .clone();
    for i in 0..count {
        let attr: id = msg![env;attrs objectAtIndex:i];
        let category: NSInteger = msg![env;attr representedElementCategory];
        if category != 0 {
            continue;
        }
        let p: id = msg![env;attr indexPath];
        let frame: CGRect = msg![env;attr frame];
        let k = key(env, p);
        frames.insert(k, frame);
        if intersects(frame, bounds) {
            retain(env, attr);
            if let Some(old) = visible.insert(k, attr) {
                release(env, old);
            }
        }
    }
    super::oldnewios_supplementary::layout(env,view,attrs,reload);
    let mut content: CGSize = if layout == nil {
        base_content
    } else {
        msg![env;layout collectionViewContentSize]
    };
    let adjustment = std::mem::take(&mut env.objc.borrow_mut::<UICollectionViewHostObject>(view).collection.size_adjustment);
    content.width = (content.width + adjustment.width).max(0.0);
    content.height = (content.height + adjustment.height).max(0.0);
    let (old_cells, mut old_paths) = {
        let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
        h.collection.frames = frames;
        (
            std::mem::take(&mut h.cells),
            std::mem::take(&mut h.collection.paths),
        )
    };
    let mut retained = HashMap::new();
    for cell in old_cells {
        let k = old_paths
            .remove(&cell)
            .expect("visible cell has an index path");
        if !reload && visible.contains_key(&k) {
            retained.insert(k, cell);
        } else {
            () = msg![env;cell removeFromSuperview];
            if supports(
                env,
                delegate,
                "collectionView:didEndDisplayingCell:forItemAtIndexPath:",
            ) {
                let p = path(env, k);
                () = msg![env;delegate collectionView:view didEndDisplayingCell:cell forItemAtIndexPath:p];
            }
            // Transfer the visible-list ownership to the pool, not a second retain.
            recycle(env, view, cell);
        }
    }
    for (k, attr) in visible {
        let index_path = path(env, k);
        let old = retained.remove(&k);
        let appearing = old.is_none();
        let cell: id = if let Some(cell) = old {
            cell
        } else {
            let cell: id = msg![env;source collectionView:view cellForItemAtIndexPath:index_path];
            retain(env, cell)
        };
        assert_ne!(
            cell, nil,
            "collection data source returned nil for a visible item"
        );
        // A data source may retain and return its old cell directly. It must
        // leave the reuse pool before becoming visible again.
        let mut removed = 0;
        for pool in env
            .objc
            .borrow_mut::<UICollectionViewHostObject>(view)
            .collection
            .pool
            .values_mut()
        {
            let before = pool.len();
            pool.retain(|candidate| *candidate != cell);
            removed += before - pool.len();
        }
        for _ in 0..removed {
            release(env, cell);
        }
        if appearing {
            () = msg![env;view addSubview:cell];
        }
        () = msg![env;cell applyLayoutAttributes:attr];
        let selected:id=msg![env;view indexPathsForSelectedItems];
        let selected:bool=msg![env;selected containsObject:index_path];()=msg![env;cell setSelected:selected];
        release(env, attr);
        {
            let host = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
            host.cells.push(cell);
            host.collection.paths.insert(cell, k);
        }
        if appearing
            && supports(
                env,
                delegate,
                "collectionView:willDisplayCell:forItemAtIndexPath:",
            )
        {
            () = msg![env;delegate collectionView:view willDisplayCell:cell forItemAtIndexPath:index_path];
        }
    }
    () = msg![env;view setContentSize:content];
    let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
    h.collection.bounds = bounds;
    h.collection.busy = false;
    for object in [source, delegate, layout] {
        release(env, object);
    }
    super::oldnewios_updates::complete_if_ready(env, view);
}

pub(super) fn settled(env: &Environment, view: id) -> bool {
    let state = &env.objc.borrow::<UICollectionViewHostObject>(view).collection;
    !state.busy && !state.dirty
}
pub(super) fn scroll(
    env: &mut Environment,
    view: id,
    index_path: id,
    position: NSInteger,
    animated: bool,
) {
    layout(env, view);
    let k = key(env, index_path);
    let frame = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .collection
        .frames
        .get(&k)
        .copied();
    let Some(frame) = frame else {
        return;
    };
    let bounds: CGRect = msg![env;view bounds];
    let mut offset = bounds.origin;
    if position & 7 != 0 {
        offset.y = if position & 2 != 0 {
            frame.origin.y + (frame.size.height - bounds.size.height) / 2.0
        } else if position & 4 != 0 {
            frame.origin.y + frame.size.height - bounds.size.height
        } else {
            frame.origin.y
        };
    }
    if position & 56 != 0 {
        offset.x = if position & 16 != 0 {
            frame.origin.x + (frame.size.width - bounds.size.width) / 2.0
        } else if position & 32 != 0 {
            frame.origin.x + frame.size.width - bounds.size.width
        } else {
            frame.origin.x
        };
    }
    () = msg![env;view setContentOffset:offset animated:animated];
    layout(env, view);
}
pub(super) fn path_at(env:&mut Environment,view:id,point:CGPoint)->id {
    layout(env,view);let frames=env.objc.borrow::<UICollectionViewHostObject>(view).collection.frames.clone();
    for(key,frame)in frames {
        if point.x>=frame.origin.x&&point.y>=frame.origin.y&&point.x<frame.origin.x+frame.size.width&&point.y<frame.origin.y+frame.size.height{return path(env,key);}
    }nil
}

#[derive(Default, Clone, Copy)]
struct Attributes {
    path: id,
    kind: id,
    category: NSInteger,
    frame: CGRect,
    alpha: CGFloat,
    hidden: bool,
    z: NSInteger,
}
impl HostObject for Attributes {}
pub const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation UICollectionViewLayoutAttributes: NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::new(Attributes{alpha:1.0,..Default::default()}),&mut env.mem)}
+ (id)layoutAttributesForCellWithIndexPath:(id)path {
    let result:id=msg![env;this new];retain(env,path);env.objc.borrow_mut::<Attributes>(result).path=path;autorelease(env,result)
}
+ (id)layoutAttributesForSupplementaryViewOfKind:(id)kind withIndexPath:(id)path {
    let result:id=msg![env;this layoutAttributesForCellWithIndexPath:path];let kind:id=msg![env;kind copy];
    let h=env.objc.borrow_mut::<Attributes>(result);h.kind=kind;h.category=1;result
}
+ (id)layoutAttributesForDecorationViewOfKind:(id)kind withIndexPath:(id)path {
    let result:id=msg![env;this layoutAttributesForSupplementaryViewOfKind:kind withIndexPath:path];env.objc.borrow_mut::<Attributes>(result).category=2;result
}
- (id)indexPath {env.objc.borrow::<Attributes>(this).path}
- (id)representedElementKind {env.objc.borrow::<Attributes>(this).kind}
- (NSInteger)representedElementCategory {env.objc.borrow::<Attributes>(this).category}
- (CGRect)frame {env.objc.borrow::<Attributes>(this).frame}
- (())setFrame:(CGRect)frame {env.objc.borrow_mut::<Attributes>(this).frame=frame;}
- (CGSize)size {env.objc.borrow::<Attributes>(this).frame.size}
- (())setSize:(CGSize)size {let h=env.objc.borrow_mut::<Attributes>(this);let c=CGPoint{x:h.frame.origin.x+h.frame.size.width/2.0,y:h.frame.origin.y+h.frame.size.height/2.0};h.frame=CGRect{origin:CGPoint{x:c.x-size.width/2.0,y:c.y-size.height/2.0},size};}
- (CGPoint)center {let f=env.objc.borrow::<Attributes>(this).frame;CGPoint{x:f.origin.x+f.size.width/2.0,y:f.origin.y+f.size.height/2.0}}
- (())setCenter:(CGPoint)center {let h=env.objc.borrow_mut::<Attributes>(this);h.frame.origin=CGPoint{x:center.x-h.frame.size.width/2.0,y:center.y-h.frame.size.height/2.0};}
- (CGFloat)alpha {env.objc.borrow::<Attributes>(this).alpha}
- (())setAlpha:(CGFloat)value {env.objc.borrow_mut::<Attributes>(this).alpha=value;}
- (bool)isHidden {env.objc.borrow::<Attributes>(this).hidden}
- (())setHidden:(bool)value {env.objc.borrow_mut::<Attributes>(this).hidden=value;}
- (NSInteger)zIndex {env.objc.borrow::<Attributes>(this).z}
- (())setZIndex:(NSInteger)value {env.objc.borrow_mut::<Attributes>(this).z=value;}
- (id)copyWithZone:(NSZonePtr)_zone {
    let value=*env.objc.borrow::<Attributes>(this);retain(env,value.path);retain(env,value.kind);
    let class:id=msg![env;this class];let copy:id=msg![env;class new];
    *env.objc.borrow_mut::<Attributes>(copy)=value;copy
}
- (())dealloc {let h=env.objc.borrow::<Attributes>(this);let(path,kind)=(h.path,h.kind);release(env,path);release(env,kind);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
