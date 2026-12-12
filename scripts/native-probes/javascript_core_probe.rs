//! Synthetic JSExport protocols; every call executes native iOS27 JavaScript.
use crate::{
    abi::{CallFromHost, GuestFunction},
    frameworks::{
        core_graphics::cg_geometry::{CGPoint, CGRect, CGSize},
        foundation::{ns_string, NSUInteger},
    },
    mem::{ConstVoidPtr, MutVoidPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
fn guest_block(_env: &mut Environment, _block: MutVoidPtr, value: f64) -> f64 {
    value * 2.0
}
fn block(env: &mut Environment) -> id {
    let invoke = env.dyld.create_guest_function(
        &mut env.mem,
        "ci_js_block",
        &(guest_block as fn(&mut Environment, _, _) -> _),
    );
    let signature = cstr(env, "d16@?0d4");
    let descriptor = words(env, &[0, 20, signature]);
    let class = env.objc.get_known_class("__NSGlobalBlock", &mut env.mem);
    id::from_bits(words(
        env,
        &[
            class.to_bits(),
            (1 << 28) | (1 << 30),
            0,
            invoke.to_ptr().to_bits(),
            descriptor,
        ],
    ))
}
#[derive(Default)]
struct ExportObject {
    value: f64,
}
impl HostObject for ExportObject {}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation CIJavaScriptExport:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<ExportObject>::default(),&mut env.mem)}
- (id)initWithValue:(f64)value{env.objc.borrow_mut::<ExportObject>(this).value=value;this}
- (f64)value{env.objc.borrow::<ExportObject>(this).value}
- (())setValue:(f64)value{env.objc.borrow_mut::<ExportObject>(this).value=value;}
- (f64)sum:(f64)a plus:(f64)b{a+b}
- (id)echo:(id)object{object}
- (id)nilObject{nil}
- (id)stringEcho:(id)object{let _:NSUInteger=msg![env;object length];object}
- (CGRect)rect{CGRect{origin:CGPoint{x:1.0,y:2.0},size:CGSize{width:30.0,height:40.0}}}
- (id)roundtrip:(id)callback value:(f64)value{
    let context:id=msg_class![env;JSContext currentContext];assert_ne!(context,nil);
    let args:id=msg_class![env;JSContext currentArguments];let count:NSUInteger=msg![env;args count];assert_eq!(count,2);
    let receiver:id=msg_class![env;JSContext currentThis];let object:id=msg![env;receiver toObject];assert_eq!(object,this);
    let callee:id=msg_class![env;JSContext currentCallee];let yes:bool=msg![env;callee isObject];assert!(yes);
    let number:id=msg_class![env;NSNumber numberWithDouble:value];let args:id=msg_class![env;NSArray arrayWithObject:number];
    msg![env;callback callWithArguments:args]
}
@end
};
fn cstr(env: &mut Environment, text: &str) -> u32 {
    env.mem.alloc_and_write_cstr(text.as_bytes()).to_bits()
}
fn words(env: &mut Environment, data: &[u32]) -> u32 {
    let pointer = env.mem.alloc(data.len() as u32 * 4).cast::<u32>();
    for (i, &word) in data.iter().enumerate() {
        env.mem.write(pointer + i as u32, word);
    }
    pointer.to_bits()
}
fn attach(env: &mut Environment) {
    let export_name = cstr(env, "JSExport");
    let marker = words(env, &[0, export_name, 0, 0, 0, 0, 0, 0, 48, 0, 0, 0]);
    let parents = words(env, &[1, marker]);
    let declarations = [
        ("initWithValue:", "@@:d"),
        ("value", "d@:"),
        ("setValue:", "v@:d"),
        ("sum:plus:", "d@:dd"),
        ("echo:", "@@:@"),
        ("nilObject", "@@:"),
        ("stringEcho:", "@@:@\"NSString\""),
        ("rect", "{CGRect={CGPoint=ff}{CGSize=ff}}@:"),
        ("roundtrip:value:", "@@:@\"JSValue\"d"),
    ];
    let mut data = vec![12, declarations.len() as u32];
    let mut extended = Vec::new();
    for (selector, types) in declarations {
        let selector = cstr(env, selector);
        let types = cstr(env, types);
        data.extend([selector, types, 0]);
        extended.push(types);
    }
    let required = words(env, &data);
    let alias = cstr(env, "sum:plus:__JS_EXPORT_AS__add:");
    let types = cstr(env, "v@:dd@");
    let optional = words(env, &[12, 1, alias, types, 0]);
    extended.push(types);
    let extended = words(env, &extended);
    let value_name = cstr(env, "value");
    let value_attributes = cstr(env, "Td,N");
    let rect_name = cstr(env, "rect");
    let rect_attributes = cstr(env, "T{CGRect={CGPoint=ff}{CGSize=ff}},R,N");
    let properties = words(
        env,
        &[
            8,
            2,
            value_name,
            value_attributes,
            rect_name,
            rect_attributes,
        ],
    );
    let name = cstr(env, "CIExportProtocol");
    let protocol = words(
        env,
        &[
            0, name, parents, required, 0, optional, 0, properties, 48, 0, extended, 0,
        ],
    );
    let list = words(env, &[1, protocol]);
    let class = env.objc.get_known_class("CIJavaScriptExport", &mut env.mem);
    crate::objc::js_export::ci_attach_protocols(env, class, list);
    let exports = crate::objc::js_export::exports(env, class);
    assert!(exports.class);
    assert_eq!(exports.constructors.len(), 1);
}
fn evaluate(env: &mut Environment, context: id, source: &str) -> id {
    let script = ns_string::from_rust_string(env, source.into());
    let value: id = msg![env;context evaluateScript:script];
    release(env, script);
    let exception: id = msg![env;context exception];
    if exception != nil {
        let text: id = msg![env;exception toString];
        panic!(
            "Native JS exception: {}",
            ns_string::to_rust_string(env, text)
        );
    }
    value
}
pub(crate) fn run(env: &mut Environment) {
    attach(env);
    let context: id = msg_class![env;JSContext new];
    assert_ne!(context, nil);
    let pool: id = msg_class![env;NSAutoreleasePool new];
    let array_class = env.objc.get_known_class("NSArray", &mut env.mem);
    let key = ns_string::get_static_str(env, "ArrayClass");
    () = msg![env;context setObject:array_class forKeyedSubscript:key];
    let value = evaluate(
        env,
        context,
        "typeof ArrayClass === 'function' && !Array.isArray(ArrayClass)",
    );
    let correct: bool = msg![env;value toBool];
    assert!(
        correct,
        "Objective-C classes must not be converted as Foundation instances"
    );
    let value = evaluate(
        env,
        context,
        "(function(){const a=[2,4,6];return a.reduce((x,y)=>x+y,0)})()",
    );
    let number: f64 = msg![env;value toDouble];
    assert_eq!(number, 12.0);
    let class = env.objc.get_known_class("CIJavaScriptExport", &mut env.mem);
    let key = ns_string::get_static_str(env, "Bridge");
    () = msg![env;context setObject:class forKeyedSubscript:key];
    let value=evaluate(env,context,"globalThis.b=new Bridge(7);b.value+=2;if(b.add(3,4)!==7)throw Error('double ABI');if(b.echo({a:[1,true,'ok']}).a[2]!=='ok')throw Error('Foundation graph');if(b.stringEcho(42)!=='42')throw Error('typed NSString');if(!(b instanceof Bridge))throw Error('constructor prototype');if(b.rect.width!==30||b.rect.y!==2)throw Error('struct return');if(!Object.keys(b).includes('value'))throw Error('property enumeration');b.roundtripValue(x=>x+b.value,10)");
    let number: f64 = msg![env;value toDouble];
    assert_eq!(number, 19.0);
    let vm: id = msg![env;context virtualMachine];
    let proxy = evaluate(env, context, "b");
    let guest: id = msg![env;proxy toObject];
    let owner: id = msg_class![env;NSObject new];
    let managed: id = msg_class![env;JSManagedValue managedValueWithValue:proxy];
    for target in [guest, proxy, managed] {
        () = msg![env;vm addManagedReference:target withOwner:owner];
        () = msg![env;vm addManagedReference:target withOwner:owner];
        () = msg![env;vm removeManagedReference:target withOwner:owner];
    }
    let held: id = msg![env;managed value];
    let object: id = msg![env;held toObject];
    assert_eq!(object, guest);
    () = msg![env;vm removeManagedReference:proxy withOwner:owner];
    release(env, owner);
    let after = evaluate(env, context, "b.value");
    let number: i32 = msg![env;after toInt32];
    assert_eq!(number, 9);
    eprintln!("[CI-JS-OWNER-TEST] ObjC, proxy and managed add/remove and owner release passed");
    extern "C" {
        fn oldnewios_ci_js_nil_kinds() -> u32;
    }
    let direct: id = msg_class![env;JSValue valueWithObject:nil inContext:context];
    let returned = evaluate(env, context, "b.nilObject()");
    let du: bool = msg![env;direct isUndefined];
    let dn: bool = msg![env;direct isNull];
    let ru: bool = msg![env;returned isUndefined];
    let rn: bool = msg![env;returned isNull];
    let kinds = u32::from(du) | (u32::from(dn) << 1) | (u32::from(ru) << 2) | (u32::from(rn) << 3);
    assert_eq!(kinds,unsafe{oldnewios_ci_js_nil_kinds()},"Objective-C nil conversion must match native JavaScriptCore for both explicit values and exported method returns");
    let outside: id = msg_class![env;JSContext currentContext];
    assert_eq!(outside, nil);
    let callback = block(env);
    let key = ns_string::get_static_str(env, "doubleIt");
    () = msg![env;context setObject:callback forKeyedSubscript:key];
    let value = evaluate(env, context, "doubleIt(21)");
    let number: f64 = msg![env;value toDouble];
    assert_eq!(number, 42.0);
    let descriptor = evaluate(
        env,
        context,
        "({value:5,writable:false,enumerable:true,configurable:true})",
    );
    let object: id = msg_class![env;JSValue valueWithNewObjectInContext:context];
    let key = ns_string::get_static_str(env, "a");
    () = msg![env;object defineProperty:key descriptor:descriptor];
    let value: id = msg![env;object valueForProperty:key];
    let number: i32 = msg![env;value toInt32];
    assert_eq!(number, 5);
    check_c_api(env, context);
    // A graph with a repeated Foundation object and an actual cycle retains
    // both edges in JavaScript instead of recursively copying forever.
    let array: id = msg_class![env;NSMutableArray new];
    let child: id = msg_class![env;NSMutableDictionary new];
    () = msg![env;array addObject:child];
    () = msg![env;array addObject:child];
    () = msg![env;array addObject:array];
    let key = ns_string::get_static_str(env, "graph");
    () = msg![env;context setObject:array forKeyedSubscript:key];
    let value = evaluate(env, context, "graph[0]===graph[1] && graph[2]===graph");
    let result: bool = msg![env;value toBool];
    assert!(result);
    () = msg![env;array removeAllObjects];
    release(env, array);
    release(env, child);
    let source = ns_string::get_static_str(env, "throw new Error('native-bridge-marker')");
    let _: id = msg![env;context evaluateScript:source];
    let exception: id = msg![env;context exception];
    assert_ne!(exception, nil);
    let text: id = msg![env;exception toString];
    assert!(ns_string::to_rust_string(env, text).contains("native-bridge-marker"));
    () = msg![env;context setException:nil];
    let cleared: id = msg![env;context exception];
    assert_eq!(cleared, nil, "clearing must remove the exception handle");
    let undefined: id = msg_class![env;JSValue valueWithUndefinedInContext:context];
    () = msg![env;context setException:undefined];
    let thrown: id = msg![env;context exception];
    assert_ne!(thrown, nil);
    let is_undefined: bool = msg![env;thrown isUndefined];
    assert!(is_undefined);
    () = msg![env;context setException:nil];
    let value = evaluate(env, context, "21*2");
    let result: i32 = msg![env;value toInt32];
    assert_eq!(result, 42);
    // Shared VM contexts can exchange values; independent VMs cannot share
    // native addresses or accidentally alias a token from another VM.
    let vm: id = msg![env;context virtualMachine];
    let sibling: id = msg_class![env;JSContext alloc];
    let sibling: id = msg![env;sibling initWithVirtualMachine:vm];
    let shared = evaluate(env, context, "({answer:42})");
    let key = ns_string::get_static_str(env, "shared");
    () = msg![env;sibling setObject:shared forKeyedSubscript:key];
    let result = evaluate(env, sibling, "shared.answer");
    let number: i32 = msg![env;result toInt32];
    assert_eq!(number, 42);
    () = msg![env;pool drain];
    release(env, sibling);
    release(env, context);
    eprintln!("[CI-JAVASCRIPT-CORE-TEST] native iOS27 script execution, JSExport metadata/alias, ARM32 doubles/structs, constructor/prototype, property mutation, nested callbacks/current scope, Foundation cycles, exceptions and shared-VM values passed");
}
fn proc(env: &mut Environment, name: &str) -> GuestFunction {
    env.dyld
        .create_proc_address(&mut env.mem, &mut env.cpu, name)
        .unwrap()
}
fn check_c_api(env: &mut Environment, context: id) {
    let string_make = proc(env, "_JSStringCreateWithCFString");
    let script = ns_string::get_static_str(env, "globalThis.fromC='桥接🙂';fromC");
    let script: MutVoidPtr = string_make.call_from_host(env, (script,));
    let out = env.mem.alloc_and_write(MutVoidPtr::null());
    let evaluate = proc(env, "_JSEvaluateScript");
    let value: MutVoidPtr = evaluate.call_from_host(
        env,
        (
            context.cast::<std::ffi::c_void>(),
            script,
            MutVoidPtr::null(),
            MutVoidPtr::null(),
            1i32,
            out,
        ),
    );
    let exception: MutVoidPtr = env.mem.read(out);
    assert!(exception.is_null());
    assert!(!value.is_null());
    let _: () = proc(env, "_JSValueProtect")
        .call_from_host(env, (context.cast::<std::ffi::c_void>(), value));
    let _: () = proc(env, "_JSStringRelease").call_from_host(env, (script,));
    let text: MutVoidPtr = proc(env, "_JSValueToStringCopy")
        .call_from_host(env, (context.cast::<std::ffi::c_void>(), value, out));
    let length: u32 = proc(env, "_JSStringGetLength").call_from_host(env, (text,));
    assert_eq!(length, 4);
    let chars: crate::mem::ConstPtr<u16> =
        proc(env, "_JSStringGetCharactersPtr").call_from_host(env, (text,));
    let utf16: Vec<u16> = (0..length).map(|i| env.mem.read(chars + i)).collect();
    assert_eq!(String::from_utf16(&utf16).unwrap(), "桥接🙂");
    let _: () = proc(env, "_JSStringRelease").call_from_host(env, (text,));
    let _: () = proc(env, "_JSValueUnprotect")
        .call_from_host(env, (context.cast::<std::ffi::c_void>(), value));
    let value = evaluate_js(env, context, "({alpha:1,beta:2})");
    let raw: MutVoidPtr = msg![env;value JSValueRef];
    let names: MutVoidPtr = proc(env, "_JSObjectCopyPropertyNames")
        .call_from_host(env, (context.cast::<std::ffi::c_void>(), raw));
    let count: u32 = proc(env, "_JSPropertyNameArrayGetCount").call_from_host(env, (names,));
    assert_eq!(count, 2);
    let name: MutVoidPtr =
        proc(env, "_JSPropertyNameArrayGetNameAtIndex").call_from_host(env, (names, 0u32));
    let length: u32 = proc(env, "_JSStringGetLength").call_from_host(env, (name,));
    assert_eq!(length, 5);
    let _: () = proc(env, "_JSPropertyNameArrayRelease").call_from_host(env, (names,));
    env.mem.free(out.cast());
    eprintln!("[CI-JAVASCRIPT-C-API-TEST] native iOS27 C/Objective-C shared VM, real evaluate, weak/protected references, UTF16 strings and property-name ownership passed");
}
fn evaluate_js(env: &mut Environment, context: id, script: &str) -> id {
    evaluate(env, context, script)
}
