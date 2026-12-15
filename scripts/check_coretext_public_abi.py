"""Compare the prepared CoreText ARM32 declarations to independent SDK headers.

This is an ABI inventory, not a CoreText behavior or application test. Supply
the public iOS 9 SDK headers separately; no Apple headers enter this repository.
"""
import argparse
import hashlib
import json
import re
from pathlib import Path
from check_callback_contracts import mask_noncode


def closing(text, start):
    depth = 0
    for i in range(start, len(text)):
        if text[i] == '(':
            depth += 1
        elif text[i] == ')':
            depth -= 1
            if depth == 0:
                return i
    raise ValueError('Unclosed parameter list')


def fields(text):
    # Commas inside generic pointer types must not split Rust parameters.
    result, start, depth = [], 0, 0
    for i, char in enumerate(text):
        if char in '<([{':
            depth += 1
        elif char in '>)]}':
            depth -= 1
        elif char == ',' and depth == 0:
            result.append(text[start:i].strip())
            start = i + 1
    result.append(text[start:].strip())
    return [value for value in result if value]


def abi_type(value, rust=False):
    value = re.sub(r'\b(const|__nullable|__nonnull|_Nullable|_Nonnull|__unsafe_unretained)\b', '', value).strip()
    if value in ('()', 'void'):
        return 'void'
    if value in ('f64', 'double'):
        return 'double'
    if value in ('f32', 'CGFloat', 'float'):
        return 'float'
    if value in ('bool', 'Boolean', 'u8', 'i8'):
        return 'byte'
    if value in ('u16', 'CGGlyph', 'CGFontIndex', 'uint16_t'):
        return 'half'
    records = {'CFRange', 'NSRange', 'CGPoint', 'CGSize', 'CGRect', 'CGAffineTransform'}
    pointer = '*' in value or '[' in value or re.match(r'(?:Mut|Const)Ptr<', value)
    if pointer:
        # A pointer still occupies one register, but a wrong pointed-to float
        # type corrupts output buffers. Keep that distinction in this inventory.
        base = re.sub(r'^(Mut|Const)Ptr<|>|\*|\[.*?\]', '', value).strip()
        if base in ('f32', 'CGFloat', 'float'):
            return 'ptr:float'
        if base in ('f64', 'double'):
            return 'ptr:double'
        if base in records:
            return 'ptr:' + base
        return 'ptr'
    if value in records:
        return value
    if value == 'id' or value.endswith('Ref') or value in ('ConstVoidPtr', 'MutVoidPtr', 'CFAllocatorRef'):
        return 'ptr'
    if value in ('i32', 'u32', 'CFIndex', 'CFTypeID', 'CFOptionFlags', 'CTRunStatus',
                 'CTLineBoundsOptions', 'CTLineTruncationType', 'CTParagraphStyleSpecifier', 'NSUInteger', 'size_t',
                 'uint32_t', 'int', 'unsigned', 'CTFontSymbolicTraits', 'CTFontOrientation', 'CTFontUIFontType', 'CTFontTableTag', 'CTFontTableOptions', 'CTFontOptions', 'CFStringEncoding'):
        return 'word'
    raise ValueError('Unrecognized ARM32 ABI type: ' + value)


def rust_signatures(source):
    source = mask_noncode(source)
    result = {}
    for match in re.finditer(r'\bfn\s+((?:CT|CFAttributedString)\w+)\s*\(', source):
        start = source.index('(', match.start())
        end = closing(source, start)
        arguments = fields(source[start+1:end])
        if not arguments or '&mut Environment' not in arguments[0]:
            continue
        if any(':' not in value for value in arguments[1:]):
            raise ValueError(f'Unparsed Rust parameters for {match[1]}: {arguments}')
        params = [abi_type(value.split(':', 1)[1].strip(), True) for value in arguments[1:]]
        tail = source[end+1:source.index('{', end)]
        ret = tail.split('->', 1)[1].strip() if '->' in tail else '()'
        result[match[1]] = dict(result=abi_type(ret, True), parameters=params)
    return result


def expand_inventory_macros(source):
    snippets = []
    for match in re.finditer(r'run_data!\((\w+),(\w+),\d+,(\w+),', source):
        for role, name in [('get', match[1]), ('pointer', match[2])]:
            start = source.index('fn $' + role + '(')
            header = source[start:source.index('{', start)]
            snippets.append(header.replace('$' + role, name).replace('$ty', match[3]) + '{}')
    for match in re.finditer(r'type_id_api!\((\w+),', source):
        start = source.index('fn $name(')
        header = source[start:source.index('{', start)]
        snippets.append(header.replace('$name', match[1]) + '{}')
    for macro in ('metric_api', 'copy_api', 'font_copy'):
        definition = source.find('macro_rules! ' + macro)
        if definition < 0:
            continue
        start = source.index('fn $name(', definition)
        template = source[start:source.index('{', start)]
        for match in re.finditer(macro + r'!\((\w+),\d+(?:,(\w+))?\)', source):
            header = template.replace('$name', match[1]).replace('$result', match[2] or '')
            snippets.append(header + '{}')
    return '\n'.join(snippets)


def public_signature(headers, name):
    match = re.search(r'\b(?:const\s+)?(\w+(?:\s*\*)?)\s+(?:__nullable\s+)?' + re.escape(name) + r'\s*\(', headers)
    if not match:
        return None
    start = headers.index('(', match.start())
    end = closing(headers, start)
    arguments = fields(headers[start+1:end])
    params = []
    for argument in arguments:
        if argument.strip() == 'void':
            continue
        argument = re.sub(r'\b(__nullable|__nonnull|_Nullable|_Nonnull)\b', '', argument).strip()
        # Strip the final parameter name, preserving an array declarator.
        argument = re.sub(r'\b[A-Za-z_]\w*\s*(\[.*?\])?\s*$', lambda m: m[1] or '', argument).strip()
        params.append(abi_type(argument))
    return dict(result=abi_type(match[1]), parameters=params)


def check(runtime, headers, output):
    header_paths = sorted(headers.glob('*.h'))
    if not header_paths:
        raise ValueError('No independent SDK headers provided')
    public = '\n'.join(path.read_text(encoding='utf-8') for path in header_paths)
    public = re.sub(r'/\*.*?\*/|//[^\n]*', '', public, flags=re.S)
    source_paths = [runtime/'src/frameworks/core_text.rs',
                    runtime/'src/frameworks/core_text/native_fonts/api.rs',
                    runtime/'src/frameworks/core_text/native_fonts/extended.rs',
                    runtime/'src/frameworks/core_text/native_fonts/layout.rs']
    signatures = {}
    for path in source_paths:
        source = path.read_text(encoding='utf-8')
        signatures.update(rust_signatures(source))
        signatures.update(rust_signatures(expand_inventory_macros(source)))
    records, differences, absent = [], [], []
    for name, actual in sorted(signatures.items()):
        expected = public_signature(public, name)
        if expected is None:
            absent.append(name)
            continue
        record = dict(symbol=name, public=expected, runtime=actual)
        records.append(record)
        def compatible(left, right):
            return left == right or (left.startswith('ptr') and right == 'ptr') or (right.startswith('ptr') and left == 'ptr')
        if (not compatible(expected['result'], actual['result'])
                or len(expected['parameters']) != len(actual['parameters'])
                or not all(compatible(a, b) for a, b in zip(expected['parameters'], actual['parameters']))):
            differences.append(record)
    report = dict(evidence='Independent public-header ARM32 ABI comparison only; no iOS behavior test.',
                  headers={p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in header_paths},
                  methods=records, differences=differences, absent_from_supplied_public_headers=absent)
    if not records:
        raise ValueError('No public declarations matched; this is not a successful inventory')
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2)+'\n', encoding='utf-8')
    print(f'{len(records)} CoreText public ABIs compared; {len(differences)} differences; no app test.')
    if differences:
        raise SystemExit(json.dumps(differences, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--headers', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    check(args.runtime, args.headers, args.output)
