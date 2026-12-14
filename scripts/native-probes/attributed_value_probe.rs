//! CI-only value semantics, including a parser-like key that copies its text.
pub(crate) mod ci_attributed_values {
    use super::*;
    #[derive(Default)]
    struct Key {
        text: id,
    }
    impl HostObject for Key {}
    pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation OldNewiOSAttributedKey:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Key>::default(),&mut env.mem)}
    - (id)initWithText:(id)text {retain(env,text);env.objc.borrow_mut::<Key>(this).text=text;this}
    - (NSUInteger)hash {let text=env.objc.borrow::<Key>(this).text;msg![env;text hash]}
    - (bool)isEqual:(id)other {
        let class:Class=msg_class![env;OldNewiOSAttributedKey class];
        if !msg![env;other isKindOfClass:class] {return false;}
        let a=env.objc.borrow::<Key>(this).text;
        let b=env.objc.borrow::<Key>(other).text;
        msg![env;a isEqualToAttributedString:b]
    }
    - (id)copyWithZone:(NSZonePtr)_zone {
        let text=env.objc.borrow::<Key>(this).text;
        let copied:id=msg![env;text mutableCopy];
        let value:id=msg_class![env;OldNewiOSAttributedKey alloc];
        let value:id=msg![env;value initWithText:copied];release(env,copied);value
    }
    - (())dealloc {let text=env.objc.borrow::<Key>(this).text;release(env,text);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    };
    extern "C" {
        fn oldnewios_ci_attributed_values_oracle() -> u32;
    }
    fn value(env: &mut Environment, text: &'static str, attribute: &str) -> id {
        let text = ns_string::get_static_str(env, text);
        let key = ns_string::get_static_str(env, "test.attribute");
        let attr = ns_string::from_rust_string(env, attribute.to_owned());
        let attrs: id = msg_class![env;NSDictionary dictionaryWithObject:attr forKey:key];
        let value: id = msg_class![env;NSMutableAttributedString alloc];
        let value: id = msg![env;value initWithString:text attributes:attrs];
        release(env, attr);
        value
    }
    fn key(env: &mut Environment, text: id) -> id {
        let key: id = msg_class![env;OldNewiOSAttributedKey alloc];
        msg![env;key initWithText:text]
    }
    pub(crate) fn run(env: &mut Environment) {
        let native = unsafe { oldnewios_ci_attributed_values_oracle() };
        assert_eq!(native, 0xffff, "independent Foundation value/key oracle");
        let mut passed = 0u32;
        let a = value(env, "abcd", "one");
        let b = value(env, "abcd", "one");
        let changed = value(env, "abcd", "two");
        let different = value(env, "abce", "one");
        let ha: u32 = msg![env;a hash];
        let hb: u32 = msg![env;b hash];
        if msg![env;a isEqual:b] && msg![env;b isEqualToAttributedString:a] && ha == hb {
            passed |= 1;
        }
        if !msg![env;a isEqualToAttributedString:different] {
            passed |= 2;
        }
        if !msg![env;a isEqual:changed] {
            passed |= 4;
        }
        let attrs: id =
            msg![env;b attributesAtIndex:0u32 effectiveRange:(MutPtr::<NSRange>::null())];
        retain(env, attrs);
        () = msg![env;b setAttributes:attrs range:(NSRange{location:1,length:2})];
        if msg![env;a isEqual:b] && msg![env;b isEqual:a] {
            passed |= 8;
        }
        let empty = value(env, "", "one");
        let empty2 = value(env, "", "two");
        if msg![env;empty isEqual:empty2] {
            passed |= 16;
        }
        let emoji = value(env, "A😀Z", "one");
        let emoji_copy: id = msg![env;emoji mutableCopy];
        let n: u32 = msg![env;emoji length];
        () = msg![env;emoji_copy setAttributes:attrs range:(NSRange{location:1,length:2})];
        if n == 4 && msg![env;emoji isEqual:emoji_copy] {
            passed |= 32;
        }
        let copied: id = msg![env;a mutableCopy];
        let hc: u32 = msg![env;copied hash];
        if copied != a && msg![env;a isEqual:copied] && ha == hc {
            passed |= 64;
        }
        let snapshot: id = msg![env;copied copy];
        let changed_attrs: id =
            msg![env;changed attributesAtIndex:0u32 effectiveRange:(MutPtr::<NSRange>::null())];
        () = msg![env;copied setAttributes:changed_attrs range:(NSRange{location:0,length:4})];
        if msg![env;snapshot isEqual:a] && !msg![env;snapshot isEqual:copied] {
            passed |= 128;
        }
        let dictionary: id = msg_class![env;NSMutableDictionary new];
        let token = ns_string::get_static_str(env, "layout");
        () = msg![env;dictionary setObject:token forKey:a];
        let found: id = msg![env;dictionary objectForKey:b];
        if found == token {
            passed |= 256;
        }
        let ka = key(env, a);
        let kb = key(env, b);
        let kc = key(env, changed);
        let indexed: id = msg_class![env;NSMutableDictionary new];
        () = msg![env;indexed setObject:token forKey:ka];
        let original: id = msg![env;indexed objectForKey:ka];
        let equivalent: id = msg![env;indexed objectForKey:kb];
        if original == token && equivalent == token {
            passed |= 512;
        }
        let collision: id = msg![env;indexed objectForKey:kc];
        if collision == nil {
            passed |= 1024;
        }
        () = msg![env;a setAttributes:changed_attrs range:(NSRange{location:0,length:4})];
        let old: id = msg![env;indexed objectForKey:kb];
        let mutated: id = msg![env;indexed objectForKey:ka];
        if old == token && mutated == nil {
            passed |= 2048;
        }
        let plain = ns_string::get_static_str(env, "abcd");
        if !msg![env;b isEqual:plain]
            && !msg![env;b isEqual:nil]
            && !msg![env;b isEqualToAttributedString:nil]
        {
            passed |= 4096;
        }
        let extra = ns_string::get_static_str(env, "extra");
        let c: id = msg![env;b mutableCopy];
        let d: id = msg![env;b mutableCopy];
        () = msg![env;c addAttribute:extra value:token range:(NSRange{location:0,length:4})];
        () = msg![env;d addAttribute:extra value:token range:(NSRange{location:0,length:1})];
        () = msg![env;d addAttribute:extra value:token range:(NSRange{location:1,length:3})];
        if msg![env;c isEqual:d] {
            passed |= 8192;
        }
        let set: id = msg_class![env;NSMutableSet new];
        () = msg![env;set addObject:c];
        () = msg![env;set addObject:d];
        let count: u32 = msg![env;set count];
        if count == 1 {
            passed |= 16384;
        }
        () = msg![env;d setAttributes:changed_attrs range:(NSRange{location:3,length:1})];
        if !msg![env;c isEqual:d] && !msg![env;d isEqual:c] {
            passed |= 32768;
        }
        for item in [
            set, c, d, indexed, ka, kb, kc, dictionary, snapshot, copied, emoji_copy, emoji,
            empty2, empty, different, changed, b, a, attrs,
        ] {
            release(env, item);
        }
        assert_eq!(
            passed, native,
            "attributed value semantics mask: {passed:#x}"
        );
        eprintln!("[CI-ATTRIBUTED-VALUES] Foundation oracle, UTF16/run partition equality, copy/hash and copied parser dictionary keys passed mask={passed:#x}");
    }
}
