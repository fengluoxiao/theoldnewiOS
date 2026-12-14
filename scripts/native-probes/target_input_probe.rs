//! CI-only ordinary touch events located from the live, visible guest view tree.
use super::UIViewHostObject;
use crate::{
    frameworks::core_graphics::{CGPoint, CGRect},
    objc::{id, msg, nil, ObjC},
    Environment,
};
use std::{
    sync::{Mutex, OnceLock},
    time::{Duration, Instant},
};
#[derive(Clone)]
struct Target {
    seconds: f64,
    class: String,
    descendant: Option<String>,
    titles: Vec<String>,
    occurrence: usize,
    done: bool,
}
struct Driver {
    started: Instant,
    checked: Instant,
    targets: Vec<Target>,
}
static DRIVER: OnceLock<Option<Mutex<Driver>>> = OnceLock::new();
fn find(
    env: &mut Environment,
    view: id,
    target: &Target,
    within: bool,
    remaining: &mut usize,
) -> Option<id> {
    let h = env.objc.borrow::<UIViewHostObject>(view);
    let children = h.subviews.clone();
    let hidden: bool = msg![env;view isHidden];
    let alpha: f32 = msg![env;view alpha];
    if hidden || alpha <= 0.01 {
        return None;
    }
    let class = env.objc.get_class_name(ObjC::read_isa(view, &env.mem));
    let bar_item = class == "UIBarButtonItem";
    let matches = class == target.class;
    if (matches && target.descendant.is_none())
        || (within && target.descendant.as_deref() == Some(class))
    {
        let bounds: CGRect = msg![env;view bounds];
        if bounds.size.width > 0.0 && bounds.size.height > 0.0 {
            if !target.titles.is_empty() {
                if !env
                    .objc
                    .class_has_method_named(ObjC::read_isa(view, &env.mem), "title")
                {
                    return None;
                }
                let mut title: id = msg![env;view title];
                // System items can draw localized text without a custom title.
                if title == nil && bar_item {
                    let label: id = msg![env;view label];
                    if label != nil {
                        let hidden: bool = msg![env;label isHidden];
                        if !hidden { title = msg![env;label text]; }
                    }
                }
                if title == nil {
                    return None;
                }
                let title = crate::frameworks::foundation::ns_string::to_rust_string(env, title);
                if !target.titles.iter().any(|t| t.as_str() == title.as_ref()) {
                    return None;
                }
            }
            if *remaining == 0 {
                return Some(view);
            }
            *remaining -= 1;
        }
    }
    for child in children {
        if let Some(found) = find(env, child, target, within || matches, remaining) {
            return Some(found);
        }
    }
    None
}
pub(super) fn poll(env: &mut Environment) {
    let Some(lock) = DRIVER.get_or_init(|| {
        let input = std::env::var("OLDNEWIOS_PROBE_TARGETS").ok()?;
        let parsed = plist::Value::from_reader(std::io::Cursor::new(input.as_bytes())).ok()?;
        let targets = parsed
            .as_array()?
            .iter()
            .filter_map(|t| {
                let t = t.as_dictionary()?;
                Some(Target {
                    seconds: t
                        .get("seconds")?
                        .as_real()
                        .or_else(|| t.get("seconds")?.as_unsigned_integer().map(|v| v as f64))?,
                    class: t.get("view_class")?.as_string()?.into(),
                    descendant: t
                        .get("descendant_class")
                        .and_then(|v| v.as_string())
                        .map(str::to_owned),
                    done: false,
                    titles: t
                        .get("titles")
                        .and_then(|v| v.as_array())
                        .map(|a| {
                            a.iter()
                                .filter_map(|v| v.as_string().map(str::to_owned))
                                .collect()
                        })
                        .unwrap_or_default(),
                    occurrence: t
                        .get("occurrence")
                        .and_then(|v| v.as_unsigned_integer())
                        .unwrap_or(0) as usize,
                })
            })
            .collect();
        Some(Mutex::new(Driver {
            started: Instant::now(),
            checked: Instant::now() - Duration::from_secs(1),
            targets,
        }))
    }) else {
        return;
    };
    let (elapsed, due) = {
        let mut d = lock.lock().unwrap();
        if d.checked.elapsed() < Duration::from_millis(250) {
            return;
        }
        d.checked = Instant::now();
        let elapsed = d.started.elapsed().as_secs_f64();
        let due = d
            .targets
            .iter()
            .enumerate()
            .filter(|(_, t)| !t.done && elapsed >= t.seconds)
            .map(|(i, t)| (i, t.clone()))
            .collect::<Vec<_>>();
        (elapsed, due)
    };
    for (index, target) in due {
        let windows = env.framework_state.uikit.ui_view.ui_window.windows.clone();
        let mut remaining = target.occurrence;
        let found = windows.iter().find_map(|&window| {
            find(env, window, &target, false, &mut remaining).map(|view| (window, view))
        });
        if let Some((window, view)) = found {
            let bounds: CGRect = msg![env;view bounds];
            let center = CGPoint {
                x: bounds.origin.x + bounds.size.width / 2.0,
                y: bounds.origin.y + bounds.size.height / 2.0,
            };
            let point: CGPoint = msg![env;view convertPoint:center toView:window];
            let viewport: CGRect = msg![env;window bounds];
            let x = (point.x - viewport.origin.x) / viewport.size.width;
            let y = (point.y - viewport.origin.y) / viewport.size.height;
            if !(0.0..=1.0).contains(&x) || !(0.0..=1.0).contains(&y) {
                continue;
            }
            let hit: id = msg![env;window hitTest:point withEvent:nil];
            if hit == nil {
                continue;
            }
            // A positive-size/offscreen sibling is not an actionable target.
            // Deliver only if hit testing resolves to the target or its child.
            let mut ancestor = hit;
            while ancestor != nil && ancestor != view {
                ancestor = env.objc.borrow::<UIViewHostObject>(ancestor).superview;
            }
            if ancestor != view {
                continue;
            }
            let hit_class = env
                .objc
                .get_class_name(ObjC::read_isa(hit, &env.mem))
                .to_owned();
            let Ok(queue) = std::env::var("OLDNEWIOS_PROBE_TARGET_POINT") else {
                continue;
            };
            let queue = std::path::PathBuf::from(queue);
            let incoming = queue.with_extension("incoming");
            if queue.exists() {
                continue;
            }
            if std::fs::write(&incoming, format!("[{},{}]", x, y)).is_err()
                || std::fs::rename(&incoming, &queue).is_err()
            {
                continue;
            }
            lock.lock().unwrap().targets[index].done = true;
            log!(
                "[CI-TARGET-INPUT] class={} hit={} x={} y={} seconds={} occurrence={}",
                target.class,
                hit_class,
                x,
                y,
                elapsed,
                target.occurrence
            );
        } else if elapsed > target.seconds + 30.0 {
            lock.lock().unwrap().targets[index].done = true;
            log!("[CI-TARGET-MISSED] no visible {}", target.class);
        }
    }
}
