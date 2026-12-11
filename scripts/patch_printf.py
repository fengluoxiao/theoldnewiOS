"""Honor C printf dynamic negative widths and precision without aborting."""


def apply(destination, replace_once):
    path = destination / 'src/libc/stdio/printf.rs'
    replace_once(path, 'fn printf(env:', '''// Darwin declares abort_report_np noreturn. Returning here would execute
// unrelated instructions after the caller's fatal-error branch.
fn abort_report_np(env: &mut Environment, format: ConstPtr<u8>, args: DotDotDot) {
    let report = printf_inner::<false, _>(env, |mem, i| mem.read(format + i), args.start());
    let report = String::from_utf8_lossy(&report);
    echo!("Guest abort_report_np: {}", report);
    env.stack_trace_current();
    panic!("Guest abort_report_np: {}", report);
}

fn printf(env:''')
    replace_once(path, '    export_c_func!(printf(_, _)),',
                 '    export_c_func!(abort_report_np(_, _)),\n    export_c_func!(printf(_, _)),')
    replace_once(path, 'fn vasprintf(', '''fn asprintf(env: &mut Environment, ret: MutPtr<MutPtr<u8>>, format: ConstPtr<u8>, args: DotDotDot) -> i32 {
    vasprintf(env, ret, format, args.start())
}

fn vasprintf(''')
    replace_once(path, '    export_c_func!(vasprintf(_, _, _)),',
                 '    export_c_func!(asprintf(_, _, _)),\n    export_c_func!(vasprintf(_, _, _)),')
    replace_once(path, '        let left_justified = if ', '        let mut left_justified = if ')
    replace_once(path, '        assert!(pad_width >= 0); // TODO: Implement right-padding', '''        // A negative '*' width is the '-' flag followed by its absolute value.
        if pad_width < 0 { left_justified = true; }
        let pad_width = pad_width.unsigned_abs() as usize;''')
    replace_once(path, '''                assert!(precision >= 0); // TODO: ignore negative
                format_char_idx += 1;
                precision as usize''', '''                format_char_idx += 1;
                // Negative dynamic precision is treated as if omitted.
                (precision >= 0).then_some(precision as usize)''')
    replace_once(path, '''                precision
            };
            Some(precision)''', '''                Some(precision)
            };
            precision''')
    replace_once(path, '''                        res.extend_from_slice(
                            env.mem.bytes_at(c_string, str_len.min(precision as _)),
                        )''', '''                        let value = env.mem.bytes_at(c_string, str_len.min(precision as _));
                        let padding = pad_width.saturating_sub(value.len());
                        if !left_justified { res.extend(std::iter::repeat_n(b' ', padding)); }
                        res.extend_from_slice(value);
                        if left_justified { res.extend(std::iter::repeat_n(b' ', padding)); }''')
    with path.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\n#[cfg(test)]\nmod oldnewios_printf_tests;\n')
