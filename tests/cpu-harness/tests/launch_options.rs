#[path = "../../../runtime/platform/ios/rust-entry/src/oldnewios_launch_options.rs"]
mod options;
#[test]
fn native_profile_arguments_are_bounded_and_never_admit_execution_modes() {
    let previous = std::env::var_os("OLDNEWIOS_LAUNCH_OPTIONS");
    let mut args = vec!["touchHLE".to_owned(), "game.ipa".to_owned()];
    std::env::set_var("OLDNEWIOS_LAUNCH_OPTIONS", "--force-composition --device-family=iphone-5 --fps-limit=30");
    options::append(&mut args).unwrap();
    assert_eq!(&args[2..], ["--force-composition", "--device-family=iphone-5", "--fps-limit=30"]);
    for rejected in ["--jit", "--guest-aot", "--headless", "--device-family=arbitrary", "--fps-limit=999999"] {
        std::env::set_var("OLDNEWIOS_LAUNCH_OPTIONS", rejected);
        assert!(options::append(&mut Vec::new()).is_err());
    }
    std::env::set_var("OLDNEWIOS_LAUNCH_OPTIONS", "x".repeat(1025));
    assert!(options::append(&mut Vec::new()).is_err());
    if let Some(previous) = previous { std::env::set_var("OLDNEWIOS_LAUNCH_OPTIONS", previous); }
    else { std::env::remove_var("OLDNEWIOS_LAUNCH_OPTIONS"); }
}
