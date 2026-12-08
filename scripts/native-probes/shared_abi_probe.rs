//! Exported C calls through real guest registers/stack in the iOS27 runtime.
use crate::{Environment,cpu::Cpu,mem::{MutPtr,Ptr},frameworks::foundation::ns_string};

fn call(env:&mut Environment,name:&str,words:&[u32])->[u32;2] {
    let function=env.dyld.create_proc_address(&mut env.mem,&mut env.cpu,name).unwrap();
    let original_sp=env.cpu.regs()[Cpu::SP];
    let stack=original_sp-128;
    for (i,&value) in words.iter().enumerate() {
        if i<4 {env.cpu.regs_mut()[i]=value;}
        else {let ptr:MutPtr<u32>=Ptr::from_bits(stack+(i as u32-4)*4);env.mem.write(ptr,value);}
    }
    env.cpu.regs_mut()[Cpu::SP]=stack;
    function.call_without_pushing_stack_frame(env);
    let result=[env.cpu.regs()[0],env.cpu.regs()[1]];
    env.cpu.regs_mut()[Cpu::SP]=original_sp;
    result
}
fn output_words(env:&Environment,ptr:MutPtr<u8>,count:u32)->Vec<u32> {
    (0..count).map(|i|env.mem.read((ptr+i*4).cast::<u32>())).collect()
}
pub fn run(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    let buffer:MutPtr<u8>=env.mem.alloc(52).cast();
    env.mem.bytes_at_mut(buffer,52).fill(0xa5);
    call(env,"_CMTimeMake",&[buffer.to_bits(),1,0,2]);
    let start=output_words(env,buffer,6);
    assert_eq!(start,[1,0,2,1,0,0]);
    assert_eq!(env.mem.bytes_at(buffer+24u32,4),&[0xa5;4]);
    let bits=1.25f64.to_bits();
    call(env,"_CMTimeMakeWithSeconds",&[buffer.to_bits(),bits as u32,(bits>>32) as u32,600]);
    let duration=output_words(env,buffer,6);
    assert_eq!(duration[0],750);assert_eq!(duration[2],600);
    let mut words=vec![buffer.to_bits()];words.extend_from_slice(&start);words.extend_from_slice(&duration);
    env.mem.bytes_at_mut(buffer,52).fill(0xa5);
    call(env,"_CMTimeRangeMake",&words);
    assert_eq!(output_words(env,buffer,12),[start.clone(),duration.clone()].concat());
    assert_eq!(env.mem.bytes_at(buffer+48u32,4),&[0xa5;4]);
    let result=call(env,"_CMTimeGetSeconds",&start);
    assert_eq!(f64::from_bits(u64::from(result[0])|u64::from(result[1])<<32),0.5);
    let mut words=start.clone();words.extend_from_slice(&duration);
    assert_eq!(call(env,"_CMTimeCompare",&words)[0] as i32,-1);
    eprintln!("[CI-SHARED-ABI] CMTime 24-byte return, CMTimeRange 48-byte return, split stack arguments and double result passed");
    assert_eq!(call(env,"_CFStringGetMaximumSizeForEncoding",&[100,0x08000100])[0],300);
    assert_eq!(call(env,"_CFStringGetMaximumSizeForEncoding",&[i32::MAX as u32,0x08000100])[0],u32::MAX);
    assert_eq!(call(env,"_CFStringConvertWindowsCodepageToEncoding",&[65001])[0],0x08000100);
    let name=call(env,"_CFStringConvertEncodingToIANACharSetName",&[0x08000100])[0];
    let guest_name=Ptr::from_bits(name);
    assert_eq!(ns_string::to_rust_string(env,guest_name).to_lowercase(),"utf-8");
    assert_eq!(call(env,"_CFStringConvertIANACharSetNameToEncoding",&[name])[0],0x08000100);
    assert_eq!(call(env,"_CFStringConvertEncodingToIANACharSetName",&[0x08000100])[0],name);
    env.mem.free(buffer.cast());
    env.cpu.regs_mut().copy_from_slice(&regs);env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-SHARED-ABI] native charset tables, ARM32 overflow and guest string ownership passed");
}
