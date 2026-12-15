"""Keep bounded device geometry after drawing; suppress inherited debug spam."""


def apply(root, replace_once):
    view = root / 'src/frameworks/uikit/ui_view.rs'
    replace_once(view, 'mod oldnewios_trace;', 'pub(crate) mod oldnewios_trace;')
    layer = root / 'src/frameworks/core_animation/ca_layer.rs'
    with layer.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\npub(crate) mod oldnewios_diagnostics;\n')
    composition = root / 'src/frameworks/core_animation/composition.rs'
    replace_once(composition, '''        .collect();

    let screen_bounds: CGRect = {''', '''        .collect();

    crate::frameworks::uikit::ui_view::oldnewios_trace::after_display(env);
    let screen_bounds: CGRect = {''')
    string = root / 'src/frameworks/foundation/ns_string.rs'
    replace_once(string, 'println!("Formatting {:?} ({:?})", format, format_string);',
                 'log_dbg!("Formatting {:?} ({:?})", format, format_string);')
    replace_once(string, 'println!("[{:?} length]: converted string to UTF-16", this);',
                 'log_dbg!("[{:?} length]: converted string to UTF-16", this);')
    bundle = root / 'src/frameworks/foundation/ns_bundle.rs'
    source = bundle.read_text(encoding='utf-8')
    start = source.index('    let requested_path = ns_string::to_rust_string(env, path).into_owned();')
    end = source.index('    if data_path_exists {', start)
    body = source[start:end]
    replace_once(bundle, body, '    if crate::log::ENABLED_MODULES.contains(&module_path!()) {\n' +
                 ''.join('    ' + line for line in body.splitlines(keepends=True)) + '    }\n')
    messages = root / 'src/objc/messages.rs'
    replace_once(messages, '                if count <= PER_PAIR_LOG_LIMIT {',
                 '''                if count <= PER_PAIR_LOG_LIMIT {
                    log!("[UNRECOGNIZED-CALL] class={} selector={} receiver={:?} pc=0x{:08x} lr=0x{:08x}",
                         class_name_for_log, sel_str, receiver, env.cpu.last_instruction_address(),
                         env.cpu.regs()[crate::cpu::Cpu::LR]);''')
