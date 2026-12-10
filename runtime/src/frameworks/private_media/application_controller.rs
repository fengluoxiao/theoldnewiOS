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
mod document_view;
#[derive(Default)]
pub(crate) struct State {
    controllers: Vec<id>,
}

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
    fn oldnewios_script_context_configure(context: *mut c_void, bytes: *const u8, length: u32);
    fn oldnewios_script_context_document_copy(
        context: *mut c_void,
        length: *mut u32,
    ) -> *mut c_void;
    fn oldnewios_script_context_document_event(
        context: *mut c_void,
        node: u32,
        event: *const c_char,
        text: *const u8,
        length: u32,
    );
    fn oldnewios_script_context_bytes_free(bytes: *mut c_void);
    fn oldnewios_script_context_viewport(context: *mut c_void, width: f64, height: f64);
}
struct Script(
    *mut c_void,
    std::cell::RefCell<Option<std::rc::Rc<plist::Value>>>,
    std::cell::Cell<(u32, u32)>,
);
impl Script {
    fn new(env: &mut Environment) -> Result<Self, String> {
        #[cfg(target_os = "ios")]
        {
            // JavaScriptCore validates pthread stack bounds. Guest coroutines
            // have different stacks; every JS entry must use the native parent.
            let p = env.on_parent_stack_in_coroutine(|_, _| unsafe {
                oldnewios_script_context_create() as usize
            }) as *mut c_void;
            if p.is_null() {
                Err("Native script context could not be created".into())
            } else {
                let script = Self(p, Default::default(), Default::default());
                script.evaluate(
                    env,
                    include_bytes!("dom/xmldom.js"),
                    "oldnewios://standards-xml-dom",
                    false,
                )?;
                script.evaluate(
                    env,
                    include_bytes!("document_runtime.js"),
                    "oldnewios://document-runtime",
                    false,
                )?;
                Ok(script)
            }
        }
        #[cfg(not(target_os = "ios"))]
        {
            Err("Script execution requires the native iOS host".into())
        }
    }
    fn configure(&self, env: &mut Environment, value: &plist::Value) -> Result<(), String> {
        let mut bytes = Vec::new();
        value
            .to_writer_binary(&mut bytes)
            .map_err(|e| e.to_string())?;
        #[cfg(target_os = "ios")]
        {
            let handle = self.0 as usize;
            let length = bytes
                .len()
                .try_into()
                .map_err(|_| "Script configuration is too large")?;
            env.on_parent_stack_in_coroutine(move |_, _| unsafe {
                oldnewios_script_context_configure(handle as *mut c_void, bytes.as_ptr(), length);
            });
        }
        Ok(())
    }
    fn document(&self, env: &mut Environment) -> Option<std::rc::Rc<plist::Value>> {
        #[cfg(target_os = "ios")]
        unsafe {
            let handle = self.0 as usize;
            let (bytes, length) = env.on_parent_stack_in_coroutine(move |_, _| {
                let mut length = 0;
                let bytes =
                    oldnewios_script_context_document_copy(handle as *mut c_void, &mut length);
                (bytes as usize, length)
            });
            let bytes = bytes as *mut c_void;
            if bytes.is_null() {
                return self.1.borrow().clone();
            }
            let value = plist::Value::from_reader(std::io::Cursor::new(
                std::slice::from_raw_parts(bytes.cast::<u8>(), length as usize),
            ))
            .ok();
            oldnewios_script_context_bytes_free(bytes);
            if let Some(value) = value {
                let error = value
                    .as_dictionary()
                    .is_some_and(|v| v.contains_key("error"));
                let value = std::rc::Rc::new(value);
                if !error {
                    *self.1.borrow_mut() = Some(value.clone());
                }
                Some(value)
            } else {
                self.1.borrow().clone()
            }
        }
        #[cfg(not(target_os = "ios"))]
        None
    }
    fn viewport(&self, env: &mut Environment, width: f32, height: f32) {
        let size = (width.to_bits(), height.to_bits());
        if self.2.replace(size) == size {
            return;
        }
        #[cfg(target_os = "ios")]
        {
            let handle = self.0 as usize;
            env.on_parent_stack_in_coroutine(move |_, _| unsafe {
                oldnewios_script_context_viewport(
                    handle as *mut c_void,
                    width as f64,
                    height as f64,
                );
            });
        }
    }
    fn event(&self, env: &mut Environment, node: u32, event: &str, value: Option<&str>) {
        #[cfg(target_os = "ios")]
        if let Ok(event) = CString::new(event) {
            let handle = self.0 as usize;
            env.on_parent_stack_in_coroutine(move |_, _| unsafe {
                oldnewios_script_context_document_event(
                    handle as *mut c_void,
                    node,
                    event.as_ptr(),
                    value.map_or(std::ptr::null(), |s| s.as_ptr()),
                    value.map_or(0, |s| s.len() as u32),
                );
            });
        }
    }
    fn evaluate(
        &self,
        env: &mut Environment,
        bytes: &[u8],
        url: &str,
        launch: bool,
    ) -> Result<(), String> {
        #[cfg(target_os = "ios")]
        {
            let url = CString::new(url).map_err(|e| e.to_string())?;
            let handle = self.0 as usize;
            let length = bytes.len().try_into().map_err(|_| "Script is too large")?;
            let error = env.on_parent_stack_in_coroutine(move |_, _| unsafe {
                oldnewios_script_context_evaluate(
                    handle as *mut c_void,
                    bytes.as_ptr(),
                    length,
                    url.as_ptr(),
                    launch as i32,
                ) as usize
            }) as *mut c_char;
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
    client_context: id,
    script: Option<std::rc::Rc<Script>>,
    blocks: Vec<ConstVoidPtr>,
    view: document_view::State,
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
fn load(env: &mut Environment, this: id, options: id) -> Result<(), String> {
    document_view::begin_load(env, this);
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
    let script = std::rc::Rc::new(Script::new(env)?);
    crate::frameworks::media_player::native_media::claim(env);
    let manifest_value =
        crate::frameworks::foundation::ns_property_list_serialization::serialize_plist(
            env, manifest,
        );
    let mut configuration = plist::Dictionary::new();
    if options != nil {
        configuration.insert(
            "launchOptions".into(),
            crate::frameworks::foundation::ns_property_list_serialization::serialize_plist(
                env, options,
            ),
        );
    }
    let context: id = msg![env;this clientContext];
    if context != nil {
        let host = env
            .objc
            .borrow_mut::<super::application_context::Context>(context);
        host.root = root.as_str().to_owned();
        host.manifest = Some(manifest_value.clone());
    }
    configuration.insert(
        "networkAccess".into(),
        plist::Value::Boolean(env.options.network_access),
    );
    let version = manifest_value
        .as_dictionary()
        .and_then(|d| d.get("version"))
        .cloned()
        .unwrap_or_else(|| plist::Value::String(String::new()));
    configuration.insert("version".into(), version);
    let mut resources = plist::Dictionary::new();
    let mut files = env.fs.enumerate_recursive(root).unwrap_or_default();
    files.sort_by(|a, b| a.as_str().cmp(b.as_str()));
    for relative in files {
        let full = root.join(relative.as_str());
        if env.fs.is_file(&full) {
            let aliases = &mut env.objc.borrow_mut::<Controller>(this).view.resources;
            aliases.insert(relative.as_str().to_owned(), full.as_str().to_owned());
            if let Some(name) = relative.file_name() {
                if !aliases.contains_key(name) {
                    aliases.insert(name.to_owned(), full.as_str().to_owned());
                }
            }
        }
        if !relative.as_str().ends_with(".json") {
            continue;
        }
        if let Ok(bytes) = env.fs.read(&full) {
            if let Ok(text) = String::from_utf8(bytes) {
                resources.insert(
                    relative.as_str().to_owned(),
                    plist::Value::String(text.clone()),
                );
                if let Some(name) = relative.file_name() {
                    if !resources.contains_key(name) {
                        resources.insert(name.to_owned(), plist::Value::String(text));
                    }
                }
            }
        }
    }
    configuration.insert("resources".into(), plist::Value::Dictionary(resources));
    configuration.insert(
        "storageNamespace".into(),
        plist::Value::String(env.bundle.bundle_identifier().to_owned()),
    );
    configuration.insert(
        "appVersion".into(),
        plist::Value::String(env.bundle.bundle_version().to_owned()),
    );
    let screen: id = msg_class![env;UIScreen mainScreen];
    let bounds: crate::frameworks::core_graphics::CGRect = msg![env;screen bounds];
    let languages: id = msg_class![env;NSLocale preferredLanguages];
    let count: u32 = msg![env;languages count];
    let language = if count > 0 {
        let language: id = msg![env;languages objectAtIndex:0u32];
        ns_string::to_rust_string(env, language).into_owned()
    } else {
        "en".to_owned()
    };
    configuration.insert(
        "settings".into(),
        plist::Value::Dictionary(plist::Dictionary::from_iter([
            ("language".to_owned(), plist::Value::String(language)),
            (
                "Screen".to_owned(),
                plist::Value::Dictionary(plist::Dictionary::from_iter([
                    (
                        "width".to_owned(),
                        plist::Value::Real(bounds.size.width as f64),
                    ),
                    (
                        "height".to_owned(),
                        plist::Value::Real(bounds.size.height as f64),
                    ),
                ])),
            ),
        ])),
    );
    script.configure(env, &plist::Value::Dictionary(configuration))?;
    let result = script.evaluate(env, &bytes, &format!("file://{}", main.as_str()), true);
    let result = result.and_then(|()| {
        if context != nil
            && env
                .objc
                .borrow::<super::application_context::Context>(context)
                .native_media
        {
            script.evaluate(
                env,
                include_bytes!("media_documents.js"),
                "oldnewios://native-media-document-provider",
                false,
            )?;
            script.evaluate(
                env,
                b"__ONInstallMediaLibraryDocuments();",
                "oldnewios://native-media-documents",
                false,
            )?;
        }
        Ok(())
    });
    env.objc.borrow_mut::<Controller>(this).script = Some(script);
    result?;
    if !env
        .framework_state
        .private_media
        .controllers
        .contains(&this)
    {
        env.framework_state.private_media.controllers.push(this);
    }
    document_view::update(env, this);
    Ok(())
}
pub(crate) fn pump(env: &mut Environment) {
    let controllers = env.framework_state.private_media.controllers.clone();
    for controller in controllers {
        if !env
            .framework_state
            .private_media
            .controllers
            .contains(&controller)
        {
            continue;
        }
        retain(env, controller);
        document_view::update(env, controller);
        release(env, controller);
    }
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
    - (id)initWithClientContextClass:(id)class tabBarControllerStyle:(i32)style {
        let options:id=msg_class![env;SKUIMutableApplicationControllerOptions new];()=msg![env;options setTabBarControllerStyle:style];
        let value:id=msg![env;this initWithClientContextClass:class options:options];release(env,options);value
    }
    - (id)options {env.objc.borrow::<Controller>(this).options}
    - (id)clientContext {
        let host=env.objc.borrow::<Controller>(this);if host.client_context!=nil{return host.client_context;}
        let class=host.context_class;if class==nil{return nil;}
        let context:id=msg![env;class new];
        if context!=nil{env.objc.borrow_mut::<super::application_context::Context>(context).controller=this;env.objc.borrow_mut::<Controller>(this).client_context=context;}
        context
    }
    - (id)delegate {env.objc.borrow::<Controller>(this).delegate}
    - (())setDelegate:(id)value {env.objc.borrow_mut::<Controller>(this).delegate=value;}
    - (())evaluateBlockWhenLoaded:(ConstVoidPtr)block {
        let block=crate::libc::blocks::copy(env,block);
        if env.objc.borrow::<Controller>(this).view.loaded {
            crate::libc::blocks::invoke(env,block.cast_mut().cast());crate::libc::blocks::release_block(env,block);return;
        }
        env.objc.borrow_mut::<Controller>(this).blocks.push(block);
    }
    - (())loadApplicationWithOptions:(id)options {if let Err(error)=load(env,this,options){fail(env,this,error);}}
    - (id)scrollingTabBarController {env.objc.borrow::<Controller>(this).view.root_controller}
    - (id)_tabBarController {env.objc.borrow::<Controller>(this).view.root_controller}
    - (id)presentationViewControllerForAppContext:(id)_context {env.objc.borrow::<Controller>(this).view.root_controller}
    - (())documentControl:(id)sender {document_view::control(env,this,sender,"select",false);}
    - (())documentEditing:(id)sender {document_view::control(env,this,sender,"change",true);}
    - (bool)textFieldShouldReturn:(id)sender {document_view::control(env,this,sender,"change",true);document_view::control(env,this,sender,"select",true);let _:bool=msg![env;sender resignFirstResponder];true}
    - (())dealloc {
        env.framework_state.private_media.controllers.retain(|&p|p!=this);
        document_view::close(env,this);
        let options=env.objc.borrow::<Controller>(this).options;
        let context=env.objc.borrow::<Controller>(this).client_context;
        if context!=nil{env.objc.borrow_mut::<super::application_context::Context>(context).controller=nil;release(env,context);}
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
