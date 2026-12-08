// Shared UIKeyInput/UITextInput implementation. Ranges are UTF-16, as in UIKit.
- (())insertText:(crate::objc::id)text {
    crate::frameworks::uikit::ui_text_input::insert(env, this, text, crate::frameworks::uikit::ui_text_input::Kind::$KIND);
}
- (())deleteBackward {
    crate::frameworks::uikit::ui_text_input::delete(env, this, crate::frameworks::uikit::ui_text_input::Kind::$KIND);
}
- (crate::objc::id)selectedTextRange {
    crate::frameworks::uikit::ui_text_input::selected_range(env, this)
}
- (())setSelectedTextRange:(crate::objc::id)range {
    crate::frameworks::uikit::ui_text_input::set_selected_range(env, this, range);
}
- (crate::frameworks::foundation::NSRange)selectedRange {
    crate::frameworks::uikit::ui_text_input::selection(env, this)
}
- (())setSelectedRange:(crate::frameworks::foundation::NSRange)range {
    crate::frameworks::uikit::ui_text_input::set_selection(env, this, range);
}
- (crate::objc::id)markedTextRange {
    crate::frameworks::uikit::ui_text_input::marked_range(env, this)
}
- (())setMarkedText:(crate::objc::id)text selectedRange:(crate::frameworks::foundation::NSRange)range {
    crate::frameworks::uikit::ui_text_input::set_marked(env, this, text, range, crate::frameworks::uikit::ui_text_input::Kind::$KIND);
}
- (())unmarkText {
    crate::frameworks::uikit::ui_text_input::unmark(env, this);
}
- (crate::objc::id)beginningOfDocument {
    crate::frameworks::uikit::ui_text_input::position(env, this, 0)
}
- (crate::objc::id)endOfDocument {
    let length = crate::frameworks::uikit::ui_text_input::length(env, this);
    crate::frameworks::uikit::ui_text_input::position(env, this, length)
}
- (crate::objc::id)textRangeFromPosition:(crate::objc::id)from toPosition:(crate::objc::id)to {
    crate::frameworks::uikit::ui_text_input::range_between(env, this, from, to)
}
- (crate::objc::id)positionFromPosition:(crate::objc::id)from offset:(crate::frameworks::foundation::NSInteger)offset {
    crate::frameworks::uikit::ui_text_input::offset_position(env, this, from, offset)
}
- (crate::frameworks::foundation::NSInteger)offsetFromPosition:(crate::objc::id)from toPosition:(crate::objc::id)to {
    crate::frameworks::uikit::ui_text_input::distance(env, this, from, to)
}
- (crate::frameworks::foundation::NSInteger)comparePosition:(crate::objc::id)from toPosition:(crate::objc::id)to {
    crate::frameworks::uikit::ui_text_input::distance(env, this, to, from).signum()
}
- (crate::objc::id)textInRange:(crate::objc::id)range {
    crate::frameworks::uikit::ui_text_input::text_in_range(env, this, range)
}
- (())replaceRange:(crate::objc::id)range withText:(crate::objc::id)text {
    crate::frameworks::uikit::ui_text_input::replace_range(env, this, range, text, crate::frameworks::uikit::ui_text_input::Kind::$KIND);
}
- (crate::objc::id)inputDelegate {
    crate::frameworks::uikit::ui_text_input::input_delegate(env, this)
}
- (())setInputDelegate:(crate::objc::id)delegate {
    crate::frameworks::uikit::ui_text_input::set_input_delegate(env, this, delegate);
}
