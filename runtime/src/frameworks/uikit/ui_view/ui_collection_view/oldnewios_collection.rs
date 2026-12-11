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
    paths: HashMap<id, Key>,
    dirty: bool,
    busy: bool,
    bounds: CGRect,
}
impl Default for State {
    fn default() -> Self {
        Self {
            registered: Default::default(),
            pool: Default::default(),
            frames: Default::default(),
            paths: Default::default(),
            dirty: true,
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
pub(super) fn dequeue(env: &mut Environment, view: id, identifier: id) -> id {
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
        .frames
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
        .frames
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
    if busy || (!dirty && previous == bounds) {
        return;
    }
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .busy = true;
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .dirty = false;
    if layout != nil {
        () = msg![env;layout prepareLayout];
    }
    clear_cells(env, view, true);
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .paths
        .clear();
    let flow_class = env
        .objc
        .get_known_class("UICollectionViewFlowLayout", &mut env.mem);
    let flow = layout == nil || {
        let isa = ObjC::read_isa(layout, &env.mem);
        env.objc.class_is_subclass_of(isa, flow_class)
    };
    let (frames, content) = if source == nil {
        (BTreeMap::new(), CGSize::default())
    } else if flow {
        flow_frames(env, view, layout, bounds, delegate)
    } else {
        let attrs: id = msg![env;layout layoutAttributesForElementsInRect:bounds];
        let count: NSUInteger = msg![env;attrs count];
        let mut frames = BTreeMap::new();
        for i in 0..count {
            let attr: id = msg![env;attrs objectAtIndex:i];
            let category: NSInteger = msg![env;attr representedElementCategory];
            if category != 0 {
                continue;
            }
            let p: id = msg![env;attr indexPath];
            let frame: CGRect = msg![env;attr frame];
            frames.insert(key(env, p), frame);
        }
        let size: CGSize = msg![env;layout collectionViewContentSize];
        (frames, size)
    };
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .collection
        .frames = frames.clone();
    for (k, frame) in frames {
        if !intersects(frame, bounds) {
            continue;
        }
        let index_path = path(env, k);
        let cell: id = msg![env;source collectionView:view cellForItemAtIndexPath:index_path];
        assert_ne!(
            cell, nil,
            "collection data source returned nil for a visible item"
        );
        retain(env, cell);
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
        () = msg![env;cell setFrame:frame];
        () = msg![env;view addSubview:cell];
        let attr = attributes(env, view, index_path);
        () = msg![env;cell applyLayoutAttributes:attr];
        {
            let host = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
            host.cells.push(cell);
            host.collection.paths.insert(cell, k);
        }
        if supports(
            env,
            delegate,
            "collectionView:willDisplayCell:forItemAtIndexPath:",
        ) {
            () = msg![env;delegate collectionView:view willDisplayCell:cell forItemAtIndexPath:index_path];
        }
    }
    () = msg![env;view setContentSize:content];
    let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
    h.collection.bounds = bounds;
    h.collection.busy = false;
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

#[derive(Default, Clone, Copy)]
struct Attributes {
    path: id,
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
- (id)indexPath {env.objc.borrow::<Attributes>(this).path}
- (NSInteger)representedElementCategory {0}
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
    let value=*env.objc.borrow::<Attributes>(this);retain(env,value.path);
    let class:id=msg![env;this class];let copy:id=msg![env;class new];
    *env.objc.borrow_mut::<Attributes>(copy)=value;copy
}
- (())dealloc {let path=env.objc.borrow::<Attributes>(this).path;release(env,path);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
