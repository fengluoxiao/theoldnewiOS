/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Shared UIKeyInput routing and UTF-16 editing for guest UIKit controls.
use super::ui_view::UIViewHostObject;
use crate::frameworks::foundation::{ns_string, NSInteger, NSRange};
use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject,
};
use crate::window::TextInputEvent;
use crate::Environment;
use std::ops::Range;

#[derive(Default)]
pub(crate) struct Editor {
    selected: Option<Range<u32>>,
    marked: Option<Range<u32>>,
    input_delegate: id, // weak, as specified by UITextInput
    updating: bool,
}

#[derive(Clone, Copy, PartialEq, Eq)]
pub(crate) enum Kind {
    Field,
    View,
    Search,
}

pub(crate) fn responds(env: &mut Environment, object: id, name: &str) -> bool {
    if object == nil {
        return false;
    }
    let selector = env.objc.register_host_selector(name.into(), &mut env.mem);
    msg![env; object respondsToSelector:selector]
}

pub(crate) fn dispatch(env: &mut Environment, event: TextInputEvent) {
    let responder = env.framework_state.uikit.ui_responder.first_responder;
    if responder == nil {
        return;
    }
    retain(env, responder);
    match event {
        TextInputEvent::Backspace if responds(env, responder, "deleteBackward") => {
            () = msg![env; responder deleteBackward];
        }
        TextInputEvent::Text(text) if responds(env, responder, "insertText:") => {
            let value = ns_string::from_rust_string(env, text);
            () = msg![env; responder insertText:value];
            release(env, value);
        }
        TextInputEvent::Return if responds(env, responder, "insertText:") => {
            let value = ns_string::get_static_str(env, "\n");
            () = msg![env; responder insertText:value];
        }
        _ => {}
    }
    release(env, responder);
}

fn keyboard(env: &mut Environment, visible: bool) {
    if env.window.is_some() {
        env.on_parent_stack_in_coroutine(move |window, _| {
            if visible {
                window.start_text_input();
            } else {
                window.stop_text_input();
            }
        });
    }
}

/// Hardware-keyboard responders can supply an empty custom inputView to
/// suppress the software keyboard. Do not replace it with the native IME.
fn show_system_keyboard(env: &mut Environment, responder: id) {
    let mut visible = true;
    if responds(env, responder, "inputView") {
        let input: id = msg![env; responder inputView];
        if input != nil && responds(env, input, "bounds") {
            let bounds: crate::frameworks::core_graphics::CGRect = msg![env; input bounds];
            if bounds.size.height == 0.0 { visible = false; }
        }
    }
    keyboard(env, visible);
}

/// The responder owns focus; a veto by its predecessor must be respected.
pub(crate) fn claim(env: &mut Environment, this: id) -> bool {
    if !msg![env; this canBecomeFirstResponder] {
        return false;
    }
    let old = env.framework_state.uikit.ui_responder.first_responder;
    if old != this && old != nil {
        let resigned: bool = msg![env; old resignFirstResponder];
        if !resigned {
            return false;
        }
        let current = env.framework_state.uikit.ui_responder.first_responder;
        if current != nil && current != this {
            return false;
        }
    }
    env.framework_state.uikit.ui_responder.first_responder = this;
    if responds(env, this, "insertText:") && responds(env, this, "deleteBackward") {
        show_system_keyboard(env, this);
    }
    true
}

pub(crate) fn resign(env: &mut Environment, this: id) -> bool {
    if !msg![env; this canResignFirstResponder] {
        return false;
    }
    forget(env, this);
    true
}

pub(crate) fn forget(env: &mut Environment, this: id) {
    if env.framework_state.uikit.ui_responder.first_responder == this {
        env.framework_state.uikit.ui_responder.first_responder = nil;
        keyboard(env, false);
    }
}

fn delegate(env: &mut Environment, this: id) -> id {
    msg![env; this delegate]
}

fn notify(env: &mut Environment, this: id, name: &'static str) {
    let center: id = msg_class![env; NSNotificationCenter defaultCenter];
    let name = ns_string::get_static_str(env, name);
    () = msg![env; center postNotificationName:name object:this userInfo:nil];
}

pub(crate) fn can_edit(env: &mut Environment, this: id, kind: Kind) -> bool {
    match kind {
        Kind::View => msg![env; this isEditable],
        Kind::Field => msg![env; this isEnabled],
        Kind::Search => true,
    }
}

pub(crate) fn begin(env: &mut Environment, this: id, kind: Kind) -> bool {
    if !can_edit(env, this, kind) {
        return false;
    }
    if env.framework_state.uikit.ui_responder.first_responder == this {
        show_system_keyboard(env, this);
        return true;
    }
    let d = delegate(env, this);
    let allowed = match kind {
        Kind::Field if responds(env, d, "textFieldShouldBeginEditing:") => {
            msg![env; d textFieldShouldBeginEditing:this]
        }
        Kind::View if responds(env, d, "textViewShouldBeginEditing:") => {
            msg![env; d textViewShouldBeginEditing:this]
        }
        Kind::Search if responds(env, d, "searchBarShouldBeginEditing:") => {
            msg![env; d searchBarShouldBeginEditing:this]
        }
        _ => true,
    };
    if !allowed || !claim(env, this) {
        return false;
    }
    if kind == Kind::Field && msg![env; this clearsOnBeginEditing] {
        let empty = ns_string::get_static_str(env, "");
        () = msg![env; this setText:empty];
    }
    match kind {
        Kind::Field => {
            notify(env, this, "UITextFieldTextDidBeginEditingNotification");
            () = msg![env; this sendActionsForControlEvents:(1u32 << 16)];
            if responds(env, d, "textFieldDidBeginEditing:") {
                () = msg![env; d textFieldDidBeginEditing:this];
            }
        }
        Kind::View => {
            notify(env, this, "UITextViewTextDidBeginEditingNotification");
            if responds(env, d, "textViewDidBeginEditing:") {
                () = msg![env; d textViewDidBeginEditing:this];
            }
        }
        Kind::Search => {
            if responds(env, d, "searchBarTextDidBeginEditing:") {
                () = msg![env; d searchBarTextDidBeginEditing:this];
            }
        }
    }
    true
}

pub(crate) fn end(env: &mut Environment, this: id, kind: Kind) -> bool {
    if env.framework_state.uikit.ui_responder.first_responder != this {
        return true;
    }
    let d = delegate(env, this);
    let allowed = match kind {
        Kind::Field if responds(env, d, "textFieldShouldEndEditing:") => {
            msg![env; d textFieldShouldEndEditing:this]
        }
        Kind::View if responds(env, d, "textViewShouldEndEditing:") => {
            msg![env; d textViewShouldEndEditing:this]
        }
        Kind::Search if responds(env, d, "searchBarShouldEndEditing:") => {
            msg![env; d searchBarShouldEndEditing:this]
        }
        _ => true,
    };
    if !allowed {
        return false;
    }
    unmark(env, this);
    if !resign(env, this) {
        return false;
    }
    match kind {
        Kind::Field => {
            notify(env, this, "UITextFieldTextDidEndEditingNotification");
            () = msg![env; this sendActionsForControlEvents:(1u32 << 18)];
            if responds(env, d, "textFieldDidEndEditing:") {
                () = msg![env; d textFieldDidEndEditing:this];
            }
        }
        Kind::View => {
            notify(env, this, "UITextViewTextDidEndEditingNotification");
            if responds(env, d, "textViewDidEndEditing:") {
                () = msg![env; d textViewDidEndEditing:this];
            }
        }
        Kind::Search => {
            if responds(env, d, "searchBarTextDidEndEditing:") {
                () = msg![env; d searchBarTextDidEndEditing:this];
            }
        }
    }
    true
}

fn units(env: &mut Environment, text: id) -> Vec<u16> {
    let mut result = Vec::new();
    if text != nil {
        ns_string::for_each_code_unit(env, text, |_, c| result.push(c));
    }
    result
}
fn document(env: &mut Environment, this: id) -> Vec<u16> {
    let text: id = msg![env; this text];
    units(env, text)
}
pub(crate) fn length(env: &mut Environment, this: id) -> u32 {
    let text: id = msg![env; this text];
    msg![env; text length]
}

fn valid_range(text: &[u16], range: &Range<u32>) -> bool {
    let boundary = |i: u32| {
        i == 0
            || i as usize == text.len()
            || !((0xdc00..=0xdfff).contains(&text[i as usize])
                && (0xd800..=0xdbff).contains(&text[i as usize - 1]))
    };
    range.start <= range.end
        && range.end as usize <= text.len()
        && boundary(range.start)
        && boundary(range.end)
}

fn selected(env: &mut Environment, this: id) -> Range<u32> {
    let len = length(env, this);
    env.objc
        .borrow::<UIViewHostObject>(this)
        .text_editor
        .selected
        .clone()
        .filter(|r| r.start <= r.end && r.end <= len)
        .unwrap_or(len..len)
}

pub(crate) fn selection(env: &mut Environment, this: id) -> NSRange {
    let r = selected(env, this);
    NSRange {
        location: r.start,
        length: r.end - r.start,
    }
}
pub(crate) fn text_was_set(env: &mut Environment, this: id) {
    let len = length(env, this);
    let editor = &mut env.objc.borrow_mut::<UIViewHostObject>(this).text_editor;
    if !editor.updating {
        editor.selected = Some(len..len);
        editor.marked = None;
    }
}
pub(crate) fn input_delegate(env: &mut Environment, this: id) -> id {
    env.objc
        .borrow::<UIViewHostObject>(this)
        .text_editor
        .input_delegate
}
pub(crate) fn set_input_delegate(env: &mut Environment, this: id, d: id) {
    env.objc
        .borrow_mut::<UIViewHostObject>(this)
        .text_editor
        .input_delegate = d;
}
fn selection_will_change(env: &mut Environment, this: id) {
    let d = input_delegate(env, this);
    if responds(env, d, "selectionWillChange:") {
        () = msg![env; d selectionWillChange:this];
    }
}
fn selection_did_change(env: &mut Environment, this: id) {
    let d = input_delegate(env, this);
    if responds(env, d, "selectionDidChange:") {
        () = msg![env; d selectionDidChange:this];
    }
}
pub(crate) fn set_selection(env: &mut Environment, this: id, range: NSRange) {
    let Some(end) = range.location.checked_add(range.length) else {
        return;
    };
    let r = range.location..end;
    if !valid_range(&document(env, this), &r) {
        return;
    }
    selection_will_change(env, this);
    env.objc
        .borrow_mut::<UIViewHostObject>(this)
        .text_editor
        .selected = Some(r);
    selection_did_change(env, this);
}

pub(crate) fn redraw(env: &mut Environment, this: id) {
    () = msg![env; this setNeedsLayout];
    () = msg![env; this setNeedsDisplay];
}

fn change(
    env: &mut Environment,
    this: id,
    range: Range<u32>,
    replacement: id,
    kind: Kind,
    selected_after: Range<u32>,
    marked_after: Option<Range<u32>>,
) -> bool {
    if !can_edit(env, this, kind) {
        return false;
    }
    let mut old = document(env, this);
    if !valid_range(&old, &range) {
        return false;
    }
    let value = units(env, replacement);
    let d = delegate(env, this);
    let ns_range = NSRange {
        location: range.start,
        length: range.end - range.start,
    };
    let allow = match kind {
        Kind::Field
            if responds(
                env,
                d,
                "textField:shouldChangeCharactersInRange:replacementString:",
            ) =>
        {
            msg![env; d textField:this shouldChangeCharactersInRange:ns_range replacementString:replacement]
        }
        Kind::View if responds(env, d, "textView:shouldChangeTextInRange:replacementText:") => {
            msg![env; d textView:this shouldChangeTextInRange:ns_range replacementText:replacement]
        }
        Kind::Search if responds(env, d, "searchBar:shouldChangeTextInRange:replacementText:") => {
            msg![env; d searchBar:this shouldChangeTextInRange:ns_range replacementText:replacement]
        }
        _ => true,
    };
    if !allow {
        return false;
    }
    old.splice(range.start as usize..range.end as usize, value);
    if !valid_range(&old, &selected_after) {
        return false;
    }
    let input = input_delegate(env, this);
    if responds(env, input, "textWillChange:") {
        () = msg![env; input textWillChange:this];
    }
    selection_will_change(env, this);
    // No borrow may cross a guest/delegate call; callbacks can reenter UIKit.
    env.objc
        .borrow_mut::<UIViewHostObject>(this)
        .text_editor
        .updating = true;
    let value = ns_string::from_u16_vec(env, old);
    () = msg![env; this setText:value];
    release(env, value);
    {
        let editor = &mut env.objc.borrow_mut::<UIViewHostObject>(this).text_editor;
        editor.updating = false;
        editor.selected = Some(selected_after);
        editor.marked = marked_after;
    }
    selection_did_change(env, this);
    if responds(env, input, "textDidChange:") {
        () = msg![env; input textDidChange:this];
    }
    redraw(env, this);
    match kind {
        Kind::Field => {
            notify(env, this, "UITextFieldTextDidChangeNotification");
            () = msg![env; this sendActionsForControlEvents:(1u32 << 17)];
        }
        Kind::View => {
            notify(env, this, "UITextViewTextDidChangeNotification");
            if responds(env, d, "textViewDidChange:") {
                () = msg![env; d textViewDidChange:this];
            }
        }
        Kind::Search => {
            if responds(env, d, "searchBar:textDidChange:") {
                let text: id = msg![env; this text];
                () = msg![env; d searchBar:this textDidChange:text];
            }
        }
    }
    true
}

pub(crate) fn insert(env: &mut Environment, this: id, text: id, kind: Kind) {
    let value = units(env, text);
    if value == [10] && kind != Kind::View {
        let d = delegate(env, this);
        if kind == Kind::Field && responds(env, d, "textFieldShouldReturn:") {
            let _: bool = msg![env; d textFieldShouldReturn:this];
        } else if kind == Kind::Search && responds(env, d, "searchBarSearchButtonClicked:") {
            () = msg![env; d searchBarSearchButtonClicked:this];
        }
        return;
    }
    let marked = env
        .objc
        .borrow::<UIViewHostObject>(this)
        .text_editor
        .marked
        .clone();
    let range = marked.unwrap_or_else(|| selected(env, this));
    let end = range.start + value.len() as u32;
    change(env, this, range, text, kind, end..end, None);
}
pub(crate) fn delete(env: &mut Environment, this: id, kind: Kind) {
    let mut range = selected(env, this);
    if range.is_empty() {
        if range.start == 0 {
            return;
        }
        let text = document(env, this);
        range.start -= 1;
        if (0xdc00..=0xdfff).contains(&text[range.start as usize])
            && range.start > 0
            && (0xd800..=0xdbff).contains(&text[range.start as usize - 1])
        {
            range.start -= 1;
        }
    }
    let end = range.start;
    let empty = ns_string::get_static_str(env, "");
    change(env, this, range, empty, kind, end..end, None);
}
pub(crate) fn set_marked(env: &mut Environment, this: id, text: id, range: NSRange, kind: Kind) {
    let replacement = units(env, text);
    let Some(end) = range.location.checked_add(range.length) else {
        return;
    };
    if !valid_range(&replacement, &(range.location..end)) {
        return;
    }
    let marked = env
        .objc
        .borrow::<UIViewHostObject>(this)
        .text_editor
        .marked
        .clone();
    let target = marked.unwrap_or_else(|| selected(env, this));
    let selection = target.start + range.location..target.start + end;
    let marked =
        (!replacement.is_empty()).then_some(target.start..target.start + replacement.len() as u32);
    change(env, this, target, text, kind, selection, marked);
}
pub(crate) fn unmark(env: &mut Environment, this: id) {
    env.objc
        .borrow_mut::<UIViewHostObject>(this)
        .text_editor
        .marked = None;
}

#[derive(Default)]
struct Position {
    owner: id,
    offset: u32,
}
impl HostObject for Position {}
#[derive(Default)]
struct TextRange {
    owner: id,
    range: Range<u32>,
}
impl HostObject for TextRange {}

pub(crate) fn position(env: &mut Environment, owner: id, offset: u32) -> id {
    let class = env
        .objc
        .get_known_class("_OldNewIOSTextPosition", &mut env.mem);
    let result = env
        .objc
        .alloc_object(class, Box::new(Position { owner, offset }), &mut env.mem);
    autorelease(env, result)
}
fn make_range(env: &mut Environment, owner: id, range: Range<u32>) -> id {
    let class = env
        .objc
        .get_known_class("_OldNewIOSTextRange", &mut env.mem);
    let result = env
        .objc
        .alloc_object(class, Box::new(TextRange { owner, range }), &mut env.mem);
    autorelease(env, result)
}
fn read_position(env: &mut Environment, owner: id, value: id) -> Option<u32> {
    if value == nil {
        return None;
    }
    let class = env
        .objc
        .get_known_class("_OldNewIOSTextPosition", &mut env.mem);
    if !msg![env; value isKindOfClass:class] {
        return None;
    }
    let p = env.objc.borrow::<Position>(value);
    (p.owner == owner).then_some(p.offset)
}
fn read_range(env: &mut Environment, owner: id, value: id) -> Option<Range<u32>> {
    if value == nil {
        return None;
    }
    let class = env
        .objc
        .get_known_class("_OldNewIOSTextRange", &mut env.mem);
    if !msg![env; value isKindOfClass:class] {
        return None;
    }
    let r = env.objc.borrow::<TextRange>(value);
    (r.owner == owner).then(|| r.range.clone())
}
pub(crate) fn selected_range(env: &mut Environment, this: id) -> id {
    let range = selected(env, this);
    make_range(env, this, range)
}
pub(crate) fn set_selected_range(env: &mut Environment, this: id, value: id) {
    if let Some(range) = read_range(env, this, value) {
        set_selection(
            env,
            this,
            NSRange {
                location: range.start,
                length: range.end - range.start,
            },
        );
    }
}
pub(crate) fn marked_range(env: &mut Environment, this: id) -> id {
    let range = env
        .objc
        .borrow::<UIViewHostObject>(this)
        .text_editor
        .marked
        .clone();
    range.map_or(nil, |range| make_range(env, this, range))
}
pub(crate) fn range_between(env: &mut Environment, this: id, from: id, to: id) -> id {
    let Some(a) = read_position(env, this, from) else {
        return nil;
    };
    let Some(b) = read_position(env, this, to) else {
        return nil;
    };
    let range = a.min(b)..a.max(b);
    if !valid_range(&document(env, this), &range) {
        return nil;
    }
    make_range(env, this, range)
}
pub(crate) fn offset_position(env: &mut Environment, this: id, from: id, offset: i32) -> id {
    let Some(start) = read_position(env, this, from) else {
        return nil;
    };
    let end = i64::from(start) + i64::from(offset);
    if end < 0 || end > i64::from(length(env, this)) {
        return nil;
    }
    let end = end as u32;
    if !valid_range(&document(env, this), &(end..end)) {
        return nil;
    }
    position(env, this, end)
}
pub(crate) fn distance(env: &mut Environment, this: id, from: id, to: id) -> i32 {
    match (read_position(env, this, from), read_position(env, this, to)) {
        (Some(a), Some(b)) => (i64::from(b) - i64::from(a)) as i32,
        _ => 0,
    }
}
pub(crate) fn text_in_range(env: &mut Environment, this: id, value: id) -> id {
    let Some(range) = read_range(env, this, value) else {
        return nil;
    };
    let text = document(env, this);
    if !valid_range(&text, &range) {
        return nil;
    }
    let result =
        ns_string::from_u16_vec(env, text[range.start as usize..range.end as usize].to_vec());
    autorelease(env, result)
}
pub(crate) fn replace_range(env: &mut Environment, this: id, value: id, text: id, kind: Kind) {
    let Some(range) = read_range(env, this, value) else {
        return;
    };
    let end = range.start + units(env, text).len() as u32;
    change(env, this, range, text, kind, end..end, None);
}

pub(crate) fn draw_search(env: &mut Environment, this: id) {
    use super::ui_graphics::UIGraphicsGetCurrentContext;
    use crate::frameworks::core_graphics::cg_context::CGContextSetRGBFillColor;
    let context = UIGraphicsGetCurrentContext(env);
    let text: id = msg![env; this text];
    let font: id = msg_class![env; UIFont systemFontOfSize:17.0f32];
    let bounds: crate::frameworks::core_graphics::CGRect = msg![env; this bounds];
    CGContextSetRGBFillColor(env, context, 0.0, 0.0, 0.0, 1.0);
    let _: crate::frameworks::core_graphics::CGSize =
        msg![env; text drawInRect:bounds withFont:font];
}

pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env, this, _cmd);
    @implementation UITextPosition: NSObject
    @end
    @implementation UITextRange: NSObject
    @end
    @implementation _OldNewIOSTextPosition: UITextPosition
    @end
    @implementation _OldNewIOSTextRange: UITextRange
    - (id)start {
        let r = env.objc.borrow::<TextRange>(this);
        let (owner, offset) = (r.owner, r.range.start);
        position(env, owner, offset)
    }
    - (id)end {
        let r = env.objc.borrow::<TextRange>(this);
        let (owner, offset) = (r.owner, r.range.end);
        position(env, owner, offset)
    }
    - (bool)isEmpty { env.objc.borrow::<TextRange>(this).range.is_empty() }
    @end
};

#[cfg(test)]
mod tests;
#[cfg(test)]
pub(crate) use tests::CLASSES as TEST_CLASSES;
