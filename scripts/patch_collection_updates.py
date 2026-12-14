"""Consume collection blocks and provide real invalidation-context objects."""


def apply(root, replace_once):
    path = root / 'src/frameworks/uikit/ui_view/ui_collection_view.rs'
    replace_once(path, 'pub(crate) mod oldnewios_collection;',
                 'pub(crate) mod oldnewios_collection;\nmod oldnewios_updates;\npub(crate) mod oldnewios_invalidation;')
    replace_once(path, '    collection: oldnewios_collection::State,',
                 '    collection: oldnewios_collection::State,\n    updates: oldnewios_updates::State,')
    replace_once(path, '            collection: Default::default(),',
                 '            collection: Default::default(),\n            updates: Default::default(),')
    replace_once(path, '''- (())performBatchUpdates:(id)_updates completion:(id)_completion {
    () = msg![env; this reloadData];
}''', '''- (())performBatchUpdates:(id)updates completion:(id)completion {
    oldnewios_updates::perform(env, this, updates, completion);
}
- (())_performBatchUpdates:(id)updates completion:(id)completion {
    oldnewios_updates::perform(env, this, updates, completion);
}''')
    replace_once(path, '@implementation UICollectionViewLayout: NSObject',
                 '''@implementation UICollectionViewLayout: NSObject
+ (id)invalidationContextClass {msg_class![env;UICollectionViewLayoutInvalidationContext class]}''')
    replace_once(path, '- (())prepareLayout {}', '''- (id)invalidationContextForBoundsChange:(CGRect)_bounds {
    let class:id=msg![env;this class];let context_class:id=msg![env;class invalidationContextClass];
    let context:id=msg![env;context_class new];crate::objc::autorelease(env,context)
}
- (())prepareLayout {}''')
    replace_once(path, '@implementation UICollectionViewFlowLayout: UICollectionViewLayout',
                 '''@implementation UICollectionViewFlowLayout: UICollectionViewLayout
+ (id)invalidationContextClass {msg_class![env;UICollectionViewFlowLayoutInvalidationContext class]}''')
    replace_once(path, '- (())invalidateLayoutWithContext:(id)_context { ()=msg![env;this invalidateLayout]; }',
                 '- (())invalidateLayoutWithContext:(id)context {oldnewios_invalidation::apply(env,this,context);}')
    replace_once(path, '''- (())invalidateLayout {
    let collection = env.objc.borrow::<UICollectionViewLayoutHostObject>(this).collection_view;
    oldnewios_collection::invalidate(env, collection);
}''', '''- (())invalidateLayout {oldnewios_invalidation::invalidate_all(env,this);}''')
    replace_once(root / 'src/frameworks/uikit.rs', '        ui_view::ui_collection_view::CLASSES,',
                 '        ui_view::ui_collection_view::CLASSES,\n        ui_view::ui_collection_view::oldnewios_invalidation::CLASSES,')
