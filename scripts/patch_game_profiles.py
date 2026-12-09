"""Connect per-import launch settings and explicit local Game Center identity."""
def apply(root, replace_once):
    entry=root/'platform/ios/rust-entry/src/lib.rs'
    with entry.open('a',encoding='utf-8') as stream:
        stream.write('\nmod oldnewios_launch_options;\n')
    replace_once(entry, '    run_touchhle(args)', '''    if let Err(error) = oldnewios_launch_options::append(&mut args) {
        eprintln!("touchHLE failed: {}",error);
        return 1;
    }
    run_touchhle(args)''')
    options=root/'src/options.rs'
    replace_once(options, '    pub initial_orientation: DeviceOrientation,',
                 '    pub initial_orientation: DeviceOrientation,\n    pub orientation_locked: bool,')
    replace_once(options, '            initial_orientation: DeviceOrientation::Portrait,',
                 '            initial_orientation: DeviceOrientation::Portrait,\n            orientation_locked: false,')
    replace_once(options, '        } else if arg == "--force-composition" {', '''        } else if let Some(value) = arg.strip_prefix("--lock-orientation=") {
            self.initial_orientation = match value {
                "portrait" => DeviceOrientation::Portrait,
                "landscape-left" => DeviceOrientation::LandscapeLeft,
                "landscape-right" => DeviceOrientation::LandscapeRight,
                _ => return Err("Invalid locked orientation".to_string()),
            };
            self.orientation_locked = true;
            self.landscape_both_directions = false;
        } else if arg == "--deny-network-access" {
            self.network_access = false;
        } else if arg == "--enable-analog-stick-tilt-controls" {
            self.analog_stick_tilt_controls = true;
        } else if arg == "--no-force-composition" {
            self.force_composition = false;
        } else if arg == "--force-composition" {''')
    environment=root/'src/environment.rs'
    replace_once(environment,
                 '        if options.initial_orientation == window::DeviceOrientation::Portrait && !portrait_supported',
                 '        if !options.orientation_locked && options.initial_orientation == window::DeviceOrientation::Portrait && !portrait_supported')
    replace_once(environment,
                 '            options.landscape_both_directions = has_left && has_right;',
                 '            options.landscape_both_directions = !options.orientation_locked && has_left && has_right;')
    path=root/'src/frameworks/game_kit/gk_local_player.rs'
    replace_once(path, '        host.player_id    = player_id;', '''        host.authenticated = std::env::var("OLDNEWIOS_GAME_CENTER_MODE").as_deref()==Ok("local");
        host.player_id    = player_id;''')
    replace_once(path, '"GKLocalPlayer:touchHLE".to_string(),',
                 '''if std::env::var("OLDNEWIOS_GAME_CENTER_MODE").as_deref()==Ok("local") {
            "OldNewiOS:local-player"
        } else { "GKLocalPlayer:touchHLE" }.to_string(),''')
    source=path.read_text(encoding='utf-8')
    for selector in ['_touchHLE_deliverAuthCompletion','_touchHLE_deliverAuthHandler']:
        start=source.index('- (())'+selector+' {')
        end=source.index('\n}',start)
        fragment=source[start:end]
        before='    let error = make_not_authenticated_error(env);'
        assert fragment.count(before)==1,selector
        fragment=fragment.replace(before,'''    // An explicit local profile authenticates locally only. Online API
    // implementations keep returning their existing offline errors.
    let error = if env.objc.borrow::<GKLocalPlayerHostObject>(this).authenticated {
        nil
    } else { make_not_authenticated_error(env) };''')
        source=source[:start]+fragment+source[end:]
    path.write_text(source,encoding='utf-8',newline='\n')
