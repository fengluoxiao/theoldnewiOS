/* This Source Code Form is subject to the terms of the Mozilla Public
 * License, v. 2.0. If a copy of the MPL was not distributed with this
 * file, You can obtain one at https://mozilla.org/MPL/2.0/. */
//! UIImage resource selection is shared by every guest, including UIKit NIBs.
use super::*;

fn failed(env: &mut Environment, path: &str) {
    let reports = &mut State::get_mut(env).failed_load_reports;
    if *reports < 32 {
        *reports += 1;
        log!("UIImage could not load {:?}; returning nil", path);
    }
}

fn scale(path: &str) -> CGFloat {
    let name = path.rsplit('/').next().unwrap_or(path);
    let stem = name.rsplit_once('.').map_or(name, |(stem, _)| stem);
    let stem = stem.split('~').next().unwrap_or(stem);
    if stem.ends_with("@3x") {
        3.0
    } else if stem.ends_with("@2x") {
        2.0
    } else {
        1.0
    }
}

// UIKit uses basename@Nx~idiom.extension. Explicit suffixes are preserved;
// lookup never searches unrelated directories or substitutes another asset.
fn candidates(name: &str, preferred: u32) -> Vec<String> {
    let slash = name.rfind('/').map_or(0, |index| index + 1);
    let (directory, file) = name.split_at(slash);
    let (stem, extension) = file.rsplit_once('.').unwrap_or((file, "png"));
    let explicit_scale = stem
        .split('~')
        .next()
        .is_some_and(|s| s.ends_with("@2x") || s.ends_with("@3x"));
    let explicit_idiom = stem.contains('~');
    let mut result = Vec::new();
    for factor in [preferred.clamp(1, 3), 1, 2, 3] {
        let suffix = if explicit_scale || factor == 1 {
            String::new()
        } else {
            format!("@{factor}x")
        };
        for idiom in ["~iphone", ""] {
            if explicit_idiom && !idiom.is_empty() {
                continue;
            }
            let candidate = format!("{directory}{stem}{suffix}{idiom}.{extension}");
            if !result.contains(&candidate) {
                result.push(candidate);
            }
        }
        if explicit_scale {
            break;
        }
    }
    result
}

pub(super) fn load(env: &mut Environment, this: id, bytes: &[u8], scale: CGFloat) -> id {
    if scale.is_finite() && scale > 0.0 {
        if let Ok(image) = Image::from_bytes(bytes) {
            let image = cg_image::from_image(env, image);
            let host = env.objc.borrow_mut::<UIImageHostObject>(this);
            host.cg_image = image;
            host.scale = scale;
            return this;
        }
    }
    release(env, this);
    nil
}

pub(super) fn data(env: &mut Environment, this: id, data: id, scale: CGFloat) -> id {
    if data == nil {
        release(env, this);
        return nil;
    }
    let bytes = ns_data::to_rust_slice(env, data).to_vec();
    load(env, this, &bytes, scale)
}

pub(super) fn file(env: &mut Environment, this: id, path: id) -> id {
    if path != nil {
        let path = ns_string::to_rust_string(env, path).into_owned();
        // initWithContentsOfFile accepts an explicit path. Do not silently
        // replace a missing absolute file with another resolution variant.
        if let Ok(bytes) = env.fs.read(GuestPath::new(&path)) {
            let result = load(env, this, &bytes, scale(&path));
            if result == nil {
                failed(env, &path);
            }
            return result;
        }
        failed(env, &path);
    }
    release(env, this);
    nil
}

pub(super) fn named(env: &mut Environment, class: id, name: id) -> id {
    named_in_bundle(env, class, name, nil, nil)
}

pub(super) fn named_in_bundle(env: &mut Environment, class: id, name: id, bundle: id, traits: id) -> id {
    if name == nil {
        return nil;
    }
    let bundle: id = if bundle == nil {msg_class![env;NSBundle mainBundle]} else {bundle};
    let bundle_path:id=msg![env;bundle bundlePath];
    let bundle_path=ns_string::to_rust_string(env,bundle_path).into_owned();
    let name = ns_string::to_rust_string(env, name).into_owned();
    let screen: id = msg_class![env; UIScreen mainScreen];
    let mut preferred: CGFloat = msg![env; screen scale];
    if traits!=nil && env.objc.object_has_method_named(&env.mem,traits,"displayScale") {
        let scale:CGFloat=msg![env;traits displayScale];
        if scale.is_finite() && scale>0.0 {preferred=scale;}
    }
    let key=format!("{bundle_path}\0{name}\0{}",preferred.to_bits());
    if let Some(&image) = State::get(env).cached_images.get(&key) {
        // An autoreleased return remains valid even if a nested lookup evicts
        // the cache in the same autorelease pool.
        let image = retain(env, image);
        return autorelease(env, image);
    }
    for candidate in candidates(&name, preferred.round() as u32) {
        let candidate_ns = ns_string::from_rust_string(env, candidate.clone());
        let path: id = msg![env; bundle pathForResource:candidate_ns ofType:nil];
        release(env, candidate_ns);
        if path == nil {
            continue;
        }
        let image: id = msg![env; class imageWithContentsOfFile:path];
        if image == nil {
            continue;
        }
        if State::get(env).cached_images.len() >= CACHE_SIZE {
            let old = std::mem::take(&mut State::get_mut(env).cached_images);
            for (_, image) in old {
                release(env, image);
            }
        }
        retain(env, image);
        State::get_mut(env).cached_images.insert(key, image);
        return image;
    }
    let image=super::oldnewios_catalog::named(env,class,&bundle_path,&name,preferred);
    if image!=nil {
        if State::get(env).cached_images.len()>=CACHE_SIZE {
            for (_,old) in std::mem::take(&mut State::get_mut(env).cached_images){release(env,old);}
        }
        retain(env,image);State::get_mut(env).cached_images.insert(key,image);return image;
    }
    failed(env, &name);
    nil
}
