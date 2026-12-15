"""Bridge CMTime value operations, preserving Darwin ARM32 argument layout."""
def apply(destination, replace_once):
    path = destination/'src/frameworks/core_media.rs'
    source = path.read_text(encoding='utf-8')
    source = source.replace('constant — `{value:0, timescale:0, flags:0, epoch:0}`.',
                            'constant — `{value:0, timescale:1, flags:1, epoch:0}`.')
    source = source.replace('kCMTimeFlags_Indefinite (=0x3)', 'kCMTimeFlags_Indefinite (=0x11 with Valid)')
    start = source.index('/// `CMTimeMake(int64_t value, int32_t timescale)')
    source = source[:start]
    source += 'mod oldnewios_time_layout;\npub(crate) use oldnewios_time_layout::CMTime;\n'
    source += '#[cfg(target_vendor = "apple")]\nmod oldnewios_time;\n'
    source += '#[cfg(target_vendor = "apple")]\nuse oldnewios_time::*;\n'
    source += '#[cfg(target_vendor = "apple")]\npub(crate) use oldnewios_time::from_seconds;\n'
    names = [('CMTimeMake',2),('CMTimeMakeWithEpoch',3),('CMTimeMakeWithSeconds',2),
             ('CMTimeGetSeconds',1),('CMTimeCompare',2),('CMTimeAdd',2),('CMTimeSubtract',2),
             ('CMTimeMultiply',2),('CMTimeMultiplyByFloat64',2),('CMTimeConvertScale',3),
             ('CMTimeAbsoluteValue',1),('CMTimeMinimum',2),('CMTimeMaximum',2),
             ('CMTimeRangeMake',2),('CMTimeRangeGetEnd',1),('CMTimeRangeContainsTime',2),
             ('CMTimeRangeContainsTimeRange',2),('CMTimeRangeEqual',2),
             ('CMTimeRangeGetUnion',2),('CMTimeRangeGetIntersection',2)]
    source += 'pub const FUNCTIONS: FunctionExports = &[\n'
    source += ''.join('    #[cfg(target_vendor = "apple")]\n    export_c_func!('+name+'('+', '.join(['_']*n)+')),\n' for name,n in names)
    source += '];\n'
    # kCMTimeZero is valid 0/1; invalid is zero bits. Rounded is bit1,
    # indefinite is bit4. Write whole u32 fields, not one inferred byte.
    source = source.replace('fn cm_time_invalid(env: &mut Environment) -> ConstVoidPtr {\n    cm_time_zero(env)\n}',
        'fn cm_time_invalid(env: &mut Environment) -> ConstVoidPtr {\n    let p = cm_time_zero(env);\n    env.mem.write(p.cast_mut().cast::<u32>() + 2u32, 0u32);\n    env.mem.write(p.cast_mut().cast::<u32>() + 3u32, 0u32);\n    p\n}')
    before = '    p.cast().cast_const()\n}'
    index = source.index(before)
    source = source[:index] + '    env.mem.write(p.cast::<u32>() + 2u32, 1u32);\n    env.mem.write(p.cast::<u32>() + 3u32, 1u32);\n' + source[index:]
    source = source.replace('env.mem.write(p + 12u32, 0x03);','env.mem.write(p.cast::<u32>() + 3u32, 0x11u32);')
    source = source.replace('env.mem.write(p + 12u32, 0x05);','env.mem.write(p.cast::<u32>() + 3u32, 0x05u32);')
    source = source.replace('env.mem.write(p + 12u32, 0x09);','env.mem.write(p.cast::<u32>() + 3u32, 0x09u32);')
    path.write_text(source,encoding='utf-8',newline='\n')
