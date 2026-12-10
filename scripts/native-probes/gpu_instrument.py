"""Install bounded ES2 observers in a CI prepared tree, never the device IPA."""
import shutil

def instrument(templates, runtime):
    shutil.copy2(templates/'gpu_probe.rs',runtime/'src/gles/oldnewios_ci_gpu.rs')
    path=runtime/'src/gles.rs'
    path.write_text(path.read_text(encoding='utf-8')+'\npub(crate) mod oldnewios_ci_gpu;\n',encoding='utf-8')
    path=runtime/'src/frameworks/opengles/eagl.rs';source=path.read_text(encoding='utf-8')
    before='- (bool)presentRenderbuffer:(NSUInteger)target {'
    assert source.count(before)==1
    source=source.replace(before,before+'\n    crate::gles::oldnewios_ci_gpu::frame(this.to_bits());')
    path.write_text(source,encoding='utf-8')
    path=runtime/'src/frameworks/opengles/gles_guest.rs';source=path.read_text(encoding='utf-8')
    functions={
        'glDrawArrays':'crate::gles::oldnewios_ci_gpu::draw(gles,mem,ci_context,mode,count,0);',
        'glDrawElements':'crate::gles::oldnewios_ci_gpu::draw(gles,mem,ci_context,mode,count,type_);',
        'glBufferData':'crate::gles::oldnewios_ci_gpu::upload(gles,ci_context,target,0,size,data.cast(),mem,true);',
        'glBufferSubData':'crate::gles::oldnewios_ci_gpu::upload(gles,ci_context,target,offset,size,data.cast(),mem,false);',
    }
    for name,call in functions.items():
        start=source.index('fn '+name+'(')
        end=source.find('\nfn ',start+1)
        if end<0:end=len(source)
        fragment=source[start:end]
        before='    with_ctx_and_mem(env, |gles, mem| unsafe {'
        assert fragment.count(before)==1,name
        after='''    let ci_context=env.framework_state.opengles.current_ctx_for_thread(env.current_thread)
        .unwrap_or(crate::objc::nil).to_bits();
'''
        if name in ['glDrawArrays','glDrawElements']:
            after+='''    if crate::gles::oldnewios_ci_gpu::want_call_stack() {
        eprintln!("[CI-GPU-CALLER] context={ci_context:x} registers={:08x?}",env.cpu.regs());
        env.stack_trace_current();
    }
'''
        after+='''    with_ctx_and_mem(env, |gles, mem| unsafe {
        '''+call
        fragment=fragment.replace(before,after)
        if name in ['glDrawArrays','glDrawElements']:
            draw_call = '        gles.DrawArrays(mode, first, count);' if name=='glDrawArrays' else '        gles.DrawElements(mode, count, type_, indices);'
            assert fragment.count(draw_call)==1
            fragment=fragment.replace(draw_call,draw_call+'\n        crate::gles::oldnewios_ci_gpu::after_draw(gles,ci_context);')
        source=source[:start]+fragment+source[end:]
    before='''    with_ctx_and_mem(env, |gles, _mem| unsafe {
        gles.ResolveMultisampleFramebufferAPPLE()
    })'''
    assert source.count(before)==1
    source=source.replace(before,'''    let ci_context=env.framework_state.opengles.current_ctx_for_thread(env.current_thread)
        .unwrap_or(crate::objc::nil).to_bits();
    with_ctx_and_mem(env, |gles, _mem| unsafe {
        gles.ResolveMultisampleFramebufferAPPLE();
        crate::gles::oldnewios_ci_gpu::after_resolve(gles,ci_context);
    })''')
    # Capture shader introspection arguments without extra GL queries or
    # consuming errors. This also works before the first draw/present.
    for name, message in {
        'glGetActiveUniform': 'program={program} index={index} capacity={bufSize}',
        'glGetActiveAttrib': 'program={program} index={index} capacity={bufSize}',
        'glGetProgramiv': 'program={program} pname={pname:#x}',
    }.items():
        start=source.index('fn '+name+'(')
        end=source.find('\nfn ',start+1)
        if end<0:end=len(source)
        fragment=source[start:end]
        before='    with_ctx_and_mem(env, |gles, mem| unsafe {'
        assert fragment.count(before)==1,name
        after='''    if std::env::var_os("OLDNEWIOS_GPU_STATE_TRACE").is_some() {
        static QUERIES: std::sync::atomic::AtomicU32 = std::sync::atomic::AtomicU32::new(0);
        if QUERIES.fetch_add(1, std::sync::atomic::Ordering::Relaxed) < 64 {
            eprintln!("[CI-GPU-QUERY] '''+name+' '+message+''' lr={:#x}", env.cpu.regs()[14]);
        }
    }
'''+before
        source=source[:start]+fragment.replace(before,after)+source[end:]
    path.write_text(source,encoding='utf-8')
