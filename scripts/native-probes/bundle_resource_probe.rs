//! Verify production NSBundle lookup through Foundation on native iOS27.
use crate::{Environment, frameworks::foundation::ns_string,
    objc::{id, msg, msg_class, nil, release}};

fn text(env: &mut Environment, value: &'static str) -> id {
    ns_string::get_static_str(env, value)
}

pub fn run(env: &mut Environment) {
    let pool: id = msg_class![env; NSAutoreleasePool new];
    let root = env.fs.home_directory().join("Library/Caches/ci-resources.bundle");
    for directory in ["Data/Textures", "Textures", "Data/fr.lproj/Textures"] {
        env.fs.create_dir_all(root.join(directory)).unwrap();
    }
    env.fs.write(root.join("Data/Textures/marker.bin"), b"secondary").unwrap();
    env.fs.write(root.join("Data/fr.lproj/Textures/local.bin"), b"localized").unwrap();
    let path = ns_string::from_rust_string(env, root.as_str().to_owned());
    let bundle: id = msg_class![env; NSBundle alloc];
    let bundle: id = msg![env; bundle initWithPath:path];
    assert!(bundle != nil);
    let name = text(env, "marker");
    let extension = text(env, "bin");
    let directory = text(env, "Textures");
    let found: id = msg![env; bundle pathForResource:name ofType:extension inDirectory:directory];
    assert!(found != nil);
    assert_eq!(ns_string::to_rust_string(env, found), root.join("Data/Textures/marker.bin").as_str());
    // URL APIs must resolve the same file and preserve its extension.
    let url: id = msg![env; bundle URLForResource:name withExtension:extension subdirectory:directory];
    let url_path: id = msg![env; url path];
    assert_eq!(ns_string::to_rust_string(env, url_path), root.join("Data/Textures/marker.bin").as_str());
    let full_name = text(env, "Textures/marker.bin");
    let found: id = msg![env; bundle pathForResource:full_name ofType:nil];
    assert!(found != nil);
    assert_eq!(ns_string::to_rust_string(env, found), root.join("Data/Textures/marker.bin").as_str());
    let local_name = text(env, "local");
    let language = text(env, "fr");
    let found: id = msg![env; bundle pathForResource:local_name ofType:extension inDirectory:directory forLocalization:language];
    assert!(found != nil);
    assert_eq!(ns_string::to_rust_string(env, found), root.join("Data/fr.lproj/Textures/local.bin").as_str());
    // A normal bundle resource wins over the secondary Data candidate.
    env.fs.write(root.join("Textures/marker.bin"), b"primary").unwrap();
    let found: id = msg![env; bundle pathForResource:name ofType:extension inDirectory:directory];
    assert_eq!(ns_string::to_rust_string(env, found), root.join("Textures/marker.bin").as_str());
    let missing = text(env, "absent");
    let found: id = msg![env; bundle pathForResource:missing ofType:extension inDirectory:directory];
    assert!(found == nil);
    release(env, bundle); release(env, path); release(env, pool);
    eprintln!("[CI-BUNDLE-TEST] native iOS27 root precedence, Data resource paths, extensions, localization, nested names and URL lookup passed");
}
