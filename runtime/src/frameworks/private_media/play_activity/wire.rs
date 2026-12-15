/* This Source Code Form is subject to the terms of the Mozilla Public License, v. 2.0. */
//! SSVPBPlayActivityEvent fields verified against the original ProtocolBuffer writer.
#[derive(Clone, PartialEq, prost::Message)]
pub struct PlayActivity {
    #[prost(string, optional, tag = "1")]
    pub container_id: Option<String>,
    #[prost(int32, optional, tag = "2")]
    pub container_type: Option<i32>,
    #[prost(string, optional, tag = "3")]
    pub device_name: Option<String>,
    #[prost(int32, optional, tag = "4")]
    pub end_reason_type: Option<i32>,
    #[prost(double, optional, tag = "5")]
    pub event_date_timestamp: Option<f64>,
    #[prost(double, optional, tag = "6")]
    pub event_seconds_from_gmt: Option<f64>,
    #[prost(string, optional, tag = "7")]
    pub external_id: Option<String>,
    #[prost(string, optional, tag = "8")]
    pub feature_name: Option<String>,
    #[prost(double, optional, tag = "9")]
    pub item_duration: Option<f64>,
    #[prost(double, optional, tag = "10")]
    pub item_end_time: Option<f64>,
    #[prost(double, optional, tag = "11")]
    pub item_start_time: Option<f64>,
    #[prost(int32, optional, tag = "12")]
    pub item_type: Option<i32>,
    #[prost(int32, optional, tag = "13")]
    pub media_type: Option<i32>,
    #[prost(bool, optional, tag = "14")]
    pub offline: Option<bool>,
    #[prost(int64, optional, tag = "15")]
    pub persistent_id: Option<i64>,
    #[prost(string, optional, tag = "16")]
    pub personalized_container_id: Option<String>,
    #[prost(bool, optional, tag = "17")]
    pub sb_enabled: Option<bool>,
    #[prost(int32, optional, tag = "18")]
    pub source_type: Option<i32>,
    #[prost(uint64, optional, tag = "19")]
    pub store_account_id: Option<u64>,
    #[prost(string, optional, tag = "20")]
    pub store_id: Option<String>,
    #[prost(bytes = "vec", optional, tag = "21")]
    pub timed_metadata: Option<Vec<u8>>,
    #[prost(bytes = "vec", optional, tag = "22")]
    pub track_info: Option<Vec<u8>>,
    #[prost(bytes = "vec", optional, tag = "23")]
    pub recommendation_data: Option<Vec<u8>>,
    #[prost(string, optional, tag = "24")]
    pub store_front_id: Option<String>,
}
pub fn container_to_wire(value: u32) -> i32 {
    [0, 1, 2, 4, 3].get(value as usize).copied().unwrap_or(0)
}
pub fn container_from_wire(value: i32) -> u32 {
    [0, 1, 2, 4, 3].iter().position(|&v| v == value).unwrap_or(0) as u32
}
const END_REASON: [i32; 15] = [0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 13, 9, 10, 11, 14];
pub fn end_reason_to_wire(value: u32) -> i32 {
    END_REASON.get(value as usize).copied().unwrap_or(0)
}
pub fn end_reason_from_wire(value: i32) -> u32 {
    END_REASON.iter().position(|&v| v == value).unwrap_or(0) as u32
}
