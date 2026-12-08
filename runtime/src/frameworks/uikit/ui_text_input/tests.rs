/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use crate::objc::{msg_super, NSZonePtr};

#[derive(Default)]
struct Probe {
    text: String,
    changes: u32,
    veto: bool,
    last_range: Option<(u32, u32)>,
}
impl HostObject for Probe {}

pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation _OldNewIOSInputProbe: UIResponder
    + (id)allocWithZone:(NSZonePtr)_zone {
        env.objc.alloc_object(this, Box::<Probe>::default(), &mut env.mem)
    }
    - (bool)canBecomeFirstResponder { true }
    - (bool)canResignFirstResponder { !env.objc.borrow::<Probe>(this).veto }
    - (())insertText:(id)text {
        let text = ns_string::to_rust_string(env, text);
        env.objc.borrow_mut::<Probe>(this).text.push_str(&text);
    }
    - (())deleteBackward { env.objc.borrow_mut::<Probe>(this).text.pop(); }
    - (bool)textFieldShouldEndEditing:(id)_field { !env.objc.borrow::<Probe>(this).veto }
    - (bool)textField:(id)_field shouldChangeCharactersInRange:(NSRange)range replacementString:(id)_text {
        let probe = env.objc.borrow_mut::<Probe>(this);
        probe.last_range = Some((range.location, range.length));
        !probe.veto
    }
    - (bool)textView:(id)_view shouldChangeTextInRange:(NSRange)range replacementText:(id)_text {
        let probe = env.objc.borrow_mut::<Probe>(this);
        probe.last_range = Some((range.location, range.length));
        !probe.veto
    }
    - (bool)searchBar:(id)_bar shouldChangeTextInRange:(NSRange)range replacementText:(id)_text {
        let probe = env.objc.borrow_mut::<Probe>(this);
        probe.last_range = Some((range.location, range.length));
        !probe.veto
    }
    - (())editingChanged:(id)_sender {
        env.objc.borrow_mut::<Probe>(this).changes += 1;
    }
    - (())textViewDidChange:(id)_sender {
        env.objc.borrow_mut::<Probe>(this).changes += 1;
    }
    - (())searchBar:(id)_sender textDidChange:(id)_text {
        env.objc.borrow_mut::<Probe>(this).changes += 1;
    }
    @end
};

fn text(env: &mut Environment, view: id) -> String {
    let value: id = msg![env; view text];
    ns_string::to_rust_string(env, value).into_owned()
}
fn insert_value(env: &mut Environment, view: id, value: &str) {
    let value = ns_string::from_rust_string(env, value.into());
    () = msg![env; view insertText:value];
    release(env, value);
}
fn new_control(env: &mut Environment, name: &str) -> id {
    let class = env.objc.get_known_class(name, &mut env.mem);
    let view: id = msg![env; class alloc];
    let frame = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 240.0,
            height: 60.0,
        },
    };
    msg![env; view initWithFrame:frame]
}

#[test]
fn oldnewios_shared_editor_three_controls_selection_composition_and_delegate_veto() {
    let mut env = Environment::new_without_app(
        Default::default(),
        crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
    )
    .unwrap();
    let env = &mut env;
    let pool: id = msg_class![env; NSAutoreleasePool new];
    for name in ["UITextField", "UITextView", "UISearchBar"] {
        let view = new_control(env, name);
        let probe: id = msg_class![env; _OldNewIOSInputProbe new];
        () = msg![env; view setDelegate:probe];
        if name == "UITextField" {
            let action = env
                .objc
                .register_host_selector("editingChanged:".into(), &mut env.mem);
            () = msg![env; view addTarget:probe action:action forControlEvents:(1u32 << 17)];
        }
        assert!(msg![env; view becomeFirstResponder]);
        dispatch(env, TextInputEvent::Text("A🦜B".into()));
        assert_eq!(text(env, view), "A🦜B", "{name}");
        let range = NSRange {
            location: 1,
            length: 2,
        };
        () = msg![env; view setSelectedRange:range];
        dispatch(env, TextInputEvent::Text("玩家".into()));
        assert_eq!(text(env, view), "A玩家B", "selection replacement: {name}");
        assert_eq!(env.objc.borrow::<Probe>(probe).last_range, Some((1, 2)));
        let selection: id = msg![env; view selectedTextRange];
        let empty: bool = msg![env; selection isEmpty];
        assert!(empty);
        let cursor: id = msg![env; selection start];
        let start: id = msg![env; view beginningOfDocument];
        let distance: i32 = msg![env; view offsetFromPosition:start toPosition:cursor];
        assert_eq!(distance, 3);
        let selected = NSRange {
            location: 0,
            length: 0,
        };
        let composing = ns_string::get_static_str(env, "ni");
        () = msg![env; view setMarkedText:composing selectedRange:selected];
        assert_eq!(text(env, view), "A玩家niB");
        assert_ne!(marked_range(env, view), nil);
        let composing = ns_string::get_static_str(env, "你");
        let selected = NSRange {
            location: 1,
            length: 0,
        };
        () = msg![env; view setMarkedText:composing selectedRange:selected];
        assert_eq!(text(env, view), "A玩家你B");
        insert_value(env, view, "你好");
        assert_eq!(text(env, view), "A玩家你好B");
        assert_eq!(marked_range(env, view), nil);
        dispatch(env, TextInputEvent::Backspace);
        assert_eq!(text(env, view), "A玩家你B");
        let old = text(env, view);
        env.objc.borrow_mut::<Probe>(probe).veto = true;
        insert_value(env, view, "禁止");
        assert_eq!(text(env, view), old, "delegate veto: {name}");
        env.objc.borrow_mut::<Probe>(probe).veto = false;
        assert!(env.objc.borrow::<Probe>(probe).changes >= 5);
        // A position from another editor must not corrupt this editor's selection.
        let other = new_control(env, "UITextField");
        let other_pos: id = msg![env; other beginningOfDocument];
        let invalid: id = msg![env; view textRangeFromPosition:start toPosition:other_pos];
        assert_eq!(invalid, nil);
        let invalid = NSRange {
            location: u32::MAX,
            length: 2,
        };
        () = msg![env; view setSelectedRange:invalid];
        assert_eq!(text(env, view), old);
        assert!(msg![env; view resignFirstResponder]);
        release(env, other);
        release(env, view);
        release(env, probe);
    }
    release(env, pool);
}

#[test]
fn oldnewios_keyinput_custom_responder_and_focus_handoff() {
    let mut env = Environment::new_without_app(
        Default::default(),
        crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
    )
    .unwrap();
    let env = &mut env;
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let a = new_control(env, "UITextField");
    let b = new_control(env, "UITextView");
    let probe: id = msg_class![env; _OldNewIOSInputProbe new];
    () = msg![env; a setDelegate:probe];
    assert!(msg![env; a becomeFirstResponder]);
    env.objc.borrow_mut::<Probe>(probe).veto = true;
    assert!(!msg![env; b becomeFirstResponder]);
    assert_eq!(env.framework_state.uikit.ui_responder.first_responder, a);
    env.objc.borrow_mut::<Probe>(probe).veto = false;
    assert!(msg![env; b becomeFirstResponder]);
    dispatch(env, TextInputEvent::Text("line".into()));
    dispatch(env, TextInputEvent::Return);
    dispatch(env, TextInputEvent::Text("two".into()));
    assert_eq!(text(env, b), "line\ntwo");
    assert_eq!(text(env, a), "");
    assert!(msg![env; probe becomeFirstResponder]);
    dispatch(env, TextInputEvent::Text("自定义🦜".into()));
    dispatch(env, TextInputEvent::Backspace);
    dispatch(env, TextInputEvent::Return);
    assert_eq!(env.objc.borrow::<Probe>(probe).text, "自定义\n");
    release(env, probe); // deallocation clears a custom UIResponder's focus
    assert_eq!(env.framework_state.uikit.ui_responder.first_responder, nil);
    dispatch(env, TextInputEvent::Text("ignored".into()));
    release(env, a);
    release(env, b);
    release(env, pool);
}
