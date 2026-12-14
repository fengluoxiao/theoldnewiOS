/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! UICollectionView supplementary elements have their own typed reuse/visibility lifecycle.
use super::*;
use crate::{frameworks::foundation::ns_string, objc::autorelease, Environment};
use std::collections::{BTreeMap, HashMap};
type Key = (String, NSInteger, NSInteger);
enum Registration {
    Class(id),
    Nib(id),
}
#[derive(Default)]
pub(super) struct State {
    registered: HashMap<(String, String), Registration>,
    pool: HashMap<(String, String), Vec<id>>,
    visible: BTreeMap<Key, id>,
    frames: BTreeMap<Key, CGRect>,
    flow_frames: BTreeMap<Key, CGRect>,
}
pub(super) fn clear_flow(env: &mut Environment, view: id) {
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary
        .flow_frames
        .clear();
}
pub(super) fn flow_element(
    env: &mut Environment,
    view: id,
    layout: id,
    delegate: id,
    section: NSInteger,
    header: bool,
    horizontal: bool,
    major: f32,
    bounds: CGRect,
) -> f32 {
    let selector = if header {
        "collectionView:layout:referenceSizeForHeaderInSection:"
    } else {
        "collectionView:layout:referenceSizeForFooterInSection:"
    };
    let size: CGSize = if delegate != nil
        && env
            .objc
            .object_has_method_named(&env.mem, delegate, selector)
    {
        if header {
            msg![env;delegate collectionView:view layout:layout referenceSizeForHeaderInSection:section]
        } else {
            msg![env;delegate collectionView:view layout:layout referenceSizeForFooterInSection:section]
        }
    } else if layout == nil {
        CGSize::default()
    } else if header {
        msg![env;layout headerReferenceSize]
    } else {
        msg![env;layout footerReferenceSize]
    };
    let extent = if horizontal { size.width } else { size.height };
    if !extent.is_finite() || extent <= 0.0 {
        return 0.0;
    }
    let kind = if header {
        "UICollectionElementKindSectionHeader"
    } else {
        "UICollectionElementKindSectionFooter"
    };
    let frame = if horizontal {
        CGRect {
            origin: CGPoint { x: major, y: 0.0 },
            size: CGSize {
                width: extent,
                height: bounds.size.height,
            },
        }
    } else {
        CGRect {
            origin: CGPoint { x: 0.0, y: major },
            size: CGSize {
                width: bounds.size.width,
                height: extent,
            },
        }
    };
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary
        .flow_frames
        .insert((kind.to_owned(), section, 0), frame);
    extent
}
pub(super) fn flow_attribute(env: &mut Environment, view: id, kind: id, path: id) -> id {
    let k = key(env, kind, path);
    let frame = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .supplementary
        .flow_frames
        .get(&k)
        .copied();
    let Some(frame) = frame else {
        return nil;
    };
    let attr: id = msg_class![env;UICollectionViewLayoutAttributes layoutAttributesForSupplementaryViewOfKind:kind withIndexPath:path];
    () = msg![env;attr setFrame:frame];
    attr
}
pub(super) fn append_flow_attributes(env: &mut Environment, view: id, rect: CGRect, array: id) {
    let values = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .supplementary
        .flow_frames
        .clone();
    for (k, frame) in values {
        if frame.origin.x < rect.origin.x + rect.size.width
            && frame.origin.x + frame.size.width > rect.origin.x
            && frame.origin.y < rect.origin.y + rect.size.height
            && frame.origin.y + frame.size.height > rect.origin.y
        {
            let kind = ns_string::from_rust_string(env, k.0.clone());
            let path = index_path(env, &k);
            let attr = flow_attribute(env, view, kind, path);
            () = msg![env;array addObject:attr];
            release(env, kind);
        }
    }
}
fn string(env: &mut Environment, value: id) -> String {
    ns_string::to_rust_string(env, value).into_owned()
}
fn key(env: &mut Environment, kind: id, path: id) -> Key {
    let section: NSUInteger = msg![env;path section];
    let item: NSUInteger = msg![env;path item];
    (string(env, kind), section as NSInteger, item as NSInteger)
}
fn index_path(env: &mut Environment, key: &Key) -> id {
    msg_class![env;NSIndexPath indexPathForItem:(key.2 as NSUInteger) inSection:(key.1 as NSUInteger)]
}
pub(super) fn register(
    env: &mut Environment,
    view: id,
    kind: id,
    identifier: id,
    provider: id,
    nib: bool,
) {
    assert!(
        kind != nil && identifier != nil,
        "supplementary kind and reuse identifier are required"
    );
    let key = (string(env, kind), string(env, identifier));
    let next = if provider == nil {
        None
    } else if nib {
        Some(Registration::Nib(retain(env, provider)))
    } else {
        Some(Registration::Class(provider))
    };
    let state = &mut env
        .objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary;
    let old = state.registered.remove(&key);
    let pool = state.pool.remove(&key).unwrap_or_default();
    if let Some(next) = next {
        state.registered.insert(key, next);
    }
    if let Some(Registration::Nib(old)) = old {
        release(env, old);
    }
    for item in pool {
        release(env, item);
    }
}
pub(super) fn dequeue(env: &mut Environment, view: id, kind: id, identifier: id, path: id) -> id {
    let k = key(env, kind, path);
    let reuse = (k.0.clone(), string(env, identifier));
    let pooled = env
        .objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary
        .pool
        .get_mut(&reuse)
        .and_then(Vec::pop);
    let result = if let Some(value) = pooled {
        () = msg![env;value prepareForReuse];
        value
    } else {
        let provider = env
            .objc
            .borrow::<UICollectionViewHostObject>(view)
            .supplementary
            .registered
            .get(&reuse)
            .map(|v| match v {
                Registration::Class(c) => (*c, false),
                Registration::Nib(n) => (*n, true),
            });
        let Some((provider, nib)) = provider else {
            return nil;
        };
        let value: id = if nib {
            let objects: id = msg![env;provider instantiateWithOwner:nil options:nil];
            let object: id = msg![env;objects firstObject];
            retain(env, object)
        } else {
            let value: id = msg![env;provider alloc];
            msg![env;value initWithFrame:(CGRect::default())]
        };
        if value == nil {
            return nil;
        }
        let class = env
            .objc
            .get_known_class("UICollectionReusableView", &mut env.mem);
        let valid: bool = msg![env;value isKindOfClass:class];
        assert!(
            valid,
            "supplementary views must inherit UICollectionReusableView"
        );
        let copied: id = msg![env;identifier copy];
        let cell_class = env
            .objc
            .get_known_class("UICollectionViewCell", &mut env.mem);
        let cell: bool = msg![env;value isKindOfClass:cell_class];
        let old = if cell {
            std::mem::replace(
                &mut env
                    .objc
                    .borrow_mut::<UICollectionViewCellHostObject>(value)
                    .reuse_identifier,
                copied,
            )
        } else {
            std::mem::replace(
                &mut env
                    .objc
                    .borrow_mut::<UICollectionReusableViewHostObject>(value)
                    .reuse_identifier,
                copied,
            )
        };
        release(env, old);
        value
    };
    let frame = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .supplementary
        .frames
        .get(&k)
        .copied();
    if let Some(frame) = frame {
        () = msg![env;result setFrame:frame];
    }
    autorelease(env, result)
}
fn callback(env: &mut Environment, view: id, delegate: id, item: id, k: &Key, will: bool) {
    let selector = if will {
        "collectionView:willDisplaySupplementaryView:forElementKind:atIndexPath:"
    } else {
        "collectionView:didEndDisplayingSupplementaryView:forElementOfKind:atIndexPath:"
    };
    if delegate == nil
        || !env
            .objc
            .object_has_method_named(&env.mem, delegate, selector)
    {
        return;
    }
    let kind = ns_string::from_rust_string(env, k.0.clone());
    let path = index_path(env, k);
    if will {
        () = msg![env;delegate collectionView:view willDisplaySupplementaryView:item forElementKind:kind atIndexPath:path];
    } else {
        () = msg![env;delegate collectionView:view didEndDisplayingSupplementaryView:item forElementOfKind:kind atIndexPath:path];
    }
    release(env, kind);
}
fn recycle(env: &mut Environment, view: id, k: &Key, item: id) {
    () = msg![env;item removeFromSuperview];
    let identifier: id = msg![env;item reuseIdentifier];
    if identifier == nil {
        release(env, item);
        return;
    }
    let reuse = (k.0.clone(), string(env, identifier));
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary
        .pool
        .entry(reuse)
        .or_default()
        .push(item);
}
pub(super) fn layout(env: &mut Environment, view: id, attributes: id, reload: bool) {
    let bounds: CGRect = msg![env;view bounds];
    let count: NSUInteger = msg![env;attributes count];
    let mut desired = BTreeMap::new();
    let mut frames = BTreeMap::new();
    for i in 0..count {
        let attr: id = msg![env;attributes objectAtIndex:i];
        let category: NSInteger = msg![env;attr representedElementCategory];
        if category != 1 {
            continue;
        }
        let kind: id = msg![env;attr representedElementKind];
        let path: id = msg![env;attr indexPath];
        if kind == nil || path == nil {
            continue;
        }
        let k = key(env, kind, path);
        let frame: CGRect = msg![env;attr frame];
        frames.insert(k.clone(), frame);
        if frame.size.width > 0.0
            && frame.size.height > 0.0
            && frame.origin.x < bounds.origin.x + bounds.size.width
            && frame.origin.x + frame.size.width > bounds.origin.x
            && frame.origin.y < bounds.origin.y + bounds.size.height
            && frame.origin.y + frame.size.height > bounds.origin.y
        {
            retain(env, attr);
            if let Some(old) = desired.insert(k, attr) {
                release(env, old);
            }
        }
    }
    let h = env.objc.borrow_mut::<UICollectionViewHostObject>(view);
    let (source, delegate) = (h.data_source, h.collection_delegate);
    h.supplementary.frames = frames;
    let mut previous = std::mem::take(&mut h.supplementary.visible);
    retain(env, source);
    retain(env, delegate);
    let mut visible = BTreeMap::new();
    for (k, attr) in desired {
        let old = previous.remove(&k);
        let current = if reload {
            if let Some(old) = old {
                callback(env, view, delegate, old, &k, false);
                recycle(env, view, &k, old);
            }
            None
        } else {
            old
        };
        let appearing = current.is_none();
        let item = if let Some(item) = current {
            item
        } else if source != nil
            && env.objc.object_has_method_named(
                &env.mem,
                source,
                "collectionView:viewForSupplementaryElementOfKind:atIndexPath:",
            )
        {
            let kind = ns_string::from_rust_string(env, k.0.clone());
            let path = index_path(env, &k);
            let item: id = msg![env;source collectionView:view viewForSupplementaryElementOfKind:kind atIndexPath:path];
            release(env, kind);
            retain(env, item)
        } else {
            nil
        };
        if item != nil {
            // A source may return an old view without dequeuing it.
            let mut removed = 0;
            for pool in env
                .objc
                .borrow_mut::<UICollectionViewHostObject>(view)
                .supplementary
                .pool
                .values_mut()
            {
                let n = pool.len();
                pool.retain(|v| *v != item);
                removed += n - pool.len();
            }
            for _ in 0..removed {
                release(env, item);
            }
            if appearing {
                () = msg![env;view addSubview:item];
            }
            () = msg![env;item applyLayoutAttributes:attr];
            visible.insert(k.clone(), item);
            if appearing {
                callback(env, view, delegate, item, &k, true);
            }
        }
        release(env, attr);
    }
    for (k, item) in previous {
        callback(env, view, delegate, item, &k, false);
        recycle(env, view, &k, item);
    }
    env.objc
        .borrow_mut::<UICollectionViewHostObject>(view)
        .supplementary
        .visible = visible;
    release(env, source);
    release(env, delegate);
}
pub(super) fn lookup(env: &mut Environment, view: id, kind: id, path: id) -> id {
    let k = key(env, kind, path);
    env.objc
        .borrow::<UICollectionViewHostObject>(view)
        .supplementary
        .visible
        .get(&k)
        .copied()
        .unwrap_or(nil)
}
pub(super) fn visible(env: &mut Environment, view: id, kind: id, paths: bool) -> id {
    let kind = string(env, kind);
    let values = env
        .objc
        .borrow::<UICollectionViewHostObject>(view)
        .supplementary
        .visible
        .iter()
        .filter(|(k, _)| k.0 == kind)
        .map(|(k, &v)| (k.clone(), v))
        .collect::<Vec<_>>();
    let array: id = msg_class![env;NSMutableArray array];
    for (k, v) in values {
        let value = if paths { index_path(env, &k) } else { v };
        () = msg![env;array addObject:value];
    }
    array
}
pub(super) fn cleanup(env: &mut Environment, view: id) {
    let state = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UICollectionViewHostObject>(view)
            .supplementary,
    );
    for entry in state.registered.into_values() {
        if let Registration::Nib(n) = entry {
            release(env, n);
        }
    }
    for item in state
        .pool
        .into_values()
        .flatten()
        .chain(state.visible.into_values())
    {
        release(env, item);
    }
}
