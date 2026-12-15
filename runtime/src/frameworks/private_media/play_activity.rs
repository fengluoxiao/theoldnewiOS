/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! StoreServices playback-event values share owned fields and the original protobuf schema.
use crate::{
    frameworks::foundation::{ns_data, ns_string},
    objc::{id, msg, msg_class, nil, objc_classes, release, retain, ClassExports, HostObject, NSZonePtr},
    Environment,
};
use prost::Message;
use std::collections::BTreeMap;
mod wire;

#[derive(Default)]
struct Event { fields: BTreeMap<&'static str, id> }
impl HostObject for Event {}
fn get(env: &Environment, this: id, key: &str) -> id {
    env.objc.borrow::<Event>(this).fields.get(key).copied().unwrap_or(nil)
}
fn put(env: &mut Environment, this: id, key: &'static str, value: id) {
    let copied: id = msg![env; value copy];
    let fields = &mut env.objc.borrow_mut::<Event>(this).fields;
    let old = if copied == nil { fields.remove(key) } else { fields.insert(key, copied) };
    if let Some(old) = old { release(env, old); }
}
fn copy(env: &mut Environment, this: id, mutable: bool) -> id {
    let result: id = if mutable { msg_class![env; SSVMutablePlayActivityEvent new] }
                    else { msg_class![env; SSVPlayActivityEvent new] };
    let fields = env.objc.borrow::<Event>(this).fields.clone();
    for &object in fields.values() { retain(env, object); }
    env.objc.borrow_mut::<Event>(result).fields = fields;
    result
}
fn equal(env: &mut Environment, this: id, other: id) -> bool {
    if this == other { return true; }
    let class: id = msg_class![env; SSVPlayActivityEvent class];
    let matches: bool = msg![env; other isKindOfClass:class];
    if !matches { return false; }
    let left: i64 = msg![env; this persistentID];
    let right: i64 = msg![env; other persistentID];
    left == right
}
fn string(env: &mut Environment, this: id, key: &str) -> Option<String> {
    let value = get(env, this, key);
    (value != nil).then(|| ns_string::to_rust_string(env, value).into_owned())
}
fn bytes(env: &mut Environment, this: id, key: &str) -> Option<Vec<u8>> {
    let value = get(env, this, key);
    (value != nil).then(|| ns_data::to_rust_slice(env, value).to_vec())
}
fn data(env: &mut Environment, bytes: &[u8]) -> id {
    let len: u32 = bytes.len().try_into().expect("Play activity record is too large");
    if len == 0 { return msg_class![env; NSData data]; }
    let buffer = env.mem.alloc(len);
    env.mem.bytes_at_mut(buffer.cast(), len).copy_from_slice(bytes);
    msg_class![env; NSData dataWithBytesNoCopy:buffer length:len]
}
fn representation(env: &mut Environment, this: id) -> id {
    let message = wire::PlayActivity {
        container_id: string(env, this, "containerID"),
        container_type: Some(wire::container_to_wire(msg![env; this containerType])),
        device_name: string(env, this, "deviceName"),
        end_reason_type: Some(wire::end_reason_to_wire(msg![env; this endReasonType])),
        event_date_timestamp: Some({ let value = get(env, this, "eventDate"); msg![env; value timeIntervalSinceReferenceDate] }),
        event_seconds_from_gmt: Some({ let value = get(env, this, "eventTimeZone"); let seconds: i32 = msg![env; value secondsFromGMT]; seconds as f64 }),
        external_id: string(env, this, "externalID"),
        feature_name: string(env, this, "featureName"),
        item_duration: Some(msg![env; this itemDuration]),
        item_end_time: Some(msg![env; this itemEndTime]),
        item_start_time: Some(msg![env; this itemStartTime]),
        item_type: Some({ let value: u32 = msg![env; this itemType]; if (1..=7).contains(&value) { value as i32 } else { 0 } }),
        media_type: Some({ let value: u32 = msg![env; this mediaType]; value as i32 }),
        offline: Some(msg![env; this isOffline]),
        persistent_id: Some(msg![env; this persistentID]),
        personalized_container_id: string(env, this, "personalizedContainerID"),
        sb_enabled: Some(msg![env; this isSBEnabled]),
        source_type: Some({ let value: u32 = msg![env; this sourceType]; value as i32 }),
        store_account_id: Some(msg![env; this storeAccountID]),
        store_id: string(env, this, "storeID"),
        timed_metadata: bytes(env, this, "timedMetadata"),
        track_info: bytes(env, this, "trackInfo"),
        recommendation_data: bytes(env, this, "recommendationData"),
        store_front_id: string(env, this, "storeFrontID"),
    };
    data(env, &message.encode_to_vec())
}
fn initialize(env: &mut Environment, this: id, source: id) -> id {
    if source == nil { release(env, this); return nil; }
    let Ok(message) = wire::PlayActivity::decode(ns_data::to_rust_slice(env, source)) else {
        release(env, this); return nil;
    };
    if let Some(value) = message.container_id { let object = ns_string::from_rust_string(env, value); put(env, this, "containerID", object); release(env, object); }
    { let value = wire::container_from_wire(message.container_type.unwrap_or_default()); if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedInt:value]; put(env, this, "containerType", object); } }
    if let Some(value) = message.device_name { let object = ns_string::from_rust_string(env, value); put(env, this, "deviceName", object); release(env, object); }
    { let value = wire::end_reason_from_wire(message.end_reason_type.unwrap_or_default()); if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedInt:value]; put(env, this, "endReasonType", object); } }
    if let Some(value) = message.event_date_timestamp { let object: id = msg_class![env; NSDate dateWithTimeIntervalSinceReferenceDate:value]; put(env, this, "eventDate", object); }
    if let Some(value) = message.event_seconds_from_gmt { let seconds = value as i32; let object: id = msg_class![env; NSTimeZone timeZoneForSecondsFromGMT:seconds]; put(env, this, "eventTimeZone", object); }
    if let Some(value) = message.external_id { let object = ns_string::from_rust_string(env, value); put(env, this, "externalID", object); release(env, object); }
    if let Some(value) = message.feature_name { let object = ns_string::from_rust_string(env, value); put(env, this, "featureName", object); release(env, object); }
    { let value = message.item_duration.unwrap_or_default(); if value != 0.0 { let object: id = msg_class![env; NSNumber numberWithDouble:value]; put(env, this, "itemDuration", object); } }
    { let value = message.item_end_time.unwrap_or_default(); if value != 0.0 { let object: id = msg_class![env; NSNumber numberWithDouble:value]; put(env, this, "itemEndTime", object); } }
    { let value = message.item_start_time.unwrap_or_default(); if value != 0.0 { let object: id = msg_class![env; NSNumber numberWithDouble:value]; put(env, this, "itemStartTime", object); } }
    { let value = (message.item_type.unwrap_or_default()) as u32; if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedInt:value]; put(env, this, "itemType", object); } }
    { let value = (message.media_type.unwrap_or_default()) as u32; if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedInt:value]; put(env, this, "mediaType", object); } }
    { let value = message.offline.unwrap_or_default(); if value != false { let object: id = msg_class![env; NSNumber numberWithBool:value]; put(env, this, "offline", object); } }
    { let value = message.persistent_id.unwrap_or_default(); if value != 0 { let object: id = msg_class![env; NSNumber numberWithLongLong:value]; put(env, this, "persistentID", object); } }
    if let Some(value) = message.personalized_container_id { let object = ns_string::from_rust_string(env, value); put(env, this, "personalizedContainerID", object); release(env, object); }
    { let value = message.sb_enabled.unwrap_or_default(); if value != false { let object: id = msg_class![env; NSNumber numberWithBool:value]; put(env, this, "sbEnabled", object); } }
    { let value = (message.source_type.unwrap_or_default()) as u32; if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedInt:value]; put(env, this, "sourceType", object); } }
    { let value = message.store_account_id.unwrap_or_default(); if value != 0 { let object: id = msg_class![env; NSNumber numberWithUnsignedLongLong:value]; put(env, this, "storeAccountID", object); } }
    if let Some(value) = message.store_id { let object = ns_string::from_rust_string(env, value); put(env, this, "storeID", object); release(env, object); }
    if let Some(value) = message.timed_metadata { let object = data(env, &value); put(env, this, "timedMetadata", object); }
    if let Some(value) = message.track_info { let object = data(env, &value); put(env, this, "trackInfo", object); }
    if let Some(value) = message.recommendation_data { let object = data(env, &value); put(env, this, "recommendationData", object); }
    if let Some(value) = message.store_front_id { let object = ns_string::from_rust_string(env, value); put(env, this, "storeFrontID", object); release(env, object); }
    this
}
pub(crate) const CLASSES: ClassExports = objc_classes! {
(env,this,_cmd);
@implementation SSVPlayActivityEvent:NSObject
+ (id)allocWithZone:(NSZonePtr)_zone {env.objc.alloc_object(this,Box::<Event>::default(),&mut env.mem)}
+ (bool)supportsSecureCoding {true}
- (id)initWithDataRepresentation:(id)source {initialize(env,this,source)}
- (id)dataRepresentation {representation(env,this)}
- (id)initWithCoder:(id)coder {
    let key=ns_string::get_static_str(env,"_SSVPlayActivityEventCoderDataRepresentation");
    let source:id=msg![env;coder decodeObjectForKey:key];initialize(env,this,source)
}
- (())encodeWithCoder:(id)coder {
    let key=ns_string::get_static_str(env,"_SSVPlayActivityEventCoderDataRepresentation");
    let source=representation(env,this);()=msg![env;coder encodeObject:source forKey:key];
}
- (id)copyWithZone:(NSZonePtr)_zone {retain(env,this)}
- (id)mutableCopyWithZone:(NSZonePtr)_zone {copy(env,this,true)}
- (id)_mutableCopyClass {msg_class![env;SSVMutablePlayActivityEvent class]}
- (bool)isEqual:(id)other {equal(env,this,other)}
- (u32)hash {let value:i64=msg![env;this persistentID];value as u32}
- (id)containerID {get(env,this,"containerID")}
- (u32)containerType {let value=get(env,this,"containerType");msg![env;value unsignedIntValue]}
- (id)deviceName {get(env,this,"deviceName")}
- (u32)endReasonType {let value=get(env,this,"endReasonType");msg![env;value unsignedIntValue]}
- (id)externalID {get(env,this,"externalID")}
- (id)featureName {get(env,this,"featureName")}
- (f64)itemDuration {let value=get(env,this,"itemDuration");msg![env;value doubleValue]}
- (f64)itemEndTime {let value=get(env,this,"itemEndTime");msg![env;value doubleValue]}
- (f64)itemStartTime {let value=get(env,this,"itemStartTime");msg![env;value doubleValue]}
- (u32)itemType {let value=get(env,this,"itemType");msg![env;value unsignedIntValue]}
- (u32)mediaType {let value=get(env,this,"mediaType");msg![env;value unsignedIntValue]}
- (bool)isOffline {let value=get(env,this,"offline");msg![env;value boolValue]}
- (i64)persistentID {let value=get(env,this,"persistentID");msg![env;value longLongValue]}
- (id)personalizedContainerID {get(env,this,"personalizedContainerID")}
- (bool)isSBEnabled {let value=get(env,this,"sbEnabled");msg![env;value boolValue]}
- (u32)sourceType {let value=get(env,this,"sourceType");msg![env;value unsignedIntValue]}
- (u64)storeAccountID {let value=get(env,this,"storeAccountID");msg![env;value unsignedLongLongValue]}
- (id)storeID {get(env,this,"storeID")}
- (id)timedMetadata {get(env,this,"timedMetadata")}
- (id)trackInfo {get(env,this,"trackInfo")}
- (id)recommendationData {get(env,this,"recommendationData")}
- (id)storeFrontID {get(env,this,"storeFrontID")}
- (id)eventDate {get(env,this,"eventDate")}
- (id)eventTimeZone {get(env,this,"eventTimeZone")}
- (())dealloc {
    let fields=std::mem::take(&mut env.objc.borrow_mut::<Event>(this).fields);
    for object in fields.into_values() {release(env,object);}
    env.objc.dealloc_object(this,&mut env.mem);
}
@end
@implementation SSVMutablePlayActivityEvent:SSVPlayActivityEvent
- (id)copyWithZone:(NSZonePtr)_zone {copy(env,this,false)}
- (())setContainerID:(id)value {put(env,this,"containerID",value);}
- (())setContainerType:(u32)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedInt:value]};
    put(env,this,"containerType",object);
}
- (())setDeviceName:(id)value {put(env,this,"deviceName",value);}
- (())setEndReasonType:(u32)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedInt:value]};
    put(env,this,"endReasonType",object);
}
- (())setExternalID:(id)value {put(env,this,"externalID",value);}
- (())setFeatureName:(id)value {put(env,this,"featureName",value);}
- (())setItemDuration:(f64)value {
    let object:id=if value==0.0 {nil}else{msg_class![env;NSNumber numberWithDouble:value]};
    put(env,this,"itemDuration",object);
}
- (())setItemEndTime:(f64)value {
    let object:id=if value==0.0 {nil}else{msg_class![env;NSNumber numberWithDouble:value]};
    put(env,this,"itemEndTime",object);
}
- (())setItemStartTime:(f64)value {
    let object:id=if value==0.0 {nil}else{msg_class![env;NSNumber numberWithDouble:value]};
    put(env,this,"itemStartTime",object);
}
- (())setItemType:(u32)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedInt:value]};
    put(env,this,"itemType",object);
}
- (())setMediaType:(u32)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedInt:value]};
    put(env,this,"mediaType",object);
}
- (())setOffline:(bool)value {
    let object:id=if value==false {nil}else{msg_class![env;NSNumber numberWithBool:value]};
    put(env,this,"offline",object);
}
- (())setPersistentID:(i64)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithLongLong:value]};
    put(env,this,"persistentID",object);
}
- (())setPersonalizedContainerID:(id)value {put(env,this,"personalizedContainerID",value);}
- (())setSBEnabled:(bool)value {
    let object:id=if value==false {nil}else{msg_class![env;NSNumber numberWithBool:value]};
    put(env,this,"sbEnabled",object);
}
- (())setSourceType:(u32)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedInt:value]};
    put(env,this,"sourceType",object);
}
- (())setStoreAccountID:(u64)value {
    let object:id=if value==0 {nil}else{msg_class![env;NSNumber numberWithUnsignedLongLong:value]};
    put(env,this,"storeAccountID",object);
}
- (())setStoreID:(id)value {put(env,this,"storeID",value);}
- (())setTimedMetadata:(id)value {put(env,this,"timedMetadata",value);}
- (())setTrackInfo:(id)value {put(env,this,"trackInfo",value);}
- (())setRecommendationData:(id)value {put(env,this,"recommendationData",value);}
- (())setStoreFrontID:(id)value {put(env,this,"storeFrontID",value);}
- (())setEventDate:(id)value {put(env,this,"eventDate",value);}
- (())setEventTimeZone:(id)value {put(env,this,"eventTimeZone",value);}
@end
};
