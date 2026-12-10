/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Shared StoreKitUI resource/script loading. DOM/view/media services are still
//! incomplete: actual failures reach the delegate; no blank "loaded" success.
use crate::frameworks::foundation::ns_string;
use crate::mem::{ConstVoidPtr, MutPtr};
use crate::objc::{
    id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject, NSZonePtr,
};
use crate::{fs::GuestPath, Environment};
use std::ffi::{c_char, c_void, CStr, CString};

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_script_context_create() -> *mut c_void;
    fn oldnewios_script_context_destroy(context: *mut c_void);
    fn oldnewios_script_context_evaluate(
        context: *mut c_void,
        bytes: *const u8,
        length: u32,
        url: *const c_char,
        launch: i32,
    ) -> *mut c_char;
    fn oldnewios_script_context_error_free(error: *mut c_char);
}
struct Script(*mut c_void);
impl Script {
    fn new() -> Result<Self, String> {
        #[cfg(target_os = "ios")]
        {
            let p = unsafe { oldnewios_script_context_create() };
            if p.is_null() {
                Err("Native script context could not be created".into())
            } else {
                Ok(Self(p))
            }
        }
        #[cfg(not(target_os = "ios"))]
        {
            Err("Script execution requires the native iOS host".into())
        }
    }
    fn evaluate(&self, bytes: &[u8], url: &str, launch: bool) -> Result<(), String> {
        #[cfg(target_os = "ios")]
        {
            let url = CString::new(url).map_err(|e| e.to_string())?;
            let error = unsafe {
                oldnewios_script_context_evaluate(
                    self.0,
                    bytes.as_ptr(),
                    bytes.len().try_into().map_err(|_| "Script is too large")?,
                    url.as_ptr(),
                    launch as i32,
                )
            };
            if error.is_null() {
                return Ok(());
            }
            let message = unsafe { CStr::from_ptr(error).to_string_lossy().into_owned() };
            unsafe { oldnewios_script_context_error_free(error) };
            Err(message)
        }
        #[cfg(not(target_os = "ios"))]
        {
            let _ = (bytes, url, launch);
            Err("Script execution requires the native iOS host".into())
        }
    }
}
impl Drop for Script {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        unsafe {
            oldnewios_script_context_destroy(self.0)
        }
    }
}
#[derive(Default)]
struct Controller {
    delegate: id,
    options: id,
    context_class: id,
    script: Option<Script>,
    blocks: Vec<ConstVoidPtr>,
}
impl HostObject for Controller {}

fn fail(env: &mut Environment, this: id, message: String) {
    log!("[APPLICATION-SCRIPT] load failed: {}", message);
    let description = ns_string::from_rust_string(env, message);
    let key = ns_string::get_static_str(env, "NSLocalizedDescription");
    let info: id = msg_class![env;NSDictionary dictionaryWithObject:description forKey:key];
    let domain = ns_string::get_static_str(env, "ITMLKitErrorDomain");
    let error: id = msg_class![env;NSError errorWithDomain:domain code:1i32 userInfo:info];
    let delegate = env.objc.borrow::<Controller>(this).delegate;
    let selector = env
        .objc
        .register_host_selector("application:didFailToLoadWithError:".into(), &mut env.mem);
    let responds: bool = msg![env;delegate respondsToSelector:selector];
    if responds {
        () = msg![env;delegate application:this didFailToLoadWithError:error];
    }
    release(env, description);
}
fn load(env: &mut Environment, this: id) -> Result<(), String> {
    let delegate = env.objc.borrow::<Controller>(this).delegate;
    let selector = env
        .objc
        .register_host_selector("bundledUpdatableAssetsManifestURL".into(), &mut env.mem);
    let responds: bool = msg![env;delegate respondsToSelector:selector];
    if !responds {
        return Err("Application delegate has no bundled manifest URL".into());
    }
    let url: id = msg![env;delegate bundledUpdatableAssetsManifestURL];
    if url == nil {
        return Err("Application delegate returned no bundled manifest URL".into());
    }
    let path: id = msg![env;url path];
    let path = ns_string::to_rust_string(env, path).into_owned();
    let data: id = {
        let path = ns_string::from_rust_string(env, path.clone());
        let data: id = msg_class![env;NSData dataWithContentsOfFile:path];
        release(env, path);
        data
    };
    if data == nil {
        return Err(format!(
            "Bundled manifest not found: {path}; attach its resource pack in application settings"
        ));
    }
    let manifest: id = msg_class![env;NSJSONSerialization JSONObjectWithData:data options:0u32 error:(MutPtr::<id>::null())];
    let dictionary = env.objc.get_known_class("NSDictionary", &mut env.mem);
    let valid: bool = msg![env;manifest isKindOfClass:dictionary];
    if !valid {
        return Err("Bundled manifest is not a JSON object".into());
    }
    let key = ns_string::get_static_str(env, "main");
    let main: id = msg![env;manifest objectForKey:key];
    let string = env.objc.get_known_class("NSString", &mut env.mem);
    let valid: bool = msg![env;main isKindOfClass:string];
    if !valid {
        return Err("Bundled manifest has no main script".into());
    }
    let main = ns_string::to_rust_string(env, main).into_owned();
    if main.starts_with('/')
        || main.split('/').any(|p| p == "..")
        || main.contains(['\\', '\0', ':'])
    {
        return Err("Invalid bundled main script path".into());
    }
    let root = GuestPath::new(&path)
        .parent()
        .ok_or("Manifest has no resource directory")?;
    let main = root.join(main);
    let bytes = env
        .fs
        .read(&main)
        .map_err(|_| format!("Bundled main script missing: {}", main.as_str()))?;
    log!("[APPLICATION-SCRIPT] loaded manifest {}; executing {} ({} bytes) through native JavaScriptCore",path,main.as_str(),bytes.len());
    let script = Script::new()?;
    let result = script.evaluate(&bytes, &format!("file://{}", main.as_str()), true);
    env.objc.borrow_mut::<Controller>(this).script = Some(script);
    result?;
    // Successful JavaScript evaluation alone does not establish a rendered app.
    Err("Application script executed; shared document/view bindings are not implemented yet".into())
}
pub(super) const STORE_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation SKUIApplicationController:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Controller>::default(),&mut env.mem)}
    - (id)initWithClientContextClass:(id)class options:(id)options {
        let copied:id=msg![env;options copy];
        let old=std::mem::replace(&mut env.objc.borrow_mut::<Controller>(this).options,copied);release(env,old);
        env.objc.borrow_mut::<Controller>(this).context_class=class;this
    }
    - (id)initWithClientContextClass:(id)class {
        let options:id=msg_class![env;SKUIApplicationControllerOptions new];
        let value:id=msg![env;this initWithClientContextClass:class options:options];release(env,options);value
    }
    - (id)options {env.objc.borrow::<Controller>(this).options}
    - (id)delegate {env.objc.borrow::<Controller>(this).delegate}
    - (())setDelegate:(id)value {env.objc.borrow_mut::<Controller>(this).delegate=value;}
    - (())evaluateBlockWhenLoaded:(ConstVoidPtr)block {
        let block=crate::libc::blocks::copy(env,block);
        env.objc.borrow_mut::<Controller>(this).blocks.push(block);
    }
    - (())loadApplicationWithOptions:(id)_options {if let Err(error)=load(env,this){fail(env,this,error);}}
    - (())dealloc {
        let options=env.objc.borrow::<Controller>(this).options;
        let blocks=std::mem::take(&mut env.objc.borrow_mut::<Controller>(this).blocks);
        for block in blocks{crate::libc::blocks::release_block(env,block);}
        release(env,options);env.objc.dealloc_object(this,&mut env.mem);
    }
    @end
};
pub(super) const FUSE_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation MusicApplicationController:SKUIApplicationController
    - (())loadApplicationWithOptions:(id)options {()=crate::objc::msg_super![env;this loadApplicationWithOptions:options];}
    @end
};
