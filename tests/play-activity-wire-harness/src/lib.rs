#[cfg(test)]
#[path = "../../../runtime/src/frameworks/private_media/play_activity/wire.rs"]
mod wire;

#[cfg(test)]
mod tests {
    use super::wire::*;
    use prost::Message;

    #[test]
    fn original_field_tags_and_signed_unsigned_widths_match_wire_bytes() {
        let message = PlayActivity {
            container_id: Some("A".into()),
            container_type: Some(4),
            item_duration: Some(1.5),
            persistent_id: Some(-1),
            store_account_id: Some(u64::MAX),
            store_front_id: Some("US".into()),
            ..Default::default()
        };
        let expected = [
            0x0a, 0x01, 0x41, 0x10, 0x04,
            0x49, 0, 0, 0, 0, 0, 0, 0xf8, 0x3f,
            0x78, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x01,
            0x98, 0x01, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0xff, 0x01,
            0xc2, 0x01, 0x02, 0x55, 0x53,
        ];
        assert_eq!(message.encode_to_vec(), expected);
        assert_eq!(PlayActivity::decode(&expected[..]).unwrap(), message);
    }

    #[test]
    fn zero_presence_binary_data_and_unknown_future_fields() {
        let message = PlayActivity {
            offline: Some(false), sb_enabled: Some(true),
            timed_metadata: Some(vec![0, 255, 128]), track_info: Some(Vec::new()),
            recommendation_data: Some(vec![1]), ..Default::default()
        };
        let mut bytes = message.encode_to_vec();
        bytes.extend_from_slice(&[0xf8, 0x01, 0x01]);
        assert_eq!(PlayActivity::decode(&bytes[..]).unwrap(), message);
        assert!(PlayActivity::decode(&[0u8][..]).is_err());
        assert!(PlayActivity::decode(&[0x49u8, 0][..]).is_err());
    }

    #[test]
    fn non_identity_legacy_enum_domains_are_reversible() {
        assert_eq!((container_to_wire(3), container_to_wire(4)), (4, 3));
        for value in 0..=4 { assert_eq!(container_from_wire(container_to_wire(value)), value); }
        assert_eq!((end_reason_to_wire(9), end_reason_to_wire(11)), (12, 9));
        for value in 0..=14 { assert_eq!(end_reason_from_wire(end_reason_to_wire(value)), value); }
        assert_eq!(container_to_wire(u32::MAX), 0);
        assert_eq!(end_reason_from_wire(i32::MAX), 0);
    }
}
