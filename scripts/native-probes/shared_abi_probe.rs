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
pub(crate) fn verify_asprintf(env: &mut Environment) {
    let regs = *env.cpu.regs(); let cpsr = env.cpu.cpsr();
    let format: MutPtr<u8> = env.mem.alloc(18).cast();
    let format_bytes = b"%s %llu %.2f %d\0";
    env.mem.bytes_at_mut(format, format_bytes.len() as u32).copy_from_slice(format_bytes);
    let text: MutPtr<u8> = env.mem.alloc(6).cast();
    env.mem.bytes_at_mut(text, 6).copy_from_slice(b"token\0");
    let out: MutPtr<u8> = env.mem.alloc(12).cast();
    env.mem.bytes_at_mut(out, 12).fill(0xa5);
    let integer = 0x123456789abcdef0u64;
    let double = 1.25f64.to_bits();
    // Darwin ARM32 places the string in r2 and splits the following u64
    // across r3/stack, then passes the double and signed integer on stack.
    let result = call(env, "_asprintf", &[out.to_bits()+4, format.to_bits(), text.to_bits(),
        integer as u32, (integer>>32) as u32, double as u32, (double>>32) as u32, (-7i32) as u32]);
    let expected = "token 1311768467463790320 1.25 -7";
    assert_eq!(result[0], expected.len() as u32);
    let allocated: MutPtr<u8> = env.mem.read((out+4u32).cast::<MutPtr<u8>>());
    assert_eq!(env.mem.cstr_at_utf8(allocated.cast_const()).unwrap(), expected);
    assert_eq!(env.mem.bytes_at(out, 4), &[0xa5;4]);
    assert_eq!(env.mem.bytes_at(out+8u32, 4), &[0xa5;4]);
    env.mem.free(allocated.cast()); env.mem.free(out.cast());
    env.mem.free(text.cast()); env.mem.free(format.cast());
    env.cpu.regs_mut().copy_from_slice(&regs); env.cpu.set_cpsr(cpsr);
    eprintln!("[CI-ASPRINTF-ABI] native iOS27 exported varargs string, split register/stack u64, double, signed integer, terminator and output guards passed");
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
