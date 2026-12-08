"""Use actual host/guest method encodings instead of fabricated void signatures."""


def apply(destination, replace_once):
    objc = destination / 'src/objc.rs'
    replace_once(objc, 'mod methods;', 'mod methods;\npub(crate) mod oldnewios_signature;')
    methods = destination / 'src/objc/methods.rs'
    replace_once(methods,
                 "    fn type_info(&self) -> (TypeId, &'static str);",
                 "    fn type_info(&self) -> (TypeId, &'static str);\n"
                 "    fn objc_encoding(&self) -> Option<String> { None }")
    source = methods.read_text(encoding='utf-8')
    before = '''            fn type_info(&self) -> (TypeId, &'static str) {
                <(R, (id, SEL, $($P,)*)) as MsgSendSignature>::type_info()
            }'''
    assert source.count(before) == 2
    after = before + '''
            fn objc_encoding(&self) -> Option<String> {
                use super::oldnewios_signature::host_type;
                let mut encoding = host_type::<R>()?;
                encoding.push_str("@:");
                $(encoding.push_str(&host_type::<$P>()?);)*
                Some(encoding)
            }'''
    methods.write_text(source.replace(before, after), encoding='utf-8', newline='\n')
    obj = destination / 'src/frameworks/foundation/ns_object.rs'
    source = obj.read_text(encoding='utf-8')
    body = '''    let sig: id = msg_class![env; NSMethodSignature signatureWithObjCTypes:(MutVoidPtr::null())];
    let sel_str = selector.as_str(&env.mem);
    let explicit_args = sel_str.chars().filter(|&c| c == ':').count() as NSUInteger;
    let total_args = explicit_args + 2;
    () = msg![env; sig _touchHLE_setNumberOfArguments:total_args];
    sig'''
    for prefix, helper in [('+ (id)instanceMethodSignatureForSelector:(SEL)selector {', 'for_class'),
                           ('- (id)methodSignatureForSelector:(SEL)selector {', 'for_receiver')]:
        before = prefix + '\n' + body + '\n}'
        assert source.count(before) == 1
        source = source.replace(before, prefix + '\n    crate::objc::oldnewios_signature::' + helper + '(env, this, selector)\n}')
    obj.write_text(source, encoding='utf-8', newline='\n')
