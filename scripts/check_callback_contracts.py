#!/usr/bin/env python3
"""Find discarded callbacks and required empty APIs before packaging a runtime.

This checks argument consumption, not execution, callback order or UI success.
Passing a callback to a helper remains an unverified delegation.
"""
import argparse
import json
from pathlib import Path
import re


HEADER = re.compile(r'^[ \t]*([+-])\s*\((?:[^()]|\([^()]*\))*\)\s*(\w+)(.*?)\{', re.M | re.S)
PARAMETER = re.compile(r':\s*\((?:[^()]|\([^()]*\))*\)\s*(\w+)')
CALLBACK = re.compile(r'(?:updates|animations|actions|completion(?:_?(?:block|handler))?|handler|callback|block|predicate|comparator|visitor)$', re.I)
CRITICAL = {
    ('UICollectionView', '-', 'performBatchUpdates:completion:'),
    ('UITableView', '-', 'performBatchUpdates:completion:'),
    ('UIView', '+', 'animateWithDuration:delay:options:animations:completion:'),
    ('UIViewController', '-', 'presentViewController:animated:completion:'),
}
PLAY_EVENT_FIELDS = [
    'StoreAccountID', 'StoreFrontID', 'EndReasonType', 'FeatureName', 'ItemDuration',
    'ItemEndTime', 'ItemStartTime', 'Offline', 'PersistentID', 'PersonalizedContainerID',
    'SBEnabled', 'TimedMetadata', 'TrackInfo', 'EventTimeZone', 'SourceType', 'EventDate',
    'ExternalID', 'DeviceName', 'StoreID', 'ItemType', 'MediaType', 'ContainerID',
    'ContainerType', 'RecommendationData',
]
CRITICAL.update(('SSVMutablePlayActivityEvent', '-', 'set' + name + ':') for name in PLAY_EVENT_FIELDS)
CRITICAL.update({
    ('SSVPlayActivityEvent', '-', 'initWithDataRepresentation:'),
    ('SSVPlayActivityEvent', '-', 'dataRepresentation'),
    ('SSVPlayActivityEvent', '-', 'mutableCopyWithZone:'),
    ('SSVMutablePlayActivityEvent', '-', 'copyWithZone:'),
    ('MPAVController', '-', 'feeder'),
    ('MPAVItem', '-', 'setFeeder:'),
    ('MPAVItem', '-', 'setQueueIdentifier:'),
    ('MPMediaQueryQueueFeeder', '-', 'setQuery:'),
    ('MPQueueFeeder', '-', 'itemForIndex:'),
    ('MPQueueFeeder', '-', 'itemForIdentifier:'),
    ('MPQueueFeeder', '-', 'indexOfItemWithIdentifier:'),
    ('MPMediaLibraryPlaybackItemMetadata', '-', 'initWithMediaItem:'),
    ('MPMediaLibraryPlaybackItemMetadata', '-', 'setMediaItem:'),
    ('UIView', '-', 'setMaskView:'),
    ('CAReplicatorLayer', '-', 'instanceCount'),
    ('CAReplicatorLayer', '-', 'setInstanceCount:'),
    ('CAReplicatorLayer', '-', 'instanceTransform'),
    ('CAReplicatorLayer', '-', 'setInstanceTransform:'),
    ('UIButton', '-', 'imageRectForContentRect:'),
    ('UIButton', '-', 'titleRectForContentRect:'),
    ('UIKit', 'C', 'UIRectIntegralWithScale'),
    ('MPRemoteCommandCenter', '+', 'sharedCommandCenter'),
    ('MPRemoteCommandCenter', '-', '_copySupportedCommands'),
    ('MPRemoteCommandCenter', '-', '_pushMediaRemoteCommand:withOptions:'),
    ('MPRemoteCommand', '-', 'addTarget:action:'),
    ('MPRemoteCommand', '-', 'addTargetWithHandler:'),
    ('MPRemoteCommand', '-', 'setEnabled:'),
    ('MPRemoteCommand', '-', 'createCommandInfoRepresentation'),
})
for part in ['MinimumTrack','MaximumTrack','Thumb']:
    CRITICAL.update(('UISlider','-',selector) for selector in [
        'set'+part+'Image:forState:', 'set'+part+'Image:forStates:',
        '_set'+part+'Image:forStates:', 'set'+part+'TintColor:',
    ])


def mask_noncode(text):
    """Keep offsets/newlines while hiding Rust literals and nested comments."""
    result = list(text)
    index = 0
    while index < len(text):
        start = index
        if text.startswith('//', index):
            index = text.find('\n', index)
            if index < 0:
                index = len(text)
        elif text.startswith('/*', index):
            depth = 1
            index += 2
            while index < len(text) and depth:
                if text.startswith('/*', index):
                    depth += 1
                    index += 2
                elif text.startswith('*/', index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
        else:
            raw = re.match(r'r(#{0,32})"', text[index:]) if text[index] == 'r' else None
            if raw:
                closing = '"' + raw[1]
                end = text.find(closing, index + len(raw[0]))
                index = len(text) if end < 0 else end + len(closing)
            elif text[index] == '"':
                index += 1
                while index < len(text):
                    if text[index] == '\\':
                        index += 2
                    elif text[index] == '"':
                        index += 1
                        break
                    else:
                        index += 1
            elif text[index] == "'" and (char := re.match(r"'(?:\\(?:u\{[0-9a-fA-F]+\}|x[0-9a-fA-F]{2}|.)|[^'\\\n])'", text[index:])):
                index += len(char[0])
            else:
                index += 1
                continue
        for offset in range(start, min(index, len(text))):
            if text[offset] != '\n':
                result[offset] = ' '
    return ''.join(result)


def balanced_end(code, start):
    stack = []
    pairs = {'{': '}', '[': ']', '(': ')'}
    for index in range(start, len(code)):
        token = code[index]
        if token in pairs:
            stack.append(pairs[token])
        elif token in '}])':
            if not stack or token != stack.pop():
                raise ValueError('Unbalanced Rust token tree')
            if not stack:
                return index + 1
    raise ValueError('Unterminated Rust token tree')


def without_diagnostics(code):
    result = list(code)
    for match in re.finditer(r'\b(?:log|log_dbg|log_once|log_no_panic|echo|echo_no_panic|println|eprintln|print|eprint)!\s*([({\[])', code):
        end = balanced_end(code, match.end() - 1)
        result[match.start():end] = ' ' * (end - match.start())
    return ''.join(result)


def methods(source, path='fixture.rs'):
    code = mask_noncode(source)
    for cls in re.finditer(r'@implementation\s+(\w+)(?:\s*:\s*(\w+))?(.*?)@end', code, re.S):
        name, superclass, body = cls.groups()
        position = 0
        while match := HEADER.search(body, position):
            kind, first, signature = match.groups()
            start = match.end() - 1
            end = balanced_end(body, start)
            position = end
            selector = first
            if re.match(r'\s*:', signature):
                selector += ':' + ''.join(part + ':' for part in re.findall(r'\b(\w+)\s*:\s*\(', signature))
            implementation = body[start:end]
            meaningful = without_diagnostics(implementation)
            identifiers = set(re.findall(r'\b\w+\b', meaningful))
            callbacks = [arg for arg in PARAMETER.findall(signature) if CALLBACK.fullmatch(arg.lstrip('_'))]
            ignored = [arg for arg in callbacks if arg not in identifiers]
            yield dict(receiver=name, superclass=superclass, kind=kind, selector=selector,
                       source=path, line=source.count('\n', 0, cls.start(3) + match.start()) + 1,
                       callback_arguments=callbacks, discarded_callbacks=ignored,
                       status='discarded_callback' if ignored else 'argument_used_execution_unverified',
                       empty_setter=selector.startswith('set') and bool(re.fullmatch(r'\{[\s;]*\}', meaningful)),
                       null_initializer=selector.startswith('init') and bool(re.fullmatch(r'\{\s*(?:return\s+)?(?:nil|0)\s*;?\s*\}', meaningful)))


def audit(root):
    sources={str(path.relative_to(root)):path.read_text(encoding='utf-8') for path in sorted((root/'src').rglob('*.rs'))}
    definitions = [method for path,source in sources.items() for method in methods(source,path)]
    by_key = {(m['receiver'], m['kind'], m['selector']): m for m in definitions}
    critical = []
    for key in sorted(CRITICAL):
        if key[1]=='C':
            exported=any(re.search(r'\bexport_c_func!\s*\(\s*'+re.escape(key[2])+r'\s*\(',mask_noncode(source)) for source in sources.values())
            implementation=None
            for source in sources.values():
                masked=mask_noncode(source)
                match=re.search(r'\bfn\s+'+re.escape(key[2])+r'\s*\((.*?)\)\s*->\s*CGRect\s*\{',masked,re.S)
                if match:
                    start=match.end()-1;body=without_diagnostics(source[start:balanced_end(masked,start)])
                    args=re.findall(r'(?:^|,)\s*(\w+)\s*:',match[1])[1:]
                    implementation=all(re.search(r'\b'+re.escape(arg)+r'\b',body) for arg in args)
                    break
            if not exported or implementation is not True:
                critical.append(dict(receiver=key[0],kind='C',selector=key[2],status='missing_export' if not exported else 'missing_CGRect_return_contract' if implementation is None else 'discarded_arguments'))
            continue
        definition = by_key.get(key)
        if definition is None or definition['discarded_callbacks'] or definition['empty_setter'] or definition['null_initializer']:
            critical.append(dict(receiver=key[0], kind=key[1], selector=key[2],
                                 status='missing_method' if definition is None else
                                        'empty_implementation' if definition['empty_setter'] or definition['null_initializer'] else 'discarded_callback'))
    candidates = [m for m in definitions if m['discarded_callbacks'] or m['empty_setter'] or m['null_initializer']]
    return dict(evidence='static argument consumption only; no application, ABI, ordering or drawing pass',
                methods_scanned=len(definitions), callback_methods=sum(bool(m['callback_arguments']) for m in definitions),
                critical_failures=critical, candidates=candidates,
                limits=['Delegation/variable use does not prove invocation or correct callback lifetime.',
                        'Argument-name candidates may include object-valued predicates or handlers; confirm their API signatures.',
                        'An empty setter or null initializer can be intentional; review each candidate.',
                        'Runtime-created methods and macro-generated class names may require separate review.'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--check-critical', action='store_true')
    args = parser.parse_args()
    report = audit(args.runtime)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: report[key] for key in ['methods_scanned', 'callback_methods', 'critical_failures']}))
    print(f'Static candidates: {len(report["candidates"])}; report: {args.output}')
    if args.check_critical and report['critical_failures']:
        raise SystemExit('Required API methods are missing, empty or discard their callbacks')


if __name__ == '__main__':
    main()
