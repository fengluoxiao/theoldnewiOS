//! Native iOS27 launch-option and both legacy GameKit authentication contracts.
use crate::{
    dyld::HostFunction,
    frameworks::foundation::{ns_run_loop, ns_string},
    objc::{id, msg, msg_class, nil, release},
    Environment,
};
use std::sync::atomic::{AtomicU32, Ordering::SeqCst};
static COMPLETION: AtomicU32 = AtomicU32::new(0);
static HANDLER: AtomicU32 = AtomicU32::new(0);
static EXPECT_LOCAL: AtomicU32 = AtomicU32::new(0);
fn check(env: &mut Environment, error: id) {
    assert_eq!(error == nil, EXPECT_LOCAL.load(SeqCst) == 1);
    if error != nil {
        let code: i32 = msg![env;error code];
        assert_eq!(code, 6);
    }
}
fn complete(env: &mut Environment, _block: id, error: id) {
    check(env, error);
    COMPLETION.fetch_add(1, SeqCst);
}
fn handler(env: &mut Environment, _block: id, vc: id, error: id) {
    assert!(vc == nil);
    check(env, error);
    HANDLER.fetch_add(1, SeqCst);
}
fn block(env: &mut Environment, function: HostFunction) -> id {
    let class = env.objc.get_known_class("__NSStackBlock", &mut env.mem);
    let descriptor = env.mem.alloc(8).cast::<u32>();
    env.mem.write(descriptor, 0u32);
    env.mem.write(descriptor + 1, 20u32);
    let function = env
        .dyld
        .create_guest_function(&mut env.mem, "__CIProfileCallback", function);
    let block = env.mem.alloc(20).cast::<u32>();
    for (i, word) in [
        class.to_bits(),
        0,
        0,
        function.addr_with_thumb_bit(),
        descriptor.to_bits(),
    ]
    .into_iter()
    .enumerate()
    {
        env.mem.write(block + i as u32, word);
    }
    block.cast()
}
pub fn run(env: &mut Environment) {
    let mode = std::env::var("OLDNEWIOS_PROFILE_SELFTEST").unwrap();
    let local = mode != "default";
    EXPECT_LOCAL.store(u32::from(local), SeqCst);
    assert_eq!(
        env.options.device_family,
        Some(crate::window::DeviceFamily::iPhone5)
    );
    assert!(env.options.orientation_locked);
    assert!(!env.options.landscape_both_directions);
    assert!(!env.options.network_access);
    assert_eq!(env.options.fps_limit, Some(30.0));
    let expected = match mode.as_str() {
        "local-left" => crate::window::DeviceOrientation::LandscapeLeft,
        "local-right" => crate::window::DeviceOrientation::LandscapeRight,
        _ => crate::window::DeviceOrientation::Portrait,
    };
    assert_eq!(env.options.initial_orientation, expected);
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let player: id = msg_class![env;GKLocalPlayer localPlayer];
    let same: id = msg_class![env;GKLocalPlayer localPlayer];
    assert!(player == same);
    let auth: bool = msg![env;player isAuthenticated];
    assert_eq!(auth, local);
    let identity: id = msg![env;player playerID];
    assert_eq!(
        ns_string::to_rust_string(env, identity),
        if local {
            "OldNewiOS:local-player"
        } else {
            "GKLocalPlayer:touchHLE"
        }
    );
    let a = block(env, &(complete as fn(&mut Environment, id, id)));
    let b = block(env, &(handler as fn(&mut Environment, id, id, id)));
    () = msg![env;player authenticateWithCompletionHandler:a];
    () = msg![env;player setAuthenticateHandler:b];
    assert_eq!(COMPLETION.load(SeqCst), 0);
    assert_eq!(HANDLER.load(SeqCst), 0);
    // Callbacks must run after registration returns, through the real run loop.
    let run_loop: id = msg_class![env;NSRunLoop mainRunLoop];
    // NSTimer deliberately clamps zero delays to 100 microseconds. A first
    // iteration may precede that deadline; require eventual deferred delivery.
    let deadline = std::time::Instant::now() + std::time::Duration::from_secs(2);
    while COMPLETION.load(SeqCst) == 0 || HANDLER.load(SeqCst) == 0 {
        assert!(
            std::time::Instant::now() < deadline,
            "deferred GameKit authentication timed out"
        );
        ns_run_loop::run_run_loop_single_iteration(env, run_loop);
        env.sleep(std::time::Duration::from_millis(2));
    }
    assert_eq!(COMPLETION.load(SeqCst), 1);
    assert_eq!(HANDLER.load(SeqCst), 1);
    () = msg![env;player setAuthenticateHandler:nil];
    // The explicit local player must not turn online APIs into success.
    EXPECT_LOCAL.store(0, SeqCst);
    let name = ns_string::get_static_str(env, "ci-online-leaderboard");
    () = msg_class![env;GKLocalPlayer setDefaultLeaderboardIdentifier:name withCompletionHandler:a];
    assert_eq!(COMPLETION.load(SeqCst), 2);
    release(env, pool);
    eprintln!("[CI-PROFILE-TEST] native iOS27 persisted settings reach device, orientation, network and FPS options; asynchronous legacy and iOS6 authentication agree with explicit local identity; online services remain offline");
}
