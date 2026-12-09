//! Native iOS27 test of guest-callable host IMPs and saved snapshots.
use crate::{Environment, abi::{CallFromHost, GuestFunction},
    frameworks::core_graphics::{CGPoint, CGRect, CGSize},
    objc::{self, id, msg, msg_class, objc_classes, release, SEL}};

pub const CLASSES: objc::ClassExports = objc_classes! {
(env, this, _cmd);
@implementation OldNewiOSHostIMPProbe: NSObject
- (u32)first { 0x11 }
- (u32)second { 0x22 }
- (u32)mix:(u32)a b:(u32)b c:(u32)c d:(u32)d e:(u32)e {
    a.wrapping_add(b.wrapping_mul(3)).wrapping_add(c.wrapping_mul(5))
        .wrapping_add(d.wrapping_mul(7)).wrapping_add(e.wrapping_mul(11))
}
- (CGRect)rectangle { CGRect{origin:CGPoint{x:3.5,y:-2.0},size:CGSize{width:19.0,height:23.0}} }
@end
};

fn invoke(env:&mut Environment, pointer:crate::mem::ConstVoidPtr, object:id, selector:SEL)->u32 {
    GuestFunction::from_addr_with_thumb_bit(pointer.to_bits()).call_from_host(env,(object,selector))
}

pub fn run(env:&mut Environment) {
    let registers=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let object:id=msg_class![env;OldNewiOSHostIMPProbe new];
    let class=env.objc.get_known_class("OldNewiOSHostIMPProbe",&mut env.mem);
    let first=env.objc.lookup_selector("first").unwrap();
    let second=env.objc.lookup_selector("second").unwrap();
    let method_a=objc::class_getInstanceMethod(env,class,first);
    let method_b=objc::class_getInstanceMethod(env,class,second);
    let original_a=objc::method_getImplementation(env,method_a);
    let original_b=objc::method_getImplementation(env,method_b);
    assert_ne!(original_a,original_b);
    assert_eq!(invoke(env,original_a,object,first),0x11,"direct host IMP call");
    assert_eq!(invoke(env,original_b,object,second),0x22);
    assert_eq!(objc::method_getImplementation(env,method_a),original_a,"stable lookup");
    assert_eq!(objc::method_setImplementation(env,method_a,original_b),original_a);
    assert_eq!(objc::class_getMethodImplementation(env,class,first),original_b);
    assert_eq!(invoke(env,original_a,object,first),0x11,"saved old IMP after replacement");
    let value:u32=msg![env;object first];assert_eq!(value,0x22);
    objc::method_setImplementation(env,method_a,original_a);
    objc::method_exchangeImplementations(env,method_a,method_b);
    let value:u32=msg![env;object first];assert_eq!(value,0x22);
    let value:u32=msg![env;object second];assert_eq!(value,0x11);
    assert_eq!(objc::method_getImplementation(env,method_b),original_a,"IMP follows implementation across selectors");
    assert_eq!(invoke(env,original_a,object,first),0x11,"saved IMP after exchange");
    objc::method_exchangeImplementations(env,method_a,method_b);
    let mix=env.objc.lookup_selector("mix:b:c:d:e:").unwrap();
    let pointer=objc::class_getMethodImplementation(env,class,mix);
    let actual:u32=GuestFunction::from_addr_with_thumb_bit(pointer.to_bits())
        .call_from_host(env,(object,mix,2u32,3u32,5u32,7u32,11u32));
    assert_eq!(actual,206,"IMP register and stack arguments");
    eprintln!("[CI-HOST-IMP-CALLS] native direct calls, immutable snapshots, method exchange and stack arguments passed");
    let rectangle=env.objc.lookup_selector("rectangle").unwrap();
    let pointer=objc::class_getMethodImplementation_stret(env,class,rectangle);
    // A normal ARM32 caller passes the struct destination in r0 before self
    // and _cmd. Spell that ABI explicitly: the host-to-guest test convenience
    // adapter does not implement large Rust return values and asserts before
    // entering guest code. Keep the actual bridge's struct-return assertion.
    let output=env.mem.alloc(crate::mem::guest_size_of::<CGRect>()).cast::<CGRect>();
    let _:()=GuestFunction::from_addr_with_thumb_bit(pointer.to_bits()).call_from_host(env,(output,object,rectangle));
    let actual:CGRect=env.mem.read(output);
    env.mem.free(output.cast());
    assert_eq!((actual.origin.x,actual.origin.y,actual.size.width,actual.size.height),(3.5,-2.0,19.0,23.0),"IMP struct return");
    release(env,object);env.cpu.regs_mut().copy_from_slice(&registers);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-HOST-IMP-TEST] native iOS27 direct calls, stable saved implementations, replacement, exchange, stack arguments and struct returns passed");
}
