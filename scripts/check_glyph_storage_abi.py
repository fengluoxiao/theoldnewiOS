"""Verify declared guest glyph fields and callbacks against a private cache.

No Apple binary is copied to the repository. Abstract default methods are
checked too, so a data-bearing original base is not replaced by an empty class.
This proves memory/method ABI only, not shaping or an application's UI.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from check_callback_contracts import HEADER,mask_noncode
from check_coretext_public_abi import closing
from check_original_ui_contracts import class_table,method
from scan_cached_framework_contracts import Cache


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();root=Path(__file__).resolve().parents[1]
    declarations=root/'runtime/src/frameworks/core_text/native_fonts/glyph_storage.rs'
    source=declarations.read_text(encoding='utf-8');cache=Cache(args.cache)
    image='/System/Library/Frameworks/CoreText.framework/CoreText'
    cls=class_table(cache,[image])['CTGlyphStorageInterface']
    ro=cache.word(cls+16)&~3;size=cache.word(ro+8)
    rust_size=int(re.search(r'GuestLayout\s*\{\s*size:\s*(\d+)',source)[1])
    ivars=cache.word(ro+28);stride=cache.word(ivars);count=cache.word(ivars+4)
    expected={}
    for index in range(count):
        entry=ivars+8+index*stride
        expected[cache.string(cache.word(entry+4))]=dict(
            encoding=cache.string(cache.word(entry+8)),offset=cache.word(cache.word(entry)),
            alignment=cache.word(entry+12),size=cache.word(entry+16))
    pattern=r'GuestIvar\s*\{\s*name:"([^"]+)",encoding:"([^"]+)",offset:(\d+),size:(\d+),alignment:(\d+)\s*\}'
    actual={name:dict(encoding=encoding,offset=int(offset),size=int(length),alignment=int(alignment))
            for name,encoding,offset,length,alignment in re.findall(pattern,source)}
    if expected!=actual or rust_size!=size:raise ValueError('Glyph interface memory ABI mismatch')
    fields=[dict(name=name,**value)for name,value in expected.items()]
    records=[]
    types={'MutVoidPtr':'^v','MutPtr<CGSize>':'^{CGSize=ff}','i32':'i','u16':'S','u32':'I',
           'CGSize':'{CGSize=ff}','CFRange':'{?=ii}','()':'v'}
    code=mask_noncode(source)
    body=re.search(r'@implementation\s+CTGlyphStorageInterface\s*:\s*NSObject(.*?)@end',code,re.S)[1]
    for match in HEADER.finditer(body):
        kind,selector,signature=match.groups()
        header=body[match.start():match.end()];opening=header.index('(');end=closing(header,opening)
        result=header[opening+1:end].strip()
        if re.match(r'\s*:',signature):selector+=':'+''.join(p+':'for p in re.findall(r'\b(\w+)\s*:\s*\(',signature))
        parameters=re.findall(r':\s*\(([^()]*)\)\s*\w+',signature)
        encoding=method(cache,cls,selector)
        if not encoding:raise ValueError('Original glyph callback absent: '+selector)
        rust=types[result]+'@:'+''.join(types[p]for p in parameters)
        records.append(dict(selector=selector,original=encoding,rust=rust))
    # Use the actual production ARM32 encoding parser for widths/alignment.
    # Pointer pointee records are opaque here; the declared output CGSize
    # width is checked separately by its explicit Rust method type above.
    script=r'''
#![allow(dead_code)]
#[path=ENCODING]mod encoding;
fn normalize(value:&str)->String {
    value.replace("{?=","{=").replace("{CGSize=","{=").replace('l',"i")
}
fn main(){
    use std::io::Read;
    let mut data=String::new();std::io::stdin().read_to_string(&mut data).unwrap();
    for line in data.lines(){let(a,b)=line.split_once('\t').unwrap();
        let a=encoding::method_types(a).unwrap();let b=encoding::method_types(b).unwrap();
        assert_eq!(a.len(),b.len());
        for(a,b)in a.iter().zip(b.iter()){
            assert_eq!((a.size,a.align,&a.kind),(b.size,b.align,&b.kind));
            if a.kind!=encoding::Kind::Pointer{assert_eq!(normalize(&a.encoding),normalize(&b.encoding));}
        }
    }
}'''.replace('ENCODING',json.dumps((root/'runtime/src/objc/oldnewios_signature/encoding.rs').as_posix()))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='glyph-abi-',dir=args.output.parent)as directory:
        path=Path(directory)/'check.rs';path.write_text(script,encoding='utf-8');exe=path.with_suffix('.exe')
        subprocess.run(['rustc','--edition=2021',path,'-o',exe],check=True)
        subprocess.run([exe],input=''.join(r['original']+'\t'+r['rust']+'\n'for r in records),text=True,check=True)
    # Inspect the original base IMPs without saving Apple code in this report.
    methods=cache.word(ro+20);entry_size=cache.word(methods)&0xfffc
    abstracts=[]
    for index in range(cache.word(methods+4)):
        entry=methods+8+index*entry_size;name=cache.string(cache.word(entry))
        address=cache.word(entry+8)&~1;offset=cache.offset(address)
        first=int.from_bytes(cache.data[offset:offset+2],'little')
        second=int.from_bytes(cache.data[offset+2:offset+4],'little')
        correct=(first==0x2000 and second==0x4770)if name=='createCopy:'else first==0x4770
        if not correct:raise ValueError('Original abstract behavior differs: '+name)
        abstracts.append(name)
    if len(records)!=14 or len(abstracts)!=14 or len(fields)!=6:raise ValueError('Incomplete glyph interface contract')
    args.output.write_text(json.dumps(dict(evidence='Static ARM32 fields/callback ABI and abstract base behavior only; no UI pass',
        cache_sha256=hashlib.sha256(cache.data).hexdigest(),declarations_sha256=hashlib.sha256(source.encode()).hexdigest(),
        instance_bytes=size,ivars=fields,methods=records,abstract_methods_verified=abstracts),indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(instance_bytes=size,fields=len(fields),methods=len(records),abstract_methods=len(abstracts),differences=0)))


if __name__=='__main__':main()
