"""Check the original mutable glyph-storage constructor's borrowed interface.

Reads private ARM32 metadata/code without executing it or copying Apple bytes
into a report. Requires capstone. This is an ownership/ABI clue, not an iOS
application, native shaping or callback behavior test.
"""
from pathlib import Path
import argparse
import hashlib
import json
import struct
from capstone import Cs,CS_ARCH_ARM,CS_MODE_ARM,CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM,ARM_OP_MEM,ARM_OP_REG
from check_original_ui_contracts import class_table
from scan_cached_framework_contracts import Cache


def symbols(cache,image):
    offset=cache.offset(cache.images[image]);count=struct.unpack_from('<I',cache.data,offset+16)[0]
    offset+=28
    for _ in range(count):
        command,size=struct.unpack_from('<II',cache.data,offset)
        if command==2:
            entries,length,strings,_=struct.unpack_from('<IIII',cache.data,offset+8)
            return {value&~1:cache.file_string(strings+name)
                    for i in range(length)
                    for name,_,_,_,value in [struct.unpack_from('<IBBHI',cache.data,entries+i*12)]
                    if value and name}
        offset+=size
    raise ValueError('Original libobjc symbol table absent')


def inspect(cache):
    image=next(p for p in cache.images if p.endswith('/CoreText.framework/CoreText'))
    cls=class_table(cache,[image])['_CTMutableGlyphStorage'];ro=cache.word(cls+16)&~3
    ivars=cache.word(ro+28);fields={}
    for i in range(cache.word(ivars+4)):
        item=ivars+8+i*cache.word(ivars)
        fields[cache.string(cache.word(item+4))]=cache.word(cache.word(item))
    methods=cache.word(ro+20);entry=None
    for i in range(cache.word(methods+4)):
        item=methods+8+i*(cache.word(methods)&~3)
        if cache.string(cache.word(item))=='initWithInterface:':entry=cache.word(item+8)
    if entry is None or not entry&1:raise ValueError('Expected original Thumb initializer')
    objc=next(p for p in cache.images if p.endswith('/libobjc.A.dylib'))
    exports=symbols(cache,objc);thumb=Cs(CS_ARCH_ARM,CS_MODE_THUMB);thumb.detail=True
    arm=Cs(CS_ARCH_ARM,CS_MODE_ARM);arm.detail=True
    def resolve(address):
        if address&~1 in exports:return exports[address&~1]
        values={};offset=cache.offset(address&~1)
        for ins in arm.disasm(cache.data[offset:offset+16],address&~1):
            ops=ins.operands;name=lambda op:ins.reg_name(op.reg)
            if ins.mnemonic=='ldr' and ops[1].type==ARM_OP_MEM:
                mem=ops[1].mem;base=ins.reg_name(mem.base)
                where=ins.address+8 if base=='pc'else values.get(base,0)
                values[name(ops[0])]=cache.word(where+mem.disp)
            elif ins.mnemonic=='add':
                values[name(ops[0])]=sum(ins.address+8 if name(op)=='pc'else values.get(name(op),0)for op in ops[1:])&0xffffffff
            if 'pc'in values:return exports.get(values['pc']&~1,'unknown')
        return 'unknown'
    regs={'r0':'self','r2':'borrowed interface'};calls=[];stores=[];finished=False
    start=entry&~1;offset=cache.offset(start)
    for ins in thumb.disasm(cache.data[offset:offset+512],start):
        ops=ins.operands;name=lambda op:ins.reg_name(op.reg)
        value=lambda op:op.imm if op.type==ARM_OP_IMM else regs.get(name(op))
        m=ins.mnemonic.split('.')[0]
        if m in ('mov','movs','movw','movt'):
            v=value(ops[1]);dest=name(ops[0])
            regs[dest]=((regs.get(dest,0)&65535)|(v<<16))if m=='movt'else v
        elif m in ('add','adds'):
            args=ops[1:]if len(ops)>2 else [ops[0],ops[1]]
            values=[ins.address+4 if op.type==ARM_OP_REG and name(op)=='pc'else value(op)for op in args]
            regs[name(ops[0])]=sum(values)&0xffffffff if all(isinstance(v,int)for v in values)else None
        elif m=='ldr' and ops[1].type==ARM_OP_MEM:
            mem=ops[1].mem;base=ins.reg_name(mem.base)
            where=(ins.address+4)&~3 if base=='pc'else regs.get(base)
            regs[name(ops[0])]=cache.word(where+mem.disp)if isinstance(where,int)else None
        elif m=='str' and ops[1].type==ARM_OP_MEM:
            mem=ops[1].mem;base=regs.get(ins.reg_name(mem.base));extra=regs.get(ins.reg_name(mem.index),0)if mem.index else 0
            if base=='initialized storage' and isinstance(extra,int):stores.append((mem.disp+extra,value(ops[0])))
        elif m in ('bl','blx'):
            symbol=resolve(value(ops[0]));selector=cache.string(regs['r1'])
            calls.append((symbol,selector))
            regs['r0']='initialized storage'if selector=='initWithCount:'else None
            for r in ('r1','r2','r3','ip'):regs[r]=None
        if m=='pop' and 'pc'in ins.op_str:finished=True;break
    if not finished:raise ValueError('Original constructor end not established')
    if [selector for _,selector in calls]!=['initWithCount:','release']:
        raise ValueError('Original constructor acquired additional calls; ownership needs review')
    if any(symbol not in ('_objc_msgSend','_objc_msgSendSuper','_objc_msgSendSuper2')for symbol,_ in calls):
        raise ValueError('Unrecognized constructor callee; ownership needs review')
    if (fields['_interface'],'borrowed interface')not in stores:raise ValueError('Direct borrowed interface ivar store absent')
    return dict(evidence='Static original ARM32 initializer only; no native or application execution',
        constructor='-[_CTMutableGlyphStorage initWithInterface:]',interface_ivar_offset=fields['_interface'],
        interface_store='borrowed argument directly stored; no retain call',calls=[dict(symbol=s,selector=m)for s,m in calls])


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--cache',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path);args=parser.parse_args()
    cache=Cache(args.cache);report=inspect(cache);report['cache_sha256']=hashlib.sha256(cache.data).hexdigest()
    args.output.parent.mkdir(parents=True,exist_ok=True);args.output.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report))
if __name__=='__main__':main()
