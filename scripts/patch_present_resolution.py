"""Avoid host display supersampling when the virtual device is non-Retina."""


def apply(root, replace_once):
    replace_once(root / 'src/window.rs', '''            #[cfg(target_os = "ios")]
            window_builder.allow_highdpi();''', '''            #[cfg(target_os = "ios")]
            {
                let mode = std::env::var("OLDNEWIOS_PRESENT_RESOLUTION").unwrap_or_default();
                let high_dpi = match mode.as_str() {
                    "native" => true,
                    "standard" => false,
                    _ => device_family.scale_factor() > 1.0 || scale_hack.get() > 1,
                };
                log!("[IOS-PRESENT-RESOLUTION] mode={:?} virtual_scale={} render_scale={} high_dpi={}",
                    mode, device_family.scale_factor(), scale_hack, high_dpi);
                if high_dpi { window_builder.allow_highdpi(); }
            }''')
