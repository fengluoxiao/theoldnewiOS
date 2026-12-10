// Appended only to the prepared UIView module during iOS27 native CI.
fn ci_scope_inner(env:&mut Environment, block:crate::mem::MutVoidPtr) {
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(!enabled);
    let data=env.mem.read(block.cast::<u32>()+5);
    let data=crate::mem::MutPtr::<u32>::from_bits(data);
    let result=env.mem.read(data);env.mem.write(data,result|4u32);
}
fn ci_scope_outer(env:&mut Environment, block:crate::mem::MutVoidPtr) {
    let data=crate::mem::MutPtr::<u32>::from_bits(env.mem.read(block.cast::<u32>()+5));
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(!enabled);
    let result=env.mem.read(data);env.mem.write(data,result|2u32);
    let inner=ci_scope_block(env,&(ci_scope_inner as fn(&mut Environment,crate::mem::MutVoidPtr)),data);
    ()=msg_class![env;UIView performWithoutAnimation:inner];
    env.mem.free(inner.cast());
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(!enabled);
    let result=env.mem.read(data);env.mem.write(data,result|8u32);
    ()=msg_class![env;UIView setAnimationsEnabled:true];
}
fn ci_scope_disabled(env:&mut Environment,block:crate::mem::MutVoidPtr) {
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(!enabled);
    let data=crate::mem::MutPtr::<u32>::from_bits(env.mem.read(block.cast::<u32>()+5));
    let result=env.mem.read(data);env.mem.write(data,result|32u32);
}
fn ci_scope_block(env:&mut Environment,
    action:crate::dyld::HostFunction,data:crate::mem::MutPtr<u32>)->crate::mem::MutPtr<()> {
    let class=env.objc.get_known_class("__NSStackBlock",&mut env.mem);
    let function:crate::dyld::HostFunction=action;
    let invoke=env.dyld.create_guest_function(&mut env.mem,"__CIAnimationScope",function);
    let block=env.mem.alloc(24).cast::<u32>();
    for (i,value) in [class.to_bits(),0,0,invoke.addr_with_thumb_bit(),0,data.to_bits()].into_iter().enumerate() {
        env.mem.write(block+i as u32,value);
    }
    block.cast()
}
pub(crate) fn ci_verify_animation_scope(env:&mut Environment) {
    extern "C" {fn oldnewios_ci_animation_scope()->u32;}
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let initial:bool=msg_class![env;UIView areAnimationsEnabled];
    let data=env.mem.alloc(4).cast::<u32>();env.mem.write(data,0u32);
    ()=msg_class![env;UIView setAnimationsEnabled:true];
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(enabled);
    env.mem.write(data,1u32);
    let block=ci_scope_block(env,&(ci_scope_outer as fn(&mut Environment,crate::mem::MutVoidPtr)),data);
    ()=msg_class![env;UIView performWithoutAnimation:block];
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(enabled);
    let result=env.mem.read(data);env.mem.write(data,result|16u32);
    env.mem.free(block.cast());
    ()=msg_class![env;UIView setAnimationsEnabled:false];
    let block=ci_scope_block(env,&(ci_scope_disabled as fn(&mut Environment,crate::mem::MutVoidPtr)),data);
    ()=msg_class![env;UIView performWithoutAnimation:block];
    let enabled:bool=msg_class![env;UIView areAnimationsEnabled];assert!(!enabled);
    let result=env.mem.read(data)|64u32;
    assert_eq!(result,unsafe{oldnewios_ci_animation_scope()});assert_eq!(result,127);
    ()=msg_class![env;UIView setAnimationsEnabled:initial];
    env.mem.free(block.cast());env.mem.free(data.cast());
    env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-ANIMATION-SCOPE-TEST] native iOS27 synchronous nested performWithoutAnimation, disabled initial state, restoration and ARM32 BOOL setters match; not Music UI or animation frame-rate evidence");
}
