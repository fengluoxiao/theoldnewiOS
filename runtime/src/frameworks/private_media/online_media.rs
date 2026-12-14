/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Real URL-bag distribution and public host cloud capabilities.
use crate::{
    abi::{CallFromHost, GuestFunction},
    frameworks::foundation::native_http,
    mem::{ConstVoidPtr, MutPtr},
    objc::{
        id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject, NSZonePtr,
    },
    Environment,
};
use plist::{Dictionary, Value};
use std::time::Instant;
#[derive(Default)]
pub(super) struct State {
    loader: id,
    cloud: id,
    account_store: id,
    device: id,
    coordinator: id,
    social: id,
    status_blocks: Vec<ConstVoidPtr>,
    task: Option<native_http::Task>,
    started: Option<Instant>,
    refreshed: Option<Instant>,
    snapshot: Option<Dictionary>,
    observing: u32,
    availability_observers: u32,
}
#[derive(Default)]
struct Loader {
    bag: id,
    queue: id,
    observers: Vec<MutPtr<id>>,
    last_dictionary: id,
    last_error: id,
}
impl HostObject for Loader {}
#[derive(Default)]
struct Access {
    owner: id,
    block: ConstVoidPtr,
}
impl HostObject for Access {}
#[derive(Default)]
struct SubscriptionStatus {
    account: i32,
}
impl HostObject for SubscriptionStatus {}
fn shared(env: &mut Environment, kind: u8) -> id {
    let s = &env.framework_state.private_media.online;
    let existing = match kind {
        0 => s.loader,
        1 => s.cloud,
        2 => s.account_store,
        3 => s.device,
        4 => s.coordinator,
        _ => s.social,
    };
    if existing != nil {
        return existing;
    }
    let name = match kind {
        0 => "ISURLBagLoadingController",
        1 => "MPCloudServiceStatusController",
        2 => "SSAccountStore",
        3 => "SSDevice",
        4 => "SSVSubscriptionStatusCoordinator",
        _ => "SSVMediaSocialAdminPermissionsCoordinator",
    };
    let class = env.objc.get_known_class(name, &mut env.mem);
    let object: id = msg![env;class new];
    let s = &mut env.framework_state.private_media.online;
    match kind {
        0 => s.loader = object,
        1 => s.cloud = object,
        2 => s.account_store = object,
        3 => s.device = object,
        4 => s.coordinator = object,
        _ => s.social = object,
    };
    object
}
fn refresh(env: &mut Environment) {
    if !env.options.network_access {
        return;
    }
    let state = &mut env.framework_state.private_media.online;
    if state.task.is_none() && state.refreshed.is_none_or(|t| t.elapsed().as_secs() >= 60) {
        state.task = native_http::cloud_query();
        state.started = Some(Instant::now());
    }
}
pub(crate) fn pump(env: &mut Environment) {
    super::network::pump(env);
    let state = &mut env.framework_state.private_media.online;
    if let Some(task) = &state.task {
        if let Some(value) = task.poll() {
            state.snapshot = value.into_dictionary();
            state.task = None;
            state.refreshed = Some(Instant::now());
            let snapshot = state.snapshot.as_ref();
            log!("[CLOUD-SERVICE] public host status authorization={:?} known={:?} capabilities={:?} error={:?} domain={:?} description={:?}",
                snapshot.and_then(|d|d.get("authorization")),snapshot.and_then(|d|d.get("capabilitiesKnown")),
                snapshot.and_then(|d|d.get("capabilities")),snapshot.and_then(|d|d.get("errorCode")),
                snapshot.and_then(|d|d.get("errorDomain")),snapshot.and_then(|d|d.get("errorDescription")));
            let object = state.cloud;
            if object != nil {
                let center: id = msg_class![env;NSNotificationCenter defaultCenter];
                for name in [
                    "MPCloudServiceStatusControllerSubscriptionAvailabilityDidChangeNotification",
                    "MPCloudServiceStatusControllerSubscriptionStatusDidChangeNotification",
                ] {
                    let name = crate::frameworks::foundation::ns_string::get_static_str(env, name);
                    () = msg![env;center postNotificationName:name object:object];
                }
            }
        } else if state.started.is_some_and(|t| t.elapsed().as_secs() > 20) {
            state.task = None;
            state.snapshot = None;
            state.refreshed = Some(Instant::now());
            log!(
                "[CLOUD-SERVICE] public host query timed out; subscription status remains unknown"
            );
        }
    }
    if env.framework_state.private_media.online.observing != 0 {
        refresh(env);
    }
    let state = &mut env.framework_state.private_media.online;
    if state.task.is_none() && !state.status_blocks.is_empty() {
        // Detach before calling guest code: callbacks may request another refresh.
        let blocks = std::mem::take(&mut state.status_blocks);
        let status = new_status(env);
        for block in blocks {
            let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
            if invoke != 0 {
                let _: () = GuestFunction::from_addr_with_thumb_bit(invoke)
                    .call_from_host(env, (block, status, true, nil));
            }
            crate::libc::blocks::release_block(env, block);
        }
        release(env, status);
    }
}
fn available(env: &mut Environment) -> bool {
    // iOS9 records service availability from the URL bag, independently of
    // account status. Lack of a route does not erase that recorded capability.
    if !env.options.network_access {
        // The first layout can precede delivery of the asynchronous bag change.
        // Inspect only already-restored configuration; never request an account.
        let loader = shared(env, 0);
        let bag = env.objc.borrow::<Loader>(loader).bag;
        let dictionary: id = msg![env;bag existingBagDictionary];
        if dictionary != nil {
            let key = crate::frameworks::foundation::ns_string::get_static_str(env,"musicSubscription");
            let value: id = msg![env;dictionary objectForKey:key];
            return value != nil;
        }
    }
    let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"_MPCloudServiceStatusControllerSubscriptionAvailability");
    msg![env;defaults boolForKey:key]
}
fn update_availability(env:&mut Environment,dictionary:id) {
    if dictionary==nil{return;}
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"musicSubscription");
    let value:id=msg![env;dictionary objectForKey:key];let available=value!=nil;
    let defaults:id=msg_class![env;NSUserDefaults standardUserDefaults];
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"_MPCloudServiceStatusControllerSubscriptionAvailability");
    let previous:bool=msg![env;defaults boolForKey:key];
    ()=msg![env;defaults setBool:available forKey:key];
    let cloud=env.framework_state.private_media.online.cloud;
    if previous!=available && cloud!=nil {
        let selector=env.objc.register_host_selector("oldnewiosAvailabilityDidChange:".into(),&mut env.mem);
        ()=msg![env;cloud performSelectorOnMainThread:selector withObject:nil waitUntilDone:false];
    }
}
fn info_text(env: &mut Environment, key: &'static str) -> Option<String> {
    let bundle: id = msg_class![env;NSBundle mainBundle];
    let key = crate::frameworks::foundation::ns_string::get_static_str(env, key);
    let value: id = msg![env;bundle objectForInfoDictionaryKey:key];
    if value == nil {
        None
    } else {
        let text: id = msg![env;value description];
        Some(crate::frameworks::foundation::ns_string::to_rust_string(env, text).into_owned())
    }
}
fn agent_token(value: &str) -> String {
    value
        .chars()
        .map(|c| {
            if c.is_ascii_alphanumeric() || matches!(c, '.' | '_' | '-' | ',') {
                c
            } else {
                '_'
            }
        })
        .collect()
}
pub(super) fn user_agent(
    env: &mut Environment,
    client: Option<String>,
    version: Option<String>,
) -> id {
    // Preserve the guest client's product/version and recorded platform context.
    // The modern host app's NSURLSession user agent selects a different bag.
    let name = client
        .or_else(|| info_text(env, "CFBundleExecutable"))
        .unwrap_or_else(|| env.bundle.bundle_identifier().to_owned());
    let version = version
        .or_else(|| info_text(env, "CFBundleShortVersionString"))
        .unwrap_or_else(|| env.bundle.bundle_version().to_owned());
    let device: id = msg_class![env;UIDevice currentDevice];
    let os = info_text(env, "DTPlatformVersion")
        .or_else(|| env.bundle.minimum_os_version())
        .unwrap_or_else(|| {
            let os: id = msg![env;device systemVersion];
            crate::frameworks::foundation::ns_string::to_rust_string(env, os).into_owned()
        });
    let model: id = msg![env;device model];
    let model = crate::frameworks::foundation::ns_string::to_rust_string(env, model).into_owned();
    let text = format!(
        "{}/{} iOS/{} model/{}",
        agent_token(&name),
        agent_token(&version),
        agent_token(&os),
        agent_token(&model)
    );
    let text = crate::frameworks::foundation::ns_string::from_rust_string(env, text);
    crate::objc::autorelease(env, text)
}
pub(crate) fn account_status(d: &Dictionary) -> i32 {
    // Objective-C boxes a !expression as NSNumber<int>; other producers use
    // CFBoolean. Both encodings are valid, while unknown/unauthorized stay false.
    let known = d.get("capabilitiesKnown").and_then(|value| {
        value
            .as_boolean()
            .or_else(|| value.as_signed_integer().map(|n| n != 0))
    });
    // Legacy account status: 0 unknown, 1 needs authentication, 2 not
    // subscribed, 3 subscribed. App authorization is not an account login.
    if d.get("authorization").and_then(Value::as_unsigned_integer) != Some(3) || known != Some(true)
    {
        return 0;
    }
    match d.get("capabilities").and_then(Value::as_unsigned_integer) {
        Some(bits) if bits & 1 != 0 => 3, // MusicCatalogPlayback
        Some(bits) if bits & 2 != 0 => 2, // MusicCatalogSubscriptionEligible
        _ => 0,
    }
}
fn new_status(env: &mut Environment) -> id {
    let account = if env.options.network_access {
        env.framework_state
            .private_media
            .online
            .snapshot
            .as_ref()
            .map_or(0, account_status)
    } else {
        0
    };
    let status: id = msg_class![env;SSVSubscriptionStatus new];
    env.objc.borrow_mut::<SubscriptionStatus>(status).account = account;
    status
}
fn last_status(env: &mut Environment) -> id {
    refresh(env);
    let status = new_status(env);
    crate::objc::autorelease(env, status)
}
pub(super) fn storefront(env: &mut Environment) -> id {
    refresh(env);
    pump(env);
    let text = env
        .framework_state
        .private_media
        .online
        .snapshot
        .as_ref()
        .and_then(|d| d.get("storefront"))
        .and_then(Value::as_string)
        .map(str::to_owned)
        .or_else(native_http::current_storefront);
    text.map(|s| {
        let s = crate::frameworks::foundation::ns_string::from_rust_string(env, s);
        crate::objc::autorelease(env, s)
    })
    .unwrap_or(nil)
}
fn observe(env: &mut Environment, begin: bool) {
    let state = &mut env.framework_state.private_media.online;
    state.observing = if begin {
        state.observing.saturating_add(1)
    } else {
        state.observing.saturating_sub(1)
    };
    if begin {
        refresh(env);
    }
}
fn observe_availability(env: &mut Environment, cloud: id, begin: bool) {
    let state = &mut env.framework_state.private_media.online;
    let previous = state.availability_observers;
    state.availability_observers = if begin { previous.saturating_add(1) } else { previous.saturating_sub(1) };
    let current = state.availability_observers;
    if previous == 0 && current > 0 {
        let loader = shared(env, 0);
        () = msg![env;loader addBagObserver:cloud];
    } else if previous > 0 && current == 0 {
        let loader = shared(env, 0);
        () = msg![env;loader removeBagObserver:cloud];
    }
}
fn schedule(env: &mut Environment, owner: id, block: ConstVoidPtr) {
    let block = if block.is_null() {
        block
    } else {
        crate::libc::blocks::copy(env, block)
    };
    retain(env, owner);
    let task: id = msg_class![env;_OldNewiOSBagAccess new];
    *env.objc.borrow_mut::<Access>(task) = Access { owner, block };
    let queue = env.objc.borrow::<Loader>(owner).queue;
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env;NSInvocationOperation alloc];
    let operation: id = msg![env;operation initWithTarget:task selector:selector object:nil];
    () = msg![env;queue addOperation:operation];
    release(env, operation);
    release(env, task);
}
fn loaded(env: &mut Environment, owner: id) -> (id, id) {
    let bag = env.objc.borrow::<Loader>(owner).bag;
    let (dictionary, error) = super::store_services::load_dictionary(env, bag);
    publish_dictionary(env, owner, dictionary, error);
    (dictionary, error)
}
fn publish_dictionary(env: &mut Environment, owner: id, dictionary: id, error: id) {
    if error==nil{update_availability(env,dictionary);}
    let dictionary: id = msg![env;dictionary copy];
    let previous = env.objc.borrow::<Loader>(owner).last_dictionary;
    let changed = previous != dictionary
        && !(previous != nil && dictionary != nil
            && msg![env;previous isEqualToDictionary:dictionary]);
    retain(env, dictionary);
    retain(env, error);
    let h = env.objc.borrow_mut::<Loader>(owner);
    let old = (h.last_dictionary, h.last_error);
    h.last_dictionary = dictionary;
    h.last_error = error;
    let observers = h.observers.clone();
    release(env, old.0);
    release(env, old.1);
    if changed && dictionary != nil {
        for slot in observers {
            let object = crate::objc::weak::objc_loadWeakRetained(env, slot);
            if object != nil
                && env
                    .objc
                    .object_has_method_named(&env.mem, object, "bagDidChange:")
            {
                let selector = env
                    .objc
                    .register_host_selector("bagDidChange:".into(), &mut env.mem);
                () = msg![env;object performSelectorOnMainThread:selector withObject:dictionary waitUntilDone:false];
            }
            release(env, object);
        }
    }
    release(env, dictionary);
}
pub(super) const BAG_CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation ISURLBagLoadingController:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Loader>::default(),&mut env.mem)}
+ (id)sharedBagLoadingController {shared(env,0)}
- (id)init {
    let context:id=msg_class![env;SSURLBagContext contextWithBagType:0i32];
    let bag:id=msg_class![env;SSURLBag URLBagForContext:context];retain(env,bag);
    let queue:id=msg_class![env;NSOperationQueue new];()=msg![env;queue setMaxConcurrentOperationCount:1i32];
    let h=env.objc.borrow_mut::<Loader>(this);let old=(h.bag,h.queue);h.bag=bag;h.queue=queue;
    release(env,old.0);release(env,old.1);this
}
- (id)bagDictionary {let bag=env.objc.borrow::<Loader>(this).bag;msg![env;bag existingBagDictionary]}
- (())requestAccessToBagUsingBlock:(ConstVoidPtr)block {schedule(env,this,block)}
- (())addBagObserver:(id)observer {
    if observer==nil {return;}
    if env.objc.borrow::<Loader>(this).observers.iter().any(|p|env.mem.read(*p)==observer) {return;}
    let slot=env.mem.alloc_and_write(nil);
    crate::objc::weak::objc_initWeak(env,slot,observer);
    env.objc.borrow_mut::<Loader>(this).observers.push(slot);
    schedule(env,this,ConstVoidPtr::null());
}
- (())removeBagObserver:(id)observer {
    let slots=env.objc.borrow::<Loader>(this).observers.clone();
    for slot in slots {
        if env.mem.read(slot)==observer || env.mem.read(slot)==nil {
            env.objc.borrow_mut::<Loader>(this).observers.retain(|p|*p!=slot);
            crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());
        }
    }
}
- (())dealloc {
    let h=env.objc.borrow::<Loader>(this);let (bag,queue,slots,previous,failure)=(h.bag,h.queue,h.observers.clone(),h.last_dictionary,h.last_error);
    for slot in slots {crate::objc::weak::objc_destroyWeak(env,slot);env.mem.free(slot.cast());}
    release(env,bag);release(env,queue);release(env,previous);release(env,failure);env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation _OldNewiOSBagAccess:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Access>::default(),&mut env.mem)}
- (())execute:(id)_argument {
    let h=env.objc.borrow::<Access>(this);let (owner,block)=(h.owner,h.block);
    let (dictionary,error)=loaded(env,owner);
    if !block.is_null() {
        let address:u32=env.mem.read(block.cast::<u32>()+3);
        if address!=0 {
            retain(env,dictionary);retain(env,error);
            let _:()=GuestFunction::from_addr_with_thumb_bit(address).call_from_host(env,(block,dictionary,error));
            release(env,dictionary);release(env,error);
        }
    }
}
- (())dealloc {
    let h=env.objc.borrow::<Access>(this);let (owner,block)=(h.owner,h.block);
    if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,owner);env.objc.dealloc_object(this,&mut env.mem);
}
@end
};
pub(crate) const CLOUD_CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation MPCloudServiceStatusController:NSObject
+ (id)sharedController {shared(env,1)}
- (bool)isSubscriptionAvailable {available(env)}
- (())_updateWithURLBagDictionary:(id)dictionary {update_availability(env,dictionary);}
- (())oldnewiosAvailabilityDidChange:(id)_argument {
    let center:id=msg_class![env;NSNotificationCenter defaultCenter];
    let name=crate::frameworks::foundation::ns_string::get_static_str(env,"MPCloudServiceStatusControllerSubscriptionAvailabilityDidChangeNotification");
    ()=msg![env;center postNotificationName:name object:this];
}
- (id)subscriptionStatus {last_status(env)}
- (())beginObservingSubscriptionAvailability {observe_availability(env,this,true)}
- (())endObservingSubscriptionAvailability {observe_availability(env,this,false)}
- (())_beginObservingURLBag {observe_availability(env,this,true)}
- (())_endObservingURLBag {observe_availability(env,this,false)}
- (())_reloadURLBag {let loader=shared(env,0);schedule(env,loader,ConstVoidPtr::null());}
- (())bagDidChange:(id)dictionary {update_availability(env,dictionary);}
- (())beginObservingSubscriptionStatus {observe(env,true)}
- (())endObservingSubscriptionStatus {observe(env,false)}
@end
};
pub(super) const ACCOUNT_CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation SSDevice:NSObject
+ (id)currentDevice {shared(env,3)}
- (id)storeFrontIdentifier {storefront(env)}
- (id)userAgent {user_agent(env,None,None)}
- (id)legacyUserAgent {user_agent(env,None,None)}
- (id)userAgentWithClientName:(id)client version:(id)version {
    let client=if client==nil {None}else{Some(crate::frameworks::foundation::ns_string::to_rust_string(env,client).into_owned())};
    let version=if version==nil {None}else{Some(crate::frameworks::foundation::ns_string::to_rust_string(env,version).into_owned())};
    user_agent(env,client,version)
}
@end
@implementation SSAccountStore:NSObject
+ (id)defaultStore {shared(env,2)}
- (id)activeAccount {nil} // sandboxed public APIs do not expose the system's private account identity
- (id)accounts {msg_class![env;NSArray array]}
@end
@implementation SSVSubscriptionStatusCoordinator:NSObject
+ (id)sharedCoordinator {shared(env,4)}
- (id)lastKnownStatus {last_status(env)}
- (())getStatusWithOptions:(id)options statusBlock:(ConstVoidPtr)block {
    let key=crate::frameworks::foundation::ns_string::get_static_str(env,"SSVSubscriptionStatusOptionIgnoreCache");
    let ignore:id=msg![env;options objectForKey:key];
    let force:bool=msg![env;ignore boolValue];
    if force {env.framework_state.private_media.online.refreshed=None;}
    refresh(env);
    if !block.is_null() {
        let block=crate::libc::blocks::copy(env,block);
        env.framework_state.private_media.online.status_blocks.push(block);
    }
}
- (())reset {
    let state=&mut env.framework_state.private_media.online;
    state.task=None;
    state.snapshot=None;
    state.refreshed=None;
    refresh(env);
}
@end
@implementation SSVSubscriptionStatus:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<SubscriptionStatus>::default(),&mut env.mem)}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
- (i32)accountStatus {env.objc.borrow::<SubscriptionStatus>(this).account}
- (u64)MP_capabilities {
    let account:i32=msg![env;this accountStatus];let carrier:i32=msg![env;this carrierBundlingStatus];
    if account==3||carrier==1{3}else if carrier==4{1}else{0}
}
- (bool)isSubscribed {env.objc.borrow::<SubscriptionStatus>(this).account==3}
// The public StoreKit API exposes no legacy account, lease, family or
// carrier data. Do not infer those privileges from catalog playback.
- (id)accountIdentifier {nil}
- (id)sessionIdentifier {nil}
- (id)accountPermissions {nil}
- (id)subscriptionExpirationDate {nil}
- (id)rawResponseData {nil}
- (i32)carrierBundlingStatus {0}
- (bool)isDiscoveryModeEligible {false}
- (bool)isFamilyOrganizer {false}
- (bool)isFamilySubscription {false}
- (bool)hasFamily {false}
- (bool)hasFamilyMembers {false}
- (bool)isSubscriptionPurchaser {false}
- (u64)acceptedStoreTermsVersion {0}
- (u64)latestStoreTermsVersion {0}
@end
@implementation SSVMediaSocialAdminPermissionsCoordinator:NSObject
+ (id)sharedCoordinator {shared(env,5)}
- (bool)isCurrentUserAdmin {false}
- (())getAdminStatusWithOptions:(id)_options resultBlock:(ConstVoidPtr)block {
    super::store_services::unavailable_reply(env,this,block,true,false);
}
- (())getAdminStatusAndWaitWithOptions:(id)_options resultBlock:(ConstVoidPtr)block {
    super::store_services::unavailable_reply(env,this,block,true,true);
}
@end
};
