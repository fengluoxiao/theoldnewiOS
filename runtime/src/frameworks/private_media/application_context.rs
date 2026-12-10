/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Resource-backed client context; never a dummy account or cloud service.
use crate::frameworks::foundation::{ns_property_list_serialization as property_list, ns_string};
use crate::mem::MutPtr;
use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, release, ClassExports, HostObject,
    NSZonePtr,
};
use crate::Environment;
#[derive(Default)]
pub(super) struct Context {
    pub(super) controller: id,
    pub(super) manifest: Option<plist::Value>,
    pub(super) root: String,
    pub(super) native_media: bool,
}
impl HostObject for Context {}
fn configuration(env: &mut Environment, this: id, key: id) -> id {
    if key == nil {
        return nil;
    }
    let key = ns_string::to_rust_string(env, key).into_owned();
    let value = env
        .objc
        .borrow::<Context>(this)
        .manifest
        .as_ref()
        .and_then(plist::Value::as_dictionary)
        .and_then(|m| m.get(&key))
        .cloned();
    value
        .map(|v| {
            let value = property_list::deserialize_plist(env, &v, 0);
            autorelease(env, value)
        })
        .unwrap_or(nil)
}
fn json(env: &mut Environment, this: id, key: id) -> id {
    let reference = configuration(env, this, key);
    if reference == nil {
        return nil;
    }
    let string = env.objc.get_known_class("NSString", &mut env.mem);
    let is_string: bool = msg![env;reference isKindOfClass:string];
    if !is_string {
        return reference;
    }
    let relative = ns_string::to_rust_string(env, reference).into_owned();
    if relative.starts_with('/')
        || relative.split('/').any(|p| p == "..")
        || relative.contains(['\\', '\0', ':'])
    {
        return nil;
    }
    let root = env.objc.borrow::<Context>(this).root.clone();
    let path = crate::fs::GuestPath::new(&root).join(relative);
    let path = ns_string::from_rust_string(env, path.as_str().to_owned());
    let data: id = msg_class![env;NSData dataWithContentsOfFile:path];
    release(env, path);
    if data == nil {
        return nil;
    }
    msg_class![env;NSJSONSerialization JSONObjectWithData:data options:0u32 error:(MutPtr::<id>::null())]
}
pub(super) const STORE_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation SKUIClientContext:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Context>::default(),&mut env.mem)}
    - (id)_applicationController{env.objc.borrow::<Context>(this).controller}
    - (())_setApplicationController:(id)controller{env.objc.borrow_mut::<Context>(this).controller=controller;}
    - (id)valueForConfigurationKey:(id)key{configuration(env,this,key)}
    @end
};
pub(super) const FUSE_CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation MusicClientContext:SKUIClientContext
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::new(Context{native_media:true,..Default::default()}),&mut env.mem)}
    - (id)JSONObjectForUpdatableAssetWithManifestExtraInfoKey:(id)key{json(env,this,key)}
    @end
};
