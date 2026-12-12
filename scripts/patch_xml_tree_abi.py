"""Give libxml2 tree pointers real ARM32 storage, scoped to each environment."""
import re


def add_environment_arguments(source, names):
    # Helpers take Environment last, so nested native pointer lookups finish
    # before the outer call borrows it. Definitions are changed separately.
    pattern = re.compile(r'\b('+'|'.join(names)+r')\s*\(')
    changes=[]
    for match in pattern.finditer(source):
        if source[max(0,match.start()-4):match.start()].endswith('fn '):
            continue
        position=match.end();depth=1
        while depth:
            if source[position]=='(':depth+=1
            elif source[position]==')':depth-=1
            position+=1
        changes.append((position-1,', env'))
    for position,text in reversed(changes):source=source[:position]+text+source[position:]
    for name in names:
        source,count=re.subn(r'(fn '+name+r'\([^)]*)(\))',r'\1, env: &mut Environment\2',source,count=1)
        assert count==1,name
    return source


def apply(root, replace_once):
    path=root/'src/frameworks/libxml2.rs'
    source=path.read_text(encoding='utf-8').replace('_env:', 'env:')
    source=source.replace('use std::sync::Mutex;','mod tree_abi;')
    start=source.index('struct HandleTable {')
    end=source.index('// Convenience casts.',start)
    source=source[:start]+'''pub struct State {
    next_id:u32,
    by_id:HashMap<u32,*mut c_void>,
    by_ptr:HashMap<usize,u32>,
    tree:tree_abi::State,
}
impl Default for State {
    fn default()->Self {xml::init_once();Self{next_id:HANDLE_BASE,by_id:HashMap::new(),by_ptr:HashMap::new(),tree:Default::default()}}
}
fn id_for(pointer:*mut c_void,env:&mut Environment)->u32 {
    if pointer.is_null(){return 0;}
    let state=&mut env.framework_state.libxml2;
    if let Some(&id)=state.by_ptr.get(&(pointer as usize)){return id;}
    let id=state.next_id;state.next_id=state.next_id.checked_add(1).expect("XML handle overflow");
    state.by_id.insert(id,pointer);state.by_ptr.insert(pointer as usize,id);id
}
fn ptr_for(id:u32,env:&mut Environment)->*mut c_void {
    env.framework_state.libxml2.by_id.get(&id).copied().unwrap_or(ptr::null_mut())
}
fn release_handle(id:u32,env:&mut Environment)->*mut c_void {
    let state=&mut env.framework_state.libxml2;
    let pointer=state.by_id.remove(&id).unwrap_or(ptr::null_mut());
    if !pointer.is_null(){state.by_ptr.remove(&(pointer as usize));}pointer
}
fn is_handle(id:u32,env:&mut Environment)->bool{env.framework_state.libxml2.by_id.contains_key(&id)}

''' +source[end:]
    # Scope every old opaque handle lookup as well as new tree mirrors.
    old_start=source.index('// Convenience casts.')
    source=source[:old_start]+add_environment_arguments(source[old_start:],
        re.findall(r'fn (h2\w+)\(',source[old_start:]))
    # Calls to the four table helpers have their definitions above this part.
    tail=source[old_start:]
    for name in ['id_for','ptr_for','release_handle','is_handle']:
        # Reuse the balanced-call transformer with a temporary declaration.
        dummy='fn '+name+'(value:u32) {}\n'
        tail=add_environment_arguments(dummy+tail,[name]).split('\n',1)[1]
    source=source[:old_start]+tail
    source=source.replace('with_state(|_| {});','xml::init_once();')
    assert 'with_state(' not in source
    # Discover native tree-returning contracts from the actual FFI types.
    bindings=(root/'src/frameworks/libxml2_wrapper/lib.rs').read_text(encoding='utf-8')
    types={'xmlNs':'ns','xmlXPathObject':'xpathObject','xmlXPathContext':'xpathContext'}
    kinds={name:types.get(ty,'node') for name,ty in re.findall(
        r'pub fn (\w+)\([^;]*?\)\s*->\s*\*mut\s+(xmlDoc|xmlNode|xmlAttr|xmlNs|xmlXPathObject|xmlXPathContext)\b',bindings,re.S)}
    kinds.update({name:'node' for name in ['xmlChildrenNode','xmlNodeGetDoc','xmlNodeGetParent','xmlNodeGetNext','xmlNodeGetPrev','xmlNodeGetProperties']})
    exported=set(re.findall(r'export_c_func!\((\w+)',source))
    wrappers=[]
    # Read-only calls need no full refresh: a tree mutation refreshes all live
    # relations; each newly returned node is exposed before the guest reads it.
    readonly=('Get','Has','Is','Count','Content','Path','Line','Dump','Save')
    frees={'xmlFreeDoc':'doc','xmlFreeNode':'cur','xmlFreeNodeList':'cur','xmlFreeProp':'cur','xmlFreePropList':'cur','xmlFreeNs':'cur','xmlFreeNsList':'cur','xmlXPathFreeContext':'ctx','xmlXPathFreeObject':'obj'}
    original=source
    for match in list(re.finditer(r'fn (\w+)\((.*?)\)(\s*->\s*[^\{]+)?\s*\{',original,re.S)):
        name,params,returns=match.group(1,2,3)
        if name not in exported:continue
        # Every tree-family entry point, not a selected client's imports.
        depth=1;end=match.end()
        while depth:
            if original[end]=='{':depth+=1
            elif original[end]=='}':depth-=1
            end+=1
        body=original[match.end():end-1]
        if name not in kinds and name not in frees and not re.search(r'\bh2(doc|node|attr|ns|xpath_ctxt)\(',body):continue
        args=[p.split(':',1)[0].strip() for p in params.split(',')]
        assert args[0]=='env',(name,args)
        args=args[1:]
        before=''
        after=''
        if name in frees:
            target=frees[name]
            if target not in args:target=args[0]
            before=f'let disposed=tree_abi::prepare_free(env,{target},"{name}");'
            after='tree_abi::finish_free(env,disposed);'
        elif name=='xmlUnlinkNode':
            before='tree_abi::detach_root(env,cur);'
        elif name in ['xmlAddChild','xmlAddPrevSibling','xmlAddNextSibling','xmlAddSibling']:
            before='tree_abi::forget_root(env,'+('elem' if 'elem' in args else 'cur')+');'
        if name not in frees:
            for argument in set(re.findall(r'h2xpath_ctxt\((\w+), env\)',body)):
                before+=f'tree_abi::sync_xpath_context(env,{argument});'
        call=f'raw_{name}(env'+(' ,'+','.join(args) if args else '')+')'
        statement=f'let result={call};'
        parser=name.startswith(('xmlRead','xmlParse','xmlCtxtRead','htmlRead','htmlParse')) and kinds.get(name)=='node'
        if parser:
            before+='unsafe{xml::xmlResetLastError();}'
            statement+='if result==0{tree_abi::report_parser_error(env);}'
        if name in kinds:
            statement+=f'let result=tree_abi::expose(env,result,"{kinds[name]}");'
        # Add/remove/rename/content/property operations can change native links.
        mutation=not any(word in name for word in readonly) or name.startswith(('xmlNodeSet','xmlNodeAdd','xmlSet','xmlUnset','xmlRemove','xmlReplace'))
        if mutation and name not in frees:after+='tree_abi::refresh(env);'
        if name not in frees and ('xpathContext'==kinds.get(name) or 'h2xpath_ctxt('in body):
            after+='tree_abi::refresh_xpath_contexts(env);'
        wrappers.append(f'#[allow(non_snake_case)]\nfn {name}({params}){returns or ""}{{{before}{statement}{after}result}}\n')
        source=source.replace('fn '+name+'(', 'fn raw_'+name+'(',1)
    source+='\n'+''.join(wrappers)
    source=source.replace('function_exports: &[FUNCTIONS],','function_exports: &[FUNCTIONS,tree_abi::FUNCTIONS],')
    path.write_text(source,encoding='utf-8')
    replace_once(root/'src/frameworks.rs','pub struct State {','pub struct State {\n    libxml2: libxml2::State,')
