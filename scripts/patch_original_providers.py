"""Original framework images supersede every host export of that framework."""
import re


def apply(root, replace_once):
    path = root / 'src/dyld.rs'
    replace_once(path, 'mod dylib_list;',
                 'mod dylib_list;\npub(crate) mod original_providers;')
    replace_once(path, 'pub struct Dyld {',
                 'pub struct Dyld {\n    pub(crate) original_providers: original_providers::OriginalProviders,')
    replace_once(path, '            linked_host_functions: Vec::new(),',
                 '            original_providers: Default::default(),\n            linked_host_functions: Vec::new(),')
    header = '''    pub fn do_initial_linking(
        &mut self,
        bundle: &bundle::Bundle,
        bins: &[MachO],
        mem: &mut Mem,
        objc: &mut ObjC,
    ) {'''
    replace_once(path, header, header + '''
        self.original_providers = original_providers::OriginalProviders::from_images(
            bins.iter().map(|image| image.name.as_str()));
        objc.original_providers = self.original_providers.clone();''')
    # Associated dump helpers are inventories, not live resolution. Only
    # instance functions have a per-environment provider policy.
    source = path.read_text(encoding='utf-8')
    starts = list(re.finditer(r'^    (?:pub(?:\([^)]*\))? )?fn (\w+)\(', source, re.M))
    for index in range(len(starts) - 1, -1, -1):
        match = starts[index]
        end = starts[index + 1].start() if index + 1 < len(starts) else len(source)
        body = source[match.start():end]
        header = body.split('{', 1)[0]
        if '&self' in header or '&mut self' in header:
            body = re.sub(r'(?<![\w.:])search_host_dylibs\(',
                          'self.original_providers.search(', body)
        elif match[1] == 'resolve_host_data':
            body = body.replace('search_host_dylibs(', 'env.dyld.original_providers.search(')
        source = source[:match.start()] + body + source[end:]
    path.write_text(source, encoding='utf-8', newline='\n')

    path = root / 'src/objc.rs'
    replace_once(path, 'pub struct ObjC {', '''pub struct ObjC {
    pub(crate) original_providers: crate::dyld::original_providers::OriginalProviders,''')
    replace_once(path, '            classes: HashMap::new(),',
                 '            original_providers: Default::default(),\n            classes: HashMap::new(),')
    path = root / 'src/objc/classes.rs'
    replace_once(path, '    fn find_template(name: &str)',
                 '    fn find_template(&self, name: &str)')
    replace_once(path, 'crate::dyld::search_host_dylibs(|dylib| dylib.class_exports, name)',
                 'self.original_providers.search(|dylib| dylib.class_exports, name)')
    source = path.read_text(encoding='utf-8')
    source = source.replace('Self::find_template(', 'self.find_template(')
    source = source.replace('ObjC::find_template(', 'env.objc.find_template(')
    # The legacy optional-ad filter's broad FB prefix also matched Apple's
    # FrontBoard FBSWorkspace/FBSScene/etc and silently turned missing system
    # services into nil. FBS has a capitalized class word; FBSession,
    # FBSettings/FBShare and the FBSDK namespace remain optional third-party APIs.
    before = '            let is_fake = name.starts_with("AdMob")'
    assert source.count(before) == 1
    source = source.replace(before, '''            let frontboard = name.strip_prefix("FBS")
                .and_then(|suffix| suffix.as_bytes().first())
                .is_some_and(|first| first.is_ascii_uppercase() || *first == b'_')
                && !name.starts_with("FBSDK");
            let is_fake = name.starts_with("AdMob")''')
    before = '                || name.starts_with("FB")'
    assert source.count(before) == 1
    source = source.replace(before, '                || (name.starts_with("FB") && !frontboard)')
    path.write_text(source, encoding='utf-8', newline='\n')
