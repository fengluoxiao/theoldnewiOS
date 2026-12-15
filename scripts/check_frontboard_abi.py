"""Compare actual Rust method declarations with private original method tables.

The separately supplied Apple cache stays private. This is ABI evidence only,
not an original UIKit application or scene/lifecycle execution result.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
from check_callback_contracts import HEADER,mask_noncode
from check_coretext_public_abi import closing
from check_original_ui_contracts import class_table,method
from scan_cached_framework_contracts import Cache


def rust_methods(path):
    code=mask_noncode(path.read_text(encoding='utf-8'))
    for cls in re.finditer(r'@implementation\s+(\w+)(?:\s*:\s*\w+)?(.*?)@end',code,re.S):
        name,body=cls.groups()
        if name!='FBSSerialQueue':continue
        for match in HEADER.finditer(body):
            kind,first,signature=match.groups()
            header=body[match.start():match.end()]
            start=header.index('(');end=closing(header,start)
            result=header[start+1:end].strip()
            selector=first
            if re.match(r'\s*:',signature):
                selector+=':'+''.join(part+':'for part in re.findall(r'\b(\w+)\s*:\s*\(',signature))
            parameters=re.findall(r':\s*\(([^()]*)\)\s*\w+',signature)
            yield name,kind=='+',selector,result,parameters


def rust_type(value):
    if value in {'id','NSZonePtr'}:return 'ptr'
    if value=='()':return 'void'
    if value=='bool':return 'byte'
    if value in {'u32','i32'}:return 'word'
    if value=='f64':return 'double'
    raise ValueError('Unrecognized Rust FrontBoard ABI type: '+value)


def objc_types(value):
    # These FBS methods only use void, object/block/zone pointers, BOOL,
    # NSUInteger and double. Reject unfamiliar types instead of guessing.
    result=[];cursor=0
    while cursor<len(value):
        token=value[cursor];cursor+=1
        if token.isdigit():continue
        if token=='^':
            if value[cursor:cursor+1]!='{':raise ValueError('Unrecognized pointer '+value)
            end=value.index('}',cursor);cursor=end+1;result.append('ptr');continue
        if token in {'@',':'}:
            if value[cursor:cursor+1]=='?':cursor+=1
            result.append('ptr')
        elif token in {'c','B'}:result.append('byte')
        elif token in {'I','i','L','l'}:result.append('word')
        elif token=='d':result.append('double')
        elif token=='v':result.append('void')
        else:raise ValueError('Unrecognized Objective-C FrontBoard ABI type: '+value)
    if result[1:3]!=['ptr','ptr']:raise ValueError('Missing self/selector')
    return [result[0],*result[3:]]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    declarations=root/'runtime/src/frameworks/front_board_services.rs'
    cache=Cache(args.cache)
    image='/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices'
    classes=class_table(cache,[image]);records=[];local_only=[]
    for name,meta,selector,result,parameters in rust_methods(declarations):
        # allocWithZone is a standard NSObject allocation hook rather than a
        # method implemented by the original FBS class itself.
        if selector=='allocWithZone:':local_only.append(selector);continue
        address=classes[name]
        if meta:address=cache.word(address)
        encoding=method(cache,address,selector)
        actual=[rust_type(result),*[rust_type(p)for p in parameters]]
        expected=objc_types(encoding)if encoding else None
        records.append(dict(receiver=name,meta=meta,selector=selector,encoding=encoding,
                            rust=actual,original=expected,match=actual==expected))
    report=dict(evidence='Static original ARM32 ABI only; not native execution or launch success',
        cache_sha256=hashlib.sha256(cache.data).hexdigest(),
        declarations_sha256=hashlib.sha256(declarations.read_bytes()).hexdigest(),
        records=records,local_only=local_only)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    failures=[r['selector']for r in records if not r['match']]
    print(json.dumps(dict(checked=len(records),differences=failures,local_only=local_only)))
    if len(records)<14 or failures:raise SystemExit(1)


if __name__=='__main__':main()
