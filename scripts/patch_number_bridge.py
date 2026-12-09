"""Bridge NSNumber subclasses through their primitive accessors, not host casts."""


def apply(root, replace_once):
    path = root / 'src/frameworks/foundation/ns_value.rs'
    replace_once(path, '#[derive(Debug)]\npub(super) enum NSNumberHostObject',
                 '#[derive(Debug, Clone, Copy)]\npub(super) enum NSNumberHostObject')
    with path.open('a', encoding='utf-8', newline='\n') as f:
        f.write('''
// A subclass can have its own host storage (or entirely guest storage).
// Only the concrete NSNumber implementation may be read as NSNumberHostObject.
pub(super) fn number_snapshot(env: &mut Environment, number: id) -> NSNumberHostObject {
    if let Some(value) = env.objc.get_host_object(number)
        .and_then(|host| host.as_any().downcast_ref::<NSNumberHostObject>()) {
        return *value;
    }
    let encoding: ConstVoidPtr = msg![env; number objCType];
    let kind: u8 = env.mem.read(encoding.cast());
    match kind {
        b'B' => NSNumberHostObject::Bool(msg![env; number boolValue]),
        b'c' => NSNumberHostObject::Char(msg![env; number charValue]),
        b'C' => {
            let value: u8 = msg![env; number unsignedCharValue];
            NSNumberHostObject::UnsignedInt(u32::from(value))
        }
        b's' => NSNumberHostObject::Short(msg![env; number shortValue]),
        b'S' => NSNumberHostObject::UnsignedShort(msg![env; number unsignedShortValue]),
        b'i' | b'l' => NSNumberHostObject::Int(msg![env; number intValue]),
        b'I' | b'L' => NSNumberHostObject::UnsignedInt(msg![env; number unsignedIntValue]),
        b'q' => NSNumberHostObject::LongLong(msg![env; number longLongValue]),
        b'Q' => NSNumberHostObject::UnsignedLongLong(msg![env; number unsignedLongLongValue]),
        b'f' => NSNumberHostObject::Float(msg![env; number floatValue]),
        b'd' => NSNumberHostObject::Double(msg![env; number doubleValue]),
        _ => panic!("Invalid NSNumber primitive type encoding {kind:#x}"),
    }
}
''')
    replace_once(path, '    let num = env.objc.borrow::<NSNumberHostObject>(this);\n    let other_num = env.objc.borrow::<NSNumberHostObject>(other);',
                 '    let num = number_snapshot(env, this);\n    let other_num = number_snapshot(env, other);')
    replace_once(path, '    let num = env.objc.borrow::<NSNumberHostObject>(this);\n    let num2: id = match type_ {',
                 '    let num = number_snapshot(env, this);\n    let num2: id = match type_ {')
    replace_once(path, '- (CFNumberType)cfNumberType {\n    match env.objc.borrow::<NSNumberHostObject>(this) {',
                 '- (CFNumberType)cfNumberType {\n    match number_snapshot(env, this) {')
    replace_once(path, '    match env.objc.borrow::<NSNumberHostObject>(this) {\n        NSNumberHostObject::Bool(v)              => env.mem.write(buffer.cast::<i8>(), *v as i8),',
                 '    let snapshot = number_snapshot(env, this);\n    match &snapshot {\n        NSNumberHostObject::Bool(v)              => env.mem.write(buffer.cast::<i8>(), *v as i8),')
    replace_once(path, '    let desc = match env.objc.borrow(this) {',
                 '    let snapshot = number_snapshot(env, this);\n    let desc = match &snapshot {')
    source = path.read_text(encoding='utf-8')
    start = source.index('- (NSUInteger)hash {', source.index('@implementation NSNumber'))
    end = source.index('\n}', start) + 2
    source = source[:start] + '''- (NSUInteger)hash {
    // Equal numeric values must hash alike across integer/float/subclass
    // storage. Loss of integer precision may collide; that is permitted.
    let value = number_snapshot(env, this).as_double();
    let canonical = if value.is_nan() { f64::NAN.to_bits() } else { value.to_bits() };
    super::hash_helper(&canonical)
}''' + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')

    path = root / 'src/frameworks/foundation/ns_json_serialization.rs'
    replace_once(path, '    let host = env.objc.borrow::<NSNumberHostObject>(num);\n    match host {',
                 '    let snapshot = super::ns_value::number_snapshot(env, num);\n    match &snapshot {')
    path = root / 'src/frameworks/foundation/ns_property_list_serialization.rs'
    replace_once(path, '        let num = env.objc.borrow::<NSNumberHostObject>(plist);\n        match num {',
                 '        let snapshot = super::ns_value::number_snapshot(env, plist);\n        match &snapshot {')

    path = root / 'src/frameworks/foundation/ns_decimal_number.rs'
    replace_once(path, '''- (id)objCType {
    // Type encoding for double.
    ns_string::get_static_str(env, "d")
}''', '''- (crate::mem::ConstVoidPtr)objCType {
    // objCType returns a NUL-terminated C string, never an NSString object.
    env.mem.alloc_and_write(u16::from_le_bytes(*b"d\\0")).cast_void().cast_const()
}''')
    replace_once(path, '''    let a = env.objc.borrow::<NSDecimalNumberHostObject>(this).value;
    let b = env.objc.borrow::<NSDecimalNumberHostObject>(other).value;
    if a < b  { return -1; } // NSOrderedAscending
    if a > b  { return  1; } // NSOrderedDescending
    0                        // NSOrderedSame''', '''    let a = env.objc.borrow::<NSDecimalNumberHostObject>(this).value;
    let boxed: id = msg_class![env; NSNumber numberWithDouble:a];
    msg![env; boxed compare:other]''')
    replace_once(path, '''    // ИСПРАВЛЕНИЕ: Безопасная проверка класса вместо try_borrow
    let other_class: crate::objc::Class = msg![env; other class];
    let ns_decimal_class = env.objc.get_known_class("NSDecimalNumber", &mut env.mem);
    if !env.objc.class_is_subclass_of(other_class, ns_decimal_class) {
        return false;
    }

    let a = env.objc.borrow::<NSDecimalNumberHostObject>(this).value;
    let b = env.objc.borrow::<NSDecimalNumberHostObject>(other).value;
    a == b''', '''    let number_class = env.objc.get_known_class("NSNumber", &mut env.mem);
    if !msg![env; other isKindOfClass:number_class] { return false; }
    let result: NSComparisonResult = msg![env; this compare:other];
    result == 0''')

    path = root / 'src/frameworks/core_foundation/cf_number.rs'
    replace_once(path, '    export_c_func!(CFNumberCreate(_, _, _)),', '''    export_c_func!(CFNumberCreate(_, _, _)),
    export_c_func!(CFNumberGetType(_)),
    export_c_func!(CFNumberGetByteSize(_)),
    export_c_func!(CFNumberIsFloatType(_)),''')
    with path.open('a', encoding='utf-8', newline='\n') as f:
        f.write('''
fn CFNumberGetType(env: &mut Environment, num: CFNumberRef) -> CFNumberType {
    let encoding: ConstVoidPtr = msg![env; num objCType];
    let kind: u8 = env.mem.read(encoding.cast());
    match kind {
        b'c' | b'C' | b'B' => kCFNumberSInt8Type,
        b's' | b'S' => kCFNumberSInt16Type,
        b'i' | b'I' | b'l' | b'L' => kCFNumberSInt32Type,
        b'q' | b'Q' => kCFNumberSInt64Type,
        b'f' => kCFNumberFloat32Type,
        b'd' => kCFNumberFloat64Type,
        _ => panic!("Invalid CFNumber primitive type encoding {kind:#x}"),
    }
}
fn CFNumberGetByteSize(env: &mut Environment, num: CFNumberRef) -> CFIndex {
    match CFNumberGetType(env, num) {
        kCFNumberSInt8Type => 1,
        kCFNumberSInt16Type => 2,
        kCFNumberSInt32Type | kCFNumberFloat32Type => 4,
        kCFNumberSInt64Type | kCFNumberFloat64Type => 8,
        _ => unreachable!(),
    }
}
fn CFNumberIsFloatType(env: &mut Environment, num: CFNumberRef) -> bool {
    matches!(CFNumberGetType(env, num), kCFNumberFloat32Type | kCFNumberFloat64Type)
}
''')
