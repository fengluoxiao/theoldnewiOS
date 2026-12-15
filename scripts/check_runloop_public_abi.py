"""Check ARM32 public run-loop contracts against an independent CF header."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from check_callback_contracts import mask_noncode
from check_coretext_public_abi import abi_type, closing, fields


def kind(value):
    value = re.sub(r'\bconst\b', '', value).strip()
    if value in {'CFAbsoluteTime', 'CFTimeInterval', 'NSTimeInterval'}: return 'double'
    if value in {'SInt32', 'CFRunLoopActivity'}: return 'word'
    if value in {'GuestFunction', 'CFRunLoopObserverCallBack', 'CFRunLoopTimerCallBack'}: return 'ptr'
    if value == 'CFRunLoopMode': return 'ptr'
    if '(^' in value: return 'ptr'
    return abi_type(value, True)


def signatures(path):
    result = {}
    source = mask_noncode(path.read_text(encoding='utf-8'))
    for match in re.finditer(r'\bfn\s+(CFRunLoop\w*)\s*\(', source):
        start = source.index('(', match.start()); end = closing(source, start)
        parameters = fields(source[start+1:end])
        if not parameters or '&mut Environment' not in parameters[0]: continue
        tail = source[end+1:source.index('{', end)]
        ret = tail.split('->', 1)[1].strip() if '->' in tail else '()'
        result[match[1]] = dict(result=kind(ret), parameters=[kind(p.split(':', 1)[1]) for p in parameters[1:]])
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--header', required=True, type=Path)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]/'build/runtime/src/frameworks/core_foundation'
    declarations = {}
    for file in [root/'cf_run_loop.rs', root/'cf_run_loop_timer.rs', root/'cf_run_loop/oldnewios_driver.rs']:
        for name, signature in signatures(file).items():
            if name in declarations: raise RuntimeError('Duplicate implementation: '+name)
            declarations[name] = signature
    source = mask_noncode(args.header.read_text(encoding='utf-8'))
    records = []
    for match in re.finditer(r'CF_EXPORT\s+([\w\s*]+?)\s+(CFRunLoop\w*)\s*\(', source):
        name = match[2]
        if name not in declarations: continue
        start = source.index('(', match.start());end = closing(source, start)
        params = []
        for value in fields(source[start+1:end]):
            if value == 'void': continue
            if '(^' in value: params.append('ptr');continue
            value = re.sub(r'\b[A-Za-z_]\w*\s*$', '', value).strip()
            params.append(kind(value))
        expected = dict(result=kind(match[1]), parameters=params)
        actual = declarations[name]
        records.append(dict(name=name, expected=expected, actual=actual, match=expected == actual))
    report = dict(evidence='Static ARM32 public ABI only; no application or native behavior pass',
        reference_sha256=hashlib.sha256(args.header.read_bytes()).hexdigest(), records=records,
        missing_public=sorted(set(declarations)-{r['name'] for r in records}),
        differences=[r['name'] for r in records if not r['match']])
    args.output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(checked=len(records), differences=report['differences'],
                         missing_public=report['missing_public'])))
    if len(records) < 35 or report['differences']: raise SystemExit(1)


if __name__ == '__main__': main()
