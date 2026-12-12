/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
use super::*;
use crate::frameworks::foundation::ns_property_list_serialization::serialize_plist;
use crate::Environment;
use plist::{Dictionary, Value};

extern "C" {
    fn oldnewios_parse_date(
        config: *const u8,
        config_length: usize,
        text: *const u8,
        text_length: usize,
        result: *mut f64,
    ) -> u8;
}

pub(super) fn parse(env: &mut Environment, formatter: id, input: id) -> Option<f64> {
    let host = env.objc.borrow::<NSDateFormatterHostObject>(formatter);
    let (locale, zone) = (host.locale, host.time_zone);
    let mut config = Dictionary::new();
    config.insert("dateStyle".into(), Value::Integer(host.date_style.into()));
    config.insert("timeStyle".into(), Value::Integer(host.time_style.into()));
    config.insert("lenient".into(), Value::Boolean(host.lenient));
    for (name, value) in [
        ("format", host.date_format),
        ("defaultDate", host.default_date),
        ("twoDigitStartDate", host.two_digit_start_date),
        ("AMSymbol", host.am_symbol),
        ("PMSymbol", host.pm_symbol),
        ("shortMonthSymbols", host.short_month_symbols),
        ("monthSymbols", host.month_symbols),
        ("shortWeekdaySymbols", host.short_weekday_symbols),
        ("weekdaySymbols", host.weekday_symbols),
    ] {
        if value != nil {
            config.insert(name.into(), serialize_plist(env, value));
        }
    }
    if locale != nil {
        let identifier: id = msg![env; locale localeIdentifier];
        if identifier != nil {
            config.insert("locale".into(), serialize_plist(env, identifier));
        }
    }
    if zone != nil {
        let name: id = msg![env; zone name];
        if name != nil {
            config.insert("zone".into(), serialize_plist(env, name));
        }
        let offset: i32 = msg![env; zone secondsFromGMT];
        config.insert("offset".into(), Value::Integer(offset.into()));
    }
    let mut bytes = Vec::new();
    Value::Dictionary(config)
        .to_writer_binary(&mut bytes)
        .ok()?;
    let text = ns_string::to_rust_string(env, input);
    let mut time = 0.0;
    let ok = unsafe {
        oldnewios_parse_date(
            bytes.as_ptr(),
            bytes.len(),
            text.as_ptr(),
            text.len(),
            &mut time,
        )
    };
    (ok != 0 && time.is_finite()).then_some(time)
}
