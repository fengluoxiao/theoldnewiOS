/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Decode a guest asset catalog with the host's public UIImage bundle API.
//! Native bundles contain resource data only; no guest executable is loaded.
use super::*;
use std::{
    path::PathBuf,
    sync::atomic::{AtomicU64, Ordering},
};
pub(super) struct Catalog {
    directory: PathBuf,
}
impl Drop for Catalog {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(self.directory.join("Assets.car"));
        let _ = std::fs::remove_file(self.directory.join("Info.plist"));
        let _ = std::fs::remove_dir(&self.directory);
    }
}
impl Catalog {
    fn create(bytes: &[u8]) -> Option<Self> {
        static NEXT: AtomicU64 = AtomicU64::new(1);
        let unique = NEXT.fetch_add(1, Ordering::Relaxed);
        let directory = std::env::temp_dir().join(format!(
            "oldnewios-catalog-{}-{unique}.bundle",
            std::process::id()
        ));
        std::fs::create_dir(&directory).ok()?;
        let catalog = Self { directory };
        let info=format!("<?xml version=\"1.0\"?><plist version=\"1.0\"><dict><key>CFBundleIdentifier</key><string>org.oldnewios.catalog.{}.{unique}</string><key>CFBundlePackageType</key><string>BNDL</string></dict></plist>",std::process::id());
        std::fs::write(catalog.directory.join("Info.plist"), info).ok()?;
        std::fs::write(catalog.directory.join("Assets.car"), bytes).ok()?;
        Some(catalog)
    }
}
pub(super) fn named(
    env: &mut Environment,
    class: id,
    bundle: &str,
    name: &str,
    scale: CGFloat,
) -> id {
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (env, class, bundle, name, scale);
        nil
    }
    #[cfg(target_os = "ios")]
    {
        if !State::get(env).catalogs.contains_key(bundle) {
            let path = format!("{bundle}/Assets.car");
            let catalog = env
                .fs
                .read(GuestPath::new(&path))
                .ok()
                .and_then(|bytes| Catalog::create(&bytes));
            State::get_mut(env)
                .catalogs
                .insert(bundle.to_owned(), catalog);
        }
        let directory = State::get(env)
            .catalogs
            .get(bundle)
            .and_then(Option::as_ref)
            .map(|c| c.directory.clone());
        let Some(directory) = directory else {
            return nil;
        };
        let device: id = msg_class![env;UIDevice currentDevice];
        let idiom: i32 = msg![env;device userInterfaceIdiom];
        let Some((bytes, actual_scale, orientation)) =
            native::image(&directory, name, scale, idiom)
        else {
            return nil;
        };
        let value: id = msg![env;class alloc];
        let value = super::oldnewios_images::load(env, value, &bytes, actual_scale);
        if value != nil {
            env.objc.borrow_mut::<UIImageHostObject>(value).orientation = orientation;
            autorelease(env, value)
        } else {
            nil
        }
    }
}
#[cfg(target_os = "ios")]
mod native {
    use std::{
        ffi::{c_char, c_void},
        path::Path,
    };
    type Ref = *mut c_void;
    #[link(name = "objc")]
    extern "C" {
        fn objc_getClass(n: *const c_char) -> Ref;
        fn sel_registerName(n: *const c_char) -> Ref;
        fn objc_msgSend();
    }
    #[link(name = "CoreFoundation", kind = "framework")]
    extern "C" {
        fn CFStringCreateWithBytes(a: Ref, b: *const u8, n: isize, e: u32, x: u8) -> Ref;
        fn CFDataGetLength(d: Ref) -> isize;
        fn CFDataGetBytePtr(d: Ref) -> *const u8;
        fn CFRelease(d: Ref);
    }
    #[link(name = "UIKit", kind = "framework")]
    extern "C" {
        fn UIImagePNGRepresentation(i: Ref) -> Ref;
    }
    struct Owned(Ref);
    impl Drop for Owned {
        fn drop(&mut self) {
            if !self.0.is_null() {
                unsafe { CFRelease(self.0) }
            }
        }
    }
    unsafe fn string(s: &str) -> Owned {
        Owned(CFStringCreateWithBytes(
            std::ptr::null_mut(),
            s.as_ptr(),
            s.len() as isize,
            0x08000100,
            0,
        ))
    }
    pub(super) fn image(
        path: &Path,
        name: &str,
        scale: f32,
        idiom: i32,
    ) -> Option<(Vec<u8>, f32, i32)> {
        unsafe {
            let object: unsafe extern "C" fn(Ref, Ref) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let one: unsafe extern "C" fn(Ref, Ref, Ref) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let float: unsafe extern "C" fn(Ref, Ref, f64) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let integer: unsafe extern "C" fn(Ref, Ref, isize) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let array: unsafe extern "C" fn(Ref, Ref, *const Ref, usize) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let image: unsafe extern "C" fn(Ref, Ref, Ref, Ref, Ref) -> Ref =
                std::mem::transmute(objc_msgSend as *const ());
            let number: unsafe extern "C" fn(Ref, Ref) -> f64 =
                std::mem::transmute(objc_msgSend as *const ());
            let integer_value: unsafe extern "C" fn(Ref, Ref) -> isize =
                std::mem::transmute(objc_msgSend as *const ());
            let pool = Owned(object(
                objc_getClass(c"NSAutoreleasePool".as_ptr()),
                sel_registerName(c"new".as_ptr()),
            ));
            let path = string(path.to_str()?);
            let name = string(name);
            if path.0.is_null() || name.0.is_null() {
                return None;
            }
            let bundle = one(
                objc_getClass(c"NSBundle".as_ptr()),
                sel_registerName(c"bundleWithPath:".as_ptr()),
                path.0,
            );
            if bundle.is_null() {
                return None;
            }
            let traits_class = objc_getClass(c"UITraitCollection".as_ptr());
            let traits = [
                float(
                    traits_class,
                    sel_registerName(c"traitCollectionWithDisplayScale:".as_ptr()),
                    scale as f64,
                ),
                integer(
                    traits_class,
                    sel_registerName(c"traitCollectionWithUserInterfaceIdiom:".as_ptr()),
                    idiom as isize,
                ),
                integer(
                    traits_class,
                    sel_registerName(c"traitCollectionWithUserInterfaceStyle:".as_ptr()),
                    1,
                ),
            ];
            let values = array(
                objc_getClass(c"NSArray".as_ptr()),
                sel_registerName(c"arrayWithObjects:count:".as_ptr()),
                traits.as_ptr(),
                traits.len(),
            );
            let traits = one(
                traits_class,
                sel_registerName(c"traitCollectionWithTraitsFromCollections:".as_ptr()),
                values,
            );
            let value = image(
                objc_getClass(c"UIImage".as_ptr()),
                sel_registerName(c"imageNamed:inBundle:compatibleWithTraitCollection:".as_ptr()),
                name.0,
                bundle,
                traits,
            );
            if value.is_null() {
                return None;
            }
            let scale = number(value, sel_registerName(c"scale".as_ptr())) as f32;
            let orientation =
                integer_value(value, sel_registerName(c"imageOrientation".as_ptr())) as i32;
            let data = UIImagePNGRepresentation(value);
            if data.is_null() {
                return None;
            }
            let length = usize::try_from(CFDataGetLength(data)).ok()?;
            if length == 0 {
                return None;
            }
            let bytes = std::slice::from_raw_parts(CFDataGetBytePtr(data), length).to_vec();
            drop(pool);
            Some((bytes, scale, orientation))
        }
    }
}
