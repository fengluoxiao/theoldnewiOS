#!/usr/bin/env python3
"""Read-only ARM32 cache/class/selector inventory against a prepared runtime.

This is static dependency evidence, not application execution or a UI pass.
Named class references can be optional. Selector references do not identify a
receiver, so an absent selector is a candidate gap, never proof of execution.
"""
from pathlib import Path
import argparse
import hashlib
import json
import mmap
import re
import struct


class Cache:
    def __init__(self, path):
        self.file = path.open('rb')
        self.data = mmap.mmap(self.file.fileno(), 0, access=mmap.ACCESS_READ)
        if self.data[:7] != b'dyld_v1':
            raise ValueError('Expected a dyld shared cache')
        mo, mc, io, ic = struct.unpack_from('<4I', self.data, 16)
        self.mappings = [struct.unpack_from('<QQQII', self.data, mo + i * 32)[:3] for i in range(mc)]
        self.images = {}
        self.stub_imports = {}
        self.export_names = {}
        for i in range(ic):
            address, _, _, name, _ = struct.unpack_from('<QQQII', self.data, io + i * 32)
            self.images[self.file_string(name)] = address

    def file_string(self, offset):
        end = self.data.find(b'\0', offset)
        if end < 0:
            raise ValueError('Unterminated string')
        return self.data[offset:end].decode('utf-8', errors='replace')

    def offset(self, address):
        for start, size, offset in self.mappings:
            if start <= address < start + size:
                return offset + address - start
        raise ValueError(f'Unmapped cache address {address:#x}')

    def word(self, address):
        return struct.unpack_from('<I', self.data, self.offset(address))[0]

    def string(self, address):
        return self.file_string(self.offset(address))

    def sections(self, image):
        base = self.images[image]
        offset = self.offset(base)
        magic, _, _, _, count, _, _ = struct.unpack_from('<7I', self.data, offset)
        if magic != 0xfeedface:
            raise ValueError('Only ARM32 Mach-O cache images are supported')
        offset += 28
        sections, dependencies = {}, []
        symtab = indirect = export_range = None
        stub_indices = []
        for _ in range(count):
            command, size = struct.unpack_from('<II', self.data, offset)
            if size < 8:
                raise ValueError('Invalid Mach-O load command')
            if command == 1:
                section_count = struct.unpack_from('<I', self.data, offset + 48)[0]
                for index in range(section_count):
                    item = offset + 56 + index * 68
                    name = self.data[item:item + 16].split(b'\0')[0].decode()
                    segment = self.data[item + 16:item + 32].split(b'\0')[0].decode()
                    address, length = struct.unpack_from('<II', self.data, item + 32)
                    sections[(segment, name)] = (address, length)
                    flags, first, stride = struct.unpack_from('<III', self.data, item + 56)
                    if flags & 0xff == 8:
                        if not stride or length % stride:
                            raise ValueError('Invalid symbol stub stride')
                        stub_indices.extend(range(first, first + length // stride))
            elif command == 2:
                symtab = struct.unpack_from('<4I', self.data, offset + 8)
            elif command == 11:
                indirect = struct.unpack_from('<2I', self.data, offset + 56)
            elif command in (0x22, 0x80000022):
                export_range = struct.unpack_from('<2I', self.data, offset + 40)
            elif command in (12, 0x80000018, 0x8000001f, 0x80000023):
                name_offset = struct.unpack_from('<I', self.data, offset + 8)[0]
                dependencies.append(self.file_string(offset + name_offset))
            offset += size
        imports = set()
        if symtab and indirect:
            symbols, count, strings, string_size = symtab
            indices, index_count = indirect
            for index in stub_indices:
                if index >= index_count:
                    raise ValueError('Stub exceeds indirect table')
                symbol = struct.unpack_from('<I', self.data, indices + index * 4)[0]
                if symbol & 0xc0000000:
                    continue
                if symbol >= count:
                    raise ValueError('Indirect symbol exceeds nlist table')
                string = struct.unpack_from('<I', self.data, symbols + symbol * 12)[0]
                if string >= string_size:
                    raise ValueError('Symbol string exceeds table')
                imports.add(self.file_string(strings + string))
        self.stub_imports[image] = imports
        exports = set()
        if export_range:
            begin, length = export_range
            trie = self.data[begin:begin + length]
            visited = set()

            def leb(position):
                result = shift = 0
                while True:
                    byte = trie[position]
                    position += 1
                    result |= (byte & 127) << shift
                    if not byte & 128:
                        return result, position
                    shift += 7
                    if shift > 63:
                        raise ValueError('Invalid export trie integer')

            def node(position, prefix):
                if (position, prefix) in visited:
                    raise ValueError('Cyclic export trie')
                visited.add((position, prefix))
                terminal_size, cursor = leb(position)
                if terminal_size:
                    flags, _ = leb(cursor)
                    # A re-export is a forwarding claim, not a code/data
                    # definition supplied by the selected guest image itself.
                    if not flags & 8:
                        exports.add(prefix)
                end = cursor + terminal_size
                count = trie[end]
                cursor = end + 1
                for _ in range(count):
                    stop = trie.index(0, cursor)
                    suffix = trie[cursor:stop].decode()
                    child, cursor = leb(stop + 1)
                    node(child, prefix + suffix)

            if trie:
                node(0, '')
        self.export_names[image] = exports
        return sections, dependencies

    def pointers(self, sections, section):
        for (_, name), (address, length) in sections.items():
            if name == section:
                if length % 4:
                    raise ValueError(f'Unaligned pointer section {section}')
                for offset in range(0, length, 4):
                    value = self.word(address + offset)
                    if value:
                        yield value

    def class_name(self, address):
        ro = self.word(address + 16) & ~3
        return self.string(self.word(ro + 16))

    def methods(self, address):
        result = {'+': set(), '-': set()}
        for kind, pointer in [('-', address), ('+', self.word(address))]:
            ro = self.word(pointer + 16) & ~3
            methods = self.word(ro + 20)
            if not methods:
                continue
            stride, count = self.word(methods) & 0xfffc, self.word(methods + 4)
            if stride < 12 or stride > 64 or count > 100000:
                raise ValueError('Invalid Objective-C method list')
            for index in range(count):
                result[kind].add(self.string(self.word(methods + 8 + index * stride)))
        return result


def host_classes(root):
    classes = {}
    # Read prepared production sources: patches have already supplied new
    # methods, while CI-only probe classes have not been injected yet.
    for path in sorted((root / 'src').rglob('*.rs')):
        source = path.read_text(encoding='utf-8')
        source = re.sub(r'/\*.*?\*/|//[^\n]*', '', source, flags=re.S)
        for match in re.finditer(r'@implementation\s+(\w+)(?:\s*:\s*(\w+))?(.*?)@end', source, re.S):
            name, superclass, body = match.groups()
            item = classes.setdefault(name, {'superclass': superclass, '+': set(), '-': set(), 'sources': []})
            if superclass:
                item['superclass'] = superclass
            item['sources'].append(str(path.relative_to(root)))
            block_methods=set()
            for method in re.finditer(r'^[ \t]*([+-])\s*\((?:[^()]|\([^()]*\))*\)\s*(\w+)(.*?)(?=\{)', body, re.S | re.M):
                kind, first, arguments = method.groups()
                if re.match(r'\s*:', arguments):
                    # Skip the first unnamed colon; subsequent named parts
                    # appear outside each argument's Rust type parentheses.
                    selector = first + ':' + ''.join(part + ':' for part in re.findall(r'\b(\w+)\s*:\s*\(', arguments))
                else:
                    selector = first
                if (kind,selector) in block_methods:
                    item.setdefault('duplicate_declarations',[]).append(dict(kind=kind,selector=selector,source=str(path.relative_to(root))))
                block_methods.add((kind,selector))
                item[kind].add(selector)
                if re.match(r'\{\s*(?:nil|false|0|\(\))?\s*\}', body[method.end():]):
                    item.setdefault('constant_body', set()).add(kind + selector)
    return classes


def host_c_exports(root):
    exports = set()
    for path in (root / 'src').rglob('*.rs'):
        source = path.read_text(encoding='utf-8')
        source = re.sub(r'/\*.*?\*/|//[^\n]*', '', source, flags=re.S)
        exports.update('_' + name for name in re.findall(r'export_c_func!\(\s*(\w+)\s*\(', source))
        exports.update('_' + name for name in re.findall(r'export_c_func_aliased!\(\s*"([^"]+)"', source))
        exports.update(re.findall(r'\(\s*"([^"]+)"\s*,\s*(?:&|(?:\w+::)*HostConstant::)', source))
    return exports


def dynamic_class_contracts(literals, dependency_exports, available):
    prefix = '_OBJC_CLASS_$_'
    names = {name[len(prefix):] for name in dependency_exports if name.startswith(prefix)}
    return [dict(name=name, symbol=prefix + name, status='dynamic_class_not_inventoried')
            for name in sorted(set(literals) & names - set(available))]


def receiver_contract(classes, receiver, kind, selector):
    seen = set()
    while receiver and receiver not in seen:
        seen.add(receiver)
        info = classes.get(receiver)
        if not info:
            return 'unknown_receiver_or_ancestor'
        if selector in info[kind]:
            if kind + selector in info.get('constant_body', ()):
                return 'constant_body'
            return 'declared'
        receiver = info['superclass']
    return 'not_declared'


def inherited_host_contracts(host, loaded, selectors):
    """Report the host ancestor actually supplying a selected guest selector.

    A global selector set hides missing behavior on a particular receiver.
    These remain candidates: selrefs alone do not prove the receiving object.
    Guest overrides mask host implementations, including constant bodies.
    """
    result={}
    classes={**host,**loaded}
    for receiver,definition in sorted(loaded.items()):
        masked={kind:set(definition[kind]) for kind in ('+','-')}
        ancestor=definition['superclass'];seen={receiver}
        while ancestor and ancestor not in seen:
            seen.add(ancestor)
            info=classes.get(ancestor)
            if info is None:break
            for kind in ('+','-'):
                inherited=(set(info[kind]) & selectors)-masked[kind]
                if ancestor in host and ancestor not in loaded:
                    for selector in sorted(inherited):
                        entry=result.setdefault((ancestor,kind,selector),dict(kind=kind,selector=selector,
                                           provider=ancestor,receivers=[],
                                           inventory='constant_body' if kind+selector in info.get('constant_body',()) else 'declared_behavior_unverified'))
                        entry['receivers'].append(receiver)
                masked[kind].update(info[kind])
            ancestor=info['superclass']
    return list(result.values())


def api_surface_losses(baseline, runtime):
    """Find formerly declared APIs lost during preparation, including inheritance.

    This is independent of the application's trace: a faulty text splice must
    be caught before building even if the current fixture never calls the API.
    Dynamic method providers remain inventory candidates for manual review.
    """
    before, after = host_classes(baseline), host_classes(runtime)
    return [dict(receiver=name, kind=kind, selector=selector,
                 baseline_sources=item['sources'],
                 prepared_sources=after.get(name, {}).get('sources', []))
            for name, item in sorted(before.items()) for kind in ['+', '-']
            for selector in sorted(item[kind])
            if receiver_contract(after, name, kind, selector) in
               ('not_declared', 'unknown_receiver_or_ancestor')]


def compare_traces(paths, classes, symbols):
    # Recheck historical misses against *this* source tree. Never copy log
    # lines, command arguments, URLs, cookies or JS exception text to a report.
    methods = [
        (re.compile(r'Object \S+ \(class "(\w+)", \S+\) does not respond to selector "([\w:]+)"'), '-'),
        (re.compile(r'Class "(\w+)" \(\S+\) is unimplemented\. Call to class method "([\w:]+)"'), '+'),
        (re.compile(r'Class "(\w+)" \(\S+\) does not respond to selector "([\w:]+)"'), '+'),
        (re.compile(r'Class \S+ \(metaclass "(\w+)", \S+\) does not respond to selector "([\w:]+)"'), '+'),
    ]
    function = re.compile(r'call to unimplemented function (\w+) at ')
    misses = {}
    summaries = []
    for run, path in enumerate(paths):
        summary = {'trace': run, 'js_exceptions': 0, 'cookie_sets': 0, 'cookie_query_counts': []}
        with path.open(encoding='utf-8', errors='replace') as lines:
            for number, line in enumerate(lines, 1):
                if '[JAVASCRIPT-EXCEPTION]' in line:
                    summary['js_exceptions'] += 1
                if '[CI-COOKIE-TRANSFER]' in line:
                    op = re.search(r'operation=(\w+) created=\w+ cookies=(\d+)', line)
                    if op and op[1] == 'set':
                        summary['cookie_sets'] += 1
                    elif op and op[1] in ('get', 'storeQuery'):
                        summary['cookie_query_counts'].append(int(op[2]))
                symbol = function.search(line)
                if symbol:
                    key = symbol[1]
                    status = 'declared' if key in symbols else 'not_declared'
                else:
                    for pattern, kind in methods:
                        match = pattern.search(line)
                        if match:
                            receiver, selector = match.groups()
                            key = f'{kind}[{receiver} {selector}]'
                            status = receiver_contract(classes, receiver, kind, selector)
                            break
                    else:
                        continue
                item = misses.setdefault(key, {'current_inventory': status, 'observations': {}})
                occurrence = item['observations'].setdefault(run, {'first_line': number, 'count': 0})
                occurrence['count'] += 1
        summaries.append(summary)
    return {'traces': summaries, 'observed_misses': misses}


def behavioral_edges(runtime, guest_selectors):
    """Inventory real callback sends separately from method declarations.

    A delegate method supplied by the guest can exist while the host never
    dispatches it. Such gaps are invisible to an unimplemented-selector log.
    These are contract candidates, not proof that a callback must fire now.
    """
    families={
        'UITableView': ['tableView:willDisplayCell:forRowAtIndexPath:',
                        'tableView:didEndDisplayingCell:forRowAtIndexPath:',
                        'tableView:willSelectRowAtIndexPath:','tableView:didSelectRowAtIndexPath:',
                        'tableView:willDeselectRowAtIndexPath:','tableView:didDeselectRowAtIndexPath:',
                        'tableView:willDisplayHeaderView:forSection:',
                        'tableView:willDisplayFooterView:forSection:'],
        'UICollectionView':['collectionView:willDisplayCell:forItemAtIndexPath:',
                            'collectionView:didEndDisplayingCell:forItemAtIndexPath:',
                            'collectionView:didSelectItemAtIndexPath:',
                            'collectionView:didDeselectItemAtIndexPath:',
                            'collectionView:viewForSupplementaryElementOfKind:atIndexPath:',
                            'collectionView:willDisplaySupplementaryView:forElementKind:atIndexPath:',
                            'collectionView:didEndDisplayingSupplementaryView:forElementOfKind:atIndexPath:',
                            'collectionView:layout:referenceSizeForHeaderInSection:',
                            'collectionView:layout:referenceSizeForFooterInSection:'],
        'UIScrollView':['scrollViewDidScroll:','scrollViewWillBeginDragging:',
                        'scrollViewWillEndDragging:withVelocity:targetContentOffset:',
                        'scrollViewDidEndDragging:willDecelerate:',
                        'scrollViewDidEndDecelerating:','scrollViewDidEndScrollingAnimation:'],
        'UIViewController':['viewWillLayoutSubviews','viewDidLayoutSubviews',
                            'traitCollectionDidChange:','preferredContentSizeDidChangeForChildContentContainer:'],
        'CALayer':['displayLayer:','drawLayer:inContext:','layoutSublayersOfLayer:'],
    }
    sends={}
    # Macro arguments are single token trees. Remove nested argument groups,
    # so colons within structs/types cannot be mistaken for selector parts.
    token=re.compile(r'//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\])*"|\w+|[^\s]',re.S)
    for path in sorted((runtime/'src/frameworks').rglob('*.rs')):
        if '_tests' in path.stem or 'oldnewios_ci' in str(path):continue
        source=path.read_text(encoding='utf-8').split('#[cfg(test)]',1)[0]
        tokens=[m[0] for m in token.finditer(source) if not m[0].startswith(('//','/*'))]
        for i,t in enumerate(tokens[:-4]):
            if t not in ('msg','msg_class','msg_super') or tokens[i+1:i+3]!=['!','[']:continue
            p=i+3
            while p<len(tokens) and tokens[p]!=';':p+=1
            p+=1
            def skip_tree(p):
                if tokens[p] not in ('[','{','('):return p+1
                stack=[{'[':']','{':'}','(':')'}[tokens[p]]];p+=1
                while stack:
                    if tokens[p] in ('[','{','('):stack.append({'[':']','{':'}','(':')'}[tokens[p]])
                    elif tokens[p]==stack[-1]:stack.pop()
                    p+=1
                return p
            p=skip_tree(p)
            if p>=len(tokens) or not re.fullmatch(r'\w+',tokens[p]):continue
            selector=tokens[p];p+=1
            if tokens[p]==':':
                selector+=':';p=skip_tree(p+1)
                while tokens[p]!=']':
                    if tokens[p]==':':selector+=':';p=skip_tree(p+1)
                    elif p+1<len(tokens) and tokens[p+1]==':':selector+=tokens[p]+':';p=skip_tree(p+2)
                    else:break
            sends.setdefault(selector,set()).add(str(path.relative_to(runtime)))
    return [dict(family=family,selector=selector,
                 required_by_selected_guest=selector in guest_selectors,
                 dispatch_sources=sorted(sends.get(selector,())),
                 status='dispatch_found_semantics_unverified' if selector in sends else 'no_source_dispatch_found')
            for family,selectors in families.items() for selector in selectors]


def scan(cache, names, runtime, traces=()):
    host = host_classes(runtime)
    c_exports = host_c_exports(runtime)
    loaded = {}
    images = []
    for name in names:
        matches = [path for path in cache.images if path == name or path.endswith('/' + name)]
        if len(matches) > 1 and '/' not in name:
            matches = [path for path in matches if f'/{name}.framework/' in path]
        if len(matches) != 1:
            raise ValueError(f'Expected exactly one image for {name}: {matches}')
        image = matches[0]
        sections, dependencies = cache.sections(image)
        definitions = {}
        for address in cache.pointers(sections, '__objc_classlist'):
            class_name = cache.class_name(address)
            superclass = cache.word(address + 4)
            methods = cache.methods(address)
            definitions[class_name] = {'superclass': cache.class_name(superclass) if superclass else None, **methods}
        loaded.update(definitions)
        selectors = {cache.string(pointer) for pointer in cache.pointers(sections, '__objc_selrefs')}
        references = {cache.class_name(pointer) for pointer in cache.pointers(sections, '__objc_classrefs')}
        # Superclass edges are also hard dependencies even without classrefs.
        references.update(item['superclass'] for item in definitions.values() if item['superclass'])
        # Categories can supply otherwise missing selectors on existing classes.
        category_selectors = set()
        for category in cache.pointers(sections, '__objc_catlist'):
            for offset in [8, 12]:
                methods = cache.word(category + offset)
                if methods:
                    stride, count = cache.word(methods) & 0xfffc, cache.word(methods + 4)
                    if not 12 <= stride <= 64 or count > 100000:
                        raise ValueError('Invalid category method list')
                    category_selectors.update(cache.string(cache.word(methods + 8 + i * stride)) for i in range(count))
        images.append({'image': image, 'dependencies': dependencies, 'defined_classes': definitions,
                       'selectors': selectors, 'named_class_references': references,
                       'category_selectors': category_selectors, 'c_stub_imports': cache.stub_imports[image],
                       'symbol_literals': {word.decode('utf-8', errors='replace') for (_,section),(address,length) in sections.items() if section=='__cstring' for word in cache.data[cache.offset(address):cache.offset(address)+length].split(b'\0') if word}})
    available = set(host) | set(loaded)
    implemented_selectors = {selector for item in [*host.values(), *loaded.values()] for kind in ['+', '-'] for selector in item[kind]}
    implemented_selectors.update(selector for item in images for selector in item['category_selectors'])
    available_symbols = c_exports | set().union(*(cache.export_names[image['image']] for image in images))
    # dlsym/soft-link helpers embed symbol names in __cstring rather than in
    # symbol stubs. Match these names against real exports of dependencies;
    # arbitrary text is not classified as a missing symbol.
    dependency_exports = set()
    for dependency in sorted({path for item in images for path in item['dependencies']}):
        if dependency in cache.images:
            if dependency not in cache.export_names:
                cache.sections(dependency)
            dependency_exports.update(cache.export_names[dependency])
    for item in images:
        # Unlike globally absent selector names, these partial implementations
        # warrant semantic tests even before a first launch.
        item['host_constant_body_candidates'] = sorted(
            f'{entry[0]}[{name} {entry[1:]}]'
            for name in item['named_class_references'] & host.keys()
            for entry in host[name].get('constant_body', ())
            if entry[1:] in item['selectors'])
        item['unresolved_named_classes'] = sorted(item['named_class_references'] - available)
        item['selectors_without_any_inventoried_implementation'] = sorted(item['selectors'] - implemented_selectors)
        item['class_count'] = len(item['defined_classes'])
        item['selector_reference_count'] = len(item['selectors'])
        item['c_stub_imports_without_inventoried_exports'] = sorted(item['c_stub_imports'] - available_symbols)
        raw_literals = item.pop('symbol_literals')
        item['dynamic_class_literals_without_inventoried_implementation'] = dynamic_class_contracts(raw_literals, dependency_exports, available)
        literals = {name if name.startswith('_') else '_'+name for name in raw_literals}
        item['dependency_export_symbol_literals'] = sorted(literals & dependency_exports)
        item['dynamic_literal_symbols_without_inventoried_exports'] = sorted((literals & dependency_exports) - available_symbols)
    guest_selectors={selector for item in loaded.values() for kind in ['+','-'] for selector in item[kind]}
    guest_selectors.update(selector for image in images for selector in image['selectors'])
    return {'evidence': 'source inventory; optional historical observations are not a new run or UI pass',
            'duplicate_host_method_candidates':{name:item['duplicate_declarations'] for name,item in host.items() if item.get('duplicate_declarations')},
            'behavioral_contract_candidates':behavioral_edges(runtime,guest_selectors),
            'guest_inherited_host_contract_candidates':inherited_host_contracts(host,loaded,guest_selectors),
            'historical': compare_traces(traces, {**host, **loaded}, available_symbols),
            'limits': ['Class references may be guarded/optional, not necessarily startup blockers.',
                       'Constant returns can be legitimate. Class and selector co-occurrence does not prove a call.',
                       'Historical receiver lookups may miss categories and dynamic resolution. Declaration does not establish behavior.',
                       'Selector references have unknown dynamic receivers. Do not replace each with a return-zero stub.',
                       'A selector present on one class does not establish that other receivers implement it.',
                       'Host source inventory includes parsed class declarations; dynamic registration and macro-generated methods require separate review.',
                       'C stub imports are compared with explicit host export declarations and selected guest export tries; generated/dynamic providers require review.',
                       'Dynamic symbol literals are matched against direct dependency export names; constructed names and transitive-only dependencies may remain unseen.',
                       'Dynamic class literals are matched against Objective-C class exports; availability and optional lookup sites still require review.',
                       'Asset catalogs, callback order, ABI correctness and nonzero layout still require dedicated checks.'],
            'host_class_count': len(host), 'loaded_guest_class_count': len(loaded), 'images': images}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache', type=Path, required=True)
    parser.add_argument('--runtime', type=Path, required=True)
    parser.add_argument('--framework', action='append', required=True)
    parser.add_argument('--trace', type=Path, action='append', default=[],
                        help='Optional historical native log; repeat in launch order')
    parser.add_argument('--baseline', type=Path,
                        help='Pinned source tree for detecting APIs removed by preparation')
    parser.add_argument('--require-preserved-class', action='append', default=[],
                        help='Fail when an explicitly required class loses a baseline API')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    cache = Cache(args.cache)
    report = scan(cache, args.framework, args.runtime, args.trace)
    report['baseline_api_surface_loss_candidates'] = api_surface_losses(args.baseline,args.runtime) if args.baseline else []
    report['cache_sha256'] = hashlib.sha256(cache.data).hexdigest()
    report['runtime'] = str(args.runtime.resolve())
    report['source_commit'] = json.loads((args.runtime / 'oldnewios-build.json').read_text()).get('commit') if (args.runtime / 'oldnewios-build.json').exists() else None
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2, default=lambda value: sorted(value)) + '\n', encoding='utf-8')
    summary=['# Framework and UI contract audit','',
             'Static candidates only. Source dispatch does not establish ABI, callback order, drawing or application success.','',
             f"Frameworks: {len(report['images'])}; host classes: {report['host_class_count']}; original framework classes: {report['loaded_guest_class_count']}.",'',
             '| Component | Callback used by selected frameworks | Source dispatch |','|---|---|---|']
    for edge in report['behavioral_contract_candidates']:
        if edge['required_by_selected_guest']:
            summary.append(f"| {edge['family']} | `{edge['selector']}` | {'Found; behavior unverified' if edge['dispatch_sources'] else 'No dispatch found'} |")
    summary+=['','Missing class/method observations and constant implementations remain candidates in the JSON. Optional references and inactive feature paths are not startup failures.']
    args.output.with_suffix('.md').write_text('\n'.join(summary)+'\n',encoding='utf-8')
    for image in report['images']:
        print(json.dumps({'image': image['image'], 'classes': image['class_count'], 'selector_refs': image['selector_reference_count'],
                          'unresolved_named_classes': len(image['unresolved_named_classes']),
                          'constant_body_candidates': len(image['host_constant_body_candidates']),
                          'unresolved_selector_candidates': len(image['selectors_without_any_inventoried_implementation']),
                          'unresolved_c_stub_candidates': len(image['c_stub_imports_without_inventoried_exports']),
                          'unresolved_dynamic_class_candidates': len(image['dynamic_class_literals_without_inventoried_implementation']),
                          'unresolved_dynamic_literal_candidates': len(image['dynamic_literal_symbols_without_inventoried_exports'])}))
    if args.trace:
        print('Historical receiver/symbol misses:', len(report['historical']['observed_misses']))
        print(json.dumps(report['historical']['traces']))
    edges=report['behavioral_contract_candidates']
    print('Required callback contracts with no source dispatch:',
          [(item['family'],item['selector']) for item in edges
           if item['required_by_selected_guest'] and item['status']=='no_source_dispatch_found'])
    print(f'Saved static candidate inventory: {args.output}')
    lost=[item for item in report['baseline_api_surface_loss_candidates']
          if item['receiver'] in args.require_preserved_class]
    if lost:
        raise SystemExit('Required baseline APIs were removed: '+json.dumps(lost))


if __name__ == '__main__':
    main()
