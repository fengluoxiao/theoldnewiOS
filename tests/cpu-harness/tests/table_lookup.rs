use oldnewios_cpu_tests::{cpu::{Cpu,CpuContext,CpuError,CpuState},mem::Mem};

#[test]
fn byte_table_and_extension_cover_all_lengths_register_banks_and_aliases() {
 for thumb in [false,true] {
  for extend in [false,true] {
   for count in 1..=4usize {
    for base in [0usize,16,28] {
     for (destination,index_register) in [(4usize,12usize),(base,12),(base,base),(12,12)] {
      let mut instruction=0xf3b00800u32 | (((count-1) as u32)<<8)
        | (((base&15) as u32)<<16) | (((base&16) as u32)<<3)
        | (((destination&15) as u32)<<12) | (((destination&16) as u32)<<18)
        | (index_register&15) as u32 | (((index_register&16) as u32)<<1)
        | ((extend as u32)<<6);
      if thumb { instruction=(instruction&0x00ffffff)|0xff000000; }
      let mut mem=Mem::new();
      mem.load(0x1000,&if thumb {instruction.rotate_left(16).to_le_bytes()} else {instruction.to_le_bytes()});
      let mut cpu=Cpu::new(Some(&mut mem));let mut context=CpuContext::new();
      let mut bytes=[0u8;256];
      for (i,value) in bytes.iter_mut().enumerate(){*value=(i as u8).wrapping_add(0x31);}
      let indexes=[0u8,7,8,15,23,31,32,255];
      bytes[index_register*8..index_register*8+8].copy_from_slice(&indexes);
      let old=bytes;
      for (r,word) in context.extregs.iter_mut().enumerate(){*word=u32::from_le_bytes(bytes[r*4..r*4+4].try_into().unwrap());}
      context.regs[15]=0x1000;context.cpsr=Cpu::CPSR_USER_MODE|if thumb {Cpu::CPSR_THUMB}else{0};
      context.fpscr=0xa800009f;
      cpu.swap_context(&mut context);
      assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Normal),"{instruction:08x}");
      cpu.swap_context(&mut context);
      for lane in 0..8 {
       let index=indexes[lane] as usize;
       bytes[destination*8+lane]=if index<count*8 {old[base*8+index]}
          else if extend {old[destination*8+lane]}else{0};
      }
      for r in 0..64 {assert_eq!(context.extregs[r],u32::from_le_bytes(bytes[r*4..r*4+4].try_into().unwrap()),"{instruction:08x} s{r}");}
      assert_eq!(context.fpscr,0xa800009f);assert_eq!(context.regs[15],0x1004);
     }
    }
   }
  }
 }
}

#[test]
fn invalid_vfp_register_lists_and_table_ranges_return_guest_undefined() {
 // Odd count three is a valid legacy one-double transfer plus padding.
 // Odd count one still has no registers and must remain undefined.
 for instruction in [0xf3bf0b80u32,0xecc0fa02,0xec8efa35,0xec800b01,0xec800b00] {
  let mut mem=Mem::new();mem.load(0x1000,&instruction.to_le_bytes());
  let mut cpu=Cpu::new(Some(&mut mem));cpu.regs_mut()[15]=0x1000;cpu.regs_mut()[0]=0x4000;
  assert!(matches!(cpu.run_or_step(&mut mem,None),CpuState::Error(CpuError::UndefinedInstruction)),"{instruction:08x}");
  assert_eq!(&mem.bytes[0x4000..0x4100],&[0u8;256]);
 }
}
