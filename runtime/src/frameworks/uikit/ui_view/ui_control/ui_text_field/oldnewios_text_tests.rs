/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;

#[test]
fn oldnewios_text_input_unicode_roundtrip() {
    let mut env = Environment::new_without_app(
        Default::default(),
        crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1)),
    )
    .unwrap();
    let env = &mut env;
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let field: id = msg_class![env; UITextField alloc];
    let rect = CGRect {
        origin: CGPoint { x: 0.0, y: 0.0 },
        size: CGSize {
            width: 160.0,
            height: 30.0,
        },
    };
    let field: id = msg![env; field initWithFrame:rect];
    handle_text(env, field, "玩家🦜".to_string());
    let text: id = msg![env; field text];
    assert_eq!(ns_string::to_rust_string(env, text), "玩家🦜");
    handle_backspace(env, field);
    let text: id = msg![env; field text];
    assert_eq!(ns_string::to_rust_string(env, text), "玩家");
    handle_text(env, field, "一号".to_string());
    let text: id = msg![env; field text];
    assert_eq!(ns_string::to_rust_string(env, text), "玩家一号");
    for _ in 0..5 {
        handle_backspace(env, field);
    }
    let text: id = msg![env; field text];
    assert_eq!(ns_string::to_rust_string(env, text), "");
    release(env, field);
    release(env, pool);
}
