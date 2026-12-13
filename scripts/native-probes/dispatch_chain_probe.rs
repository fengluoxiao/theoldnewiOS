//! CI-only bounded ancestry at the first real Objective-C recursion overflow.
use crate::{
    cpu::Cpu,
    objc::{id, SEL},
    Environment,
};
use std::{
    cell::RefCell,
    collections::{HashMap, HashSet},
};

#[derive(Clone, Copy)]
struct Frame {
    receiver: id,
    selector: SEL,
    sp: u32,
    lr: u32,
}
#[derive(Default)]
struct State {
    frames: HashMap<(usize, usize), Vec<Frame>>,
    reported: HashSet<usize>,
    startup_calls: HashMap<usize, u32>,
    asset_calls: HashMap<usize, u32>,
    contract_calls: HashMap<(usize, SEL, bool), u32>,
}
std::thread_local! {static STATE:RefCell<State>=RefCell::new(State::default());}
pub struct Guard {
    owner: usize,
    thread: usize,
}
impl Drop for Guard {
    fn drop(&mut self) {
        STATE.with(|state| {
            let mut state = state.borrow_mut();
            state
                .frames
                .get_mut(&(self.owner, self.thread))
                .unwrap()
                .pop();
        });
    }
}
pub fn enter(env: &Environment, owner: usize, receiver: id, selector: SEL, depth: usize) -> Guard {
    contract(env, owner, receiver, selector, false);
    let thread = env.current_thread;
    let frame = Frame {
        receiver,
        selector,
        sp: env.cpu.regs()[Cpu::SP],
        lr: env.cpu.regs()[Cpu::LR],
    };
    static TRACE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    if *TRACE.get_or_init(|| std::env::var_os("OLDNEWIOS_OBJC_STARTUP_TRACE").is_some()) {
        let number = STATE.with(|state| {
            let mut state = state.borrow_mut();
            let counter = state.startup_calls.entry(owner).or_default();
            *counter = counter.saturating_add(1);
            *counter
        });
        if number <= 2048 {
            eprintln!("[CI-OBJC-STARTUP] call={} thread={} receiver={:?} selector={} sp={:#010x} lr={:#010x}",
                number,thread,receiver,selector.as_str(&env.mem),frame.sp,frame.lr);
        }
        let name = selector.as_str(&env.mem);
        if matches!(
            name,
            "_loadApplicationFromUpdatableAssetsCache:"
                | "_startScriptContextWithURL:"
                | "currentManifest"
                | "newestCachedManifest"
                | "bootstrapAsset"
                | "cacheURL"
                | "refreshCachedManifest:"
                | "initWithApplication:mode:delegate:"
                | "_jsThreadMain"
                | "_sourceScheduledOnRunLoop:"
                | "_startWithURL:urlTrusted:"
                | "_startWithScript:scriptUrl:"
                | "evaluateFoundationJS"
                | "jsContext"
                | "evaluateScript:"
                | "evaluateScript:withSourceURL:"
                | "loadApplicationAfterUpdatableAssetsRefresh"
        ) {
            let count = STATE.with(|state| {
                let mut state = state.borrow_mut();
                let count = state.asset_calls.entry(owner).or_default();
                *count += 1;
                *count
            });
            if count <= 128 {
                eprintln!(
                    "[CI-ASSET-CALL] thread={} receiver={:?} selector={} r2={:#x} r3={:#x}",
                    thread,
                    receiver,
                    name,
                    env.cpu.regs()[2],
                    env.cpu.regs()[3]
                );
            }
        }
    }
    let snapshot = STATE.with(|state| {
        let mut state = state.borrow_mut();
        // Production stops dispatch at257; this observer never grows beyond
        // that bound and never changes the limit or the returned value.
        state.frames.entry((owner, thread)).or_default().push(frame);
        if depth > 256 && state.reported.insert(owner) {
            Some(state.frames[&(owner, thread)].clone())
        } else {
            None
        }
    });
    let guard = Guard { owner, thread };
    if let Some(frames) = snapshot {
        eprintln!(
            "[CI-DISPATCH-CHAIN] guest_thread={} depth={} frames={}",
            thread,
            depth,
            frames.len()
        );
        for (index, frame) in frames.into_iter().enumerate() {
            eprintln!(
                "[CI-DISPATCH-CHAIN] level={} receiver={:?} selector={} sp={:#010x} lr={:#010x}",
                index + 1,
                frame.receiver,
                frame.selector.as_str(&env.mem),
                frame.sp,
                frame.lr
            );
        }
    }
    guard
}

// Read only metadata around the real Foundation calls. Do not print cookie
// values or change the arguments, returned objects, or application state.
pub fn contract(env: &Environment, owner: usize, receiver: id, selector: SEL, returned: bool) {
    let name = selector.as_str(&env.mem);
    let document = matches!(name, "title" | "text" | "string" | "message" | "buttons" |
        "count" | "children" | "childElements" | "elementType" | "templateElement" |
        "dialogType" | "alertControllerWithTitle:message:preferredStyle:" |
        "initWithDOMElement:parent:elementFactory:" | "elementForDOMElement:parent:" |
        "shouldParseChildDOMElements" | "enumerateChildrenUsingBlock:" |
        "elementTypeByTagName:" | "setTabBarItems:" | "setViewControllers:animated:" |
        "setItems:animated:" | "setItems:" | "setChildren:" |
        "canShowRadio" | "canShowSubscriptionContent" | "canShowConnect" |
        "tabConfigurations" | "isRadioAvailable" | "supportedTabIdentifiersForTraitCollection:");
    if document && !receiver.is_null() {
        let class = crate::objc::ObjC::read_isa(receiver, &env.mem);
        let class_name = env.objc.try_get_class_name(class).unwrap_or("?");
        if class_name.starts_with("IK") || class_name.starts_with("SKUI") ||
            class_name.contains("TabBar") || class_name.contains("AlertController") ||
            class_name.contains("Availability") || class_name.contains("UserInterfaceStatus") ||
            class_name == "MusicStoreBag" {
            let count = STATE.with(|state| {
                let mut state = state.borrow_mut();
                let count = state.contract_calls.entry((owner,selector,returned)).or_default();
                *count += 1;
                *count
            });
            if count <= 80 {
                eprintln!("[CI-DOCUMENT] {} {} {:?} {} r0={:#x} r2={:#x} r3={:#x}",
                    if returned {"return"} else {"call"}, class_name, receiver, name,
                    env.cpu.regs()[0],env.cpu.regs()[2],env.cpu.regs()[3]);
            }
        }
        return;
    }
    if !matches!(
        name,
        "jsFoundation"
            | "setJsFoundation:"
            | "appContext"
            | "getCookieForURL:useSSCookieStorage:"
            | "setCookie:useSSCookieStorage:"
            | "initWithProperties:"
            | "cookieHeadersForURL:userIdentifier:"
            | "setCookies:forUserIdentifier:"
            | "rfc1123DateFormatter"
            | "dateFromString:"
            | "initWithBagContext:"
            | "URLBag"
            | "URLBagDictionary"
            | "bagDictionary"
            | "_updateBag:"
            | "_updateWithBag:"
            | "setJSValue:forProperty:"
            | "jsValueForProperty:"
            | "getBag"
            | "connectionTypeHeader"
            | "makeStoreXMLHttpRequest"
            | "initWithAppContext:jingleRequest:"
            | "open:::::"
            | "send:"
            | "_sendWithData:"
            | "setRequestReadyState:"
            | "setRequestStatusCode:"
            | "setRequestError:"
    ) {
        return;
    }
    let count = STATE.with(|state| {
        let mut state = state.borrow_mut();
        let count = state
            .contract_calls
            .entry((owner, selector, returned))
            .or_default();
        *count += 1;
        *count
    });
    if count > 12 {
        return;
    }
    let class = if receiver.is_null() {
        receiver
    } else {
        crate::objc::ObjC::read_isa(receiver, &env.mem)
    };
    eprintln!("[CI-FOUNDATION-CONTRACT] phase={} class={} selector={} receiver={:?} r0={:#x} r2={:#x} r3={:#x}",
        if returned { "return" } else { "call" },
        env.objc.try_get_class_name(class).unwrap_or("nil"), name, receiver,
        env.cpu.regs()[0], env.cpu.regs()[2], env.cpu.regs()[3]);
}
