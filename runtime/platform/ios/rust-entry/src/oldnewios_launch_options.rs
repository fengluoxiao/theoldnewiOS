//! Typed native UI choices enter the normal parser, without editing a user's
//! options file or changing the core's public launch ABI.
pub(super) fn append(args: &mut Vec<String>) -> Result<(), String> {
    let Some(value) = std::env::var_os("OLDNEWIOS_LAUNCH_OPTIONS") else { return Ok(()); };
    let value = value.to_str().ok_or("Invalid native launch options encoding")?;
    if value.len() > 1024 { return Err("Native launch options are too long".into()); }
    for option in value.split_ascii_whitespace() {
        if !matches!(option,
            "--force-composition" | "--ios-es2-direct-present" | "--no-ios-es2-direct-present" |
            "--fix-texture-min-filter" | "--prefer-gles2-context" |
            "--device-family=iphone-3gs" | "--device-family=iphone-4" | "--device-family=iphone-5" |
            "--lock-orientation=portrait" | "--lock-orientation=landscape-left" | "--lock-orientation=landscape-right" |
            "--allow-network-access" | "--deny-network-access" | "--no-force-composition" |
            "--enable-analog-stick-tilt-controls" | "--disable-analog-stick-tilt-controls" |
            "--preferred-languages=zh-Hans,en" | "--preferred-languages=en" |
            "--fps-limit=30" | "--fps-limit=60") {
            return Err(format!("Unsupported native launch option: {option}"));
        }
        args.push(option.to_owned());
    }
    Ok(())
}
