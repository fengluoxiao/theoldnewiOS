"""Compile small native iOS services without adding a build dependency."""


def apply(root, replace_once):
    replace_once(root / 'build.rs', 'pub fn main() {', '''pub fn main() {
    if std::env::var("CARGO_CFG_TARGET_OS").unwrap() == "ios" {
        let target = std::env::var("TARGET").unwrap();
        let simulator = target.ends_with("-sim");
        let sdk = if simulator { "iphonesimulator" } else { "iphoneos" };
        let triple = if simulator { "arm64-apple-ios27.0-simulator" } else { "arm64-apple-ios27.0" };
        let sdk_path = std::process::Command::new("xcrun").args(["--sdk", sdk, "--show-sdk-path"]).output().unwrap();
        assert!(sdk_path.status.success());
        let sdk_path = String::from_utf8(sdk_path.stdout).unwrap();
        let out = std::path::PathBuf::from(std::env::var("OUT_DIR").unwrap());
        let mut objects = Vec::new();
        for name in ["motion"] {
            let source = format!("native/{name}.m");
            let object = out.join(format!("oldnewios-{name}.o"));
            println!("cargo:rerun-if-changed={source}");
            let status = std::process::Command::new("xcrun")
                .args(["--sdk", sdk, "clang", "-target", triple, "-isysroot", sdk_path.trim(),
                       "-fobjc-arc", "-fblocks", "-O2", "-c", &source, "-o"])
                .arg(&object).status().unwrap();
            assert!(status.success(), "native iOS service compilation failed");
            objects.push(object);
        }
        let archive = out.join("liboldnewios_services.a");
        let status = std::process::Command::new("xcrun").args(["ar", "rcs"]).arg(&archive).args(&objects).status().unwrap();
        assert!(status.success());
        println!("cargo:rustc-link-search=native={}", out.display());
        println!("cargo:rustc-link-lib=static=oldnewios_services");
        for framework in ["Foundation", "CoreMotion"] {
            println!("cargo:rustc-link-lib=framework={framework}");
        }
    }
''')
    replace_once(root / 'src/frameworks/core_motion.rs',
                 'use crate::Environment;', 'use crate::Environment;\npub(crate) mod native;')
