"""Run complete guest Objective-C classes without class-name substitutions."""


def apply(root, replace_once):
    path = root / 'src/objc/classes.rs'
    source = path.read_text(encoding='utf-8')
    start = source.index('/// Decide whether a certain class/metaclass pair')
    end = source.index('\nimpl ObjC {', start)
    source = source[:start] + '''// Complete classes in the application retain their own methods and ivars.
// Optional service failure belongs at the framework/API boundary, not in a
// class-name rule that erases application code (including SDK state machines).
fn substitute_classes(
    _bundle: &bundle::Bundle, _mem: &Mem, _class: Class, _metaclass: Class,
) -> Option<(Box<FakeClass>, Box<FakeClass>)> {
    None
}
''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')
