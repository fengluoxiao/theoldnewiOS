"""Preserve Unicode boundaries in the native IME / guest text-field bridge."""


def apply(destination, replace_once):
    pump = destination / 'vendor/rust-sdl2/sdl2-sys/SDL/src/video/uikit/SDL_uikitevents.m'
    text = pump.read_text(encoding='utf-8')
    start = text.index('    /* touchHLE: while the emulated app is receiving text,')
    end = text.index('    /* Pump most event types. */', start)
    text = text[:start] + '''    /* OldNewiOS: input must not add a 20ms wait to every SDL poll.
     * The host launches the interpreter outside GCD's main queue, so the
     * keyboard's asynchronous replies can now run normally. Drain ready
     * sources, with a shared time budget for both run-loop modes, then
     * return control to guest timers, rendering and UIKeyInput delivery. */
    const CFAbsoluteTime pumpDeadline = CFAbsoluteTimeGetCurrent() + 0.002;

''' + text[end:]
    text = text.replace('while (result == kCFRunLoopRunHandledSource);',
                        'while (result == kCFRunLoopRunHandledSource && CFAbsoluteTimeGetCurrent() < pumpDeadline);')
    text = text.replace('while(result == kCFRunLoopRunHandledSource);',
                        'while (result == kCFRunLoopRunHandledSource && CFAbsoluteTimeGetCurrent() < pumpDeadline);')
    pump.write_text(text, encoding='utf-8', newline='\n')
    field = destination / 'src/frameworks/uikit/ui_view/ui_control/ui_text_field.rs'
    replace_once(field,
        '    let range = NSRange {\n        location: len - 1,\n        length: 1,\n    };',
        '''    // SDL backspace events remove Unicode scalars. NSString ranges use
    // UTF-16 units, so a supplementary character must be removed as a pair.
    let last: u16 = msg![env; curr_text characterAtIndex:(len - 1)];
    let mut removed = 1;
    if (0xdc00..=0xdfff).contains(&last) && len >= 2 {
        let previous: u16 = msg![env; curr_text characterAtIndex:(len - 2)];
        if (0xd800..=0xdbff).contains(&previous) { removed = 2; }
    }
    let range = NSRange { location: len - removed, length: removed };''')
    replace_once(field, 'curr_text substringToIndex:(len - 1)',
                 'curr_text substringToIndex:(len - removed)')
    with field.open('a', encoding='utf-8', newline='\n') as stream:
        stream.write('\n#[cfg(test)]\nmod oldnewios_text_tests;\n')
    native = destination / 'vendor/rust-sdl2/sdl2-sys/SDL/src/video/uikit/SDL_uikitviewcontroller.m'
    replace_once(native,
        '        if (matchLength < committedText.length) {',
        '''        /* An IME may replace one supplementary character with another
         * sharing its high surrogate. Never diff at the middle of a pair. */
        if (matchLength > 0 && matchLength < committedText.length) {
            unichar previous = [committedText characterAtIndex:matchLength - 1];
            unichar next = [committedText characterAtIndex:matchLength];
            if (previous >= 0xd800 && previous <= 0xdbff && next >= 0xdc00 && next <= 0xdfff) {
                --matchLength;
            }
        }
        if (matchLength < committedText.length) {''')
