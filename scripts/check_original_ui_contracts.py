#!/usr/bin/env python3
"""Verify transport ABIs against original method tables, without running iOS.

The runtime checks the same contracts before guest execution. This read-only
check catches mismatched resources and declarations before spending a device
build. It uses the production Rust encoding parser, not a second ABI model.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re
import subprocess
import tempfile
from scan_cached_framework_contracts import Cache


def contracts(path):
    source = path.read_text(encoding='utf-8')
    body = source.split('const METHODS:', 1)[1].split('= &[', 1)[1].split('];', 1)[0]
    pattern = re.compile(r'\(\s*"([^"\n]+)",\s*(true|false),\s*"([^"\n]+)",\s*"([^"\n]+)"\s*,?\s*\),')
    result = [(name, meta == 'true', method, types)
              for name, meta, method, types in pattern.findall(body)]
    if not result or pattern.sub('', body).strip():
        raise ValueError('Unparsed original UI ABI contract declaration')
    return result


def class_table(cache, images):
    classes = {}
    for image in images:
        sections, _ = cache.sections(image)
        for address in cache.pointers(sections, '__objc_classlist'):
            name = cache.class_name(address)
            if name in classes and classes[name] != address:
                raise ValueError('Ambiguous original class provider: ' + name)
            classes[name] = address
    return classes


def method(cache, address, selector):
    visited = set()
    while address:
        if address in visited:
            raise ValueError('Cyclic original class inheritance')
        visited.add(address)
        ro = cache.word(address + 16) & ~3
        methods = cache.word(ro + 20)
        if methods:
            stride, count = cache.word(methods) & 0xfffc, cache.word(methods + 4)
            if stride < 12 or stride > 64 or count > 100000:
                raise ValueError('Invalid original method table')
            for index in range(count):
                entry = methods + 8 + index * stride
                if cache.string(cache.word(entry)) == selector:
                    return cache.string(cache.word(entry + 4))
        address = cache.word(address + 4)
    return None


def check(cache_path, root, images, output):
    cache = Cache(cache_path)
    table = class_table(cache, images)
    declarations = root / 'runtime/src/frameworks/original_ui/contracts.rs'
    entrypoints = declarations.read_text(encoding='utf-8').split('const C_ENTRYPOINTS:', 1)[1].split('= &[', 1)[1].split('];', 1)[0]
    entrypoints = re.findall(r'"([^"]+)"', entrypoints)
    uikit = next(image for image in images if image.endswith('/UIKit.framework/UIKit'))
    for entrypoint in entrypoints:
        if entrypoint not in cache.export_names[uikit]:
            raise ValueError('Required original UIKit C export is absent: ' + entrypoint)
    records = []
    for name, meta, selector, expected in contracts(declarations):
        address = table.get(name)
        if address is None:
            raise ValueError('Required original class is absent: ' + name)
        if meta:
            address = cache.word(address)
        actual = method(cache, address, selector)
        if actual is None:
            raise ValueError(f'Original transport method is absent: {name} {selector}')
        records.append(dict(receiver=name, meta=meta, selector=selector,
                            actual=actual, expected=expected))
    parser = (root / 'runtime/src/objc/oldnewios_signature/encoding.rs').as_posix()
    contract_source = declarations.as_posix()
    rust = fr'''
#![allow(dead_code)]
mod objc {{ pub mod oldnewios_signature {{
    #[path={json.dumps(parser, ensure_ascii=False)}] pub mod encoding;
}} }}
#[path={json.dumps(contract_source, ensure_ascii=False)}] mod transport;
fn main() {{
    use std::io::Read;
    let mut input = String::new();
    std::io::stdin().read_to_string(&mut input).unwrap();
    for (index, line) in input.lines().enumerate() {{
        let (actual, expected) = line.split_once('\t').unwrap();
        assert!(transport::compatible(actual, expected).unwrap(),
                "original ABI contract {{}}: {{}} != {{}}", index, actual, expected);
    }}
}}
'''
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='original-ui-abi-', dir=output.parent) as directory:
        source = Path(directory) / 'check.rs'
        executable = Path(directory) / 'check.exe'
        source.write_text(rust, encoding='utf-8')
        subprocess.run(['rustc', '--edition=2021', str(source), '-o', str(executable)], check=True)
        subprocess.run([str(executable)], input=''.join(
            item['actual'] + '\t' + item['expected'] + '\n' for item in records),
            text=True, check=True)
    report = dict(evidence='Original method-table ABI compatibility only; no iOS execution or UI pass.',
                  cache_sha256=hashlib.sha256(cache.data).hexdigest(),
                  declarations_sha256=hashlib.sha256(declarations.read_bytes()).hexdigest(),
                  methods=records, original_uikit_c_exports=entrypoints)
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'{len(records)} original method-table ABIs match; {len(entrypoints)} required original C exports present; no iOS behavior test.')
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', required=True, type=Path)
    parser.add_argument('--root', type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument('--framework', action='append', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    check(args.cache, args.root.resolve(), args.framework, args.output)


if __name__ == '__main__':
    main()
