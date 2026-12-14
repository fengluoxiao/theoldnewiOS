"""Bridge the UIKit actions and text properties used by document controllers."""


def apply(root, replace_once):
    predicates = []
    for kind in ("NSString", "NSNumber", "NSValue", "NSArray", "NSDictionary", "NSData", "NSDate", "NSSet", "NSURL"):
        predicates.append(f'''- (bool)is{kind}__ {{
    let class = env.objc.get_known_class("{kind}", &mut env.mem);
    msg![env;this isKindOfClass:class]
}}''')
    replace_once(root / 'src/frameworks/foundation/ns_object.rs',
                 '- (bool)isMemberOfClass:(Class)class {',
                 '\n'.join(predicates)+'\n- (bool)isMemberOfClass:(Class)class {')
    replace_once(root / 'src/frameworks/uikit/ui_view.rs', '    pub ui_window: ui_window::State,',
                 '''    pub ui_window: ui_window::State,
    summary: oldnewios_trace::Summary,''')
    cf = root / 'src/frameworks/core_foundation/cf_type.rs'
    # CF clients compare against the public type, not the class cluster's
    # concrete implementation (including its mutable subclasses).
    replace_once(cf, '''    let class: Class = msg![env; cf class];
    class.to_bits() as CFTypeID''', '''    let class: Class = msg![env; cf class];
    if class.is_null() { return 0; }
    for name in ["NSString", "NSArray", "NSDictionary", "NSDate", "NSData", "NSNumber", "NSURL"] {
        let base = env.objc.get_known_class(name, &mut env.mem);
        if env.objc.class_is_subclass_of(class, base) {
            return base.to_bits() as CFTypeID;
        }
    }
    class.to_bits() as CFTypeID''')
    replace_once(cf, 'pub fn CFDataGetTypeID(', '''pub fn CFDateGetTypeID(env: &mut Environment) -> CFTypeID {
    let class: Class = msg_class![env; NSDate class];
    class.to_bits() as CFTypeID
}

pub fn CFDataGetTypeID(''')
    replace_once(cf, '    export_c_func!(CFDataGetTypeID()),',
                 '    export_c_func!(CFDataGetTypeID()),\n    export_c_func!(CFDateGetTypeID()),')
    ui = root / 'src/frameworks/uikit/ui_alert_controller.rs'
    replace_once(ui, '    handler: id,\n    enabled: bool,', '''    handler: id,
    should_dismiss: id,
    descriptive_text: id,
    image: id,
    alignment: NSInteger,
    enabled: bool,''')
    replace_once(ui, '        handler: nil,', '''        handler: nil,
        should_dismiss: nil,
        descriptive_text: nil,
        image: nil,
        alignment: 1,''')
    replace_once(ui, '- (id)initWithTitle:(id)title style:', '''+ (id)_actionWithTitle:(id)title image:(id)image style:(UIAlertActionStyle)style handler:(id)handler shouldDismissHandler:(id)predicate {
    let action: id = msg![env; this actionWithTitle:title style:style handler:handler];
    let predicate = objc_retainBlock(env, predicate);
    let image = retain(env, image);
    let state = env.objc.borrow_mut::<UIAlertActionHostObject>(action);
    state.should_dismiss = predicate;
    state.image = image;
    action
}

+ (id)_actionWithTitle:(id)title descriptiveText:(id)description image:(id)image style:(UIAlertActionStyle)style handler:(id)handler shouldDismissHandler:(id)predicate {
    let action: id = msg![env;this _actionWithTitle:title image:image style:style handler:handler shouldDismissHandler:predicate];
    let description: id = msg![env;description copy];
    env.objc.borrow_mut::<UIAlertActionHostObject>(action).descriptive_text = description;
    action
}

- (id)_descriptiveText {env.objc.borrow::<UIAlertActionHostObject>(this).descriptive_text}
- (id)image {env.objc.borrow::<UIAlertActionHostObject>(this).image}
- (())_setTitleTextAlignment:(NSInteger)alignment {
    env.objc.borrow_mut::<UIAlertActionHostObject>(this).alignment = alignment;
}
- (NSInteger)_titleTextAlignment {env.objc.borrow::<UIAlertActionHostObject>(this).alignment}

- (id)initWithTitle:(id)title style:''')
    replace_once(ui, 'let UIAlertActionHostObject { title, handler, .. } =',
                 'let UIAlertActionHostObject { title, handler, image, should_dismiss, descriptive_text, .. } =')
    replace_once(ui, '    release(env, handler);',
                 '    release(env, handler);\n    release(env, image);\n    release(env, should_dismiss);\n    release(env, descriptive_text);')

    sets = root / 'src/frameworks/foundation/ns_set.rs'
    replace_once(sets, '''    let new: id = msg![env; new initWithObject:object];
    autorelease(env, new)
}

+ (id)setWithObject:''', '''    let new: id = msg![env; new initWithSet:object];
    autorelease(env, new)
}

+ (id)setWithObject:''')
    replace_once(sets, '- (bool)containsObject:(id)object {', '''- (id)mutableCopyWithZone:(NSZonePtr)_zone {
    let copy:id=msg_class![env;NSMutableSet alloc];msg![env;copy initWithSet:this]
}
- (bool)isEqualToSet:(id)other {
    if this == other { return true; }
    if other == nil { return false; }
    let count: NSUInteger = msg![env; this count];
    let other_count: NSUInteger = msg![env; other count];
    if count != other_count { return false; }
    let objects: id = msg![env; this allObjects];
    for index in 0..count {
        let object: id = msg![env; objects objectAtIndex:index];
        let stored: id = msg![env; other member:object];
        if stored == nil { return false; }
    }
    true
}
- (bool)isEqual:(id)other {
    let class: id = msg_class![env; NSSet class];
    let is_set: bool = msg![env; other isKindOfClass:class];
    is_set && msg![env; this isEqualToSet:other]
}
- (NSUInteger)hash { msg![env; this count] }
- (bool)intersectsSet:(id)other {
    let objects: id = msg![env;this allObjects];
    let count: NSUInteger = msg![env;objects count];
    for index in 0..count {
        let object: id = msg![env;objects objectAtIndex:index];
        let member: id = msg![env;other member:object];
        if member != nil { return true; }
    }
    false
}
- (id)setByAddingObjectsFromSet:(id)other {
    let combined: id = msg_class![env;NSMutableSet alloc];
    let combined: id = msg![env;combined initWithSet:this];
    () = msg![env;combined unionSet:other];
    let objects: id = msg![env;combined allObjects];
    let result: id = msg_class![env;NSSet setWithArray:objects];
    release(env,combined);
    result
}
- (bool)containsObject:(id)object {''')
    source=sets.read_text(encoding='utf-8')
    start=source.index('@implementation NSMutableSet:')
    end=source.index('@end',start)
    part=source[start:end]
    old='''    let objects: id = msg![env; this allObjects];
    msg_class![env; NSSet setWithArray:objects]'''
    assert part.count(old)==1
    part=part.replace(old,'    let copy:id=msg_class![env;NSSet alloc];msg![env;copy initWithSet:this]')
    source=source[:start]+part+source[end:]
    start=source.index('@implementation _touchHLE_NSMutableSet:')
    end=source.index('@end',start)
    part=source[start:end]
    for method,kind in [('copyWithZone','NSSet'),('mutableCopyWithZone','NSMutableSet')]:
        old=f'''- (id){method}:(NSZonePtr)_zone {{
    retain(env, this)
}}'''
        assert part.count(old)==1
        part=part.replace(old,f'''- (id){method}:(NSZonePtr)_zone {{
    let copy:id=msg_class![env;{kind} alloc];msg![env;copy initWithSet:this]
}}''')
    source=source[:start]+part+source[end:]
    sets.write_text(source,encoding='utf-8',newline='\n')
    # UIViewController's inherited title setter targets different storage.
    for prop in ('title', 'message'):
        replace_once(ui, f'- (id){prop} {{\n    env.objc.borrow::<UIAlertControllerHostObject>(this).{prop}',
                     f'''- (())set{prop.title()}:(id)value {{
    let new: id = msg![env;value copy];
    let old = std::mem::replace(&mut env.objc.borrow_mut::<UIAlertControllerHostObject>(this).{prop}, new);
    release(env, old);
}}
- (id){prop} {{
    env.objc.borrow::<UIAlertControllerHostObject>(this).{prop}''')
    replace_once(ui, '''    let title = retain(env, title);
    let message = retain(env, message);''', '''    let title: id = msg![env; title copy];
    let message: id = msg![env; message copy];''')
    replace_once(ui, '''    let (title, message, actions) = {
        let host = env.objc.borrow::<UIAlertControllerHostObject>(this);
        (host.title, host.message, host.actions)
    };''', '''    let title: id = msg![env;this title];
    let message: id = msg![env;this message];
    let actions: id = msg![env;this actions];''')
    replace_once(ui, '        "Alert".to_string()', '''        if message == nil { "Alert".to_string() } else { String::new() }''')
    replace_once(ui, '''    let clicked = window::show_alert_dialog(
        env,
        &title_str,
        &message_str,
        &ordered_titles.iter().map(|s| s.as_str()).collect::<Vec<_>>(),
    );''', '''    let clicked = loop {
        let clicked = window::show_alert_dialog(
            env, &title_str, &message_str,
            &ordered_titles.iter().map(|s| s.as_str()).collect::<Vec<_>>(),
        );
        let Some(&action) = ordered_actions.get(clicked as usize) else { break clicked; };
        let predicate = env.objc.borrow::<UIAlertActionHostObject>(action).should_dismiss;
        if predicate == nil { break clicked; }
        use crate::abi::{CallFromHost, GuestFunction};
        let address: u32 = env.mem.read(predicate.cast::<u32>() + 3u32);
        let invoke = GuestFunction::from_addr_with_thumb_bit(address);
        let allowed: bool = invoke.call_from_host(env, (predicate, action));
        if allowed { break clicked; }
    };''')
    replace_once(ui, '    let _: () = msg![env; this dismissViewControllerAnimated:false completion:nil];',
                 '''    env.objc.borrow_mut::<UIAlertControllerHostObject>(this).presented = false;
    let _: () = msg![env; this dismissViewControllerAnimated:false completion:nil];''')

    string = root / 'src/frameworks/foundation/ns_string.rs'
    replace_once(string, '- (NSInteger)integerValue { msg![env; this intValue] }', '''- (NSInteger)integerValue { msg![env; this intValue] }
- (i64)longLongValue {
    let text = to_rust_string(env, this);
    let text = text.trim_start_matches(|c: char| c.is_ascii_whitespace());
    let negative = text.starts_with('-');
    let digits = text.strip_prefix('-').or_else(||text.strip_prefix('+')).unwrap_or(text);
    digits.bytes().take_while(u8::is_ascii_digit).fold(0i64, |n,d| {
        let digit = (d - b'0') as i64;
        n.saturating_mul(10).saturating_add(if negative { -digit } else { digit })
    })
}''')
    preferences = root / 'src/frameworks/core_foundation/cf_preferences.rs'
    replace_once(preferences, 'pub const FUNCTIONS: FunctionExports = &[', '''fn numeric_preference(
    env: &mut Environment, key: id, app: id, valid: crate::mem::MutPtr<u8>,
) -> id {
    let value = CFPreferencesCopyAppValue(env, key, app);
    let number = env.objc.get_known_class("NSNumber", &mut env.mem);
    let numeric: bool = msg![env;value isKindOfClass:number];
    if !valid.is_null() { env.mem.write(valid, u8::from(numeric)); }
    if numeric { value } else { crate::objc::release(env, value); nil }
}
fn CFPreferencesGetAppIntegerValue(
    env: &mut Environment, key: id, app: id, valid: crate::mem::MutPtr<u8>,
) -> i32 {
    let number = numeric_preference(env, key, app, valid);
    let value: i32 = msg![env;number intValue];
    crate::objc::release(env, number);
    value
}
fn CFPreferencesGetAppBooleanValue(
    env: &mut Environment, key: id, app: id, valid: crate::mem::MutPtr<u8>,
) -> bool {
    let number = numeric_preference(env, key, app, valid);
    let value: bool = msg![env;number boolValue];
    crate::objc::release(env, number);
    value
}
pub const FUNCTIONS: FunctionExports = &[
    export_c_func!(CFPreferencesGetAppIntegerValue(_, _, _)),
    export_c_func!(CFPreferencesGetAppBooleanValue(_, _, _)),''')
