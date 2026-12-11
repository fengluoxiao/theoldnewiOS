/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! BCP-47 preferences and historical Foundation localization directories.
pub(crate) fn projects(tag: &str) -> Vec<String> {
    let tag = tag.replace('_', "-");
    let parts: Vec<_> = tag.split('-').filter(|s| !s.is_empty()).collect();
    let mut result = Vec::new();
    let mut add = |name: String| {
        let name = format!("{name}.lproj");
        if !result.contains(&name) {
            result.push(name);
        }
    };
    if parts.is_empty() {
        return result;
    }
    add(tag.clone());
    add(tag.replace('-', "_"));
    let language = parts[0].to_ascii_lowercase();
    if language == "zh" {
        let region = parts
            .iter()
            .skip(1)
            .find(|p| p.len() == 2)
            .map(|s| s.to_ascii_uppercase());
        let script = parts
            .iter()
            .find(|p| p.len() == 4)
            .map(|s| s.to_ascii_lowercase());
        if let Some(region) = &region {
            add(format!("zh_{region}"));
        }
        if script.as_deref() == Some("hans") || matches!(region.as_deref(), Some("CN" | "SG")) {
            for name in ["zh-Hans", "zh_Hans", "zh_CN"] {
                add(name.into());
            }
        } else if script.as_deref() == Some("hant")
            || matches!(region.as_deref(), Some("TW" | "HK" | "MO"))
        {
            for name in ["zh-Hant", "zh_Hant", "zh_TW"] {
                add(name.into());
            }
        }
    }
    if let Some((_, names)) = super::LANG_ID_TO_LANG_PROJ
        .iter()
        .find(|(code, _)| *code == language)
    {
        for name in *names {
            add(name.trim_end_matches(".lproj").to_owned());
        }
    } else {
        add(language);
    }
    result
}
