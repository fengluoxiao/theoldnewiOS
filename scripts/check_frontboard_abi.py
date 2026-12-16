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
        if name not in {'FBSSerialQueue','FBSUIApplicationSystemService','FBSSceneSettings',
                        'FBSMutableSceneSettings','FBSSceneClientSettings','FBSMutableSceneClientSettings'}:continue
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
    if value=='f32':return 'float'
    if value=='CGRect':return 'rect16'
    raise ValueError('Unrecognized Rust FrontBoard ABI type: '+value)


def objc_types(value):
    # These FBS methods only use void, object/block/zone pointers, BOOL,
    # NSUInteger and double. Reject unfamiliar types instead of guessing.
    result=[];cursor=0
    while cursor<len(value):
        token=value[cursor];cursor+=1
        if token.isdigit():continue
        if token=='{':
            start=cursor-1;depth=1
            while depth:
                if value[cursor]=='{':depth+=1
                elif value[cursor]=='}':depth-=1
                cursor+=1
            if value[start:cursor]!='{CGRect={CGPoint=ff}{CGSize=ff}}':raise ValueError('Unrecognized aggregate '+value)
            result.append('rect16');continue
        if token=='^':
            if value[cursor:cursor+1]!='{':raise ValueError('Unrecognized pointer '+value)
            end=value.index('}',cursor);cursor=end+1;result.append('ptr');continue
        if token in {'@',':'}:
            if value[cursor:cursor+1]=='?':cursor+=1
            result.append('ptr')
        elif token in {'c','B'}:result.append('byte')
        elif token in {'I','i','L','l'}:result.append('word')
        elif token=='d':result.append('double')
        elif token=='f':result.append('float')
        elif token=='v':result.append('void')
        else:raise ValueError('Unrecognized Objective-C FrontBoard ABI type: '+value)
    if result[1:3]!=['ptr','ptr']:raise ValueError('Missing self/selector')
    return [result[0],*result[3:]]


def application_layout(cache,address,path,name='FBSUIApplicationSystemService',declaration='LAYOUT'):
    source=path.read_text(encoding='utf-8')
    ro=cache.word(address+16)&~3
    expected_size=cache.word(ro+8)
    body=source.split('const '+declaration+':',1)[1].split(']};',1)[0]
    actual_size=int(re.search(r'GuestLayout\s*\{\s*size:\s*(\d+)',body)[1])
    ivars=cache.word(ro+28);stride=cache.word(ivars);count=cache.word(ivars+4)
    expected={}
    for index in range(count):
        entry=ivars+8+index*stride
        expected[cache.string(cache.word(entry+4))]=dict(
            encoding=cache.string(cache.word(entry+8)),offset=cache.word(cache.word(entry)),
            alignment=cache.word(entry+12),size=cache.word(entry+16))
    pattern=r'GuestIvar\s*\{\s*name:("(?:[^"\\]|\\.)*"),encoding:("(?:[^"\\]|\\.)*"),offset:(\d+),size:(\d+),alignment:(\d+)\s*\}'
    actual={json.loads(name):dict(encoding=json.loads(encoding),offset=int(offset),size=int(size),alignment=int(alignment))
            for name,encoding,offset,size,alignment in re.findall(pattern,body)}
    parent=cache.class_name(cache.word(address+4))
    if parent!='NSObject' or expected!=actual or expected_size!=actual_size:
        raise ValueError(name+' original superclass/field/size mismatch')
    return dict(receiver=name,superclass=parent,instance_bytes=actual_size,ivars=actual)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args()
    root=Path(__file__).resolve().parents[1]
    declarations=[root/'runtime/src/frameworks/front_board_services.rs',
                  root/'runtime/src/frameworks/front_board_services/application_service.rs',
                  root/'runtime/src/frameworks/front_board_services/scene_settings.rs']
    cache=Cache(args.cache)
    image='/System/Library/PrivateFrameworks/FrontBoardServices.framework/FrontBoardServices'
    classes=class_table(cache,[image]);records=[];local_only=[]
    for name,meta,selector,result,parameters in (item for path in declarations for item in rust_methods(path)):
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
    layouts=[application_layout(cache,classes['FBSUIApplicationSystemService'],declarations[1]),
             application_layout(cache,classes['FBSSceneSettings'],declarations[2],'FBSSceneSettings','SCENE_LAYOUT'),
             application_layout(cache,classes['FBSSceneClientSettings'],declarations[2],'FBSSceneClientSettings','CLIENT_LAYOUT')]
    for name,parent,size in [('FBSMutableSceneSettings','FBSSceneSettings',48),
                             ('FBSMutableSceneClientSettings','FBSSceneClientSettings',24)]:
        address=classes[name];ro=cache.word(address+16)&~3
        if cache.class_name(cache.word(address+4))!=parent or cache.word(ro+8)!=size or cache.word(ro+28):
            raise ValueError('Unexpected original mutable settings inheritance/layout: '+name)
        layouts.append(dict(receiver=name,superclass=parent,instance_bytes=size,ivars={}))
    abstract_defaults=[]
    for name in ['FBSSceneSettings','FBSSceneClientSettings']:
        address=classes[name];ro=cache.word(address+16)&~3;table=cache.word(ro+20)
        for index in range(cache.word(table+4)):
            entry=table+8+index*(cache.word(table)&~3);selector=cache.string(cache.word(entry))
            if selector not in ['keyDescriptionForSetting:','valueDescriptionForFlag:object:ofSetting:']:continue
            offset=cache.offset(cache.word(entry+8)&~1)
            if cache.data[offset:offset+4]!=bytes.fromhex('00207047'):
                raise ValueError('Original abstract description default changed: '+selector)
            abstract_defaults.append(dict(receiver=name,selector=selector,returns='nil'))
    implemented={r['selector']for r in records if r['receiver']=='FBSUIApplicationSystemService'}
    missing=[]
    ro=cache.word(classes['FBSUIApplicationSystemService']+16)&~3
    methods=cache.word(ro+20)
    for index in range(cache.word(methods+4)):
        entry=methods+8+index*(cache.word(methods)&~3)
        selector=cache.string(cache.word(entry))
        if selector not in implemented:missing.append(selector)
    report=dict(evidence='Static original ARM32 ABI only; not native execution or launch success',
        cache_sha256=hashlib.sha256(cache.data).hexdigest(),
        declarations_sha256={path.relative_to(root).as_posix():hashlib.sha256(path.read_bytes()).hexdigest()for path in declarations},
        records=records,local_only=local_only,layouts=layouts,
        application_service_unimplemented=sorted(missing),abstract_description_defaults=abstract_defaults)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    failures=[r['selector']for r in records if not r['match']]
    print(json.dumps(dict(checked=len(records),differences=failures,local_only=local_only)))
    if len(records)!=85 or len(abstract_defaults)!=4 or failures:raise SystemExit(1)


if __name__=='__main__':main()
