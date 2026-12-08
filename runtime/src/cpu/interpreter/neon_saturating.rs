/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! Saturation, narrowing, absolute differences and pairwise integer reductions.
use super::{InterpreterCpu,vfp::{vector_lane,set_vector_lane,sign_extend_lane}};
use crate::cpu::CpuState;
fn number(value:u64,width:u32,unsigned:bool)->i128 {
    if unsigned {i128::from(value)} else {i128::from(sign_extend_lane(value,width))}
}
impl InterpreterCpu {
    fn saturate_lane(&mut self,value:i128,width:u32,unsigned:bool)->u64 {
        let (min,max)=if unsigned {(0,(1i128<<width)-1)}
            else {(-(1i128<<(width-1)),(1i128<<(width-1))-1)};
        let clipped=value.clamp(min,max);
        if clipped!=value {self.fpscr|=1<<27;}
        clipped as u64
    }
    pub(super) fn neon_saturating(&mut self,insn:u32,pc:u32,u:u32)->Option<CpuState> {
        let rd=((((insn>>22)&1)<<4)|((insn>>12)&15)) as usize;
        let rn=((((insn>>7)&1)<<4)|((insn>>16)&15)) as usize;
        let rm=((((insn>>5)&1)<<4)|(insn&15)) as usize;
        let quad=insn&0x40!=0;
        let size=(insn>>20)&3;
        let op=(insn>>8)&15;
        let mut out=[0;2];
        let count;
        if insn&0x0080_0f10==0x0000_0010 || insn&0x0080_0f10==0x0000_0210 {
            // VQADD/VQSUB, signed/unsigned 8/16/32/64, D or Q.
            if quad && (rd|rn|rm)&1!=0 {return None;}
            let width=8<<size;count=if quad {2} else {1};
            let a=[self.get_dreg(rn),if quad {self.get_dreg(rn+1)} else {0}];
            let b=[self.get_dreg(rm),if quad {self.get_dreg(rm+1)} else {0}];
            for lane in 0..64*count/width {
                let a=number(vector_lane(&a,lane,width),width,u!=0);
                let b=number(vector_lane(&b,lane,width),width,u!=0);
                let result=self.saturate_lane(if op==0 {a+b} else {a-b},width,u!=0);
                set_vector_lane(&mut out,lane,width,result);
            }
        } else if u==1 && insn&0x00b3_0f10==0x00b2_0200 && (insn>>6)&3!=0 {
            // VQMOVUN (signed -> unsigned), VQMOVN.S/U. The two opcode bits
            // are not a D/Q flag: source is Q, destination is D in every form.
            let size=(insn>>18)&3;let kind=(insn>>6)&3;
            if size==3 || rm&1!=0 {return None;}
            let width=8<<size;count=1;
            let source=[self.get_dreg(rm),self.get_dreg(rm+1)];
            for lane in 0..64/width {
                let value=number(vector_lane(&source,lane,width*2),width*2,kind==3);
                let result=self.saturate_lane(value,width,kind!=2);
                set_vector_lane(&mut out,lane,width,result);
            }
        } else if u==1 && insn&0x00b3_0fd0==0x00b2_0300 {
            // VSHLL.I8/I16/I32 by the full source width (separate encoding).
            let size=(insn>>18)&3;if size==3 || rd&1!=0 {return None;}
            let width=8<<size;count=2;
            let source=[self.get_dreg(rm),0];
            for lane in 0..64/width {
                set_vector_lane(&mut out,lane,width*2,vector_lane(&source,lane,width)<<width);
            }
        } else if (insn&0x0080_0010==0 && op==11 && matches!(size,1|2))
            || (insn&0x0080_0050==0x0080_0040 && matches!(op,12|13) && matches!(size,1|2)) {
            // VQDMULH/VQRDMULH, vector and by scalar lane. Scalar U selects D/Q;
            // vector U selects rounding. The arithmetic is always signed.
            let scalar=insn&0x0080_0000!=0;
            let quad=if scalar {u!=0} else {quad};
            if quad && (rd|rn|if scalar {0} else {rm})&1!=0 {return None;}
            let width=8<<size;count=if quad {2} else {1};
            let a=[self.get_dreg(rn),if quad {self.get_dreg(rn+1)} else {0}];
            let b=if scalar {
                let (reg,lane)=if size==1 {((insn&7) as usize,((insn>>5)&1)*2+((insn>>3)&1))}
                    else {((insn&15) as usize,(insn>>5)&1)};
                [vector_lane(&[self.get_dreg(reg),0],lane,width),0]
            } else {[self.get_dreg(rm),if quad {self.get_dreg(rm+1)} else {0}]};
            let rounding=if if scalar {op==13} else {u!=0} {1i128<<(width-1)} else {0};
            for lane in 0..64*count/width {
                let a=number(vector_lane(&a,lane,width),width,false);
                let b=number(if scalar {b[0]} else {vector_lane(&b,lane,width)},width,false);
                let result=self.saturate_lane((2*a*b+rounding)>>width,width,false);
                set_vector_lane(&mut out,lane,width,result);
            }
        } else if insn&0x0080_0000==0 && size<3 && matches!(op,6|7|10) {
            // VMAX/VMIN, VABD/VABA and VPMAX/VPMIN, signed/unsigned.
            let pairwise=op==10;
            if (pairwise && quad) || (!pairwise && quad && (rd|rn|rm)&1!=0) {return None;}
            let width=8<<size;count=if quad {2} else {1};
            let a=[self.get_dreg(rn),if quad {self.get_dreg(rn+1)} else {0}];
            let b=[self.get_dreg(rm),if quad {self.get_dreg(rm+1)} else {0}];
            let old=[self.get_dreg(rd),if quad {self.get_dreg(rd+1)} else {0}];
            let select_min=insn&0x10!=0;
            for lane in 0..64*count/width {
                let (av,bv)=if pairwise {
                    let half=32/width;let source=if lane<half {&a} else {&b};let i=lane%half*2;
                    (vector_lane(source,i,width),vector_lane(source,i+1,width))
                } else {(vector_lane(&a,lane,width),vector_lane(&b,lane,width))};
                let a=number(av,width,u!=0);let b=number(bv,width,u!=0);
                let result=if op==7 {
                    (a-b).unsigned_abs() as u64+if select_min {vector_lane(&old,lane,width)} else {0}
                } else if if select_min {a<b} else {a>b} {av} else {bv};
                set_vector_lane(&mut out,lane,width,result);
            }
        } else {return None;}
        self.set_dreg(rd,out[0]);if count==2 {self.set_dreg(rd+1,out[1]);}
        self.regs[15]=pc.wrapping_add(4);Some(CpuState::Normal)
    }
}
