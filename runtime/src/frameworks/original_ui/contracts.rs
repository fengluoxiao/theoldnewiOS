/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Interface ABI inventory, checked against the loaded original method tables.
use crate::objc::oldnewios_signature::encoding::{method_types, Kind};

pub(super) const C_ENTRYPOINTS: &[&str] = &[
    "_UIApplicationMain", "_UIGraphicsPushContext",
    "_UIGraphicsPopContext", "_UIGraphicsGetCurrentContext",
];

pub(super) const METHODS: &[(&str, bool, &str, &str)] = &[
    ("UIApplication", true, "sharedApplication", "@@:"),
    ("UIApplication", false, "windows", "@@:"),
    ("UIApplication", false, "_touchesEvent", "@@:"),
    ("UIApplication", false, "sendEvent:", "v@:@"),
    ("UIWindow", true, "keyWindow", "@@:"),
    ("UIWindow", false, "firstResponder", "@@:"),
    ("UIWindow", false, "convertPoint:fromWindow:", "{CGPoint=ff}@:{CGPoint=ff}@"),
    ("UIWindow", false, "hitTest:withEvent:", "@@:{CGPoint=ff}@"),
    ("UIEvent", false, "_setTimestamp:", "v@:d"),
    ("UITouchesEvent", false, "_addTouch:forDelayedDelivery:", "v@:@c"),
    ("UITouchesEvent", false, "_removeTouch:", "v@:@"),
    ("UITouch", false, "setWindow:", "v@:@"),
    ("UITouch", false, "setView:", "v@:@"),
    ("UITouch", false, "setPhase:", "v@:i"),
    ("UITouch", false, "phase", "i@:"),
    ("UITouch", false, "setTimestamp:", "v@:d"),
    ("UITouch", false, "setTapCount:", "v@:I"),
    ("UITouch", false, "_setType:", "v@:i"),
    ("UITouch", false, "_setPathIndex:", "v@:C"),
    ("UITouch", false, "_setPathIdentity:", "v@:C"),
    ("UITouch", false, "_setLocationInWindow:resetPrevious:", "v@:{CGPoint=ff}c"),
    ("UITouch", false, "_setIsFirstTouchForView:", "v@:c"),
    ("UITouch", false, "setMajorRadius:", "v@:f"),
    ("UITouch", false, "setMajorRadiusTolerance:", "v@:f"),
];

pub(super) fn compatible(actual: &str, expected: &str) -> Result<bool, String> {
    let actual = method_types(actual)?;
    let expected = method_types(expected)?;
    Ok(actual.len() == expected.len() && actual.iter().zip(&expected).all(|(a, b)| {
        if a.size != b.size || a.align != b.align { return false; }
        if a.kind == Kind::Object && b.kind == Kind::Object { return true; }
        // BOOL changed spelling between some compiler versions; both use one
        // byte here. Do not confuse arbitrary integer or float arguments.
        if b.encoding == "c" && a.encoding == "B" { return true; }
        a.encoding == b.encoding
    }))
}
