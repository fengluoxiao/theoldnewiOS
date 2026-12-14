// Queued error delivery is a service contract, not an original-UI pass.
static CI_SERVICE_REPLIES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
fn ci_service_boolean(env: &mut Environment, block: ConstVoidPtr, allowed: bool) {
    assert!(!allowed, "unavailable service cannot grant authentication or admin rights");
    assert_eq!(env.mem.read(block.cast::<u32>() + 5), 0x72109acfu32);
    CI_SERVICE_REPLIES.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
}
fn ci_service_result(env: &mut Environment, block: ConstVoidPtr, allowed: bool, failure: id) {
    assert_ne!(failure, nil);
    let code: i32 = msg![env;failure code];
    assert_ne!(code, 0);
    ci_service_boolean(env, block, allowed);
}
fn ci_verify_service_replies(env: &mut Environment) {
    use std::{sync::atomic::Ordering::SeqCst, time::{Duration,Instant}};
    let session: id = msg_class![env;SSVFairPlaySAPSession sharedDefaultSession];
    let admin: id = msg_class![env;SSVMediaSocialAdminPermissionsCoordinator sharedCoordinator];
    for phase in 0..4 {
        CI_SERVICE_REPLIES.store(0, SeqCst);
        let descriptor=env.mem.alloc(8).cast::<u32>();
        env.mem.write(descriptor,0u32);env.mem.write(descriptor+1,24u32);
        let literal=env.mem.alloc(24).cast::<u32>();
        let class=env.objc.get_known_class("__NSStackBlock",&mut env.mem);
        let function=if phase<2 {
            env.dyld.create_guest_function(&mut env.mem,"__CIServiceBool",&(ci_service_boolean as fn(&mut Environment,ConstVoidPtr,bool)))
        } else {
            env.dyld.create_guest_function(&mut env.mem,"__CIServiceResult",&(ci_service_result as fn(&mut Environment,ConstVoidPtr,bool,id)))
        };
        for (i,v) in [class.to_bits(),0,0,function.addr_with_thumb_bit(),descriptor.to_bits(),0x72109acf].into_iter().enumerate(){
            env.mem.write(literal+i as u32,v);
        }
        let block=literal.cast_const().cast::<std::ffi::c_void>();
        match phase {
            0 => ()=msg![env;session primeSessionWithCompletionBlock:block],
            1 => ()=msg![env;session establishSessionWithCompletionBlock:block],
            2 => ()=msg![env;admin getAdminStatusWithOptions:nil resultBlock:block],
            _ => ()=msg![env;admin getAdminStatusAndWaitWithOptions:nil resultBlock:block],
        }
        env.mem.free(literal.cast());
        assert_eq!(CI_SERVICE_REPLIES.load(SeqCst),u32::from(phase==3));
        let deadline=Instant::now()+Duration::from_secs(5);
        while CI_SERVICE_REPLIES.load(SeqCst)==0 {
            crate::frameworks::foundation::ns_operation::pump(env);
            assert!(Instant::now()<deadline);
            env.sleep(Duration::from_millis(2));
        }
        assert_eq!(CI_SERVICE_REPLIES.load(SeqCst),1);
        env.mem.free(descriptor.cast());
    }
    log!("[CI-SERVICE-REPLIES] asynchronous prime/establish/admin, synchronous admin, copied stack captures and real unavailability passed");
}
fn ci_bag_completion(env: &mut Environment, block: ConstVoidPtr, result: id, failure: id) {
    use std::sync::atomic::Ordering::SeqCst;
    assert_eq!(
        result, nil,
        "unavailable private services must not fabricate a bag/value"
    );
    assert_ne!(failure, nil);
    let code: i32 = msg![env;failure code];
    assert_eq!(code, CI_BAG_ERROR.load(SeqCst));
    let current: id = msg_class![env;NSOperationQueue currentQueue];
    assert_eq!(current.to_bits(), CI_BAG_QUEUE.load(SeqCst));
    assert_eq!(
        env.mem.read(block.cast::<u32>() + 5),
        0x9532ac71u32,
        "stack callback capture was not copied"
    );
    CI_BAG_CALLBACKS.fetch_add(1, SeqCst);
}
static CI_BAG_CALLBACKS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_BAG_QUEUE: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_BAG_ERROR: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(3328);
fn ci_play_activity_completion(env: &mut Environment, block: ConstVoidPtr, failure: id) {
    ci_bag_completion(env, block, nil, failure);
}
pub(crate) fn ci_verify_store_services(env: &mut Environment) {
    ci_verify_bag_disk_cache(env);
    super::online_media::ci_verify_bag_observer(env);
    ci_verify_service_replies(env);
    use std::{
        sync::atomic::Ordering::SeqCst,
        time::{Duration, Instant},
    };
    let saved = *env.cpu.regs();
    let cpsr = env.cpu.cpsr();
    let pool: id = msg_class![env;NSAutoreleasePool new];
    ci_verify_asset_manifest(env);
    let key = ns_string::get_static_str(env, "endpoint");
    let endpoint = ns_string::get_static_str(env, "https://example.invalid/catalog");
    let dictionary: id = msg_class![env;NSDictionary dictionaryWithObject:endpoint forKey:key];
    let wrapper: id = msg_class![env;ISURLBag alloc];
    let wrapper: id = msg![env;wrapper initWithRawDictionary:dictionary];
    let raw: id = msg![env;wrapper URLBagDictionary];
    assert_eq!(raw, dictionary);
    let value: id = msg![env;wrapper valueForKey:key];
    assert_eq!(value, endpoint);
    let url: id = msg![env;wrapper urlForKey:key];
    let absolute: id = msg![env;url absoluteString];
    assert_eq!(
        ns_string::to_rust_string(env, absolute),
        "https://example.invalid/catalog"
    );
    let valid: bool = msg![env;wrapper isValid];
    assert!(valid);
    let context: id = msg_class![env;SSURLBagContext new];
    () = msg![env;context setBagType:7i32];
    () = msg![env;wrapper setURLBagContext:context];
    let snapshot: id = msg![env;context copy];
    let cache: id = msg_class![env;ISURLBagCache new];
    () = msg![env;cache addURLBag:wrapper];
    let cached: id = msg![env;cache URLBagForContext:snapshot];
    assert_eq!(cached, wrapper);
    () = msg![env;context setBagType:8i32];
    let absent: id = msg![env;cache URLBagForContext:context];
    assert_eq!(absent, nil, "cache context must be copied");
    () = msg![env;cache invalidateURLBagForContext:snapshot];
    let absent: id = msg![env;cache URLBagForContext:snapshot];
    assert_eq!(absent, nil);
    release(env, cache);
    release(env, snapshot);
    release(env, context);
    release(env, wrapper);
    let network_allowed = env.options.network_access;
    env.options.network_access = false;
    let observer: id = msg_class![env;ISNetworkObserver sharedInstance];
    () = msg![env;observer reloadNetworkType];
    let flags: u32 = msg![env;observer networkReachabilityFlags];
    assert_eq!(flags, 0);
    () = msg![env;observer beginUsingNetwork];
    () = msg![env;observer beginUsingNetwork];
    () = msg![env;observer endUsingNetwork];
    let using: bool = msg![env;observer isUsingNetwork];
    assert!(using);
    () = msg![env;observer endUsingNetwork];
    () = msg![env;observer endUsingNetwork];
    let using: bool = msg![env;observer isUsingNetwork];
    assert!(!using);
    let reachable: bool =
        msg_class![env;ISNetworkObserver isLikelyToReachRemoteServerWithReachabilityFlags:2u32];
    assert!(reachable);
    let unreachable: bool =
        msg_class![env;ISNetworkObserver isLikelyToReachRemoteServerWithReachabilityFlags:6u32];
    assert!(!unreachable);
    let offline: i32 = msg![env;observer _networkTypeForReachabilityFlags:0u32];
    let wifi: i32 = msg![env;observer _networkTypeForReachabilityFlags:2u32];
    let cellular: i32 = msg![env;observer _networkTypeForReachabilityFlags:0x40002u32];
    assert_eq!(offline, 0);
    assert_eq!(wifi, 1000);
    assert!((1..=3).contains(&cellular), "A real WWAN route cannot be offline or WiFi");
    let automatic: bool = msg_class![env;ISNetworkObserver isLikelyToReachRemoteServerWithReachabilityFlags:14u32];
    let intervention: bool = msg_class![env;ISNetworkObserver isLikelyToReachRemoteServerWithReachabilityFlags:46u32];
    assert!(automatic);
    assert!(!intervention);
    eprintln!("[CI-NETWORK-CLASS-TEST] native iOS27 offline, WiFi, cellular and automatic-connection flag classification passed; no cellular hardware switch is simulated");
    env.options.network_access = network_allowed;
    () = msg![env;observer reloadNetworkType];
    let agent_context: id = msg_class![env;SSURLBagContext new];
    let request = configuration_request(env, agent_context);
    let agent_key = ns_string::get_static_str(env, "user-agent");
    let agent: id = msg![env;request valueForHTTPHeaderField:agent_key];
    let agent = ns_string::to_rust_string(env, agent).into_owned();
    assert!(agent.contains(" iOS/") && agent.contains(" model/"));
    let explicit = ns_string::get_static_str(env, "client/7.0");
    () = msg![env;agent_context setValue:explicit forHTTPHeaderField:agent_key];
    let request = configuration_request(env, agent_context);
    let upper = ns_string::get_static_str(env, "User-Agent");
    let actual: id = msg![env;request valueForHTTPHeaderField:upper];
    assert_eq!(
        ns_string::to_rust_string(env, actual),
        "client/7.0",
        "default transport metadata must preserve caller headers"
    );
    () = msg![env;request setValue:actual forHTTPHeaderField:upper];
    () = msg![env;request addValue:explicit forHTTPHeaderField:agent_key];
    let actual: id = msg![env;request valueForHTTPHeaderField:upper];
    assert_eq!(
        ns_string::to_rust_string(env, actual),
        "client/7.0, client/7.0"
    );
    () = msg![env;request setValue:nil forHTTPHeaderField:upper];
    let removed: id = msg![env;request valueForHTTPHeaderField:agent_key];
    assert_eq!(removed, nil);
    release(env, agent_context);
    let context: id = msg_class![env;SSURLBagContext new];
    () = msg![env;context setBagType:2i32];
    () = msg![env;context setAllowedRetryCount:3i32];
    () = msg![env;context setUsesCachedBagsOnly:true];
    let upper = ns_string::get_static_str(env, "User-Agent");
    let lower = ns_string::get_static_str(env, "user-agent");
    let before = ns_string::get_static_str(env, "before");
    let after = ns_string::get_static_str(env, "after");
    () = msg![env;context setValue:before forHTTPHeaderField:upper];
    let snapshot: id = msg![env;context copy];
    () = msg![env;context setValue:after forHTTPHeaderField:upper];
    let value: id = msg![env;snapshot valueForHTTPHeaderField:lower];
    assert_eq!(ns_string::to_rust_string(env, value), "before");
    let other: id = msg![env;snapshot copy];
    let same: bool = msg![env;snapshot isEqual:other];
    assert!(same);
    let first_hash: u32 = msg![env;snapshot hash];
    let second_hash: u32 = msg![env;other hash];
    assert_eq!(first_hash, second_hash);
    let bag: id = msg_class![env;SSURLBag URLBagForContext:snapshot];
    let again: id = msg_class![env;SSURLBag URLBagForContext:other];
    assert_eq!(bag, again);
    let queue = env.objc.borrow::<Bag>(bag).queue;
    CI_BAG_QUEUE.store(queue.to_bits(), SeqCst);
    let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 24u32);
    let function = env.dyld.create_guest_function(
        &mut env.mem,
        "__CIStoreBagCompletion",
        &(ci_bag_completion as fn(&mut Environment, ConstVoidPtr, id, id)),
    );
    for mode in 0..3 {
        CI_BAG_ERROR.store(if mode == 2 { -999 } else { 3328 }, SeqCst);
        let count = CI_BAG_CALLBACKS.load(SeqCst);
        () = msg![env;queue setSuspended:true];
        let literal = env.mem.alloc(24).cast::<u32>();
        for (i, word) in [
            class.to_bits(),
            0,
            0,
            function.addr_with_thumb_bit(),
            descriptor.to_bits(),
            0x9532ac71,
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(literal + i as u32, word);
        }
        let block = literal.cast_const().cast::<std::ffi::c_void>();
        if mode == 1 {
            () = msg![env;bag loadValueForKey:lower completionBlock:block];
        } else {
            () = msg![env;bag loadWithCompletionBlock:block];
        }
        assert_eq!(
            CI_BAG_CALLBACKS.load(SeqCst),
            count,
            "completion ran inline under caller locks"
        );
        if mode == 2 {
            () = msg![env;bag invalidate];
        }
        env.mem.write(literal + 5, 0u32);
        env.mem.free(literal.cast());
        () = msg![env;queue setSuspended:false];
        let deadline = Instant::now() + Duration::from_secs(5);
        loop {
            crate::frameworks::foundation::ns_operation::pump(env);
            let pending: u32 = msg![env;queue operationCount];
            if pending == 0 {
                break;
            }
            assert!(Instant::now() < deadline);
            env.sleep(Duration::from_millis(2));
        }
        assert_eq!(
            CI_BAG_CALLBACKS.load(SeqCst),
            count + 1,
            "callback must complete exactly once"
        );
    }
    env.mem.free(descriptor.cast());
    let out = env.mem.alloc(4).cast::<id>();
    let value: id = msg![env;bag valueForKey:lower error:out];
    assert_eq!(value, nil);
    assert_ne!(env.mem.read(out), nil);
    env.mem.free(out.cast());
    () = msg_class![env;SSURLBag setURLBag:nil forContext:snapshot];
    let replacement: id = msg_class![env;SSURLBag URLBagForContext:snapshot];
    assert_ne!(
        replacement, bag,
        "clearing a cache entry must not leave a permanent nil bag"
    );
    for object in [context, snapshot, other] {
        release(env, object);
    }
    let recorder: id = msg_class![env;SSVPlayActivityController alloc];
    let recorder: id = msg![env;recorder initWithWritingStyle:7u32];
    let style: u32 = msg![env;recorder writingStyle];
    assert_eq!(style, 7);
    let queue = env.objc.borrow::<PlayActivityController>(recorder).queue;
    retain(env, queue);
    CI_BAG_QUEUE.store(queue.to_bits(), SeqCst);
    CI_BAG_ERROR.store(3328, SeqCst);
    let function = env.dyld.create_guest_function(
        &mut env.mem,
        "__CIPlayActivityCompletion",
        &(ci_play_activity_completion as fn(&mut Environment, ConstVoidPtr, id)),
    );
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 24u32);
    let literal = env.mem.alloc(24).cast::<u32>();
    for (i, word) in [
        class.to_bits(),
        0,
        0,
        function.addr_with_thumb_bit(),
        descriptor.to_bits(),
        0x9532ac71,
    ]
    .into_iter()
    .enumerate()
    {
        env.mem.write(literal + i as u32, word);
    }
    let count = CI_BAG_CALLBACKS.load(SeqCst);
    () = msg![env;queue setSuspended:true];
    let block = literal.cast_const().cast::<std::ffi::c_void>();
    () = msg![env;recorder recordPlayActivityEvents:nil withCompletionHandler:block];
    assert_eq!(CI_BAG_CALLBACKS.load(SeqCst), count);
    env.mem.write(literal + 5, 0u32);
    env.mem.free(literal.cast());
    release(env, recorder);
    // Queue/operation ownership must keep the copied callback alive even after
    // the controller is released.
    () = msg![env;queue setSuspended:false];
    let deadline = Instant::now() + Duration::from_secs(5);
    loop {
        crate::frameworks::foundation::ns_operation::pump(env);
        let pending: u32 = msg![env;queue operationCount];
        if pending == 0 {
            break;
        }
        assert!(Instant::now() < deadline);
        env.sleep(Duration::from_millis(2));
    }
    assert_eq!(CI_BAG_CALLBACKS.load(SeqCst), count + 1);
    env.mem.free(descriptor.cast());
    release(env, queue);
    release(env, pool);
    env.cpu.regs_mut().copy_from_slice(&saved);
    env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-STORE-SERVICES-TEST] native iOS27 context/header snapshots, case-insensitive lookup, cache equality/removal, independently copied deferred callbacks, NSError delivery, cancellation and no fabricated bag passed; privileged Apple store service/UI not certified");
}

fn ci_verify_bag_disk_cache(env:&mut Environment){
    let context:id=msg_class![env;SSURLBagContext contextWithBagType:79031i32];
    let key=ns_string::get_static_str(env,"publicConfigProbe");let value=ns_string::get_static_str(env,"public value");
    let dictionary:id=msg_class![env;NSDictionary dictionaryWithObject:value forKey:key];
    let now:f64=msg_class![env;NSDate timeIntervalSinceReferenceDate];save_disk_bag(env,context,dictionary,now);
    let bag:id=msg_class![env;SSURLBag alloc];let bag:id=msg![env;bag initWithURLBagContext:context];
    let restored:id=msg![env;bag existingBagDictionary];let same:bool=msg![env;dictionary isEqualToDictionary:restored];assert!(same);
    let network=env.options.network_access;env.options.network_access=false;
    let(restored,failure)=load_dictionary(env,bag);assert_ne!(restored,nil);assert_eq!(failure,nil);
    let different:id=msg_class![env;SSURLBagContext contextWithBagType:79032i32];
    let other:id=msg_class![env;SSURLBag alloc];let other:id=msg![env;other initWithURLBagContext:different];let restored:id=msg![env;other existingBagDictionary];assert_eq!(restored,nil);
    ()=msg![env;bag invalidate];let next:id=msg_class![env;SSURLBag alloc];let next:id=msg![env;next initWithURLBagContext:context];
    let restored:id=msg![env;next existingBagDictionary];assert_eq!(restored,nil);
    env.options.network_access=network;release(env,next);release(env,other);release(env,bag);
    log!("[CI-STORE-BAG-DISK] real plist persistence, replacement-controller restore, offline reads, context isolation and explicit invalidation passed");
}

static CI_ASSET_CALLBACKS: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
static CI_ASSET_ERROR: std::sync::atomic::AtomicI32 = std::sync::atomic::AtomicI32::new(-1000);
static CI_ASSET_QUEUE: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
fn ci_asset_completion(env: &mut Environment, block: ConstVoidPtr, failure: id) {
    let expected = CI_ASSET_ERROR.load(std::sync::atomic::Ordering::SeqCst);
    if expected == 0 {
        assert_eq!(failure, nil);
    } else {
        assert_ne!(
            failure, nil,
            "missing or invalid assets must not report a successful refresh"
        );
        let code: i32 = msg![env;failure code];
        assert_eq!(code, expected);
    }
    assert_eq!(env.mem.read(block.cast::<u32>() + 5), 0xa55e7ab1u32);
    let queue: id = msg_class![env;NSOperationQueue currentQueue];
    assert_ne!(queue, nil);
    retain(env, queue);
    CI_ASSET_QUEUE.store(queue.to_bits(), std::sync::atomic::Ordering::SeqCst);
    CI_ASSET_CALLBACKS.fetch_add(1, std::sync::atomic::Ordering::SeqCst);
}
fn ci_verify_asset_manifest(env: &mut Environment) {
    use std::{
        sync::atomic::Ordering::SeqCst,
        time::{Duration, Instant},
    };
    // A retained JSON graph must survive the parser's own autorelease pool.
    // This covers immutable/mutable roots, including
    // nested containers and both owned strings and autoreleased numbers.
    for options in [0u32, 1u32] {
        let pool: id = msg_class![env;NSAutoreleasePool new];
        let literal = br#"{"version":"retained","nested":[true,7,{"name":"child"}]}"#;
        let pointer = env.mem.alloc(literal.len() as u32);
        env.mem
            .bytes_at_mut(pointer.cast(), literal.len() as u32)
            .copy_from_slice(literal);
        let data: id = msg_class![env;NSData dataWithBytes:(pointer.cast_const().cast::<std::ffi::c_void>()) length:(literal.len() as u32)];
        env.mem.free(pointer.cast());
        let graph: id = msg_class![env;NSJSONSerialization JSONObjectWithData:data options:options error:(crate::mem::MutPtr::<id>::null())];
        retain(env, graph);
        release(env, pool);
        let key = ns_string::get_static_str(env, "version");
        let value: id = msg![env;graph objectForKey:key];
        assert_eq!(ns_string::to_rust_string(env, value), "retained");
        let key = ns_string::get_static_str(env, "nested");
        let array: id = msg![env;graph objectForKey:key];
        let boolean: id = msg![env;array objectAtIndex:0u32];
        let boolean: bool = msg![env;boolean boolValue];
        assert!(boolean);
        let child: id = msg![env;array objectAtIndex:2u32];
        let key = ns_string::get_static_str(env, "name");
        let value: id = msg![env;child objectForKey:key];
        assert_eq!(ns_string::to_rust_string(env, value), "child");
        release(env, graph);
    }
    let root = env
        .fs
        .home_directory()
        .join("Library/Caches/ci-original-assets");
    env.fs.create_dir_all(&root).unwrap();
    env.fs
        .write(root.join("index.js"), b"var assetFixture=42;")
        .unwrap();
    env.fs.create_dir_all(root.join("resources/localization/hash")).unwrap();
    env.fs.write(root.join("resources/localization/hash/en-us.json"),br#"{"label":"Offline"}"#).unwrap();
    let path = root.join("manifest.json");
    env.fs.write(&path,br#"{"name":"Fixture","version":"1.0","main":"index.js","extraInfo":{"source":"original"},"dependencies":{"resources/localization/hash/en-us.json":"979236b78e541ca195191fe2495e64fb"}}"#).unwrap();
    let text = ns_string::from_rust_string(env, path.as_str().to_owned());
    let url: id = msg_class![env;NSURL fileURLWithPath:text];
    release(env, text);
    let controller: id = msg_class![env;SSUpdatableAssetController alloc];
    let controller: id = msg![env;controller initWithBundledManifestURL:url];
    let manifest: id = msg![env;controller currentManifest];
    assert_ne!(manifest, nil);
    let version: id = msg![env;manifest version];
    assert_eq!(ns_string::to_rust_string(env, version), "1.0");
    let bootstrap: id = msg![env;manifest bootstrapAsset];
    let short_name=ns_string::get_static_str(env,"en-us.json");
    let full_name=ns_string::get_static_str(env,"resources/localization/hash/en-us.json");
    let alias=ns_string::get_static_str(env,"other/directory/en-us.json");
    let locale:id=msg![env;manifest assetWithName:short_name];assert_ne!(locale,nil);
    for name in [full_name,alias] {let found:id=msg![env;manifest assetWithName:name];assert_eq!(found,locale);}
    let name:id=msg![env;locale name];assert_eq!(ns_string::to_rust_string(env,name),"en-us.json");
    let source:id=msg![env;locale cacheURL];
    let localized:id=msg_class![env;NSString stringWithContentsOfURL:source encoding:4u32 error:(crate::mem::MutPtr::<id>::null())];
    assert_eq!(ns_string::to_rust_string(env,localized),r#"{"label":"Offline"}"#);
    let missing=ns_string::get_static_str(env,"missing.json");let missing:id=msg![env;manifest assetWithName:missing];assert_eq!(missing,nil);
    eprintln!("[CI-ASSET-NAMES] basename/full-path fallback preserves original nested URL and UTF8 resource content passed");
    let source: id = msg![env;bootstrap cacheURL];
    let bytes: id = msg_class![env;NSData dataWithContentsOfURL:source];
    assert_eq!(
        crate::frameworks::foundation::ns_data::to_rust_slice(env, bytes),
        b"var assetFixture=42;"
    );
    let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 24u32);
    let function = env.dyld.create_guest_function(
        &mut env.mem,
        "__CIAssetCompletion",
        &(ci_asset_completion as fn(&mut Environment, ConstVoidPtr, id)),
    );
    for phase in 0..4 {
        CI_ASSET_ERROR.store(
            match phase {
                0 => -1000,
                2 => -1017,
                _ => 0,
            },
            SeqCst,
        );
        if phase == 1 {
            () = msg![env;controller setManifestURL:url];
        }
        if phase == 2 {
            env.fs.write(&path,br#"{"name":"Fixture","version":"broken","main":"index.js","mainAssetMD5":true}"#).unwrap();
        }
        let literal = env.mem.alloc(24).cast::<u32>();
        for (i, word) in [
            class.to_bits(),
            0,
            0,
            function.addr_with_thumb_bit(),
            descriptor.to_bits(),
            0xa55e7ab1,
        ]
        .into_iter()
        .enumerate()
        {
            env.mem.write(literal + i as u32, word);
        }
        let count = CI_ASSET_CALLBACKS.load(SeqCst);
        if phase == 3 {
            () = msg![env;controller clearCache:(literal.cast_const().cast::<std::ffi::c_void>())];
        } else {
            () = msg![env;controller refreshCachedManifest:(literal.cast_const().cast::<std::ffi::c_void>())];
        }
        env.mem.free(literal.cast());
        assert_eq!(
            CI_ASSET_CALLBACKS.load(SeqCst),
            count,
            "refresh completion must be deferred"
        );
        let deadline = Instant::now() + Duration::from_secs(5);
        while CI_ASSET_CALLBACKS.load(SeqCst) == count {
            crate::frameworks::foundation::ns_operation::pump(env);
            assert!(Instant::now() < deadline);
            env.sleep(Duration::from_millis(2));
        }
        let queue = id::from_bits(CI_ASSET_QUEUE.swap(0, SeqCst));
        loop {
            let pending: u32 = msg![env;queue operationCount];
            if pending == 0 {
                break;
            }
            assert!(Instant::now() < deadline);
            env.sleep(Duration::from_millis(2));
        }
        release(env, queue);
        if phase == 1 {
            let refreshed: id = msg![env;controller newestCachedManifest];
            assert_ne!(refreshed, nil);
            let second: id = msg_class![env;SSUpdatableAssetController alloc];
            let second: id = msg![env;second initWithBundledManifestURL:url];
            () = msg![env;second setManifestURL:url];
            let persisted: id = msg![env;second newestCachedManifest];
            assert_ne!(
                persisted, nil,
                "actual downloaded file cache must survive controller replacement"
            );
            release(env, second);
        }
        if phase == 2 {
            let retained: id = msg![env;controller newestCachedManifest];
            assert_ne!(
                retained, nil,
                "failed refresh must preserve the previous complete cache"
            );
            let version: id = msg![env;retained version];
            assert_eq!(ns_string::to_rust_string(env, version), "1.0");
        }
        if phase == 3 {
            let cleared: id = msg![env;controller newestCachedManifest];
            assert_eq!(cleared, nil);
        }
    }
    env.mem.free(descriptor.cast());
    release(env, controller);
}
