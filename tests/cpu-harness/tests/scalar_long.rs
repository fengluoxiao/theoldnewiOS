use oldnewios_cpu_tests::{cpu::{Cpu, CpuContext, CpuState}, mem::Mem};

#[test]
fn widening_scalar_multiply_families_cover_both_states_and_operand_aliases() {
    let mut cases=0;
    for thumb in [false,true] {
      for unsigned in [false,true] {
       for size in [1u32,2] {
        let width=8<<size;
        for op in [2u32,6,10] {
         for rd in [0u32,12,30] {
          for rn in [rd,rd+1,20] {
           for scalar_reg in [0,if size==1 {7} else {15}] {
            for scalar_lane in 0..64/width {
             let mut insn=0xf2800040 | (u32::from(unsigned)<<24) | (size<<20) | (op<<8)
                | ((rd&15)<<12) | ((rd&16)<<18) | ((rn&15)<<16) | ((rn&16)<<3) | scalar_reg;
             insn |= if size==1 { (scalar_lane&1)<<3 | (scalar_lane>>1)<<5 } else { scalar_lane<<5 };
             if thumb { insn=(insn&0x00ffffff) | if unsigned {0xff000000} else {0xef000000}; }
             let mut mem=Mem::new();
             let bytes=if thumb { ((insn<<16)|(insn>>16)).to_le_bytes() } else {insn.to_le_bytes()};
             mem.load(0x1000,&bytes);
             let mut cpu=Cpu::new(Some(&mut mem));
             let mut c=CpuContext::new();
             for (i,v) in c.extregs.iter_mut().enumerate() {
                 *v=[0x8000ffffu32,0x7fff0001,0xffffffff,0x80000000,0x13579bdf,0x2468ace0][i%6];
             }
             c.regs[15]=0x1000;c.cpsr=0xa80f0010 | if thumb {Cpu::CPSR_THUMB} else {0};c.fpscr=0x08000000;
             let initial=c.extregs;
             let d=|r:u32| u64::from(initial[r as usize*2]) | (u64::from(initial[r as usize*2+1])<<32);
             let mask=(1u64<<width)-1;
             let number=|value:u64| -> i128 {
                 if unsigned {value as i128} else if width==16 {value as u16 as i16 as i128} else {value as u32 as i32 as i128}
             };
             let scalar=number((d(scalar_reg)>>(scalar_lane*width))&mask);
             let source=d(rn);
             let old=(u128::from(d(rd+1))<<64)|u128::from(d(rd));
             let mut expected=0u128;
             let wide_mask=(1u128<<(width*2))-1;
             for lane in 0..64/width {
                 let product=number((source>>(lane*width))&mask)*scalar;
                 let accumulator=((old>>(lane*width*2))&wide_mask) as i128;
                 let result=match op {2=>accumulator+product,6=>accumulator-product,_=>product};
                 expected|=((result as u128)&wide_mask)<<(lane*width*2);
             }
             cpu.swap_context(&mut c);
             assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Normal),"{insn:08x}");
             cpu.swap_context(&mut c);
             for r in 0..64 {
                 let wanted=if (rd as usize*2..rd as usize*2+4).contains(&r) {
                     (expected>>((r-rd as usize*2)*32)) as u32
                 } else {initial[r]};
                 assert_eq!(c.extregs[r],wanted,"instruction {insn:08x}, register s{r}");
             }
             assert_eq!(c.fpscr,0x08000000);assert_eq!(c.regs[15],0x1004);
             cases+=1;
            }
           }
          }
         }
        }
       }
      }
    }
    assert_eq!(cases,1296);
}

#[test]
fn arm_reverse_family_and_prefetch_hints_preserve_unrelated_state() {
    for (base,expected) in [(0xe6bf0f30,0x01ff0080),(0xe6bf0fb0,0x008001ff),
                            (0xe6ff0f30,0x80ff0001),(0xe6ff0fb0,0x000001ff)] {
        for rd in [0usize,1] {
            let mut mem=Mem::new();mem.load(0x1000,&(base|((rd as u32)<<12)).to_le_bytes());
            let mut cpu=Cpu::new(Some(&mut mem));cpu.regs_mut()[15]=0x1000;cpu.regs_mut()[0]=0x8000ff01;
            assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Normal));
            assert_eq!(cpu.regs()[rd],expected);
        }
    }
    for insn in [0xf550f000u32,0xf5d0f200,0xf5dff004,0xf750f001,0xf7d0f101] {
        let mut mem=Mem::new();mem.load(0x1000,&insn.to_le_bytes());
        let mut cpu=Cpu::new(Some(&mut mem));cpu.regs_mut()[15]=0x1000;cpu.regs_mut()[0]=u32::MAX;cpu.regs_mut()[1]=0x80000000;
        assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Normal),"{insn:08x}");
        assert_eq!(cpu.regs()[0],u32::MAX);assert_eq!(cpu.regs()[1],0x80000000);
        assert_eq!(cpu.regs()[15],0x1004);
    }
}
