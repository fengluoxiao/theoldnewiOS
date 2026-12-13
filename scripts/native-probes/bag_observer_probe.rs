// ISURLBagObserver receives the dictionary, with the main-thread contract.
static CI_BAG_NOTICES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
pub(super) const CI_BAG_CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation OldNewiOSBagObserver:NSObject
- (())bagDidChange:(id)dictionary {
    assert_eq!(env.current_thread, 0);
    let valid: bool = msg![env;dictionary isNSDictionary__];
    assert!(valid, "bagDidChange: must receive a dictionary");
    let count: u32 = msg![env;dictionary count];
    assert_eq!(count, 1);
    let copy: id = msg![env;dictionary copy];
    assert_ne!(copy, nil);
    release(env, copy);
    CI_BAG_NOTICES.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
}
@end
};
pub(super) fn ci_verify_bag_observer(env: &mut Environment) {
    use std::sync::atomic::Ordering::SeqCst;
    CI_BAG_NOTICES.store(0, SeqCst);
    let owner: id = msg_class![env;ISURLBagLoadingController alloc];
    let observer: id = msg_class![env;OldNewiOSBagObserver new];
    let slot = env.mem.alloc_and_write(nil);
    crate::objc::weak::objc_initWeak(env, slot, observer);
    env.objc.borrow_mut::<Loader>(owner).observers.push(slot);
    let key = crate::frameworks::foundation::ns_string::get_static_str(env, "fixture");
    let dictionary: id = msg_class![env;NSMutableDictionary dictionaryWithObject:key forKey:key];
    publish_dictionary(env, owner, dictionary, nil);
    assert_eq!(CI_BAG_NOTICES.load(SeqCst), 1);
    let equal: id = msg![env;dictionary mutableCopy];
    publish_dictionary(env, owner, equal, nil);
    release(env, equal);
    assert_eq!(CI_BAG_NOTICES.load(SeqCst), 1, "an equal dictionary is not a configuration change");
    let failure = native_http::error(env, -1009, "offline");
    publish_dictionary(env, owner, nil, failure);
    assert_eq!(CI_BAG_NOTICES.load(SeqCst), 1, "a failed load is not a dictionary notification");
    () = msg![env;owner removeBagObserver:observer];
    publish_dictionary(env, owner, dictionary, nil);
    assert_eq!(CI_BAG_NOTICES.load(SeqCst), 1);
    release(env, observer);
    release(env, owner);
    // Availability observing must actually subscribe to configuration loads;
    // it is independent of account/subscription-status observers.
    let network=env.options.network_access;env.options.network_access=false;
    let cloud: id=msg_class![env;MPCloudServiceStatusController sharedController];
    let loader=shared(env,0);
    let before=env.objc.borrow::<Loader>(loader).observers.len();
    let status_count=env.framework_state.private_media.online.observing;
    ()=msg![env;cloud beginObservingSubscriptionAvailability];
    ()=msg![env;cloud beginObservingSubscriptionAvailability];
    assert_eq!(env.objc.borrow::<Loader>(loader).observers.len(),before+1);
    assert_eq!(env.framework_state.private_media.online.observing,status_count);
    ()=msg![env;cloud endObservingSubscriptionAvailability];
    assert_eq!(env.objc.borrow::<Loader>(loader).observers.len(),before+1);
    ()=msg![env;cloud endObservingSubscriptionAvailability];
    assert_eq!(env.objc.borrow::<Loader>(loader).observers.len(),before);
    let queue=env.objc.borrow::<Loader>(loader).queue;
    ()=msg![env;queue waitUntilAllOperationsAreFinished];
    env.options.network_access=network;
    log!("[CI-BAG-OBSERVER] dictionary payload, main delivery, equal-content suppression, failed load and observer removal passed");
}
