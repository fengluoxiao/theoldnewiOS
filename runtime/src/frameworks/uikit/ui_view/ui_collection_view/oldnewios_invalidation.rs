/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! Owned invalidation requests preserve item sets and relative geometry changes.
use super::*;
use crate::{frameworks::foundation::ns_string, Environment};
use std::collections::BTreeMap;

#[derive(Default)]
struct Context {
    items: Vec<id>,
    supplementary: BTreeMap<String, Vec<id>>,
    decoration: BTreeMap<String, Vec<id>>,
    offset: CGPoint,
    size: CGSize,
    everything: bool,
    counts: bool,
}
impl HostObject for Context {}

struct FlowContext {
    superclass: Context,
    metrics: bool,
    attributes: bool,
}
impl Default for FlowContext {
    fn default() -> Self {
        // The iOS9 initializer sets both low bits of its two-flag field.
        Self { superclass: Default::default(), metrics: true, attributes: true }
    }
}
impl_HostObject_with_superclass!(FlowContext);

fn paths(env: &mut Environment, values: &[id]) -> id {
    if values.is_empty() { return nil; }
    let array: id = msg_class![env; NSMutableArray array];
    for &value in values { () = msg![env; array addObject:value]; }
    array
}

fn append(env: &mut Environment, this: id, array: id, kind: Option<(String, bool)>) {
    let count: NSUInteger = msg![env; array count];
    for index in 0..count {
        let path: id = msg![env; array objectAtIndex:index];
        let h = env.objc.borrow::<Context>(this);
        let existing = match &kind {
            None => h.items.clone(),
            Some((kind, true)) => h.supplementary.get(kind).cloned().unwrap_or_default(),
            Some((kind, false)) => h.decoration.get(kind).cloned().unwrap_or_default(),
        };
        if existing.into_iter().any(|value| value == path || msg![env; value isEqual:path]) {
            continue;
        }
        retain(env, path);
        let h = env.objc.borrow_mut::<Context>(this);
        match &kind {
            None => h.items.push(path),
            Some((kind, true)) => h.supplementary.entry(kind.clone()).or_default().push(path),
            Some((kind, false)) => h.decoration.entry(kind.clone()).or_default().push(path),
        }
    }
}

fn elements(env: &mut Environment, this: id, supplementary: bool) -> id {
    let h = env.objc.borrow::<Context>(this);
    let groups = if supplementary { h.supplementary.clone() } else { h.decoration.clone() };
    if groups.is_empty() { return nil; }
    let dictionary: id = msg_class![env; NSMutableDictionary dictionary];
    for (kind, values) in groups {
        let kind = ns_string::from_rust_string(env, kind);
        let array = paths(env, &values);
        () = msg![env; dictionary setObject:array forKey:kind];
        release(env, kind);
    }
    dictionary
}

pub(super) fn apply(env: &mut Environment, layout: id, context: id) {
    let view = env.objc.borrow::<UICollectionViewLayoutHostObject>(layout).collection_view;
    if view == nil { return; }
    let offset: CGPoint = msg![env; context contentOffsetAdjustment];
    let size: CGSize = msg![env; context contentSizeAdjustment];
    assert!(offset.x.is_finite() && offset.y.is_finite() && size.width.is_finite() && size.height.is_finite(),
            "Collection invalidation has non-finite geometry");
    let counts: bool = msg![env; context invalidateDataSourceCounts];
    if counts { oldnewios_collection::reload(env, view); }
    else { oldnewios_collection::invalidate(env, view); }
    oldnewios_collection::adjust_size(env, view, size);
    if offset != CGPoint::default() {
        let previous: CGPoint = msg![env; view contentOffset];
        let next = CGPoint { x: previous.x + offset.x, y: previous.y + offset.y };
        () = msg![env; view setContentOffset:next];
    }
}

pub(super) fn invalidate_all(env: &mut Environment, layout: id) {
    let class: id = msg![env; layout class];
    let context_class: id = msg![env; class invalidationContextClass];
    let context: id = msg![env; context_class new];
    assert_ne!(context, nil, "A collection layout must supply an invalidation context class");
    env.objc.borrow_mut::<Context>(context).everything = true;
    () = msg![env; layout invalidateLayoutWithContext:context];
    release(env, context);
}

pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation UICollectionViewLayoutInvalidationContext:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Context>::default(),&mut env.mem)}
- (bool)invalidateEverything {env.objc.borrow::<Context>(this).everything}
- (bool)invalidateDataSourceCounts {env.objc.borrow::<Context>(this).counts}
- (id)invalidatedItemIndexPaths {let values=env.objc.borrow::<Context>(this).items.clone();paths(env,&values)}
- (())invalidateItemsAtIndexPaths:(id)array {append(env,this,array,None);}
- (id)invalidatedSupplementaryIndexPaths {elements(env,this,true)}
- (id)invalidatedDecorationIndexPaths {elements(env,this,false)}
- (())invalidateSupplementaryElementsOfKind:(id)kind atIndexPaths:(id)array {
    let kind=ns_string::to_rust_string(env,kind).into_owned();append(env,this,array,Some((kind,true)));
}
- (())invalidateDecorationElementsOfKind:(id)kind atIndexPaths:(id)array {
    let kind=ns_string::to_rust_string(env,kind).into_owned();append(env,this,array,Some((kind,false)));
}
- (CGPoint)contentOffsetAdjustment {env.objc.borrow::<Context>(this).offset}
- (())setContentOffsetAdjustment:(CGPoint)value {env.objc.borrow_mut::<Context>(this).offset=value;}
- (CGSize)contentSizeAdjustment {env.objc.borrow::<Context>(this).size}
- (())setContentSizeAdjustment:(CGSize)value {env.objc.borrow_mut::<Context>(this).size=value;}
- (())dealloc {
    let h=env.objc.borrow_mut::<Context>(this);
    let items=std::mem::take(&mut h.items);
    let supplementary=std::mem::take(&mut h.supplementary);
    let decoration=std::mem::take(&mut h.decoration);
    for object in items.into_iter().chain(supplementary.into_values().flatten()).chain(decoration.into_values().flatten()) {
        release(env,object);
    }
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation UICollectionViewFlowLayoutInvalidationContext:UICollectionViewLayoutInvalidationContext
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<FlowContext>::default(),&mut env.mem)}
- (bool)invalidateFlowLayoutDelegateMetrics {env.objc.borrow::<FlowContext>(this).metrics}
- (())setInvalidateFlowLayoutDelegateMetrics:(bool)value {env.objc.borrow_mut::<FlowContext>(this).metrics=value;}
- (bool)invalidateFlowLayoutAttributes {env.objc.borrow::<FlowContext>(this).attributes}
- (())setInvalidateFlowLayoutAttributes:(bool)value {env.objc.borrow_mut::<FlowContext>(this).attributes=value;}
@end
};
