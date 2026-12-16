"""Compare proxy C declarations with independently captured iOS27 method ABI."""
from pathlib import Path
import argparse,json,re,hashlib


def tokens(encoding):
    result=[];i=0
    while i<len(encoding):
        if encoding[i].isdigit():i+=1;continue
        start=i
        while encoding[i]in 'rnNoORV':i+=1
        if encoding[i]=='^':i+=1
        if encoding[i]=='{':
            depth=1;i+=1
            while depth:
                if encoding[i]=='{':depth+=1
                elif encoding[i]=='}':depth-=1
                i+=1
        else:i+=1
        token=encoding[start:i]
        if token.startswith('^{__CTGlyphStorage='):token='^v'
        result.append(token)
    return result


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--metadata',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    args=parser.parse_args();root=Path(__file__).resolve().parents[1]
    path=root/'runtime/native/core_text_glyph_storage.inc';source=path.read_text(encoding='utf-8')
    metadata=json.loads(args.metadata.read_text())
    if not metadata['system_version'].startswith('27.'):raise ValueError('Need actual iOS27 metadata')
    cls=next(c for c in metadata['classes']if c['name']=='CTGlyphStorageInterface')
    table={m['selector']:m['encoding']for m in cls['instance_methods']}
    part=source.split('static Class ONCTGlyphProxyClass(void)',1)[1]
    names=re.findall(r'"([^"]+)"',part.split('const char *names[]={',1)[1].split('};',1)[0])
    functions=re.findall(r'\(IMP\)(\w+)',part.split('IMP imps[]=',1)[1].split('};',1)[0])
    types={'void':'v','void *':'^v','id':'@','SEL':':','CFIndex':'q','CFRange':'{?=qq}',
           'CGSize':'{CGSize=dd}','CGSize *':'^{CGSize=dd}','CGGlyph':'S','uint32_t':'I'}
    declarations={}
    for match in re.finditer(r'static\s+(void\s*\*?)\s*(ONCTGlyph\w+)\(([^)]*)\)\s*\{',source):
        ret,name,parameters=match.groups();ret=' '.join(ret.replace('*',' *').split())
        params=[]
        for parameter in parameters.split(','):
            parameter=re.sub(r'\b\w+$','',parameter.strip()).strip()
            params.append(' '.join(parameter.replace('*',' *').split()))
        if name in functions:declarations[name]=[types[ret],*[types[t]for t in params]]
    records=[]
    for selector,function in zip(names,functions,strict=True):
        expected=tokens(table[selector]);actual=declarations[function]
        records.append(dict(selector=selector,function=function,native=table[selector],
                            c_types=actual,match=expected==actual))
    if len(records)!=14 or any(not r['match']for r in records):raise ValueError('Native glyph callback ABI mismatch: '+str(records))
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(dict(evidence='Native method metadata versus C declarations only; no callback execution/UI pass',
        metadata_sha256=hashlib.sha256(args.metadata.read_bytes()).hexdigest(),
        declarations_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),records=records),indent=2)+'\n',encoding='utf-8')
    print(json.dumps(dict(system=metadata['system_version'],callbacks=len(records),differences=0)))


if __name__=='__main__':main()
