use oldnewios_cpu_tests::{cpu::{Cpu,CpuContext,CpuState},mem::Mem};
fn execute(mut instruction:u32,thumb:bool,initial:[u32;64])->CpuContext {
    if thumb {instruction=(instruction&0x00ffffff)|if instruction&0x01000000!=0 {0xff000000} else {0xef000000};}
    let mut mem=Mem::new();
    mem.load(0x1000,&if thumb {instruction.rotate_left(16).to_le_bytes()} else {instruction.to_le_bytes()});
    let mut cpu=Cpu::new(Some(&mut mem));let mut context=CpuContext::new();
    context.extregs=initial;context.regs[15]=0x1000;context.cpsr=0xa00f0010|if thumb {0x20} else {0};
    context.fpscr=0x80;cpu.swap_context(&mut context);
    assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Normal),"{instruction:08x}");
    cpu.swap_context(&mut context);assert_eq!(context.regs[15],0x1004);assert_eq!(context.cpsr&!0x20,0xa00f0010);
    context
}
fn bytes(registers:&[u32;64],d:usize,quad:bool)->[u8;16] {
    let mut result=[0;16];
    for i in 0..if quad {4} else {2} {result[i*4..i*4+4].copy_from_slice(&registers[d*2+i].to_le_bytes());}
    result
}
fn encode(base:u32,rd:usize,rn:usize,rm:usize)->u32 {
    base|((rd as u32&15)<<12)|((rd as u32&16)<<18)|((rn as u32&15)<<16)
        |((rn as u32&16)<<3)|(rm as u32&15)|((rm as u32&16)<<1)
}
#[cfg(target_arch="aarch64")]
unsafe fn native_addsub(a:[u8;16],b:[u8;16],width:u32,unsigned:bool,sub:bool)->[u8;16] {
    use std::arch::aarch64::*;use std::mem::transmute;
    macro_rules! pair {($add:ident,$subtract:ident)=>{transmute(if sub {$subtract(transmute(a),transmute(b))} else {$add(transmute(a),transmute(b))})}}
    match (width,unsigned) {
        (8,false)=>pair!(vqaddq_s8,vqsubq_s8),(8,true)=>pair!(vqaddq_u8,vqsubq_u8),
        (16,false)=>pair!(vqaddq_s16,vqsubq_s16),(16,true)=>pair!(vqaddq_u16,vqsubq_u16),
        (32,false)=>pair!(vqaddq_s32,vqsubq_s32),(32,true)=>pair!(vqaddq_u32,vqsubq_u32),
        (64,false)=>pair!(vqaddq_s64,vqsubq_s64),(64,true)=>pair!(vqaddq_u64,vqsubq_u64),_=>unreachable!(),
    }
}
#[cfg(target_arch="aarch64")]
unsafe fn native_narrow(a:[u8;16],width:u32,kind:u32)->[u8;8] {
    use std::arch::aarch64::*;use std::mem::transmute;
    match (width,kind) {
        (8,1)=>transmute(vqmovun_s16(transmute(a))), (8,2)=>transmute(vqmovn_s16(transmute(a))), (8,3)=>transmute(vqmovn_u16(transmute(a))),
        (16,1)=>transmute(vqmovun_s32(transmute(a))), (16,2)=>transmute(vqmovn_s32(transmute(a))), (16,3)=>transmute(vqmovn_u32(transmute(a))),
        (32,1)=>transmute(vqmovun_s64(transmute(a))), (32,2)=>transmute(vqmovn_s64(transmute(a))), (32,3)=>transmute(vqmovn_u64(transmute(a))), _=>unreachable!(),
    }
}
#[cfg(target_arch="aarch64")]
unsafe fn native_mulhigh(a:[u8;16],b:[u8;16],width:u32,rounded:bool)->[u8;16] {
    use std::arch::aarch64::*;use std::mem::transmute;
    match (width,rounded) {
        (16,false)=>transmute(vqdmulhq_s16(transmute(a),transmute(b))),
        (16,true)=>transmute(vqrdmulhq_s16(transmute(a),transmute(b))),
        (32,false)=>transmute(vqdmulhq_s32(transmute(a),transmute(b))),
        (32,true)=>transmute(vqrdmulhq_s32(transmute(a),transmute(b))),_=>unreachable!(),
    }
}
#[cfg(target_arch="aarch64")]
unsafe fn native_reduction(a:[u8;16],b:[u8;16],old:[u8;16],width:u32,unsigned:bool,op:u32,select:bool)->[u8;16] {
    use std::arch::aarch64::*;use std::mem::transmute;
    let ad:[u8;8]=a[..8].try_into().unwrap();let bd:[u8;8]=b[..8].try_into().unwrap();
    macro_rules! operations {($max:ident,$min:ident,$abd:ident,$aba:ident,$pmax:ident,$pmin:ident)=>{{
        if op==6 {transmute(if select {$min(transmute(a),transmute(b))}else{$max(transmute(a),transmute(b))})}
        else if op==7 && select {transmute($aba(transmute(old),transmute(a),transmute(b)))}
        else if op==7 {transmute($abd(transmute(a),transmute(b)))}
        else {let result:[u8;8]=transmute(if select {$pmin(transmute(ad),transmute(bd))}else{$pmax(transmute(ad),transmute(bd))});let mut output=[0;16];output[..8].copy_from_slice(&result);output}
    }}}
    match (width,unsigned) {
        (8,false)=>operations!(vmaxq_s8,vminq_s8,vabdq_s8,vabaq_s8,vpmax_s8,vpmin_s8),
        (8,true)=>operations!(vmaxq_u8,vminq_u8,vabdq_u8,vabaq_u8,vpmax_u8,vpmin_u8),
        (16,false)=>operations!(vmaxq_s16,vminq_s16,vabdq_s16,vabaq_s16,vpmax_s16,vpmin_s16),
        (16,true)=>operations!(vmaxq_u16,vminq_u16,vabdq_u16,vabaq_u16,vpmax_u16,vpmin_u16),
        (32,false)=>operations!(vmaxq_s32,vminq_s32,vabdq_s32,vabaq_s32,vpmax_s32,vpmin_s32),
        (32,true)=>operations!(vmaxq_u32,vminq_u32,vabdq_u32,vabaq_u32,vpmax_u32,vpmin_u32),_=>unreachable!(),
    }
}
#[test]
fn saturating_add_subtract_cover_both_states_widths_and_aliases() {
    let mut cases=0;
    for thumb in [false,true] {for size in 0..4 {for unsigned in [false,true] {for sub in [false,true] {for quad in [false,true] {
        for rd in [0usize,14,30] {for rn in [rd,20] {for rm in [rd,12] {
            let width=8u32<<size;let length=if quad {16} else {8};
            let mut initial=[0;64];
            for (i,value) in initial.iter_mut().enumerate() {*value=[0x7fffffff,0x80000000,0xffffffff,0x00000001,0x7f8081ff,0x80807f7f][i%6];}
            let a=bytes(&initial,rn,quad);let b=bytes(&initial,rm,quad);let mut expected=[0u8;16];let mut saturated=false;
            for lane in 0..length/(width as usize/8) {
                let first=lane*(width as usize/8);let size=width as usize/8;
                let mut av=[0;8];let mut bv=[0;8];av[..size].copy_from_slice(&a[first..first+size]);bv[..size].copy_from_slice(&b[first..first+size]);
                let convert=|value:u64| if unsigned {value as i128} else {(((value<<(64-width)) as i64)>>(64-width)) as i128};
                let a=convert(u64::from_le_bytes(av));let b=convert(u64::from_le_bytes(bv));
                let exact=if sub {a-b} else {a+b};
                let (min,max)=if unsigned {(0,(1i128<<width)-1)} else {(-(1i128<<(width-1)),(1i128<<(width-1))-1)};
                let clipped=exact.clamp(min,max);saturated|=clipped!=exact;
                expected[first..first+size].copy_from_slice(&(clipped as u64).to_le_bytes()[..size]);
            }
            #[cfg(target_arch="aarch64")]
            assert_eq!(&expected[..length],&unsafe{native_addsub(a,b,width,unsigned,sub)}[..length],"native ARM saturation oracle");
            let insn=encode(0xf2000010|((unsigned as u32)<<24)|(size<<20)|((sub as u32)<<9)|((quad as u32)<<6),rd,rn,rm);
            let context=execute(insn,thumb,initial);let actual=bytes(&context.extregs,rd,quad);
            assert_eq!(&actual[..length],&expected[..length],"{insn:08x}");
            assert_eq!(context.fpscr,0x80|if saturated {1<<27} else {0});
            for r in 0..64 {if !(rd*2..rd*2+length/4).contains(&r) {assert_eq!(context.extregs[r],initial[r]);}}
            cases+=1;
        }}}
    }}}}}
    assert_eq!(cases,768);
}
#[test]
fn narrowing_saturation_and_full_width_shift_preserve_aliased_sources() {
    for thumb in [false,true] {for size in 0..3u32 {for kind in 1..=3u32 {for rd in [0usize,1,30] {for rm in [0usize,rd&!1,30] {
        let width=8u32<<size;let mut initial=[0;64];for(i,v)in initial.iter_mut().enumerate(){*v=[0x80000000,0x7fffffff,0xffff007f,0x010000ff,0x00000100,0xffffffff][i%6];}
        let source=bytes(&initial,rm,true);let mut expected=[0u8;8];let mut saturated=false;
        for lane in 0..64/width {
            let size=(width*2/8)as usize;let start=lane as usize*size;let mut value=[0;8];value[..size].copy_from_slice(&source[start..start+size]);let raw=u64::from_le_bytes(value);
            let n=if kind==3 {raw as i128} else {(((raw<<(64-width*2))as i64)>>(64-width*2))as i128};
            let (min,max)=if kind==2 {(-(1i128<<(width-1)),(1i128<<(width-1))-1)} else {(0,(1i128<<width)-1)};
            let clipped=n.clamp(min,max);saturated|=clipped!=n;let target=lane as usize*(width as usize/8);
            expected[target..target+width as usize/8].copy_from_slice(&(clipped as u64).to_le_bytes()[..width as usize/8]);
        }
        #[cfg(target_arch="aarch64")]
        assert_eq!(expected,unsafe{native_narrow(source,width,kind)},"native ARM narrowing oracle");
        let insn=encode(0xf3b20200|(size<<18)|(kind<<6),rd,0,rm);let context=execute(insn,thumb,initial);
        assert_eq!(&bytes(&context.extregs,rd,false)[..8],&expected);assert_eq!(context.fpscr,0x80|if saturated {1<<27}else{0});
    }}}}}
    // VSHLL.I32 q15,d30,#32, with destination aliasing its input.
    for thumb in [false,true] {
        let mut initial=[0;64];initial[60]=0x12345678;initial[61]=0x89abcdef;
        let result=execute(encode(0xf3ba0300,30,0,30),thumb,initial);
        assert_eq!(&result.extregs[60..64],&[0,0x12345678,0,0x89abcdef]);assert_eq!(result.fpscr,0x80);
    }
}
#[test]
fn signed_doubling_high_multiply_handles_minimum_and_rounding() {
    for thumb in [false,true] {for rounded in [false,true] {
        let mut initial=[0;64];initial[0]=0x80008000;initial[1]=0x40004000;initial[4]=0x80008000;initial[5]=0x40004000;
        let result=execute(encode(0xf2100b00|((rounded as u32)<<24),0,0,2),thumb,initial);
        assert_eq!(&result.extregs[..2],&[0x7fff7fff,0x20002000]);assert_eq!(result.fpscr,0x08000080);
    }}
}
#[test]
fn scalar_saturating_multiply_covers_widths_lanes_and_overlapping_registers() {
    for thumb in [false,true] {for size in [1u32,2] {for rounded in [false,true] {for quad in [false,true] {
        for rd in [0usize,6,30] {for rn in [rd,20] {for scalar in [0usize,if size==1 {7}else{15}] {for lane in 0..(8/(1u32<<size)) {
            let width=8u32<<size;let nbytes=width as usize/8;let len=if quad {16}else{8};
            let mut initial=[0;64];for(i,v)in initial.iter_mut().enumerate(){*v=[0x80008000,0x7fff7fff,0xffff1234,0x00008000,0x00007fff,0x40000001][i%6];}
            let a=bytes(&initial,rn,quad);let s=bytes(&initial,scalar,false);let mut sb=[0;8];sb[..nbytes].copy_from_slice(&s[lane as usize*nbytes..(lane as usize+1)*nbytes]);
            let scalar_value=(((u64::from_le_bytes(sb)<<(64-width))as i64)>>(64-width))as i128;
            let mut expected=[0u8;16];let mut qc=false;
            for i in 0..len/nbytes {
                let mut av=[0;8];av[..nbytes].copy_from_slice(&a[i*nbytes..(i+1)*nbytes]);
                let value=(((u64::from_le_bytes(av)<<(64-width))as i64)>>(64-width))as i128;
                let value=(value*scalar_value*2+if rounded {1i128<<(width-1)}else{0})>>width;
                let clipped=value.clamp(-(1i128<<(width-1)),(1i128<<(width-1))-1);qc|=clipped!=value;
                expected[i*nbytes..(i+1)*nbytes].copy_from_slice(&(clipped as u64).to_le_bytes()[..nbytes]);
            }
            #[cfg(target_arch="aarch64")]
            {
                let mut broadcast=[0;16];for chunk in broadcast.chunks_mut(nbytes){chunk.copy_from_slice(&sb[..nbytes]);}
                assert_eq!(&expected[..len],&unsafe{native_mulhigh(a,broadcast,width,rounded)}[..len],"native ARM scalar high-multiply oracle");
            }
            let bits=if size==1 {(scalar as u32)|((lane&1)<<3)|((lane>>1)<<5)}else{(scalar as u32)|(lane<<5)};
            let insn=encode(0xf2800040|((quad as u32)<<24)|(size<<20)|((12+rounded as u32)<<8),rd,rn,0)|bits;
            let result=execute(insn,thumb,initial);assert_eq!(&bytes(&result.extregs,rd,quad)[..len],&expected[..len]);assert_eq!(result.fpscr,0x80|if qc {1<<27}else{0});
        }}}}
    }}}}
}
#[test]
fn minimum_maximum_absolute_difference_and_pairwise_families_preserve_aliases() {
    for thumb in [false,true] {for size in 0..3u32 {for unsigned in [false,true] {for op in [6u32,7,10] {for select in [false,true] {for quad in [false,true] {
        if op==10 && quad {continue;}
        for rd in [0usize,14,30] {for rn in [rd,12] {for rm in [rd,20] {
            let width=8u32<<size;let nbytes=width as usize/8;let len=if quad {16}else{8};
            let mut initial=[0;64];for(i,v)in initial.iter_mut().enumerate(){*v=[0x80017fff,0xfffffffe,0x7f80ff00,0x000001ff,0x76543210,0x00000001][i%6];}
            let a=bytes(&initial,rn,quad);let b=bytes(&initial,rm,quad);let old=bytes(&initial,rd,quad);let mut expected=[0u8;16];
            let value=|data:&[u8;16],index:usize| {let mut result=[0;8];result[..nbytes].copy_from_slice(&data[index*nbytes..(index+1)*nbytes]);u64::from_le_bytes(result)};
            let number=|n:u64| if unsigned {n as i128}else{(((n<<(64-width))as i64)>>(64-width))as i128};
            for lane in 0..len/nbytes {
                let (av,bv)=if op==10 {let half=4/nbytes;let source=if lane<half {&a}else{&b};let i=lane%half*2;(value(source,i),value(source,i+1))}else{(value(&a,lane),value(&b,lane))};
                let n=if op==7 {(number(av)-number(bv)).unsigned_abs()as u64+if select {value(&old,lane)}else{0}}
                    else if if select {number(av)<number(bv)}else{number(av)>number(bv)} {av}else{bv};
                expected[lane*nbytes..(lane+1)*nbytes].copy_from_slice(&n.to_le_bytes()[..nbytes]);
            }
            #[cfg(target_arch="aarch64")]
            assert_eq!(&expected[..len],&unsafe{native_reduction(a,b,old,width,unsigned,op,select)}[..len],"native ARM reduction oracle");
            let insn=encode(0xf2000000|((unsigned as u32)<<24)|(size<<20)|(op<<8)|((select as u32)<<4)|((quad as u32)<<6),rd,rn,rm);
            let result=execute(insn,thumb,initial);assert_eq!(&bytes(&result.extregs,rd,quad)[..len],&expected[..len]);assert_eq!(result.fpscr,0x80);
            for r in 0..64 {if !(rd*2..rd*2+len/4).contains(&r) {assert_eq!(result.extregs[r],initial[r]);}}
        }}}
    }}}}}}
}
