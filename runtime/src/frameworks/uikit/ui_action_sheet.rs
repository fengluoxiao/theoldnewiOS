/*
 * This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/.
 */
//! `UIActionSheet`.

use crate::frameworks::core_graphics::{CGPoint, CGRect, CGSize};
use crate::frameworks::foundation::ns_string;
use crate::frameworks::foundation::NSUInteger;
use crate::frameworks::uikit::{ui_text_input::responds, ui_view::UIViewHostObject};
use crate::objc::{
    id, impl_HostObject_with_superclass, msg, msg_class, msg_super, nil, objc_classes, release,
    retain, ClassExports, NSZonePtr,
};
use crate::Environment;

#[derive(Default)]
struct UIActionSheetHostObject {
    superclass: UIViewHostObject,
    backdrop: id,       // The presenting view owns this; it owns the sheet as a child.
    generated: Vec<id>, // Subviews owned by UIView, excluding caller content.
    delegate: id,
    title: id,
    /// NSMutableArray* of NSString* button titles
    button_titles: id,
    cancel_button_index: i32,
    destructive_button_index: i32,
    /// Tag for app use
    tag: i32,
    visible: bool,
    action_sheet_style: i32,
}
impl_HostObject_with_superclass!(UIActionSheetHostObject);

fn present(env: &mut Environment, this: id, view: id) {
    if env.objc.borrow::<UIActionSheetHostObject>(this).visible {
        return;
    }
    let mut parent = view;
    if parent != nil {
        let window: id = msg![env;parent window];
        if window != nil {
            parent = window;
        }
    } else {
        let app: id = msg_class![env;UIApplication sharedApplication];
        parent = msg![env;app keyWindow];
    }
    if parent == nil {
        return;
    }
    let bounds: CGRect = msg![env;parent bounds];
    if bounds.size.width <= 0.0 || bounds.size.height <= 0.0 {
        return;
    }
    retain(env, this);
    let delegate = env.objc.borrow::<UIActionSheetHostObject>(this).delegate;
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).visible = true;
    if responds(env, delegate, "willPresentActionSheet:") {
        () = msg![env;delegate willPresentActionSheet:this];
    }
    if !env.objc.borrow::<UIActionSheetHostObject>(this).visible {
        release(env, this);
        return;
    }
    let generated = std::mem::take(
        &mut env
            .objc
            .borrow_mut::<UIActionSheetHostObject>(this)
            .generated,
    );
    for child in generated {
        () = msg![env;child removeFromSuperview];
    }
    let children: id = msg![env;this subviews];
    let count: u32 = msg![env;children count];
    let mut content_bottom = 0.0f32;
    for index in 0..count {
        let child: id = msg![env;children objectAtIndex:index];
        let frame: CGRect = msg![env;child frame];
        content_bottom = content_bottom.max(frame.origin.y + frame.size.height);
    }
    let title = env.objc.borrow::<UIActionSheetHostObject>(this).title;
    let text = if title == nil {
        String::new()
    } else {
        ns_string::to_rust_string(env, title).into_owned()
    };
    let title_height = if text.is_empty() {
        0.0
    } else {
        (text.lines().count().max(1) as f32) * 22.0 + 12.0
    };
    let buttons = env
        .objc
        .borrow::<UIActionSheetHostObject>(this)
        .button_titles;
    let n: u32 = msg![env;buttons count];
    let requested: CGRect = msg![env;this bounds];
    let button_top = content_bottom.max(title_height) + 8.0;
    let height = requested
        .size
        .height
        .max(button_top + n as f32 * 48.0 + 8.0)
        .min(bounds.size.height);
    let width = bounds.size.width;
    let frame = CGRect {
        origin: CGPoint {
            x: bounds.origin.x,
            y: bounds.origin.y + bounds.size.height - height,
        },
        size: CGSize { width, height },
    };
    () = msg![env;this setFrame:frame];
    let white: id = msg_class![env;UIColor whiteColor];
    () = msg![env;this setBackgroundColor:white];
    if !text.is_empty() {
        let label: id = msg_class![env;UILabel alloc];
        let rect = CGRect {
            origin: CGPoint { x: 8.0, y: 4.0 },
            size: CGSize {
                width: width - 16.0,
                height: title_height,
            },
        };
        let label: id = msg![env;label initWithFrame:rect];
        () = msg![env;label setText:title];
        () = msg![env;label setNumberOfLines:0i32];
        () = msg![env;label setTextAlignment:1i32];
        () = msg![env;this addSubview:label];
        env.objc
            .borrow_mut::<UIActionSheetHostObject>(this)
            .generated
            .push(label);
        release(env, label);
    }
    let selector = env
        .objc
        .register_host_selector("_oldNewIOSSheetButton:".into(), &mut env.mem);
    for index in 0..n {
        let button: id = msg_class![env;UIButton buttonWithType:1i32];
        let title: id = msg![env;buttons objectAtIndex:index];
        let rect = CGRect {
            origin: CGPoint {
                x: 8.0,
                y: button_top + index as f32 * 48.0,
            },
            size: CGSize {
                width: width - 16.0,
                height: 44.0,
            },
        };
        () = msg![env;button setFrame:rect];
        () = msg![env;button setTitle:title forState:0u32];
        () = msg![env;button setTag:(index as i32)];
        () = msg![env;button addTarget:this action:selector forControlEvents:0x40u32];
        () = msg![env;this addSubview:button];
        env.objc
            .borrow_mut::<UIActionSheetHostObject>(this)
            .generated
            .push(button);
    }
    let overlay: id = msg_class![env;UIControl alloc];
    let overlay: id = msg![env;overlay initWithFrame:bounds];
    let shade: id = msg_class![env;UIColor colorWithWhite:0.0f32 alpha:0.35f32];
    () = msg![env;overlay setBackgroundColor:shade];
    let cancel = env
        .objc
        .register_host_selector("_oldNewIOSSheetBackground:".into(), &mut env.mem);
    () = msg![env;overlay addTarget:this action:cancel forControlEvents:0x40u32];
    () = msg![env;overlay addSubview:this];
    () = msg![env;parent addSubview:overlay];
    env.objc
        .borrow_mut::<UIActionSheetHostObject>(this)
        .backdrop = overlay;
    release(env, overlay);
    if responds(env, delegate, "didPresentActionSheet:") {
        () = msg![env;delegate didPresentActionSheet:this];
    }
    release(env, this);
}
fn dismiss(env: &mut Environment, this: id, index: i32, clicked: bool) {
    let host = env.objc.borrow_mut::<UIActionSheetHostObject>(this);
    if !host.visible {
        return;
    }
    host.visible = false;
    let delegate = host.delegate;
    let backdrop = host.backdrop;
    host.backdrop = nil;
    retain(env, this);
    retain(env, delegate);
    retain(env, backdrop);
    if clicked && responds(env, delegate, "actionSheet:clickedButtonAtIndex:") {
        () = msg![env;delegate actionSheet:this clickedButtonAtIndex:index];
    }
    if responds(env, delegate, "actionSheet:willDismissWithButtonIndex:") {
        () = msg![env;delegate actionSheet:this willDismissWithButtonIndex:index];
    }
    () = msg![env;this removeFromSuperview];
    if backdrop != nil {
        () = msg![env;backdrop removeFromSuperview];
    }
    if responds(env, delegate, "actionSheet:didDismissWithButtonIndex:") {
        () = msg![env;delegate actionSheet:this didDismissWithButtonIndex:index];
    }
    release(env, delegate);
    release(env, backdrop);
    release(env, this);
}

pub const CLASSES: ClassExports = objc_classes! {

(env, this, _cmd);

@implementation UIActionSheet: UIView

+ (id)allocWithZone:(NSZonePtr)_zone {
    let host_object = Box::new(UIActionSheetHostObject {
        superclass: Default::default(),
        backdrop: nil,
        generated: Vec::new(),
        delegate: nil,
        title: nil,
        button_titles: nil,
        cancel_button_index: -1,
        destructive_button_index: -1,
        tag: 0,
        visible: false,
        action_sheet_style: -1,
    });
    env.objc.alloc_object(this, host_object, &mut env.mem)
}

// MARK: - Designated initializer

- (id)initWithTitle:(id)title               // NSString*
           delegate:(id)delegate
  cancelButtonTitle:(id)cancel_title        // NSString*
destructiveButtonTitle:(id)destructive_title // NSString*
  otherButtonTitles:(id)other_titles {      // NSString*, ..., nil  (varargs stub)
    let this:id=msg_super![env;this initWithFrame:(CGRect::default())];
    // Initialise button array.
    let buttons: id = msg_class![env; NSMutableArray new];
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).button_titles = buttons;

    // Set title.
    retain(env, title);
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).title = title;

    // Set delegate.
    retain(env, delegate);
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).delegate = delegate;

    // Add destructive button first (index 0 when present), matching UIKit.
    if destructive_title != nil {
        let idx: NSUInteger = msg![env; buttons count];
        let _: () = msg![env; buttons addObject:destructive_title];
        env.objc.borrow_mut::<UIActionSheetHostObject>(this).destructive_button_index =
            idx as i32;
    }

    // Add the first "other" button if provided (varargs not supported here;
    // callers wanting more buttons should use addButtonWithTitle: afterwards).
    if other_titles != nil {
        let _: () = msg![env; buttons addObject:other_titles];
    }

    // Add cancel button last, matching UIKit behaviour.
    if cancel_title != nil {
        let idx: NSUInteger = msg![env; buttons count];
        let _: () = msg![env; buttons addObject:cancel_title];
        env.objc.borrow_mut::<UIActionSheetHostObject>(this).cancel_button_index =
            idx as i32;
    }

    this
}

- (())dealloc {
    let host = env.objc.borrow::<UIActionSheetHostObject>(this);
    let (delegate, title, button_titles) =
        (host.delegate, host.title, host.button_titles);
    release(env, delegate);
    release(env, title);
    release(env, button_titles);
    msg_super![env; this dealloc]
}

// MARK: - Delegate

- (id)delegate {
    env.objc.borrow::<UIActionSheetHostObject>(this).delegate
}

- (())setDelegate:(id)delegate {
    let old = env.objc.borrow::<UIActionSheetHostObject>(this).delegate;
    retain(env, delegate);
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).delegate = delegate;
    release(env, old);
}

// MARK: - Title

- (id)title {
    env.objc.borrow::<UIActionSheetHostObject>(this).title
}

- (())setTitle:(id)title {
    let old = env.objc.borrow::<UIActionSheetHostObject>(this).title;
    retain(env, title);
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).title = title;
    release(env, old);
}

// MARK: - Tag

- (i32)tag {
    env.objc.borrow::<UIActionSheetHostObject>(this).tag
}

- (())setTag:(i32)tag {
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).tag = tag;
}

// MARK: - Buttons

- (NSUInteger)addButtonWithTitle:(id)title { // NSString* -> NSInteger (button index)
    let mut buttons = env.objc.borrow::<UIActionSheetHostObject>(this).button_titles;
    if buttons==nil {
        buttons=msg_class![env;NSMutableArray new];
        env.objc.borrow_mut::<UIActionSheetHostObject>(this).button_titles=buttons;
    }
    let idx: NSUInteger = msg![env; buttons count];
    let _: () = msg![env; buttons addObject:title];
    idx
}

- (NSUInteger)numberOfButtons {
    let buttons = env.objc.borrow::<UIActionSheetHostObject>(this).button_titles;
    msg![env; buttons count]
}

- (i32)actionSheetStyle {
    env.objc.borrow::<UIActionSheetHostObject>(this).action_sheet_style
}

- (())setActionSheetStyle:(i32)style {
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).action_sheet_style = style;
}

- (id)buttonTitleAtIndex:(NSUInteger)index { // NSString*
    let buttons = env.objc.borrow::<UIActionSheetHostObject>(this).button_titles;
    let count: NSUInteger = msg![env; buttons count];
    if index >= count {
        return nil;
    }
    msg![env; buttons objectAtIndex:index]
}

// MARK: - Special button indices

- (i32)cancelButtonIndex {
    env.objc.borrow::<UIActionSheetHostObject>(this).cancel_button_index
}

- (())setCancelButtonIndex:(i32)index {
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).cancel_button_index = index;
}

- (i32)destructiveButtonIndex {
    env.objc.borrow::<UIActionSheetHostObject>(this).destructive_button_index
}

- (())setDestructiveButtonIndex:(i32)index {
    env.objc.borrow_mut::<UIActionSheetHostObject>(this).destructive_button_index = index;
}

- (i32)firstOtherButtonIndex {
    // First button that is neither cancel nor destructive.
    let host = env.objc.borrow::<UIActionSheetHostObject>(this);
    let buttons = host.button_titles;
    let cancel = host.cancel_button_index;
    let destructive = host.destructive_button_index;
    let count: NSUInteger = msg![env; buttons count];
    for i in 0..count {
        let i_signed = i as i32;
        if i_signed != cancel && i_signed != destructive {
            return i_signed;
        }
    }
    -1
}

// MARK: - Visibility

- (bool)isVisible {
    env.objc.borrow::<UIActionSheetHostObject>(this).visible
}

// MARK: - Presentation
// Present caller-supplied content and buttons until actual dismissal.

- (())showInView:(id)view {
    present(env,this,view);
}

- (())showFromToolbar:(id)_toolbar {
    present(env,this,_toolbar);
}

- (())showFromTabBar:(id)_tab_bar {
    present(env,this,_tab_bar);
}

- (())showFromBarButtonItem:(id)_item animated:(bool)_animated {
    present(env,this,nil);
}

- (())showFromRect:(CGRect)_rect inView:(id)view animated:(bool)_animated {
    present(env,this,view);
}

// MARK: - Dismissal

- (())dismissWithClickedButtonIndex:(NSUInteger)index animated:(bool)_animated {
    dismiss(env,this,index as i32,false);
}

- (())dismissDidClickedButtonIndex:(NSUInteger)index {
    dismiss(env,this,index as i32,true);
}

// Private helper — dismiss via cancel button (or index 0 as fallback).
- (())_touchHLE_dismiss {
    let cancel=env.objc.borrow::<UIActionSheetHostObject>(this).cancel_button_index;
    dismiss(env,this,cancel,false);
}

- (())_oldNewIOSSheetButton:(id)sender {
    let index:i32=msg![env;sender tag];dismiss(env,this,index,true);
}
- (())_oldNewIOSSheetBackground:(id)_sender {
    let index=env.objc.borrow::<UIActionSheetHostObject>(this).cancel_button_index;
    if index>=0 {dismiss(env,this,index,false);}
}

@end

};
