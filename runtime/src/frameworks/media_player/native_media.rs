/* This Source Code Form is subject to the Mozilla Public License, v. 2.0. */
//! Public MediaPlayer contracts backed by the actual host library and player.
use crate::abi::{CallFromHost, GuestFunction};
use crate::frameworks::core_graphics::{cg_image, CGPoint, CGRect, CGSize};
use crate::frameworks::foundation::{
    ns_array, ns_property_list_serialization as property_list, ns_string, NSRange,
};
use crate::mem::{ConstVoidPtr, MutPtr};
use crate::objc::{
    autorelease, id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject,
    NSZonePtr,
};
use crate::Environment;
use plist::{Dictionary, Value};
use std::collections::{HashMap, VecDeque};
use std::ffi::{c_void, CString};

#[cfg(target_os = "ios")]
extern "C" {
    fn oldnewios_media_authorization() -> i32;
    fn oldnewios_media_query_copy(
        kind: i32,
        grouping: i32,
        predicates: *const u8,
        size: u32,
        fields: i32,
        length: *mut u32,
    ) -> *mut c_void;
    fn oldnewios_media_item_property_copy(
        identifier: u64,
        property: *const std::ffi::c_char,
        length: *mut u32,
    ) -> *mut c_void;
    fn oldnewios_media_library_copy(length: *mut u32) -> *mut c_void;
    fn oldnewios_media_player_copy(kind: i32, length: *mut u32) -> *mut c_void;
    fn oldnewios_media_bytes_free(bytes: *mut c_void);
    fn oldnewios_media_player_command(
        kind: i32,
        command: i32,
        value: f64,
        ids: *const u64,
        count: u32,
    ) -> i32;
    fn oldnewios_media_request_authorization() -> u64;
    fn oldnewios_media_poll_authorization(token: u64) -> i32;
    fn oldnewios_media_forget_authorization(token: u64);
    fn oldnewios_media_notifications(kind: i32, enabled: i32);
    fn oldnewios_media_events_copy(length: *mut u32) -> *mut c_void;
    fn oldnewios_media_end_guest();
    fn oldnewios_media_artwork_copy(
        persistent_id: u64,
        width: f64,
        height: f64,
        length: *mut u32,
    ) -> *mut c_void;
}
#[derive(Default)]
pub(crate) struct State {
    owned: bool,
    library: id,
    players: [id; 2],
    pending: Vec<Permission>,
    artwork: HashMap<(u64, u32, u32), id>,
    artwork_order: VecDeque<(u64, u32, u32)>,
    av_players: Vec<MutPtr<id>>,
    volume_sliders: Vec<MutPtr<id>>,
    time_observers: Vec<id>,
    pumping_time: bool,
    pumping: bool,
    queue_revision: u64,
    query_receipts: HashMap<(i32, i32, bool), (usize, usize)>,
}
struct Permission {
    token: u64,
    block: ConstVoidPtr,
}
impl Drop for Permission {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        unsafe {
            oldnewios_media_forget_authorization(self.token);
        }
    }
}
impl Drop for State {
    fn drop(&mut self) {
        #[cfg(target_os = "ios")]
        if self.owned {
            unsafe {
                oldnewios_media_end_guest();
            }
        }
    }
}
pub(crate) fn claim(env: &mut Environment) {
    env.framework_state.media_player.native_media.owned = true;
}
#[derive(Default)]
struct Entity {
    properties: id,
    items: id,
    items_query: id,
    native_item: Option<u64>,
    property_cache: HashMap<String, id>,
}
impl HostObject for Entity {}
struct Query {
    kind: i32,
    grouping: i32,
    predicates: Vec<id>,
    library: id,
}
impl Default for Query {
    fn default() -> Self {
        Self {
            kind: -1,
            grouping: -1,
            predicates: Vec::new(),
            library: nil,
        }
    }
}
impl HostObject for Query {}
struct QuerySection {
    title: id,
    range: NSRange,
    index: u32,
}
impl Default for QuerySection {
    fn default() -> Self { Self {title:nil,range:NSRange{location:0,length:0},index:0x7fff_ffff} }
}
impl HostObject for QuerySection {}
#[derive(Default)]
struct SectionInfo { sections: id, titles: id }
impl HostObject for SectionInfo {}
#[derive(Default)]
struct Predicate {
    property: id,
    value: id,
    comparison: i32,
}
impl HostObject for Predicate {}
#[derive(Default)]
struct Player {
    kind: i32,
    context: id,
    av_item: id,
    av_pid: u64,
    feeder: id,
}
impl HostObject for Player {}
pub(super) mod av_controller;
pub(super) mod artwork_catalog;
pub(super) mod artwork_color;
pub(crate) mod volume;
pub(super) mod playback_time;
pub(super) mod queue_feeder;
pub(super) mod playback_metadata;
// Exact iOS9 ARM32 helper: media-type flags and an 8-bit store-content flag.
pub(crate) fn MPMediaPlaybackItemContentTypeFromMPMediaInformation(_env: &mut Environment, media_type: u32, store: bool) -> i32 {
    if store { return if media_type & 0xff00 == 0 { 5 } else { 6 }; }
    for (mask, content) in [(0x100,4),(0x2000,7),(0x800,2),(0x200,3),(1,1),(8,8),(0x1000,9),(2,10),(0x400,11)] {
        if media_type & mask != 0 { return content; }
    }
    0
}
pub(crate) fn MPMediaPlaybackItemContentTypeToMPAVItemType(_env: &mut Environment, content: u32) -> i32 {
    const TYPES: [i32;11] = [1,2,2,2,1,2,2,1,2,1,2];
    content.checked_sub(1).and_then(|i|TYPES.get(i as usize)).copied().unwrap_or(0)
}
pub(crate) fn MPMediaPlaybackItemGetMPMediaInformationFromContentType(env: &mut Environment, content: u32, media_type: MutPtr<u32>, store: MutPtr<u8>) {
    let (kind,is_store) = match content {
        1=>(1,0),2=>(0x800,0),3=>(0x200,0),4=>(0x100,0),5=>(1,1),6=>(0x800,1),
        7=>(0x2000,0),8=>(8,0),9=>(0x1000,0),10=>(2,0),11=>(0x400,0),_=>(0,0)
    };
    if !media_type.is_null(){env.mem.write(media_type,kind);}
    if !store.is_null(){env.mem.write(store,is_store);}
}
pub(crate) const FUNCTIONS: crate::dyld::FunctionExports = &[
    crate::dyld::export_c_func!(MPMediaPlaybackItemContentTypeFromMPMediaInformation(_, _)),
    crate::dyld::export_c_func!(MPMediaPlaybackItemContentTypeToMPAVItemType(_)),
    crate::dyld::export_c_func!(MPMediaPlaybackItemGetMPMediaInformationFromContentType(_, _, _)),
];
#[derive(Default)]
struct Artwork {
    persistent_id: u64,
    bounds: CGRect,
}
impl HostObject for Artwork {}

fn authorization() -> i32 {
    #[cfg(target_os = "ios")]
    unsafe {
        return oldnewios_media_authorization();
    }
    #[cfg(not(target_os = "ios"))]
    2
}
#[cfg(target_os = "ios")]
unsafe fn decode(bytes: *mut c_void, length: u32) -> Option<Value> {
    if bytes.is_null() {
        return None;
    }
    let value = Value::from_reader(std::io::Cursor::new(std::slice::from_raw_parts(
        bytes.cast::<u8>(),
        length as usize,
    )))
    .ok();
    oldnewios_media_bytes_free(bytes);
    value
}
fn entity(env: &mut Environment, record: &Dictionary, class: &str) -> id {
    let object = env.objc.get_known_class(class, &mut env.mem);
    let object: id = msg![env;object new];
    let properties = property_list::deserialize_plist(env, &Value::Dictionary(record.clone()), 0);
    env.objc.borrow_mut::<Entity>(object).properties = properties;
    if record.get("_nativeItem").and_then(Value::as_boolean) == Some(true) {
        env.objc.borrow_mut::<Entity>(object).native_item = record
            .get("persistentID")
            .and_then(Value::as_unsigned_integer);
    }
    object
}
fn collection(env: &mut Environment, record: &Dictionary) -> id {
    let playlist = record
        .get("playlist")
        .and_then(Value::as_boolean)
        .unwrap_or(false);
    let object = entity(
        env,
        record,
        if playlist {
            "MPMediaPlaylist"
        } else {
            "MPMediaItemCollection"
        },
    );
    if let Some(items) = record.get("items").and_then(Value::as_array) {
        let items = items
            .iter()
            .filter_map(Value::as_dictionary)
            .map(|r| entity(env, r, "MPMediaItem"))
            .collect();
        let items = ns_array::from_vec(env, items);
        env.objc.borrow_mut::<Entity>(object).items = items;
    }
    object
}
fn query(env: &mut Environment, kind: i32) -> id {
    let result: id = msg_class![env;MPMediaQuery new];
    env.objc.borrow_mut::<Query>(result).kind = kind;
    autorelease(env, result)
}
fn query_snapshot(env: &mut Environment, this: id, groups: bool) -> Option<Value> {
    claim(env);
    let host = env.objc.borrow::<Query>(this);
    let (kind, grouping, predicates) = (host.kind, host.grouping, host.predicates.clone());
    let mut filters = Vec::new();
    for predicate in predicates {
        let class = env
            .objc
            .get_known_class("MPMediaPropertyPredicate", &mut env.mem);
        let supported: bool = msg![env;predicate isKindOfClass:class];
        if !supported {
            return Some(Value::Dictionary(Dictionary::from_iter([(
                "error".to_owned(),
                Value::String("Unsupported media filter predicate type".into()),
            )])));
        }
        let p = env.objc.borrow::<Predicate>(predicate);
        let (property, value, comparison) = (p.property, p.value, p.comparison);
        let property = ns_string::to_rust_string(env, property).into_owned();
        let value = property_list::serialize_plist(env, value);
        filters.push(Value::Dictionary(Dictionary::from_iter([
            ("property".to_owned(), Value::String(property)),
            ("value".to_owned(), value),
            ("comparison".to_owned(), Value::Integer(comparison.into())),
        ])));
    }
    let mut bytes = Vec::new();
    let filter_count = filters.len();
    Value::Array(filters).to_writer_binary(&mut bytes).ok()?;
    #[cfg(target_os = "ios")]
    unsafe {
        let size = bytes.len().try_into().ok()?;
        let (data, len) = native_call(env, move || {
            let mut len = 0;
            let data = oldnewios_media_query_copy(
                kind,
                grouping,
                bytes.as_ptr(),
                size,
                if groups { 2 } else { 1 },
                &mut len,
            );
            (data as usize, len)
        });
        let snapshot = decode(data as *mut c_void, len);
        if let Some(rows) = snapshot.as_ref().and_then(Value::as_dictionary)
            .and_then(|v| v.get(if groups { "collections" } else { "items" }))
            .and_then(Value::as_array) {
            let receipt = (filter_count, rows.len());
            let previous = env.framework_state.media_player.native_media.query_receipts
                .insert((kind, grouping, groups), receipt);
            if previous != Some(receipt) {
                log!("[MEDIA-QUERY] imported={} kind={} grouping={} collections={} filters={} rows={}",
                    std::env::var_os("OLDNEWIOS_IMPORTED_MUSIC_ROOT").is_some(),
                    kind, grouping, groups, receipt.0, receipt.1);
            }
        }
        snapshot
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = (kind, grouping, groups, filter_count);
        None
    }
}
fn query_count(env: &mut Environment, this: id, groups: bool) -> u32 {
    query_snapshot(env, this, groups).as_ref()
        .and_then(Value::as_dictionary)
        .and_then(|v| v.get(if groups { "collections" } else { "items" }))
        .and_then(Value::as_array)
        .map(|v| v.len().min(u32::MAX as usize) as u32).unwrap_or(0)
}
fn library_has(env: &mut Environment, kind: i32, media_types: u32) -> bool {
    let query = query(env, kind);
    query_snapshot(env, query, false).as_ref()
        .and_then(Value::as_dictionary).and_then(|v| v.get("items"))
        .and_then(Value::as_array).map(|items| items.iter().any(|item| {
            item.as_dictionary().and_then(|v| v.get("mediaType"))
                .and_then(Value::as_unsigned_integer).unwrap_or(0) & u64::from(media_types) != 0
        })).unwrap_or(false)
}
fn replace_predicates(env: &mut Environment, this: id, predicates: id) {
    // Retain the new collection before releasing anything: callers may supply
    // the receiver's own filterPredicates snapshot.
    let objects: id = msg![env;predicates allObjects];
    let count: u32 = msg![env;objects count];
    let mut next = Vec::new();
    for index in 0..count {
        let predicate: id = msg![env;objects objectAtIndex:index];
        retain(env, predicate);
        next.push(predicate);
    }
    let old = std::mem::replace(&mut env.objc.borrow_mut::<Query>(this).predicates, next);
    for predicate in old { release(env, predicate); }
}
fn remove_property_predicates(env: &mut Environment, this: id, property: id) {
    let predicates = env.objc.borrow::<Query>(this).predicates.clone();
    for predicate in predicates {
        let key: id = msg![env;predicate property];
        let same: bool = msg![env;key isEqual:property];
        if same { () = msg![env;this removeFilterPredicate:predicate]; }
    }
}
fn section_info(env: &mut Environment, this: id, groups: bool) -> id {
    let rows = sections(env, this, groups);
    let info: id = msg_class![env;MPMediaQuerySectionInfo new];
    retain(env, rows);
    let titles = ns_array::from_vec(env, Vec::new());
    *env.objc.borrow_mut::<SectionInfo>(info) = SectionInfo { sections: rows, titles };
    autorelease(env, info)
}
fn results(env: &mut Environment, this: id, groups: bool) -> id {
    let Some(snapshot) = query_snapshot(env, this, groups) else {
        return nil;
    };
    let Some(record) = snapshot.as_dictionary() else {
        return nil;
    };
    if let Some(error) = record.get("error") {
        log!("[MEDIA-QUERY] native query failed: {:?}", error);
        return nil;
    }
    let Some(values) = record
        .get(if groups { "collections" } else { "items" })
        .and_then(Value::as_array)
    else {
        return nil;
    };
    let mut result = Vec::new();
    for value in values.iter().filter_map(Value::as_dictionary) {
        result.push(if groups {
            let object = collection(env, value);
            let grouping: i32 = msg![env;this groupingType];
            let property = match grouping { 1=>"albumPID",2=>"artistPID",3=>"albumArtistPID",4=>"composerPID",5=>"genrePID",6=>"playlistPersistentID",_=>"persistentID" };
            let property = ns_string::get_static_str(env, property);
            let pid: u64 = msg![env;object persistentID];
            let number: id = msg_class![env;NSNumber numberWithUnsignedLongLong:pid];
            let predicate: id = msg_class![env;MPMediaPropertyPredicate predicateWithValue:number forProperty:property];
            let query: id = msg![env;this copy];
            () = msg![env;query setFilterPropertyPredicate:predicate];
            env.objc.borrow_mut::<Entity>(object).items_query = query;
            object
        } else {
            entity(env, value, "MPMediaItem")
        });
    }
    let result = ns_array::from_vec(env, result);
    autorelease(env, result)
}
fn representative_group(env: &mut Environment, query: id) -> (i32, id) {
    for (grouping, property) in [(1,"albumPID"),(2,"artistPID"),(3,"albumArtistPID"),(4,"composerPID"),(5,"genrePID")] {
        let property = ns_string::get_static_str(env, property);
        let predicate: id = msg![env;query predicateForProperty:property];
        if predicate != nil { return (grouping,predicate); }
    }
    (0,nil)
}
fn representative_collection(env: &mut Environment, query: id) -> id {
    let key = ns_string::get_static_str(env,"persistentID");
    let item_filter: id = msg![env;query predicateForProperty:key];
    if item_filter != nil { return nil; }
    let playlist = ns_string::get_static_str(env,"playlistPersistentID");
    let playlist_filter: id = msg![env;query predicateForProperty:playlist];
    let (grouping,predicate) = if playlist_filter != nil { (6,playlist_filter) } else { representative_group(env,query) };
    if predicate == nil { return nil; }
    let value: id = msg![env;predicate value];
    let pid: u64 = msg![env;value unsignedLongLongValue];
    if pid == 0 { return nil; }
    let grouped: id = msg![env;query copy];
    () = msg![env;grouped setGroupingType:grouping];
    let collections = results(env,grouped,true);
    let result: id = msg![env;collections firstObject];
    retain(env,result);release(env,grouped);autorelease(env,result)
}
fn sections(env: &mut Environment, this: id, groups: bool) -> id {
    let Some(snapshot) = query_snapshot(env, this, groups) else {
        return nil;
    };
    let Some(rows) = snapshot
        .as_dictionary()
        .and_then(|r| {
            r.get(if groups {
                "collectionSections"
            } else {
                "itemSections"
            })
        })
        .and_then(Value::as_array)
    else {
        return nil;
    };
    let mut values = Vec::new();
    for row in rows.iter().filter_map(Value::as_dictionary) {
        let section: id = msg_class![env;MPMediaQuerySection new];
        let title = ns_string::from_rust_string(
            env,
            row.get("title")
                .and_then(Value::as_string)
                .unwrap_or("")
                .to_owned(),
        );
        let range = NSRange {
            location: row
                .get("location")
                .and_then(Value::as_unsigned_integer)
                .unwrap_or(0) as u32,
            length: row
                .get("length")
                .and_then(Value::as_unsigned_integer)
                .unwrap_or(0) as u32,
        };
        *env.objc.borrow_mut::<QuerySection>(section) = QuerySection { title, range, index:0x7fff_ffff };
        values.push(section);
    }
    let array = ns_array::from_vec(env, values);
    autorelease(env, array)
}
#[cfg(target_os = "ios")]
fn native_call<R>(env: &mut Environment, f: impl FnOnce() -> R + Send) -> R {
    if env.window.is_some() {
        env.on_parent_stack_in_coroutine(move |_, _| f())
    } else {
        f()
    }
}
fn value(env: &mut Environment, this: id, key: &str) -> id {
    if this == nil {
        return nil;
    }
    let properties = env.objc.borrow::<Entity>(this).properties;
    if properties == nil {
        return nil;
    }
    let name = ns_string::from_rust_string(env, key.to_owned());
    let result: id = msg![env;properties objectForKey:name];
    release(env, name);
    if result != nil {
        return result;
    }
    let host = env.objc.borrow::<Entity>(this);
    if let Some(&cached) = host.property_cache.get(key) {
        return cached;
    }
    let Some(identifier) = host.native_item else {
        return nil;
    };
    #[cfg(target_os = "ios")]
    unsafe {
        let Ok(property) = CString::new(key) else {
            return nil;
        };
        let (bytes, length) = native_call(env, move || {
            let mut length = 0;
            let bytes =
                oldnewios_media_item_property_copy(identifier, property.as_ptr(), &mut length);
            (bytes as usize, length)
        });
        let Some(snapshot) = decode(bytes as *mut c_void, length) else {
            return nil;
        };
        let Some(record) = snapshot.as_dictionary() else {
            return nil;
        };
        if let Some(error) = record.get("error") {
            log!("[MEDIA-ITEM] property query failed: {:?}", error);
            return nil;
        }
        let value = record
            .get("value")
            .map_or(nil, |v| property_list::deserialize_plist(env, v, 0));
        if env.objc.borrow::<Entity>(this).property_cache.len() < 64 {
            env.objc
                .borrow_mut::<Entity>(this)
                .property_cache
                .insert(key.to_owned(), value);
            return value;
        }
        return autorelease(env, value);
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = identifier;
        nil
    }
}
fn integer(env: &mut Environment, this: id, key: &str) -> u64 {
    let object = value(env, this, key);
    msg![env;object unsignedLongLongValue]
}
fn artwork(env: &mut Environment, this: id) -> id {
    let bounds = value(env, this, "_artworkBounds");
    if bounds == nil {
        return nil;
    }
    let mut numbers = Vec::new();
    for name in ["x", "y", "width", "height"] {
        let key = ns_string::get_static_str(env, name);
        let n: id = msg![env;bounds objectForKey:key];
        let v: f64 = msg![env;n doubleValue];
        numbers.push(v as f32);
    }
    let persistent_id = integer(env, this, "persistentID");
    let object: id = msg_class![env;MPMediaItemArtwork new];
    *env.objc.borrow_mut::<Artwork>(object) = Artwork {
        persistent_id,
        bounds: CGRect {
            origin: CGPoint {
                x: numbers[0],
                y: numbers[1],
            },
            size: CGSize {
                width: numbers[2],
                height: numbers[3],
            },
        },
    };
    autorelease(env, object)
}
pub(crate) fn artwork_image(env: &mut Environment, persistent_id: u64, size: CGSize) -> id {
    if !size.width.is_finite()
        || !size.height.is_finite()
        || size.width <= 0.0
        || size.height <= 0.0
    {
        return nil;
    }
    let key = (persistent_id, size.width.to_bits(), size.height.to_bits());
    if let Some(&image) = env
        .framework_state
        .media_player
        .native_media
        .artwork
        .get(&key)
    {
        retain(env, image);
        return autorelease(env, image);
    }
    #[cfg(target_os = "ios")]
    let payload = unsafe {
        let (bytes, len) = native_call(env, move || {
            let mut len = 0;
            let bytes = oldnewios_media_artwork_copy(
                persistent_id,
                size.width as f64,
                size.height as f64,
                &mut len,
            );
            (bytes as usize, len)
        });
        decode(bytes as *mut c_void, len)
    };
    #[cfg(not(target_os = "ios"))]
    let payload: Option<Value> = None;
    let Some(record) = payload.as_ref().and_then(Value::as_dictionary) else {
        return nil;
    };
    let Some(png) = record.get("png").and_then(Value::as_data) else {
        return nil;
    };
    let Ok(image) = crate::image::Image::from_bytes(png) else {
        return nil;
    };
    let scale = record.get("scale").and_then(Value::as_real).unwrap_or(1.0) as f32;
    let orientation = record
        .get("orientation")
        .and_then(Value::as_signed_integer)
        .unwrap_or(0) as i32;
    let cg = cg_image::from_image(env, image);
    let image: id = msg_class![env;UIImage imageWithCGImage:cg scale:scale orientation:orientation];
    cg_image::CGImageRelease(env, cg);
    if image == nil {
        return nil;
    }
    retain(env, image);
    let cache = &mut env.framework_state.media_player.native_media;
    cache.artwork.insert(key, image);
    cache.artwork_order.push_back(key);
    let stale = if cache.artwork_order.len() > 64 {
        let old = cache.artwork_order.pop_front().unwrap();
        cache.artwork.remove(&old)
    } else {
        None
    };
    if let Some(stale) = stale {
        release(env, stale);
    }
    image
}
fn shared(env: &mut Environment, kind: Option<i32>) -> id {
    let old = match kind {
        Some(k) => env.framework_state.media_player.native_media.players[k as usize],
        None => env.framework_state.media_player.native_media.library,
    };
    if old != nil {
        return old;
    }
    let object: id = if let Some(kind) = kind {
        let p: id = msg_class![env;MPMusicPlayerController new];
        env.objc.borrow_mut::<Player>(p).kind = kind;
        p
    } else {
        msg_class![env;MPMediaLibrary new]
    };
    match kind {
        Some(k) => env.framework_state.media_player.native_media.players[k as usize] = object,
        None => env.framework_state.media_player.native_media.library = object,
    };
    object
}
fn player_snapshot(env: &mut Environment, this: id) -> Option<Value> {
    claim(env);
    let kind = env.objc.borrow::<Player>(this).kind;
    #[cfg(target_os = "ios")]
    unsafe {
        let (data, len) = native_call(env, move || {
            let mut len = 0;
            let data = oldnewios_media_player_copy(kind, &mut len);
            (data as usize, len)
        });
        decode(data as *mut c_void, len)
    }
    #[cfg(not(target_os = "ios"))]
    {
        let _ = kind;
        None
    }
}
fn player_number(env: &mut Environment, this: id, key: &str) -> f64 {
    player_snapshot(env, this)
        .as_ref()
        .and_then(Value::as_dictionary)
        .and_then(|r| r.get(key))
        .and_then(|v| {
            v.as_real()
                .or_else(|| v.as_signed_integer().map(|v| v as f64))
                .or_else(|| v.as_unsigned_integer().map(|v| v as f64))
        })
        .unwrap_or(0.0)
}
fn command(env: &mut Environment, this: id, command: i32, value: f64, ids: &[u64]) {
    claim(env);
    let kind = env.objc.borrow::<Player>(this).kind;
    #[cfg(target_os = "ios")]
    unsafe {
        let status = native_call(env, move || {
            oldnewios_media_player_command(kind, command, value, ids.as_ptr(), ids.len() as u32)
        });
        if status != 0 {
            log!(
                "[MEDIA-PLAYER] native command {} failed with {}",
                command,
                status
            );
        } else if env.current_thread==0 {
            // Drain notifications produced by this successful host command
            // before the action returns; preserve the native notification data.
            pump(env);
        }
    }
    #[cfg(not(target_os = "ios"))]
    let _ = (kind, command, value, ids);
}
fn generate(env: &mut Environment, this: id, enabled: bool, library: bool) {
    claim(env);
    let kind = if library {
        2
    } else {
        env.objc.borrow::<Player>(this).kind
    };
    #[cfg(target_os = "ios")]
    unsafe {
        native_call(env, move || {
            oldnewios_media_notifications(kind, enabled as i32)
        });
    }
    #[cfg(not(target_os = "ios"))]
    let _ = (kind, enabled);
}
pub(crate) fn pump(env: &mut Environment) {
    if !env.framework_state.media_player.native_media.owned || env.framework_state.media_player.native_media.pumping {
        return;
    }
    env.framework_state.media_player.native_media.pumping=true;
    playback_time::pump(env);
    let pending = std::mem::take(&mut env.framework_state.media_player.native_media.pending);
    for permission in pending {
        #[cfg(target_os = "ios")]
        let status = unsafe { oldnewios_media_poll_authorization(permission.token) };
        #[cfg(not(target_os = "ios"))]
        let status = 2;
        if status == -1 {
            env.framework_state
                .media_player
                .native_media
                .pending
                .push(permission);
            continue;
        }
        if status >= 0 {
            let block = permission.block;
            let invoke: u32 = env.mem.read(block.cast::<u32>() + 3);
            let _: () = GuestFunction::from_addr_with_thumb_bit(invoke)
                .call_from_host(env, (block, status));
        }
        crate::libc::blocks::release_block(env, permission.block);
    }
    #[cfg(target_os = "ios")]
    unsafe {
        let mut length = 0;
        let bytes = oldnewios_media_events_copy(&mut length);
        if let Some(Value::Array(events)) = decode(bytes, length) {
            for event in events {
                let Some(record) = event.as_dictionary() else {
                    continue;
                };
                let Some(name) = record.get("name").and_then(Value::as_string) else {
                    continue;
                };
                let kind = record
                    .get("kind")
                    .and_then(Value::as_signed_integer)
                    .unwrap_or(2);
                let state = &env.framework_state.media_player.native_media;
                let object = if kind == 2 {
                    state.library
                } else {
                    state.players[kind as usize]
                };
                if object != nil {
                    let name = ns_string::from_rust_string(env, name.to_owned());
                    let center: id = msg_class![env;NSNotificationCenter defaultCenter];
                    () = msg![env;center postNotificationName:name object:object];
                    release(env, name);
                }
                if kind != 2 {
                    let private_name = match name {
                        "MPMusicPlayerControllerPlaybackStateDidChangeNotification" => {
                            "MPAVControllerPlaybackStateChangedNotification"
                        }
                        "MPMusicPlayerControllerNowPlayingItemDidChangeNotification" => {
                            "MPAVControllerItemChangedNotification"
                        }
                        _ => "MPAVControllerVolumeDidChangeNotification",
                    };
                    let slots = env
                        .framework_state
                        .media_player
                        .native_media
                        .av_players
                        .clone();
                    for slot in slots {
                        let player = crate::objc::weak::objc_loadWeakRetained(env, slot);
                        if player != nil {
                            if env.objc.borrow::<Player>(player).kind==kind as i32{av_controller::notify(env, player, private_name);}
                            release(env, player);
                        }
                    }
                }
            }
        }
    }
    env.framework_state.media_player.native_media.pumping=false;
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
    (env,this,_cmd);
    @implementation MPMediaEntity:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Entity>::default(),&mut env.mem)}
    - (id)valueForProperty:(id)property{let key=ns_string::to_rust_string(env,property).into_owned();match key.as_str(){"artwork"=>artwork(env,this),"assetURL"=>{let text=value(env,this,"assetURL");if text==nil{nil}else{msg_class![env;NSURL URLWithString:text]}},_=>value(env,this,&key)}}
    - (id)valuesForProperties:(id)properties{
        let result:id=msg_class![env;NSMutableDictionary dictionary];
        let keys:id=msg![env;properties allObjects];let count:u32=msg![env;keys count];
        for index in 0..count{let key:id=msg![env;keys objectAtIndex:index];let value:id=msg![env;this valueForProperty:key];if value!=nil{()=msg![env;result setObject:value forKey:key];}}
        result
    }
    - (u64)persistentID{integer(env,this,"persistentID")}
    - (id)mediaLibrary{shared(env,None)}
    - (())dealloc{let p=env.objc.borrow::<Entity>(this);let(props,items,query)=(p.properties,p.items,p.items_query);let cache=std::mem::take(&mut env.objc.borrow_mut::<Entity>(this).property_cache);for (_,value) in cache{release(env,value);}release(env,props);release(env,items);release(env,query);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation MPMediaItem:MPMediaEntity
    - (id)representativeItem{this}
    - (id)title{value(env,this,"title")}
    - (id)artist{value(env,this,"artist")}
    - (id)albumTitle{value(env,this,"albumTitle")}
    - (id)albumArtist{value(env,this,"albumArtist")}
    - (id)genre{value(env,this,"genre")}
    - (id)composer{value(env,this,"composer")}
    - (id)artwork{artwork(env,this)}
    - (id)artworkCatalog{artwork_catalog::for_media(env,this)}
    - (u32)mediaType{integer(env,this,"mediaType") as u32}
    - (f64)playbackDuration{let n=value(env,this,"playbackDuration");msg![env;n doubleValue]}
    - (id)assetURL{let text=value(env,this,"assetURL");if text==nil{nil}else{msg_class![env;NSURL URLWithString:text]}}
    - (bool)isCloudItem{let n=value(env,this,"isCloudItem");msg![env;n boolValue]}
    - (bool)hasProtectedAsset{let n=value(env,this,"hasProtectedAsset");msg![env;n boolValue]}
    @end
    @implementation MPMediaItemArtwork:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Artwork>::default(),&mut env.mem)}
    - (CGRect)bounds{env.objc.borrow::<Artwork>(this).bounds}
    - (id)imageWithSize:(CGSize)size{let persistent_id=env.objc.borrow::<Artwork>(this).persistent_id;artwork_image(env,persistent_id,size)}
    @end
    @implementation MPMediaItemCollection:MPMediaEntity
    + (id)collectionWithItems:(id)items{let result:id=msg![env;this alloc];let result:id=msg![env;result initWithItems:items];autorelease(env,result)}
    - (id)initWithItems:(id)items{retain(env,items);let old=std::mem::replace(&mut env.objc.borrow_mut::<Entity>(this).items,items);release(env,old);this}
    - (id)initWithItemsQuery:(id)query{let copied:id=msg![env;query copy];let old=std::mem::replace(&mut env.objc.borrow_mut::<Entity>(this).items_query,copied);release(env,old);let items:id=msg![env;query items];msg![env;this initWithItems:items]}
    - (id)itemsQuery{env.objc.borrow::<Entity>(this).items_query}
    - (id)items{env.objc.borrow::<Entity>(this).items}
    - (i32)groupingType{let stored=value(env,this,"groupingType");if stored!=nil{msg![env;stored intValue]}else{let query=env.objc.borrow::<Entity>(this).items_query;msg![env;query groupingType]}}
    - (u32)count{let items=env.objc.borrow::<Entity>(this).items;msg![env;items count]}
    - (id)representativeItem{let items=env.objc.borrow::<Entity>(this).items;let count:u32=msg![env;items count];if count==0{nil}else{msg![env;items objectAtIndex:0u32]}}
    - (u32)mediaTypes{let stored=integer(env,this,"mediaType");if stored!=0{return stored as u32;}let items=env.objc.borrow::<Entity>(this).items;let count:u32=msg![env;items count];let mut types=0u32;for i in 0..count{let item:id=msg![env;items objectAtIndex:i];let t:u32=msg![env;item mediaType];types|=t;}types}
    @end
    @implementation MPMediaPlaylist:MPMediaItemCollection
    - (id)name{value(env,this,"name")}
    @end
    @implementation MPMediaPredicate:NSObject
    @end
    @implementation MPMediaPropertyPredicate:MPMediaPredicate
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Predicate>::default(),&mut env.mem)}
    + (id)predicateWithValue:(id)value forProperty:(id)property{msg![env;this predicateWithValue:value forProperty:property comparisonType:0i32]}
    + (id)predicateWithValue:(id)value forProperty:(id)property comparisonType:(i32)comparison{let result:id=msg![env;this new];retain(env,value);retain(env,property);*env.objc.borrow_mut::<Predicate>(result)=Predicate{value,property,comparison};autorelease(env,result)}
    - (id)value{env.objc.borrow::<Predicate>(this).value}
    - (id)property{env.objc.borrow::<Predicate>(this).property}
    - (i32)comparisonType{env.objc.borrow::<Predicate>(this).comparison}
    - (())dealloc{let p=env.objc.borrow::<Predicate>(this);let(v,k)=(p.value,p.property);release(env,v);release(env,k);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation MPMediaQuery:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Query>::default(),&mut env.mem)}
    + (id)songsQuery{query(env,0)}
    + (id)albumsQuery{query(env,1)}
    + (id)artistsQuery{query(env,2)}
    + (id)playlistsQuery{query(env,3)}
    + (id)podcastsQuery{query(env,4)}
    + (id)audiobooksQuery{query(env,5)}
    + (id)composersQuery{query(env,6)}
    + (id)compilationsQuery{query(env,7)}
    + (id)genresQuery{query(env,8)}
    - (id)initWithFilterPredicates:(id)predicates{replace_predicates(env,this,predicates);this}
    - (id)copyWithZone:(NSZonePtr)_zone{
        let p=env.objc.borrow::<Query>(this);
        let(kind,grouping,predicates,library)=(p.kind,p.grouping,p.predicates.clone(),p.library);
        let copied:id=msg_class![env;MPMediaQuery new];
        for &predicate in &predicates{retain(env,predicate);}
        retain(env,library);
        *env.objc.borrow_mut::<Query>(copied)=Query{kind,grouping,predicates,library};
        copied
    }
    - (id)filterPredicates{let predicates=env.objc.borrow::<Query>(this).predicates.clone();let list=ns_array::from_vec(env,predicates);let result:id=msg_class![env;NSSet setWithArray:list];release(env,list);result}
    - (())setFilterPredicates:(id)predicates{replace_predicates(env,this,predicates);}
    - (())removePredicatesForProperty:(id)property{remove_property_predicates(env,this,property);}
    - (())setFilterPredicate:(id)predicate forProperty:(id)property{remove_property_predicates(env,this,property);()=msg![env;this addFilterPredicate:predicate];}
    - (())setFilterPropertyPredicate:(id)predicate{let property:id=msg![env;predicate property];()=msg![env;this setFilterPredicate:predicate forProperty:property];}
    - (id)predicateForProperty:(id)property{
        let predicates=env.objc.borrow::<Query>(this).predicates.clone();
        for predicate in predicates{let key:id=msg![env;predicate property];let same:bool=msg![env;key isEqual:property];if same{return predicate;}}
        nil
    }
    - (bool)_hasItems{query_count(env,this,false)!=0}
    - (bool)_hasCollections{query_count(env,this,true)!=0}
    - (u32)_countOfItems{query_count(env,this,false)}
    - (u32)_countOfCollections{query_count(env,this,true)}
    - (id)itemSections{sections(env,this,false)}
    - (id)collectionSections{sections(env,this,true)}
    - (id)itemSectionInfo{section_info(env,this,false)}
    - (id)collectionSectionInfo{section_info(env,this,true)}
    - (id)items{results(env,this,false)}
    - (id)collections{results(env,this,true)}
    - (id)mediaLibrary{let library=env.objc.borrow::<Query>(this).library;if library==nil{shared(env,None)}else{library}}
    - (())setMediaLibrary:(id)library{retain(env,library);let old=std::mem::replace(&mut env.objc.borrow_mut::<Query>(this).library,library);release(env,old);}
    - (id)_representativeCollection{representative_collection(env,this)}
    - (i32)_representativeCollectionGroupingType{representative_group(env,this).0}
    - (())_getRepresentativeCollectionGrouping:(MutPtr<i32>)grouping propertyPredicate:(MutPtr<id>)predicate{let(g,p)=representative_group(env,this);if !grouping.is_null(){env.mem.write(grouping,g);}if !predicate.is_null(){env.mem.write(predicate,p);}}
    - (())setGroupingType:(i32)grouping{env.objc.borrow_mut::<Query>(this).grouping=grouping;}
    - (i32)groupingType{let q=env.objc.borrow::<Query>(this);if q.grouping>=0{q.grouping}else{match q.kind{1=>1,2=>2,3=>6,4=>7,6=>4,8=>5,_=>0}}}
    - (())addFilterPredicate:(id)predicate{if predicate!=nil&&!env.objc.borrow::<Query>(this).predicates.contains(&predicate){retain(env,predicate);env.objc.borrow_mut::<Query>(this).predicates.push(predicate);}}
    - (())removeFilterPredicate:(id)predicate{if let Some(index)=env.objc.borrow::<Query>(this).predicates.iter().position(|p|*p==predicate){env.objc.borrow_mut::<Query>(this).predicates.remove(index);release(env,predicate);}}
    - (())dealloc{let predicates=std::mem::take(&mut env.objc.borrow_mut::<Query>(this).predicates);let library=env.objc.borrow::<Query>(this).library;for p in predicates{release(env,p);}release(env,library);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation MPMediaQuerySection:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<QuerySection>::default(),&mut env.mem)}
    - (id)title{env.objc.borrow::<QuerySection>(this).title}
    - (())setTitle:(id)title{retain(env,title);let old=std::mem::replace(&mut env.objc.borrow_mut::<QuerySection>(this).title,title);release(env,old);}
    - (NSRange)range{let r=&env.objc.borrow::<QuerySection>(this).range;NSRange{location:r.location,length:r.length}}
    - (())setRange:(NSRange)range{env.objc.borrow_mut::<QuerySection>(this).range=range;}
    - (u32)sectionIndexTitleIndex{env.objc.borrow::<QuerySection>(this).index}
    - (())setSectionIndexTitleIndex:(u32)index{env.objc.borrow_mut::<QuerySection>(this).index=index;}
    - (())dealloc{let title=env.objc.borrow::<QuerySection>(this).title;release(env,title);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation MPMediaQuerySectionInfo:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<SectionInfo>::default(),&mut env.mem)}
    - (id)sections{env.objc.borrow::<SectionInfo>(this).sections}
    - (id)sectionIndexTitles{env.objc.borrow::<SectionInfo>(this).titles}
    - (u32)count{let rows=env.objc.borrow::<SectionInfo>(this).sections;let last:id=msg![env;rows lastObject];if last==nil{0}else{let range:NSRange=msg![env;last range];range.location.saturating_add(range.length)}}
    - (u32)indexOfSectionForSectionIndexTitleAtIndex:(u32)index{
        let rows=env.objc.borrow::<SectionInfo>(this).sections;let count:u32=msg![env;rows count];
        for i in 0..count{let section:id=msg![env;rows objectAtIndex:i];let title_index:u32=msg![env;section sectionIndexTitleIndex];if title_index==index{return i;}}
        0x7fff_ffff
    }
    - (())dealloc{let p=env.objc.borrow::<SectionInfo>(this);let(rows,titles)=(p.sections,p.titles);release(env,rows);release(env,titles);env.objc.dealloc_object(this,&mut env.mem);}
    @end
    @implementation MPMediaLibrary:NSObject
    + (id)mediaLibraries{let library=shared(env,None);msg_class![env;NSArray arrayWithObject:library]}
    + (id)defaultMediaLibrary{shared(env,None)}
    + (id)deviceMediaLibrary{shared(env,None)}
    + (i32)authorizationStatus{authorization()}
    + (())requestAuthorization:(ConstVoidPtr)handler{
        if handler.is_null(){return;}
        claim(env);
        let block=crate::libc::blocks::copy(env,handler);
        #[cfg(target_os="ios")]let token=native_call(env,||unsafe{oldnewios_media_request_authorization()});
        #[cfg(not(target_os="ios"))]let token=0;
        env.framework_state.media_player.native_media.pending.push(Permission{token,block});
    }
    - (bool)hasMedia{library_has(env,-1,u32::MAX)}
    - (bool)hasMediaOfType:(u32)media_types{library_has(env,-1,media_types)}
    - (bool)hasSongs{library_has(env,0,1)}
    - (bool)hasArtists{library_has(env,2,u32::MAX)}
    - (bool)hasAlbums{library_has(env,1,u32::MAX)}
    - (bool)hasPlaylists{let q=query(env,3);query_count(env,q,true)!=0}
    - (bool)hasGenres{library_has(env,8,u32::MAX)}
    - (bool)hasComposers{library_has(env,6,u32::MAX)}
    - (bool)hasPodcasts{library_has(env,4,2|0x400)}
    - (bool)hasAudiobooks{library_has(env,5,4)}
    - (bool)hasCompilations{library_has(env,7,u32::MAX)}
    - (bool)hasVideos{library_has(env,-1,0xff00)}
    - (bool)hasMovies{library_has(env,-1,0x100)}
    - (bool)hasTVShows{library_has(env,-1,0x200)}
    - (bool)hasVideoPodcasts{library_has(env,-1,0x400)}
    - (bool)hasMusicVideos{library_has(env,-1,0x800)}
    - (bool)hasHomeVideos{library_has(env,-1,0x2000)}
    - (())beginGeneratingLibraryChangeNotifications{generate(env,this,true,true);}
    - (())endGeneratingLibraryChangeNotifications{generate(env,this,false,true);}
    - (id)lastModifiedDate{
        #[cfg(target_os="ios")]unsafe{let (bytes,length)=native_call(env,||{let mut length=0;let bytes=oldnewios_media_library_copy(&mut length);(bytes as usize,length)});if let Some(v)=decode(bytes as *mut c_void,length){if let Some(date)=v.as_dictionary().and_then(|r|r.get("modified")){let value=property_list::deserialize_plist(env,date,0);return autorelease(env,value);}}}
        nil
    }
    @end
    @implementation MPMusicPlayerController:NSObject
    + (id)allocWithZone:(NSZonePtr)_zone{env.objc.alloc_object(this,Box::<Player>::default(),&mut env.mem)}
    + (id)iPodMusicPlayer{shared(env,Some(0))}
    + (id)systemMusicPlayer{shared(env,Some(0))}
    + (id)applicationMusicPlayer{shared(env,Some(1))}
    - (())play{command(env,this,0,0.0,&[]);}
    - (())pause{command(env,this,1,0.0,&[]);}
    - (())stop{command(env,this,2,0.0,&[]);}
    - (())skipToNextItem{command(env,this,3,0.0,&[]);}
    - (())skipToPreviousItem{command(env,this,4,0.0,&[]);}
    - (())skipToBeginning{command(env,this,5,0.0,&[]);}
    - (())beginSeekingForward{command(env,this,12,0.0,&[]);}
    - (())beginSeekingBackward{command(env,this,13,0.0,&[]);}
    - (())endSeeking{command(env,this,14,0.0,&[]);}
    - (i32)playbackState{player_number(env,this,"state") as i32}
    - (i32)repeatMode{player_number(env,this,"repeat") as i32}
    - (i32)shuffleMode{player_number(env,this,"shuffle") as i32}
    - (f32)volume{player_number(env,this,"volume") as f32}
    - (f64)currentPlaybackTime{player_number(env,this,"time")}
    - (u32)indexOfNowPlayingItem{player_number(env,this,"index") as u32}
    - (())setRepeatMode:(i32)v{command(env,this,7,v as f64,&[]);}
    - (())setShuffleMode:(i32)v{command(env,this,8,v as f64,&[]);}
    - (())setVolume:(f32)v{command(env,this,9,v as f64,&[]);}
    - (())setCurrentPlaybackTime:(f64)v{command(env,this,6,v,&[]);}
    - (id)nowPlayingItem{if let Some(v)=player_snapshot(env,this){if let Some(item)=v.as_dictionary().and_then(|r|r.get("item")).and_then(Value::as_dictionary){let item=entity(env,item,"MPMediaItem");return autorelease(env,item);}}nil}
    - (())setNowPlayingItem:(id)item{let id=integer(env,item,"persistentID");command(env,this,11,0.0,&[id]);}
    - (())setQueueWithItemCollection:(id)collection{let items:id=msg![env;collection items];let count:u32=msg![env;items count];let mut ids=Vec::new();for i in 0..count{let item:id=msg![env;items objectAtIndex:i];ids.push(integer(env,item,"persistentID"));}command(env,this,10,0.0,&ids);}
    - (())setQueueWithQuery:(id)query{let items:id=msg![env;query items];let collection:id=msg_class![env;MPMediaItemCollection collectionWithItems:items];()=msg![env;this setQueueWithItemCollection:collection];}
    - (())beginGeneratingPlaybackNotifications{generate(env,this,true,false);}
    - (())endGeneratingPlaybackNotifications{generate(env,this,false,false);}
    @end
};
