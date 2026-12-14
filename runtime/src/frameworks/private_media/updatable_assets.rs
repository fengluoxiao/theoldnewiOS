/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Original JSON asset manifests and script bytes; completion reports real I/O.
use crate::frameworks::foundation::{native_http, ns_data, ns_string};
use crate::{
    abi::{CallFromHost, GuestFunction},
    mem::{ConstVoidPtr, MutPtr},
    objc::{
        autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports,
        HostObject, NSZonePtr,
    },
    Environment,
};
use digest::Digest;
use md5::Md5;
use std::collections::HashMap;
#[derive(Default)]
struct Values {
    fields: HashMap<&'static str, id>,
}
impl HostObject for Values {}
#[derive(Default)]
struct Controller {
    bundled: id,
    remote: id,
    current: id,
    cached: id,
    queue: id,
}
impl HostObject for Controller {}
#[derive(Default)]
struct Job {
    owner: id,
    block: ConstVoidPtr,
    clear: bool,
}
impl HostObject for Job {}
fn get(env: &Environment, this: id, key: &'static str) -> id {
    env.objc
        .borrow::<Values>(this)
        .fields
        .get(key)
        .copied()
        .unwrap_or(nil)
}
fn set(env: &mut Environment, this: id, key: &'static str, value: id) {
    retain(env, value);
    let old = env
        .objc
        .borrow_mut::<Values>(this)
        .fields
        .insert(key, value);
    release(env, old.unwrap_or(nil));
}
fn dispose(env: &mut Environment, this: id) {
    let fields = std::mem::take(&mut env.objc.borrow_mut::<Values>(this).fields);
    for value in fields.into_values() {
        release(env, value);
    }
    env.objc.dealloc_object(this, &mut env.mem);
}
fn text(env: &mut Environment, value: id) -> String {
    let class: id = msg_class![env;NSString class];
    let string: bool = msg![env;value isKindOfClass:class];
    if !string {
        String::new()
    } else {
        ns_string::to_rust_string(env, value).into_owned()
    }
}
fn field(env: &mut Environment, object: id, key: &'static str) -> id {
    let key = ns_string::get_static_str(env, key);
    msg![env;object objectForKey:key]
}
fn error(env: &mut Environment, message: &str) -> id {
    native_http::error(env, -1017, message)
}
fn read(env: &mut Environment, url: id) -> Result<id, id> {
    if url == nil {
        return Err(native_http::error(
            env,
            -1000,
            "No asset manifest URL was provided.",
        ));
    }
    let file: bool = msg![env;url isFileURL];
    if file {
        let data: id = msg_class![env;NSData dataWithContentsOfURL:url];
        return if data == nil {
            Err(native_http::error(
                env,
                -1100,
                "The original bundled asset was not found.",
            ))
        } else {
            Ok(data)
        };
    }
    let request: id = msg_class![env;NSMutableURLRequest requestWithURL:url];
    () = msg![env;request setTimeoutInterval:20.0f64];
    let key = ns_string::get_static_str(env, "User-Agent");
    let agent = super::online_media::user_agent(env, None, None);
    () = msg![env;request setValue:agent forHTTPHeaderField:key];
    let (response, data, failure) = native_http::perform(env, request, nil);
    if failure != nil {
        return Err(failure);
    }
    let status: i32 = msg![env;response statusCode];
    if !(200..300).contains(&status) {
        return Err(error(env, &format!("Asset server returned HTTP {status}.")));
    }
    if data == nil {
        Err(error(env, "Asset server returned no data."))
    } else {
        Ok(data)
    }
}
fn relative(env: &mut Environment, base: id, name: &str) -> id {
    let name = ns_string::from_rust_string(env, name.to_owned());
    let result: id = msg_class![env;NSURL URLWithString:name relativeToURL:base];
    release(env, name);
    result
}
fn valid_name(name: &str) -> bool {
    !name.is_empty()
        && !name.starts_with('/')
        && !name.contains('\\')
        && !name.split('/').any(|part| part == ".." || part == ".")
}
fn matches(env: &mut Environment, data: id, expected: id) -> bool {
    if expected == nil {
        return true;
    }
    let expected_text = text(env, expected);
    matches_bytes(ns_data::to_rust_slice(env, data), &expected_text)
}
fn matches_bytes(bytes: &[u8], expected: &str) -> bool {
    if expected.len() != 32 || !expected.bytes().all(|c| c.is_ascii_hexdigit()) {
        return false;
    }
    format!("{:x}", Md5::digest(bytes)).eq_ignore_ascii_case(expected)
}
fn dependencies(env: &mut Environment, raw: id) -> Result<id, id> {
    let value = field(env, raw, "dependencies");
    if value != nil {
        let class: id = msg_class![env;NSDictionary class];
        let dictionary: bool = msg![env;value isKindOfClass:class];
        if !dictionary {
            return Err(error(env, "Asset dependencies are not a dictionary."));
        }
    }
    Ok(value)
}
fn parse(env: &mut Environment, data: id, url: id, server: id) -> Result<id, id> {
    let raw: id = msg_class![env;NSJSONSerialization JSONObjectWithData:data options:0u32 error:(MutPtr::<id>::null())];
    let class: id = msg_class![env;NSDictionary class];
    let dictionary: bool = msg![env;raw isKindOfClass:class];
    if !dictionary {
        return Err(error(env, "Asset manifest is not a JSON dictionary."));
    }
    let dependencies = dependencies(env, raw)?;
    let main = field(env, raw, "main");
    let main_name = text(env, main);
    if !valid_name(&main_name) {
        return Err(error(env, "Asset manifest has an invalid bootstrap path."));
    }
    let main_url = relative(env, url, &main_name);
    let main_data = read(env, main_url)?;
    let hash = field(env, raw, "mainAssetMD5");
    if !matches(env, main_data, hash) {
        return Err(error(
            env,
            "Original bootstrap script MD5 does not match its manifest.",
        ));
    }
    let manifest: id = msg_class![env;SSUpdatableAssetManifest new];
    set(env, manifest, "raw", raw);
    set(env, manifest, "cache", url);
    set(env, manifest, "server", server);
    let assets: id = msg_class![env;NSMutableArray new];
    let keys: id = msg![env;dependencies allKeys];
    let count: u32 = msg![env;keys count];
    let version = field(env, raw, "version");
    for index in 0..=count {
        let name = if index == count {
            main
        } else {
            msg![env;keys objectAtIndex:index]
        };
        let name_text = text(env, name);
        if !valid_name(&name_text) {
            release(env, assets);
            release(env, manifest);
            return Err(error(
                env,
                "Asset manifest contains an invalid resource path.",
            ));
        }
        let asset: id = msg_class![env;SSUpdatableAsset new];
        // The resource URL retains its full manifest path. The public asset
        // name is the final component, as in StoreServices' manifest index.
        let asset_name: id = msg![env;name lastPathComponent];
        set(env, asset, "name", asset_name);
        set(env, asset, "version", version);
        let hash = if index == count {
            hash
        } else {
            msg![env;dependencies objectForKey:name]
        };
        set(env, asset, "md5", hash);
        let target = relative(env, url, &name_text);
        set(env, asset, "cache", target);
        let source = relative(env, server, &name_text);
        set(env, asset, "server", source);
        if index == count {
            set(env, manifest, "bootstrap", asset);
        }
        () = msg![env;assets addObject:asset];
        release(env, asset);
    }
    set(env, manifest, "assets", assets);
    release(env, assets);
    let length: u32 = msg![env;main_data length];
    log!(
        "[UPDATABLE-ASSETS] parsed actual manifest, bootstrap bytes={}, resources={}",
        length,
        count + 1
    );
    Ok(autorelease(env, manifest))
}
fn bundled(env: &mut Environment, this: id) -> id {
    let h = env.objc.borrow::<Controller>(this);
    let (url, current) = (h.bundled, h.current);
    if current != nil {
        return current;
    }
    let result = read(env, url).and_then(|data| parse(env, data, url, url));
    match result {
        Ok(value) => {
            retain(env, value);
            env.objc.borrow_mut::<Controller>(this).current = value;
            value
        }
        Err(failure) => {
            log!(
                "[UPDATABLE-ASSETS] bundled manifest unavailable: {:?}",
                failure
            );
            nil
        }
    }
}
fn cache_root(env: &mut Environment, url: id) -> Option<crate::fs::GuestPathBuf> {
    if url == nil {
        return None;
    }
    let absolute: id = msg![env;url absoluteString];
    let namespace = format!("{:x}", Md5::digest(text(env, absolute).as_bytes()));
    Some(
        env.fs
            .home_directory()
            .join(format!("Library/Caches/OldNewiOSAssets/{namespace}")),
    )
}
fn cached(env: &mut Environment, this: id) -> id {
    let h = env.objc.borrow::<Controller>(this);
    let (remote, existing) = (h.remote, h.cached);
    if existing != nil {
        return existing;
    }
    let Some(root) = cache_root(env, remote) else {
        return nil;
    };
    let Ok(bytes) = env.fs.read(root.join("current")) else {
        return nil;
    };
    let Ok(generation) = String::from_utf8(bytes) else {
        return nil;
    };
    if generation.len() != 32 || !generation.bytes().all(|c| c.is_ascii_hexdigit()) {
        return nil;
    }
    let path = root.join(generation).join("manifest.json");
    let path = ns_string::from_rust_string(env, path.as_str().to_owned());
    let url: id = msg_class![env;NSURL fileURLWithPath:path];
    release(env, path);
    match read(env, url).and_then(|data| parse(env, data, url, remote)) {
        Ok(value) => {
            retain(env, value);
            env.objc.borrow_mut::<Controller>(this).cached = value;
            value
        }
        Err(_) => nil,
    }
}
fn clear(env: &mut Environment, this: id) -> Result<(), id> {
    let remote = env.objc.borrow::<Controller>(this).remote;
    if let Some(root) = cache_root(env, remote) {
        if env.fs.exists(&root) {
            let path = ns_string::from_rust_string(env, root.as_str().to_owned());
            let manager: id = msg_class![env;NSFileManager defaultManager];
            let out = env.mem.alloc_and_write(nil);
            let removed: bool = msg![env;manager removeItemAtPath:path error:out];
            let failure: id = env.mem.read(out);
            env.mem.free(out.cast());
            release(env, path);
            if !removed {
                return Err(if failure == nil {
                    error(env, "Could not clear the owned asset cache.")
                } else {
                    failure
                });
            }
        }
    }
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Controller>(this).cached, nil);
    release(env, old);
    Ok(())
}
fn refresh(env: &mut Environment, this: id) -> Result<(), id> {
    let url = env.objc.borrow::<Controller>(this).remote;
    let data = read(env, url)?;
    let raw: id = msg_class![env;NSJSONSerialization JSONObjectWithData:data options:0u32 error:(MutPtr::<id>::null())];
    let class: id = msg_class![env;NSDictionary class];
    let dictionary: bool = msg![env;raw isKindOfClass:class];
    if !dictionary {
        return Err(error(env, "Updated manifest is not a JSON dictionary."));
    }
    let absolute: id = msg![env;url absoluteString];
    let namespace =
        cache_root(env, url).ok_or_else(|| error(env, "No remote asset cache namespace."))?;
    let generation = format!("{:x}", Md5::digest(ns_data::to_rust_slice(env, data)));
    let root = namespace.join(&generation);
    let main = field(env, raw, "main");
    let dependencies = dependencies(env, raw)?;
    let keys: id = msg![env;dependencies allKeys];
    let count: u32 = msg![env;keys count];
    let mut reused = 0;
    for index in 0..=count {
        let name = if index == count {
            main
        } else {
            msg![env;keys objectAtIndex:index]
        };
        let name_text = text(env, name);
        if !valid_name(&name_text) {
            return Err(error(
                env,
                "Updated resource path leaves its asset directory.",
            ));
        }
        let hash = if index == count {
            field(env, raw, "mainAssetMD5")
        } else {
            msg![env;dependencies objectForKey:name]
        };
        // A refresh still fetches the manifest. Reuse only bytes in this
        // exact generation that the newly fetched manifest checksums.
        let destination = root.join(&name_text);
        if hash != nil {
            let digest = text(env, hash);
            if env
                .fs
                .read(&destination)
                .is_ok_and(|bytes| matches_bytes(&bytes, &digest))
            {
                reused += 1;
                continue;
            }
        }
        let source = relative(env, url, &name_text);
        let bytes = read(env, source)?;
        if !matches(env, bytes, hash) {
            return Err(error(
                env,
                "Downloaded asset MD5 does not match its manifest.",
            ));
        }
        let bytes = ns_data::to_rust_slice(env, bytes).to_vec();
        if env
            .fs
            .create_dir_all(destination.parent().unwrap())
            .is_err()
            || env.fs.write(&destination, &bytes).is_err()
        {
            return Err(error(env, "Could not cache downloaded asset bytes."));
        }
    }
    let manifest_path = root.join("manifest.json");
    let bytes = ns_data::to_rust_slice(env, data).to_vec();
    if env.fs.write(&manifest_path, &bytes).is_err() {
        return Err(error(env, "Could not cache the updated manifest."));
    }
    let path = ns_string::from_rust_string(env, manifest_path.as_str().to_owned());
    let file: id = msg_class![env;NSURL fileURLWithPath:path];
    release(env, path);
    let value = parse(env, data, file, url)?;
    let temporary = namespace.join(format!("current-{generation}.tmp"));
    let index = namespace.join("current");
    if env.fs.write(&temporary, generation.as_bytes()).is_err()
        || env.fs.rename(&temporary, &index).is_err()
    {
        return Err(error(
            env,
            "Could not publish the downloaded asset cache index.",
        ));
    }
    retain(env, value);
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Controller>(this).cached, value);
    release(env, old);
    log!(
        "[UPDATABLE-ASSETS] cached {} real assets ({} verified locally) from {}",
        count + 1,
        reused,
        text(env, absolute)
    );
    Ok(())
}
fn schedule(env: &mut Environment, this: id, block: ConstVoidPtr, clear: bool) {
    let block = if block.is_null() {
        block
    } else {
        crate::libc::blocks::copy(env, block)
    };
    retain(env, this);
    let job: id = msg_class![env;_OldNewiOSAssetJob new];
    *env.objc.borrow_mut::<Job>(job) = Job {
        owner: this,
        block,
        clear,
    };
    let queue = env.objc.borrow::<Controller>(this).queue;
    let selector = env
        .objc
        .register_host_selector("execute:".into(), &mut env.mem);
    let operation: id = msg_class![env;NSInvocationOperation alloc];
    let operation: id = msg![env;operation initWithTarget:job selector:selector object:nil];
    () = msg![env;queue addOperation:operation];
    release(env, operation);
    release(env, job);
}
pub(super) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation SSUpdatableAsset:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Values>::default(),&mut env.mem)}
- (id)name {get(env,this,"name")}
- (id)version {get(env,this,"version")}
- (id)md5 {get(env,this,"md5")}
- (id)cacheURL {get(env,this,"cache")}
- (id)serverURL {get(env,this,"server")}
- (())dealloc {dispose(env,this);}
@end
@implementation SSUpdatableAssetManifest:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Values>::default(),&mut env.mem)}
- (id)name {let raw=get(env,this,"raw");field(env,raw,"name")}
- (id)version {let raw=get(env,this,"raw");field(env,raw,"version")}
- (id)extraInfo {let raw=get(env,this,"raw");field(env,raw,"extraInfo")}
- (id)cacheURL {get(env,this,"cache")}
- (id)serverURL {get(env,this,"server")}
- (id)bootstrapAsset {get(env,this,"bootstrap")}
- (id)assets {get(env,this,"assets")}
- (id)assetWithName:(id)name {
    let assets=get(env,this,"assets");let count:u32=msg![env;assets count];
    // The original method tries the supplied name, then lastPathComponent.
    // This also accepts a dependency's full path without flattening cache URLs.
    let component:id=msg![env;name lastPathComponent];
    for candidate in [name,component] {for index in 0..count {
        let asset:id=msg![env;assets objectAtIndex:index];let stored=get(env,asset,"name");
        let same:bool=msg![env;stored isEqualToString:candidate];if same{return asset;}
    }}nil
}
- (())dealloc {dispose(env,this);}
@end
@implementation SSUpdatableAssetController:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Controller>::default(),&mut env.mem)}
- (id)initWithBundledManifestURL:(id)url {msg![env;this initWithBundledManifestURL:url clientIdentifier:nil]}
- (id)initWithBundledManifestURL:(id)url clientIdentifier:(id)_client {
    retain(env,url);let queue:id=msg_class![env;NSOperationQueue new];()=msg![env;queue setMaxConcurrentOperationCount:1i32];
    let h=env.objc.borrow_mut::<Controller>(this);let(a,b)=(h.bundled,h.queue);h.bundled=url;h.queue=queue;release(env,a);release(env,b);this
}
- (id)bundledManifestURL {env.objc.borrow::<Controller>(this).bundled}
- (id)manifestURL {env.objc.borrow::<Controller>(this).remote}
- (())setManifestURL:(id)value {retain(env,value);let h=env.objc.borrow_mut::<Controller>(this);let(a,b)=(std::mem::replace(&mut h.remote,value),std::mem::replace(&mut h.cached,nil));release(env,a);release(env,b);}
- (id)currentManifest {let value=cached(env,this);if value!=nil{value}else{bundled(env,this)}}
- (id)newestCachedManifest {cached(env,this)}
- (())refreshCachedManifest:(ConstVoidPtr)block {schedule(env,this,block,false);}
- (())clearCache:(ConstVoidPtr)block {schedule(env,this,block,true);}
- (())dealloc {let h=env.objc.borrow::<Controller>(this);let(a,b,c,d,e)=(h.bundled,h.remote,h.current,h.cached,h.queue);release(env,a);release(env,b);release(env,c);release(env,d);release(env,e);env.objc.dealloc_object(this,&mut env.mem);}
@end
@implementation _OldNewiOSAssetJob:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Job>::default(),&mut env.mem)}
- (())execute:(id)_argument {
    let h=env.objc.borrow::<Job>(this);let(owner,block,clear)=(h.owner,h.block,h.clear);
    let failure=if clear {self::clear(env,owner).err().unwrap_or(nil)}else{refresh(env,owner).err().unwrap_or(nil)};
    if !block.is_null(){let invoke:u32=env.mem.read(block.cast::<u32>()+3);if invoke!=0 {let _:()=GuestFunction::from_addr_with_thumb_bit(invoke).call_from_host(env,(block,failure));}}
}
- (())dealloc {let h=env.objc.borrow::<Job>(this);let(owner,block)=(h.owner,h.block);if !block.is_null(){crate::libc::blocks::release_block(env,block);}release(env,owner);env.objc.dealloc_object(this,&mut env.mem);}
@end
};
