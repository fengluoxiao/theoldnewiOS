/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
use super::*;
use crate::abi::GuestArg;

#[test]
fn oldnewios_printf_negative_dynamic_width_and_precision() {
    let mut env = Environment::new_without_app(Default::default(),
        crate::image::Image::from_pixel_vec(vec![255; 4], (1, 1))).unwrap();
    let text = env.mem.alloc_and_write_cstr(b"abc");
    let args = env.mem.alloc(12).cast::<u32>();
    for (format, values, expected) in [
        (b"%*s".as_slice(), vec![(-7i32) as u32, text.to_bits()], "abc    "),
        (b"%0*d".as_slice(), vec![(-7i32) as u32, 42], "42     "),
        (b"%.*s".as_slice(), vec![(-1i32) as u32, text.to_bits()], "abc"),
        (b"%*.*s".as_slice(), vec![(-7i32) as u32, 2, text.to_bits()], "ab     "),
        (b"%.*d".as_slice(), vec![(-3i32) as u32, 42], "42"),
    ] {
        for (index, value) in values.into_iter().enumerate() { env.mem.write(args + index as u32, value); }
        let list = VaList::from_regs(&[args.to_bits()]);
        let actual = printf_inner::<false, _>(&mut env, |_, index| format.get(index as usize).copied().unwrap_or(0), list);
        assert_eq!(actual, expected.as_bytes(), "{:?}", format);
    }
    env.mem.free(args.cast());
    env.mem.free(text.cast());
}
