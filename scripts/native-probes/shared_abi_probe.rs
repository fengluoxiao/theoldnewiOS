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
fn verify_preference_domains(env: &mut Environment) {
    use crate::objc::{id, msg, msg_class, nil, release};
    let a = ns_string::get_static_str(env, "org.example.ci.prefs-a");
    let b = ns_string::get_static_str(env, "org.example.ci.prefs-b");
    let key = ns_string::get_static_str(env, "CISharedPreference");
    let standard: id = msg_class![env; NSUserDefaults standardUserDefaults];
    let suite: id = msg_class![env; NSUserDefaults alloc];
    let suite: id = msg![env; suite initWithSuiteName:a];
    let valid: MutPtr<u8> = env.mem.alloc(1).cast();
    () = msg![env; suite setInteger:37i32 forKey:key];
    let args = [key.to_bits(), a.to_bits(), valid.to_bits()];
    assert_eq!(call(env, "_CFPreferencesGetAppIntegerValue", &args)[0], 37);
    assert_eq!(env.mem.read(valid), 1);
    let flag: id = msg_class![env; NSNumber numberWithBool:false];
    call(env, "_CFPreferencesSetAppValue", &[key.to_bits(), flag.to_bits(), b.to_bits()]);
    let other = [key.to_bits(), b.to_bits(), valid.to_bits()];
    assert_eq!(call(env, "_CFPreferencesGetAppBooleanValue", &other)[0] & 255, 0);
    assert_eq!(env.mem.read(valid), 1);
    () = msg![env; standard addSuiteNamed:a];
    let inherited: i32 = msg![env; standard integerForKey:key];
    assert_eq!(inherited, 37);
    () = msg![env; standard removeSuiteNamed:a];
    let missing: id = msg![env; standard objectForKey:key];
    assert_eq!(missing, nil);
    assert_eq!(call(env, "_CFPreferencesAppSynchronize", &[a.to_bits()])[0] & 255, 1);
    let file = env.fs.home_directory().join("Library/Preferences/org.example.ci.prefs-a.plist");
    let file = ns_string::from_rust_string(env, file.as_str().to_owned());
    let disk: id = msg_class![env; NSDictionary dictionaryWithContentsOfFile:file];
    let saved: id = msg![env; disk objectForKey:key];
    let number: i32 = msg![env; saved intValue];
    assert_eq!(number, 37);
    call(env, "_CFPreferencesSetAppValue", &[key.to_bits(), 0, b.to_bits()]);
    call(env, "_CFPreferencesGetAppBooleanValue", &other);
    assert_eq!(env.mem.read(valid), 0);
    () = msg![env; suite removeObjectForKey:key];
    let ok: bool = msg![env; standard synchronize];
    assert!(ok);
    env.mem.free(valid.cast());
    release(env, file);
    release(env, suite);
}

pub fn run(env:&mut Environment) {
    let regs=*env.cpu.regs();let cpsr=env.cpu.cpsr();
    verify_preference_domains(env);
    verify_insets_and_layout(env);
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

fn verify_insets_and_layout(env: &mut Environment) {
    use crate::{frameworks::uikit::ui_geometry::UIEdgeInsets, objc::{id, msg, msg_class, release}};
    let guarded: MutPtr<u8> = env.mem.alloc(24).cast();
    for mask in 0u32..32 {
        env.mem.bytes_at_mut(guarded, 24).fill(0xa5);
        call(env, "_UIEdgeInsetsMakeWithEdges", &[guarded.to_bits()+4, mask, (-2.5f32).to_bits()]);
        let actual = output_words(env, guarded+4u32, 4);
        let expected: Vec<u32> = [1,2,4,8].map(|bit|if mask & bit != 0 {(-2.5f32).to_bits()}else{0}).to_vec();
        assert_eq!(actual, expected);
        assert_eq!(env.mem.bytes_at(guarded, 4), &[0xa5;4]);
        assert_eq!(env.mem.bytes_at(guarded+20u32, 4), &[0xa5;4]);
    }
    let inset = UIEdgeInsets {top:1.25,left:-2.5,bottom:3.75,right:4.5};
    let scroll:id=msg_class![env;UIScrollView new];
    let zero = UIEdgeInsets::default();
    ()=msg![env;scroll setScrollIndicatorInsets:inset];
    let indicator:UIEdgeInsets=msg![env;scroll scrollIndicatorInsets];
    assert_eq!(indicator,inset);
    ()=msg![env;scroll _setContentScrollInset:inset];
    let extra:UIEdgeInsets=msg![env;scroll _contentScrollInset];
    let public:UIEdgeInsets=msg![env;scroll contentInset];
    assert_eq!((extra,public),(inset,zero));
    let mut offset:crate::frameworks::core_graphics::CGPoint=msg![env;scroll contentOffset];
    assert_eq!((offset.x,offset.y),(-inset.left,-inset.top));
    offset.y=90.0;
    ()=msg![env;scroll setContentOffset:offset];
    ()=msg![env;scroll _setContentScrollInset:zero];
    let moved:crate::frameworks::core_graphics::CGPoint=msg![env;scroll contentOffset];
    assert_eq!((moved.x,moved.y),(0.0,90.0));
    ()=msg![env;scroll _setAutomaticContentOffsetAdjustmentEnabled:false];
    ()=msg![env;scroll _setContentScrollInset:inset];
    let unchanged:crate::frameworks::core_graphics::CGPoint=msg![env;scroll contentOffset];
    assert_eq!(unchanged,moved);
    ()=msg![env;scroll setContentInset:inset];
    let result:UIEdgeInsets=msg![env;scroll contentInset];
    assert_eq!(result,inset);
    let button:id=msg_class![env;UIButton new];
    ()=msg![env;button setContentEdgeInsets:inset];
    let result:UIEdgeInsets=msg![env;button contentEdgeInsets];
    assert_eq!(result,inset);
    let value:id=msg_class![env;NSValue valueWithUIEdgeInsets:inset];
    let result:UIEdgeInsets=msg![env;value UIEdgeInsetsValue];
    assert_eq!(result,inset);
    let type_ptr:crate::mem::ConstVoidPtr=msg![env;value objCType];
    assert_eq!(env.mem.cstr_at_utf8(type_ptr.cast()).unwrap(),"{UIEdgeInsets=ffff}");
    env.mem.bytes_at_mut(guarded,24).fill(0xa5);
    let buffer=(guarded+4u32).cast::<std::ffi::c_void>();
    ()=msg![env;value getValue:buffer];
    let copied:UIEdgeInsets=env.mem.read(buffer.cast());
    assert_eq!(copied,inset);
    assert_eq!(env.mem.bytes_at(guarded,4),&[0xa5;4]);
    assert_eq!(env.mem.bytes_at(guarded+20u32,4),&[0xa5;4]);
    release(env,button);release(env,scroll);env.mem.free(guarded.cast());
    let pairs=[(0.0f32,0.0f32,true),(0.0,f32::EPSILON/2.0,true),
        (0.0,f32::EPSILON,false),(1.0,2.0,false),(f32::INFINITY,f32::INFINITY,false),(f32::NAN,0.0,false)];
    for (a,b,expected) in pairs {
        assert_eq!(call(env,"_MPUFloatEqualToFloat",&[a.to_bits(),b.to_bits()])[0]!=0,expected);
    }
    for (a,b,le,ge) in [(1.0f32,2.0f32,true,false),(2.0,1.0,false,true),(1.0,1.0,true,true),(f32::NAN,0.0,false,false)] {
        assert_eq!(call(env,"_MPUFloatLessThanOrEqualToFloat",&[a.to_bits(),b.to_bits()])[0]!=0,le);
        assert_eq!(call(env,"_MPUFloatGreaterThanOrEqualToFloat",&[a.to_bits(),b.to_bits()])[0]!=0,ge);
    }
    for (symbol,value,scale,expected) in [
        ("_MPUFloatRoundForScale",1.25f32,2.0f32,1.5f32),
        ("_MPUFloatRoundForScale",-1.25,2.0,-1.5),
        ("_MPUFloatCeilForScale",1.01,2.0,1.5),
        ("_MPUFloatCeilForScale",-1.01,2.0,-1.0),
        ("_MPUFloatFloorForScale",1.49,2.0,1.0),
        ("_MPUFloatFloorForScale",-1.01,2.0,-1.5),
    ] {assert_eq!(f32::from_bits(call(env,symbol,&[value.to_bits(),scale.to_bits()])[0]),expected);}
    let screen:id=msg_class![env;UIScreen mainScreen];let scale:f32=msg![env;screen scale];
    assert_eq!(f32::from_bits(call(env,"_MPUFloatGetSafeScaleForValue",&[0])[0]),scale);
    eprintln!("[CI-INSET-LAYOUT-ABI] native iOS27 interpreter: 32 edge masks, guarded 16-byte sret, scroll/button/NSValue round trips and MPU float epsilon/rounding contracts passed");
}
